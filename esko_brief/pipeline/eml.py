"""A saved email (.eml) -> the change request text plus its attachments.

Gmail ("Download message") and Outlook (save as .eml) both produce this format. Only the standard library is
used: no login, no network. Quoted replies and signatures are cut so the parser reads only the new request.
"""

from __future__ import annotations

import hashlib
import html
import re
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from pathlib import Path

from pydantic import BaseModel

ARTWORK_TYPES = (".pdf",)
SHEET_TYPES = (".xlsx",)
# "On Tue, 2 Dec 2026 at 10:04, Meera <m@x.com> wrote:" and the Outlook header block of a quoted message
_REPLY_START = re.compile(r"^\s*(On .{0,200}wrote:|-{2,}\s*Original Message\s*-{2,}|From: .+)\s*$", re.I)


class Attachment(BaseModel):
    name: str
    size: int
    sha256: str
    role: str  # artwork | content_sheet | other


class EmlMessage(BaseModel):
    sender: str
    date: str
    subject: str
    body: str
    attachments: list[Attachment]

    def header_line(self) -> str:
        return " · ".join(filter(None, [self.sender, self.date, self.subject]))


def _role(name: str) -> str:
    lower = name.lower()
    if lower.endswith(ARTWORK_TYPES):
        return "artwork"
    if lower.endswith(SHEET_TYPES):
        return "content_sheet"
    return "other"


def _html_to_text(markup: str) -> str:
    markup = re.sub(r"(?is)<(script|style).*?</\1>", " ", markup)
    markup = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", markup)
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


_FORWARD = re.compile(r"^\s*-{2,}\s*Forwarded message\s*-{2,}\s*$|^\s*Begin forwarded message:\s*$", re.I)
_HEADER = re.compile(r"^\s*(From|Date|Sent|To|Cc|Subject):\s.*$", re.I)


def new_text_only(body: str) -> str:
    """Drop quoted lines, the quoted thread below a reply header, and a '-- ' signature.

    A forwarded message is the request itself: its header lines are dropped and its text is kept."""
    lines = body.replace("\r\n", "\n").split("\n")
    if any(_FORWARD.match(line) for line in lines):
        lines = [line for line in lines if not (_FORWARD.match(line) or _HEADER.match(line))]
        forwarded = True
    else:
        forwarded = False
    out = []
    for line in lines:
        if line.rstrip() == "--" or (not forwarded and _REPLY_START.match(line)):
            break
        if line.lstrip().startswith(">"):
            continue
        out.append(line.rstrip())
    text = "\n".join(out).strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def _body(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    content = part.get_content()
    return _html_to_text(content) if part.get_content_type() == "text/html" else content


def read_eml(data: bytes) -> tuple[EmlMessage, dict[str, bytes]]:
    """The message and its attachments by file name. Raises ValueError for a file that is not an email."""
    msg = BytesParser(policy=policy.default).parsebytes(data)
    if not any(msg.get(h) for h in ("From", "Subject", "Date")):
        raise ValueError("this file has no email headers")
    files: dict[str, bytes] = {}
    attachments = []
    for part in msg.iter_attachments():
        name = Path(part.get_filename() or "attachment").name
        payload = part.get_payload(decode=True) or b""
        files[name] = payload
        attachments.append(
            Attachment(
                name=name, size=len(payload), sha256=hashlib.sha256(payload).hexdigest(), role=_role(name)
            )
        )
    try:
        date = parsedate_to_datetime(msg["Date"]).strftime("%d %b %Y") if msg["Date"] else ""
    except (TypeError, ValueError):
        date = str(msg["Date"] or "")
    message = EmlMessage(
        sender=str(msg["From"] or ""),
        date=date,
        subject=str(msg["Subject"] or ""),
        body=new_text_only(_body(msg)),
        attachments=attachments,
    )
    return message, files


def pick(message: EmlMessage, role: str) -> Attachment | None:
    """The single attachment with this role; None when there is none or more than one."""
    found = [a for a in message.attachments if a.role == role]
    return found[0] if len(found) == 1 else None


def save_attachments(message: EmlMessage, files: dict[str, bytes], folder: Path) -> dict[str, Path]:
    """Artwork and content sheet saved under folder/<sha256>/<name>; returns role -> path."""
    out = {}
    for role in ("artwork", "content_sheet"):
        a = pick(message, role)
        if a is None:
            continue
        path = folder / a.sha256[:16] / a.name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(files[a.name])
        out[role] = path
    return out


def build_eml(sender: str, subject: str, body: str, attachments: dict[str, bytes]) -> bytes:
    """A standard .eml, used for the downloadable sample and in tests."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "artwork-team@example.com"
    msg["Subject"] = subject
    msg["Date"] = "Tue, 02 Dec 2026 10:04:00 +0530"
    msg.set_content(body)
    for name, data in attachments.items():
        if name.lower().endswith(".pdf"):
            maintype, subtype = "application", "pdf"
        elif name.lower().endswith(".xlsx"):
            maintype, subtype = "application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            maintype, subtype = "application", "octet-stream"
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    return bytes(msg)


class Request(BaseModel):
    """What the pipeline needs from a request file: the text, and any files that came with it."""

    text: str
    header: str = ""
    artwork: Path | None = None
    content_sheet: Path | None = None
    other_files: list[str] = []


def load_request(path: Path, upload_dir: Path) -> Request:
    """A .eml (body + attachments) or a plain text file."""
    data = Path(path).read_bytes()
    if Path(path).suffix.lower() != ".eml":
        return Request(text=data.decode("utf-8-sig").replace("\r\n", "\n"))
    message, files = read_eml(data)
    saved = save_attachments(message, files, upload_dir)
    used = {p.name for p in saved.values()}
    return Request(
        text=message.body,
        header=message.header_line(),
        artwork=saved.get("artwork"),
        content_sheet=saved.get("content_sheet"),
        other_files=[a.name for a in message.attachments if a.name not in used],
    )
