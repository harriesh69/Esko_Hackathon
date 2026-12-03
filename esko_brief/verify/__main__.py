"""Verify mode from the command line.

    python -m esko_brief.verify data/artwork.pdf --v2 artwork_v2.pdf --email data/email.txt --spec data/spec.xlsx
    python -m esko_brief.verify data/artwork.pdf --demo-v2 --email data/email.txt --spec data/spec.xlsx

The brief is rebuilt from the email (and --answers), exactly as in the app, then version 2 is checked against it.
--demo-v2 makes a synthetic version 2 with three planted mistakes.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from esko_brief.config import get_settings
from esko_brief.pipeline.eml import load_request
from esko_brief.ui import state
from esko_brief.verify.checks import verify
from esko_brief.verify.demo import demo_v2
from esko_brief.verify.report import verify_pdf


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m esko_brief.verify")
    ap.add_argument("pdf", type=Path, help="version 1: the artwork the brief was written against")
    ap.add_argument("--v2", type=Path, help="version 2 from the designer")
    ap.add_argument("--demo-v2", action="store_true", help="use a synthetic version 2 with planted mistakes")
    ap.add_argument("--email", type=Path, required=True)
    ap.add_argument("--spec", type=Path)
    ap.add_argument("--answers", type=Path, help="YAML of question id -> answer")
    ap.add_argument("--out", type=Path, default=Path("data/out"))
    args = ap.parse_args(argv)
    if bool(args.v2) == args.demo_v2:
        ap.error("give exactly one of --v2 or --demo-v2")
    settings = get_settings()
    request = load_request(args.email, settings.out_dir / "uploads")
    analysis = state.analyze(args.pdf, args.spec, request.text, settings, lambda _: None)
    answers = yaml.safe_load(args.answers.read_text(encoding="utf-8")) if args.answers else {}
    brief = state.rebuild(analysis, answers or {}, settings)
    if args.demo_v2:
        v2, planted = demo_v2(analysis.result, brief.rows, args.pdf)
        print("demo version 2, planted mistakes: " + "; ".join(planted))
    else:
        v2 = args.v2.read_bytes()
    report = verify(args.pdf, v2, brief.rows, brief.do_not_change, analysis.result.elements.elements,
                    analysis.result.model.panels)  # fmt: skip
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / "verify_v2.pdf"
    out.write_bytes(verify_pdf(v2, report))
    print(report.headline())
    for c in report.checks:
        if c.status in ("FAIL", "WARN"):
            print(
                f"  {c.status} {c.what}: {c.element[:50]} | expected {c.expected[:60]} | found {c.found[:60]}"
            )
    print(f"wrote {out}")
    return 1 if report.counts()["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
