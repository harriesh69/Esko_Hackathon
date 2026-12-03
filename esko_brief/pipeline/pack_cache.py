"""Disk cache for PackModel, keyed by the artwork's sha256.

The key also covers the content sheet (it feeds the barcode comparison), the build options, and a
fingerprint of the extractor code and rules. Changing any extractor file or rule invalidates the cache
automatically, so a stale model is never served after a code change.

Cache files: cache/pack/<key>.json holding {"model": ..., "debug": ...}. The cache dir is gitignored.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from esko_brief.config import REPO_ROOT
from esko_brief.extract import pdf_layers
from esko_brief.model.pack_model import DebugData, PackModel
from esko_brief.pipeline.build_pack import BuildContext, build_pack_model

DEFAULT_CACHE_DIR = REPO_ROOT / "cache" / "pack"
_CODE_GLOBS = [
    "esko_brief/extract/*.py",
    "esko_brief/model/*.py",
    "esko_brief/pipeline/build_pack.py",
    "rules/*.yaml",
]


def code_fingerprint() -> str:
    h = hashlib.sha256()
    for pattern in _CODE_GLOBS:
        for path in sorted(REPO_ROOT.glob(pattern)):
            h.update(path.relative_to(REPO_ROOT).as_posix().encode())
            h.update(path.read_bytes())
    return h.hexdigest()[:16]


def cache_key(pdf_bytes: bytes, spec_bytes: bytes | None, render_check: bool, full_visibility: bool) -> str:
    h = hashlib.sha256()
    h.update(hashlib.sha256(pdf_bytes).digest())
    h.update(hashlib.sha256(spec_bytes or b"").digest())
    h.update(f"render={render_check};full={full_visibility};code={code_fingerprint()}".encode())
    return h.hexdigest()[:32]


def _context_from_model(raw: bytes, model: PackModel) -> BuildContext:
    """Rebuild what later steps need (artwork-only document) without re-running the extraction."""
    declared = [
        int(i.split(":")[1]) for w in model.warnings if w.code == "OCG_NOT_DECLARED" for i in w.item_ids
    ]
    raw = pdf_layers.declare_ocgs(raw, declared)
    all_xrefs = [o.xref for o in model.ocgs]
    structural = [o.xref for o in model.ocgs if o.role != "artwork"]
    ctx = BuildContext(raw=raw, all_xrefs=all_xrefs, structural_xrefs=structural)
    ctx.art_doc = pdf_layers.open_with_ocg_states(raw, all_xrefs, off=structural)
    return ctx


def build_pack_cached(
    pdf_path: str | Path,
    spec_path: str | Path | None = None,
    *,
    render_check: bool = True,
    full_visibility: bool = False,
    use_cache: bool = True,
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> tuple[PackModel, DebugData, BuildContext, bool]:
    """(model, debug, ctx, cache_hit). With use_cache=False the model is rebuilt and the cache refreshed."""
    raw = Path(pdf_path).read_bytes()
    spec_bytes = Path(spec_path).read_bytes() if spec_path else None
    path = Path(cache_dir) / f"{cache_key(raw, spec_bytes, render_check, full_visibility)}.json"

    if use_cache and path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            model = PackModel.model_validate(data["model"])
            debug = DebugData.model_validate(data["debug"])
            model.source.path = str(pdf_path)
            model.stats["cache"] = "hit"
            return model, debug, _context_from_model(raw, model), True
        except Exception:  # noqa: BLE001 - a corrupt cache entry is simply rebuilt
            path.unlink(missing_ok=True)

    model, debug, ctx = build_pack_model(pdf_path, spec_path, render_check, full_visibility)
    model.stats["cache"] = "miss" if use_cache else "disabled"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"model": model.model_dump(mode="json"), "debug": debug.model_dump(mode="json")}
    path.write_text(json.dumps(payload), encoding="utf-8")
    return model, debug, ctx, False
