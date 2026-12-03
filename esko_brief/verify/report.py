"""Verify results as a PDF: version 2 with a box on every check, then a results page."""

from __future__ import annotations

import pymupdf

from esko_brief.verify.checks import VerifyReport

COLOURS = {"FAIL": (0.80, 0.15, 0.15), "WARN": (0.90, 0.55, 0.05), "PASS": (0.15, 0.60, 0.30)}
PAGE_W, PAGE_H, MARGIN, SIZE = 842, 595, 36, 8.5


def _wrap(text: str, width: float, size: float = SIZE) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if pymupdf.get_text_length(trial, fontname="helv", fontsize=size) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + ([line] if line else [])


def verify_pdf(v2: bytes, report: VerifyReport) -> bytes:
    doc = pymupdf.open(stream=v2, filetype="pdf")
    page = doc[0]
    for k, c in enumerate(report.checks, 1):
        if c.bbox is None or c.status not in COLOURS:
            continue
        annot = page.add_rect_annot(pymupdf.Rect(c.bbox) + (-2, -2, 2, 2))
        annot.set_colors(stroke=COLOURS[c.status])
        annot.set_border(width=2.0 if c.status != "PASS" else 0.8)
        annot.set_info(title=f"{c.status}: {c.what}",
                       content=f"{c.element}\nExpected: {c.expected}\nFound: {c.found}\n{c.detail}".strip())  # fmt: skip
        annot.set_popup(pymupdf.Rect(c.bbox) + (0, 0, 180, 80))
        annot.set_open(False)
        annot.update()
        if c.status != "PASS":
            page.insert_text((c.bbox[0], c.bbox[1] - 3), f"{c.status} {k}", fontname="hebo", fontsize=8,
                             color=COLOURS[c.status])  # fmt: skip

    out = doc.new_page(width=PAGE_W, height=PAGE_H)
    y = MARGIN + 10

    def line(text: str, font: str = "helv", size: float = SIZE, colour=(0, 0, 0), indent: float = 0) -> None:
        nonlocal out, y
        for part in _wrap(text, PAGE_W - 2 * MARGIN - indent, size):
            if y > PAGE_H - MARGIN:
                out, y = doc.new_page(width=PAGE_W, height=PAGE_H), MARGIN + 10
            out.insert_text((MARGIN + indent, y), part, fontname=font, fontsize=size, color=colour)
            y += size + 3.5

    line("Verify: version 2 against the approved brief", "hebo", 14)
    line(report.headline(), "hebo", 11, COLOURS["FAIL"] if report.counts()["FAIL"] else COLOURS["PASS"])
    if not report.same_page_size:
        line(
            "The two versions have different page sizes: positions were compared as they are.",
            colour=COLOURS["WARN"],
        )
    y += 6
    for k, c in enumerate(report.checks, 1):
        colour = COLOURS.get(c.status, (0.4, 0.4, 0.4))
        line(f"{k}. {c.status}  {c.what}: {c.element}", "hebo", SIZE, colour)
        line(f"Expected: {c.expected}", indent=14)
        if c.found:
            line(f"Found: {c.found}", indent=14)
        if c.detail:
            line(c.detail, indent=14, colour=(0.35, 0.35, 0.35))
        y += 2
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data
