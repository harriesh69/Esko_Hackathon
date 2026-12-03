"""CLI: python -m esko_brief.export <artwork.pdf> --email request.txt [--spec content.xlsx]
     python -m esko_brief.export --markup marked_up.pdf [--spec content.xlsx]
     python -m esko_brief.export --demo-markup [--spec content.xlsx]   (writes the demo marked-up PDF too)

Writes the sample exports (no decisions, so DRAFT) to data/out and checks where the boxes landed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from esko_brief.config import get_settings
from esko_brief.export.common import PDF_NAME, XLSX_NAME, file_name, is_draft
from esko_brief.export.pdf import annotated_pdf, misplaced
from esko_brief.export.xlsx import xlsx_bytes
from esko_brief.llm.client import LLMError, LLMUnavailable
from esko_brief.pipeline.eml import load_request
from esko_brief.pipeline.markup import demo_markup
from esko_brief.preview.mockup import mockup_jpeg
from esko_brief.ui import state


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m esko_brief.export", description=__doc__)
    ap.add_argument("pdf", type=Path, nargs="?", help="artwork PDF; optional when the .eml attaches one")
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--email", type=Path, help="a .txt request, or a saved email (.eml)")
    source.add_argument("--markup", type=Path, help="the artwork with the changes marked up as PDF comments")
    source.add_argument("--demo-markup", action="store_true", help="the demo marked-up artwork (data/demo)")
    ap.add_argument("--spec", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=Path("data/out"))
    args = ap.parse_args(argv)
    if args.markup or args.demo_markup:
        return _from_markup(args)
    request = load_request(args.email, get_settings().out_dir / "uploads")
    args.pdf = args.pdf or request.artwork
    args.spec = args.spec or (request.content_sheet if request.artwork else None)
    if args.pdf is None:
        ap.error("no artwork: pass the PDF, or attach exactly one PDF to the .eml")
    if request.header:
        print(f"email: {request.header}")

    try:
        analysis = state.analyze(args.pdf, args.spec, request.text, get_settings(), lambda _: None)
    except (LLMUnavailable, LLMError) as exc:
        print(f"ERROR: no export, the model is unavailable: {exc}", file=sys.stderr)
        return 1
    return _write(analysis, args.pdf, args.out)


def _from_markup(args) -> int:
    args.out.mkdir(parents=True, exist_ok=True)
    if args.demo_markup:
        data = demo_markup(Path("data/artwork.pdf"))
        demo = args.out / "demo_marked_up.pdf"
        demo.write_bytes(data)
        print(f"wrote {demo.resolve()}")
    else:
        data = args.markup.read_bytes()
    try:
        analysis, clean, markup = state.analyze_markup(data, args.spec, get_settings(), lambda _: None)
    except (LLMUnavailable, LLMError) as exc:
        print(f"ERROR: no export, the model is unavailable: {exc}", file=sys.stderr)
        return 1
    print(
        f"comments: {len(markup.comments)}, read by rules: {markup.by_rule}, by the model: {markup.by_model}"
    )
    for line in markup.email.not_understood:
        print(f"  not understood: {line}")
    return _write(analysis, clean, args.out)


def _write(analysis, artwork: Path, out: Path) -> int:
    brief, elements = analysis.brief, analysis.result.elements.elements
    draft = is_draft(brief.rows, finalised=False)
    out.mkdir(parents=True, exist_ok=True)
    image, mock = mockup_jpeg(analysis.result, brief.rows, artwork)
    pdf = annotated_pdf(artwork, brief.rows, brief.questions, elements, finalised=False,
                        after=(image, mock.lines()))  # fmt: skip
    xlsx = xlsx_bytes(brief, brief.rows, finalised=False, describe=lambda e: state.evidence_text(analysis, e))
    for name, data in ((file_name(PDF_NAME, "pdf", draft), pdf), (file_name(XLSX_NAME, "xlsx", draft), xlsx)):
        path = out / name
        path.write_bytes(data)
        print(f"wrote {path.resolve()}")
    total, wrong = misplaced(pdf, artwork, brief.rows, elements)
    print(f"annotations placed: {total - len(wrong)}/{total}")
    for line in mock.warnings():
        print(f"copy-fit: {line}")
    for problem in wrong:
        print(f"  misplaced: {problem}")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
