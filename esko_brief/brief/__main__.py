"""CLI: python -m esko_brief.brief <artwork.pdf> --email request.txt [--spec content.xlsx] [--answers a.yaml]

Writes data/out/brief.json and brief_summary.txt. OFFLINE=1 uses cached LLM answers only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from esko_brief.brief.report import summary_text
from esko_brief.config import get_settings
from esko_brief.llm.client import LLMClient, LLMError, LLMUnavailable
from esko_brief.pipeline.brief_builder import brief_from_text
from esko_brief.pipeline.classify import classify
from esko_brief.pipeline.eml import load_request


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m esko_brief.brief", description=__doc__)
    ap.add_argument("pdf", type=Path, nargs="?", help="artwork PDF; optional when the .eml attaches one")
    ap.add_argument("--email", type=Path, required=True, help="a .txt request, or a saved email (.eml)")
    ap.add_argument("--spec", type=Path, default=None)
    ap.add_argument("--answers", type=Path, default=None, help="YAML: question id -> answer")
    ap.add_argument("--out", type=Path, default=Path("data/out"))
    args = ap.parse_args(argv)
    request = load_request(args.email, get_settings().out_dir / "uploads")
    args.pdf = args.pdf or request.artwork
    args.spec = args.spec or (request.content_sheet if request.artwork else None)
    if args.pdf is None:
        ap.error("no artwork: pass the PDF, or attach exactly one PDF to the .eml")
    if request.header:
        print(f"email: {request.header}")

    client = LLMClient(get_settings())
    answers = yaml.safe_load(args.answers.read_text(encoding="utf-8")) if args.answers else None
    result = classify(args.pdf, args.spec, llm=client)
    try:
        brief = brief_from_text(result, request.text, client, answers)
    except (LLMUnavailable, LLMError) as exc:
        print(f"ERROR: the email could not be read by the model: {exc}", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "brief.json").write_text(brief.model_dump_json(indent=1), encoding="utf-8")
    text = summary_text(brief)
    (args.out / "brief_summary.txt").write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"\n{client.calls} live LLM call(s), ${client.total_spent():.4f} total spend")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
