"""Numbers offered by the tool that cannot be traced to an input or to calculators.py (CLAUDE.md rule 1).

Used by eval/run_eval.py and the UI. Run it on a brief without user answers: typed numbers are not inputs here.
"""

from __future__ import annotations

import re

from esko_brief.model.parsers.net_qty import parse_quantities
from esko_brief.pipeline import calculators as calc
from esko_brief.pipeline.brief_builder import Brief
from esko_brief.pipeline.classify import ClassifyResult

NUMBER = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?")


def is_rounding_of(text: str, value: float) -> bool:
    """True if the printed number equals `value` at the precision it is printed with."""
    decimals = len(text.partition(".")[2])
    return abs(float(text) - calc.round_half_up(value, decimals)) < 1e-9


def untraceable_numbers(brief: Brief, result: ClassifyResult, email: str) -> list[str]:
    """Numbers offered by the tool that are neither in an input nor recomputed by calculators.py."""
    sources = [email] + [e.text for e in result.elements.elements]
    if result.spec:
        sources += [f.value for f in result.spec.fields]
        sources += [f"{n.amount_text} {n.percent_text or ''}" for n in result.spec.nutrients]
    sources.append(result.model.barcode.upc_a or "")
    known = {float(n) for s in sources for n in NUMBER.findall(s)}

    computed = []
    sizes = [
        e.nutrition.serving_size_amount for e in result.elements.of_kind("nutrition_panel_us") if e.nutrition
    ]
    old = [calc.to_grams(q.value, q.unit) for e in result.elements.of_kind("net_qty") for q in e.quantities]
    for q in parse_quantities(email):
        grams = calc.to_grams(q.value, q.unit)
        if grams is None:
            continue
        computed += [grams, calc.g_to_oz(grams)]
        computed += calc.lb_oz(calc.round_half_up(calc.g_to_oz(grams), 2))
        computed += [calc.servings(grams, s) for s in sizes if s]
        computed += [100 * abs(grams - o) / o for o in old if o]

    texts = [r.new for r in brief.rows] + [q.default for q in brief.questions if q.default]
    texts += [r.reason for r in brief.rows if r.key.startswith("ai.")]
    return [
        n
        for t in texts
        for n in NUMBER.findall(t)
        if float(n) not in known and not any(is_rounding_of(n, c) for c in computed)
    ]
