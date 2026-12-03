"""Phase 2 pipeline: pack model (cached) + content sheet -> classified elements + spec diff."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from esko_brief.llm.client import LLMClient
from esko_brief.model.element_builder import build_elements
from esko_brief.model.element_llm import (
    classify_text_with_llm,
    identify_marks_with_llm,
    merge_logo_lockups,
)
from esko_brief.model.elements import ClassifiedPack
from esko_brief.model.pack_model import DebugData, PackModel
from esko_brief.pipeline.build_pack import BuildContext
from esko_brief.pipeline.pack_cache import build_pack_cached
from esko_brief.spec.spec_diff import DiffResult, diff_spec
from esko_brief.spec.spec_reader import SpecModel, read_spec


@dataclass
class ClassifyResult:
    model: PackModel
    debug: DebugData
    ctx: BuildContext
    spec: SpecModel | None
    elements: ClassifiedPack
    diff: DiffResult | None
    cache_hit: bool


def _refresh_unclassified(cp: ClassifiedPack) -> None:
    """Re-count what is still undecided after the LLM step."""
    left = [e.id for e in cp.elements if e.confidence == "UNCLASSIFIED"]
    cp.warnings = [w for w in cp.warnings if w.code != "UNCLASSIFIED_ELEMENTS"]
    if left:
        cp.warn("UNCLASSIFIED_ELEMENTS", f"{len(left)} elements are still unclassified", left)
    cp.stats["unclassified"] = len(left)
    cp.stats["ai_suggested"] = sum(e.confidence == "AI_SUGGESTED" for e in cp.elements)


def classify(
    pdf: str | Path,
    spec_path: str | Path | None = None,
    use_cache: bool = True,
    llm: LLMClient | None = None,
) -> ClassifyResult:
    """llm=None: rules only (deterministic, no network). With a client, leftovers are classified AI_SUGGESTED."""
    model, debug, ctx, hit = build_pack_cached(pdf, spec_path, use_cache=use_cache)
    spec = read_spec(spec_path) if spec_path else None
    cp = build_elements(model, debug, spec)
    if llm is not None:
        classify_text_with_llm(cp, model, llm)
        identify_marks_with_llm(cp, ctx.art_doc[0], spec, llm)
        merge_logo_lockups(cp)
        _refresh_unclassified(cp)
        cp.stats.update({"llm_calls": llm.calls, "llm_cache_hits": llm.cache_hits})
        cp.stats["llm_cost_usd_this_run"] = round(llm.spent_this_run, 4)
        cp.stats["llm_cost_usd_total"] = round(llm.total_spent(), 4)
    diff = diff_spec(spec, cp, model) if spec else None
    return ClassifyResult(model, debug, ctx, spec, cp, diff, hit)
