"""CLI: python -m esko_brief.extract <artwork.pdf> [--spec content.xlsx] [--out data/out]

Writes pack_model.json, pack_model_debug.json and pack_debug.png, and prints a human-readable summary.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from esko_brief.extract.report import debug_png, summary_text
from esko_brief.pipeline.build_pack import PAGE
from esko_brief.pipeline.pack_cache import build_pack_cached


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m esko_brief.extract", description=__doc__)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--spec", type=Path, default=None, help="content sheet (xlsx) for the barcode comparison")
    ap.add_argument("--out", type=Path, default=Path("data/out"))
    ap.add_argument("--no-render-check", action="store_true", help="skip step B (geometric visibility only)")
    ap.add_argument("--full-visibility", action="store_true", help="render-check every artwork block (slow)")
    ap.add_argument(
        "--no-cache", action="store_true", help="rebuild the pack model instead of using cache/pack"
    )
    args = ap.parse_args(argv)

    t0 = time.perf_counter()
    model, debug, ctx, hit = build_pack_cached(
        args.pdf,
        args.spec,
        render_check=not args.no_render_check,
        full_visibility=args.full_visibility,
        use_cache=not args.no_cache,
    )
    elapsed = time.perf_counter() - t0
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "pack_model.json").write_text(model.model_dump_json(indent=1), encoding="utf-8")
    (args.out / "pack_model_debug.json").write_text(debug.model_dump_json(), encoding="utf-8")
    png = args.out / "pack_debug.png"
    try:
        debug_png(model, ctx.art_doc[PAGE], png)
    except Exception as exc:  # noqa: BLE001 - the PNG is a debugging aid; never fail the run for it
        print(f"WARNING: debug PNG not written: {exc}", file=sys.stderr)
    summary = summary_text(model)
    (args.out / "summary.txt").write_text(summary + "\n", encoding="utf-8")
    print(summary)
    print(f"\npack model: {'cache hit' if hit else 'built'} in {elapsed:.2f}s")
    print(f"wrote {args.out}/pack_model.json, pack_model_debug.json, summary.txt, {png.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
