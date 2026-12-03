"""CLI: python -m esko_brief.audit <artwork.pdf> [--spec content.xlsx] [--out data/out] [--no-llm]

Writes findings.json, audit_summary.txt and audit_debug.png. AI classification is read from the LLM cache only;
run `make classify` first for a new artwork. Never makes a live call.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from esko_brief.audit.report import debug_png, summary_text
from esko_brief.config import get_settings
from esko_brief.llm.client import LLMClient
from esko_brief.pipeline.auditor import audit
from esko_brief.pipeline.classify import classify


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m esko_brief.audit", description=__doc__)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--spec", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=Path("data/out"))
    ap.add_argument("--no-llm", action="store_true", help="rules only")
    args = ap.parse_args(argv)

    llm = None if args.no_llm else LLMClient(get_settings().model_copy(update={"offline": True}))
    r = classify(args.pdf, args.spec, llm=llm)
    findings = audit(r.model, r.elements, r.spec, r.diff)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "findings.json").write_text(
        json.dumps([f.model_dump() for f in findings], indent=1), encoding="utf-8"
    )
    text = summary_text(findings, r)
    (args.out / "audit_summary.txt").write_text(text + "\n", encoding="utf-8")
    debug_png(findings, r, args.out / "audit_debug.png")
    print(text)
    print(f"\nwrote {args.out}/findings.json, audit_summary.txt, audit_debug.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
