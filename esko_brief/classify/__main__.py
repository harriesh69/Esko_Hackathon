"""CLI: python -m esko_brief.classify <artwork.pdf> [--spec content.xlsx] [--out data/out] [--no-cache] [--all]

Writes elements.json, spec.json, spec_diff.json, classify_summary.txt and elements_debug.png, and prints the
element inventory, parsed ingredients and nutrition tables, the content-sheet fields and the spec diff.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from esko_brief.classify.report import debug_png, summary_text
from esko_brief.config import get_settings
from esko_brief.llm.client import LLMClient
from esko_brief.pipeline.classify import classify


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m esko_brief.classify", description=__doc__)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--spec", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=Path("data/out"))
    ap.add_argument("--no-cache", action="store_true", help="rebuild the pack model")
    ap.add_argument("--all", action="store_true", help="list dieline_label elements too")
    ap.add_argument("--no-llm", action="store_true", help="rules only: no LLM or vision step")
    ap.add_argument("--offline", action="store_true", help="LLM answers from cache only (same as OFFLINE=1)")
    args = ap.parse_args(argv)

    t0 = time.perf_counter()
    llm = None
    if not args.no_llm:
        settings = get_settings()
        if args.offline:
            settings = settings.model_copy(update={"offline": True})
        llm = LLMClient(settings)
    r = classify(args.pdf, args.spec, use_cache=not args.no_cache, llm=llm)
    elapsed = time.perf_counter() - t0
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "elements.json").write_text(r.elements.model_dump_json(indent=1), encoding="utf-8")
    if r.spec:
        (args.out / "spec.json").write_text(r.spec.model_dump_json(indent=1), encoding="utf-8")
    if r.diff:
        (args.out / "spec_diff.json").write_text(r.diff.model_dump_json(indent=1), encoding="utf-8")
    try:
        debug_png(r, args.out / "elements_debug.png")
    except Exception as exc:  # noqa: BLE001 - debugging aid only
        print(f"WARNING: elements_debug.png not written: {exc}", file=sys.stderr)
    text = summary_text(r, show_all=args.all)
    (args.out / "classify_summary.txt").write_text(text + "\n", encoding="utf-8")
    print(text)
    print(
        f"\nclassified in {elapsed:.2f}s; wrote {args.out}/elements.json, spec.json, spec_diff.json, classify_summary.txt, elements_debug.png"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
