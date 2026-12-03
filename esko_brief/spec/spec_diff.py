"""Content sheet vs artwork: real differences only, each with both values and both locations.

Texts are compared after normalize() (whitespace, line breaks, quotes, case, trailing punctuation, optional label
prefix), so cosmetic differences are MATCHes and are not reported. Ingredients and nutrients are compared item
by item. Kinds:
  DIFF            both sides have the field and they differ
  NOT_ON_ARTWORK  the sheet has it, the artwork does not
  NOT_IN_SPEC     the artwork has it, the sheet does not
  AMBIGUOUS       cannot be decided from the data (e.g. a claim that may be an unidentified graphic mark)
Every value is quoted from its source; nothing is computed here.
"""

from __future__ import annotations

import difflib
import re

from pydantic import BaseModel, Field

from esko_brief.model.elements import ClassifiedPack, Ingredient, LogicalElement
from esko_brief.model.pack_model import BBox, PackModel
from esko_brief.model.parsers.ingredients import parse_ingredients
from esko_brief.model.parsers.net_qty import parse_quantities
from esko_brief.rules_loader import load_rules
from esko_brief.spec.spec_reader import SpecField, SpecModel
from esko_brief.text_norm import normalize, words

NEAR_MATCH = 0.85


class SpecDiff(BaseModel):
    id: str = ""
    field: str
    item: str | None = None
    kind: str  # DIFF | NOT_ON_ARTWORK | NOT_IN_SPEC | AMBIGUOUS
    spec_value: str | None = None
    artwork_value: str | None = None
    spec_location: str | None = None
    spec_note: str | None = None
    artwork_element_id: str | None = None
    artwork_panel: str | None = None
    artwork_bbox: BBox | None = None
    artwork_hidden: bool = False
    artwork_confidence: str | None = None  # RULE | AI_SUGGESTED | UNCLASSIFIED
    detail: str = ""


class SuggestedMatch(BaseModel):
    """A claim matched only by an AI-identified mark: not counted as a match until a person confirms it."""

    field: str
    item: str
    element_id: str
    identified_as: str
    reason: str


class DiffResult(BaseModel):
    diffs: list[SpecDiff] = Field(default_factory=list)
    matches: list[str] = Field(default_factory=list)  # "field" or "field:item" that matched
    suggested_matches: list[SuggestedMatch] = Field(default_factory=list)


class _D:
    def __init__(self, spec: SpecModel, cp: ClassifiedPack, model: PackModel):
        self.spec, self.cp, self.model = spec, cp, model
        self.res = DiffResult()

    def add(self, fld: SpecField | None, kind: str, el: LogicalElement | None = None, **kw) -> None:
        # A row that rests on an unconfirmed AI classification is never reported as a settled difference.
        if el is not None and el.confidence == "AI_SUGGESTED":
            note = f"'{el.kind}' for {el.id} is AI_SUGGESTED - confirm first (would be {kind})"
            kw["detail"] = f"{note}; {kw['detail']}" if kw.get("detail") else note
            kind = "AMBIGUOUS"
        self.res.diffs.append(
            SpecDiff(
                field=kw.pop("field", fld.key if fld else "?"),
                kind=kind,
                spec_location=fld.cell if fld else None,
                spec_note=fld.note if fld else None,
                artwork_element_id=el.id if el else None,
                artwork_panel=el.panel_name if el else None,
                artwork_bbox=el.bbox if el else None,
                artwork_hidden=bool(el and not el.visible),
                artwork_confidence=el.confidence if el else None,
                **kw,
            )
        )

    def match(self, name: str) -> None:
        self.res.matches.append(name)

    def elements(self, kind: str) -> list[LogicalElement]:
        els = [e for e in self.cp.elements if e.kind == kind]
        els = [e for e in els if e.visible] or els  # hidden ones only when nothing visible exists
        return [e for e in els if e.confidence == "RULE"] or els  # rule results before AI suggestions


# --------------------------------------------------------------------------------------------- compare modes


def _text(d: _D, f: SpecField) -> None:
    els = d.elements(f.artwork_kind)
    if not els:
        d.add(f, "NOT_ON_ARTWORK", spec_value=f.value, detail=f"no '{f.artwork_kind}' element on the artwork")
        return
    sv = normalize(f.value, f.strip_prefix)
    for e in els:
        if normalize(e.text, f.strip_prefix) == sv:
            d.match(f.key)
            return
    best = max(
        els, key=lambda e: difflib.SequenceMatcher(None, sv, normalize(e.text, f.strip_prefix)).ratio()
    )
    ratio = difflib.SequenceMatcher(None, sv, normalize(best.text, f.strip_prefix)).ratio()
    d.add(
        f,
        "DIFF",
        best,
        spec_value=f.value,
        artwork_value=best.text,
        detail=f"text differs (similarity {ratio:.0%})",
    )


def _contains(d: _D, f: SpecField) -> None:
    els = d.elements(f.artwork_kind)
    sv = normalize(f.value, f.strip_prefix)
    for e in els:
        if sv and sv in normalize(e.text):
            d.match(f.key)
            return
    d.add(
        f,
        "DIFF" if els else "NOT_ON_ARTWORK",
        els[0] if els else None,
        spec_value=f.value,
        detail=f"spec text not found inside '{f.artwork_kind}'",
    )


def _words_on_pdp(d: _D, f: SpecField) -> None:
    pdp = {p.id for p in d.model.panels if p.is_pdp}
    text = " ".join(
        e.text for e in d.cp.elements if e.panel_id in pdp and e.visible and e.kind != "dieline_label"
    )
    have = set(words(text))
    missing = [w for w in words(f.value) if w not in have]
    if not pdp:
        d.add(f, "AMBIGUOUS", spec_value=f.value, detail="no principal display panel identified")
    elif missing:
        d.add(
            f,
            "DIFF",
            spec_value=f.value,
            artwork_value=text,
            detail=f"words not on the principal display panel: {missing}",
        )
    else:
        d.match(f.key)


def _quantity(d: _D, f: SpecField) -> None:
    spec_q = {(q.value, q.unit) for q in parse_quantities(f.value)}
    els = d.elements(f.artwork_kind)
    if not spec_q:
        d.add(f, "AMBIGUOUS", spec_value=f.value, detail="spec value is not a quantity")
        return
    if not els:
        d.add(f, "NOT_ON_ARTWORK", spec_value=f.value, detail="no net quantity statement on the artwork")
        return
    for e in els:
        art_q = {(q.value, q.unit) for q in e.quantities}
        if spec_q & art_q:
            d.match(f.key)
            return
    e = els[0]
    d.add(f, "DIFF", e, spec_value=f.value, artwork_value=e.text, detail="quantity differs")


def _servings(d: _D, f: SpecField) -> None:
    panels = d.elements("nutrition_panel_us")
    try:
        sv = float(f.value)
    except ValueError:
        d.add(f, "AMBIGUOUS", spec_value=f.value, detail="spec value is not a number")
        return
    if not panels or panels[0].nutrition.servings_per_container is None:
        d.add(
            f,
            "NOT_ON_ARTWORK",
            panels[0] if panels else None,
            spec_value=f.value,
            detail="no servings statement",
        )
        return
    e = panels[0]
    av = e.nutrition.servings_per_container
    if av == sv:
        d.match(f.key)
    else:
        d.add(
            f,
            "DIFF",
            e,
            spec_value=f.value,
            artwork_value=f"{av:g} servings per container",
            detail="servings differ",
        )


def _serving_size(d: _D, f: SpecField) -> None:
    panels = d.elements("nutrition_panel_us")
    art = panels[0].nutrition.serving_size_text if panels else None
    if not parse_quantities(f.value):
        d.add(
            f,
            "AMBIGUOUS",
            panels[0] if panels else None,
            spec_value=f.value,
            artwork_value=art,
            detail="spec value is not a quantity; cannot compare",
        )
        return
    if art and normalize(art) == normalize(f.value):
        d.match(f.key)
    else:
        d.add(
            f,
            "DIFF" if art else "NOT_ON_ARTWORK",
            panels[0] if panels else None,
            spec_value=f.value,
            artwork_value=art,
        )


def _claim_names(claim: str) -> list[str]:
    """Alternatives in a claim label: parentheticals dropped, ' / ' separates alternatives."""
    clean = re.sub(r"\(.*?\)", "", claim)
    return [normalize(part) for part in clean.split("/") if normalize(part)]


def _names_in_label(claim: str, label: str) -> list[str]:
    have = set(words(label))
    return [name for name in _claim_names(claim) if set(words(name)) <= have]


def _claims(d: _D, f: SpecField) -> None:
    texts = [e for e in d.cp.elements if e.visible and e.kind != "dieline_label" and e.text]
    unidentified = [e for e in d.cp.elements if e.kind == "mark" and e.confidence == "UNCLASSIFIED"]
    identified = [e for e in d.cp.elements if e.identified_as]
    for claim in [c.strip() for c in re.split(r"\s*;\s*", f.value) if c.strip()]:
        names = _claim_names(claim)
        if any(n in normalize(e.text) for n in names for e in texts):
            d.match(f"{f.key}:{claim}")
            continue
        mark = next((e for e in identified if _names_in_label(claim, e.identified_as)), None)
        if mark:
            d.res.suggested_matches.append(
                SuggestedMatch(
                    field=f.key,
                    item=claim,
                    element_id=mark.id,
                    identified_as=mark.identified_as,
                    reason=mark.reason,
                )
            )
            # "A / B": identifying the mark as B does not show that it is A
            proven = _names_in_label(claim, mark.identified_as)
            for name in [n for n in _claim_names(claim) if n not in proven]:
                d.add(
                    f,
                    "AMBIGUOUS",
                    item=name,
                    spec_value=claim,
                    detail=f"{mark.id} supports only '{', '.join(proven)}'; '{name}' is not proven by the artwork",
                )
        elif unidentified:
            d.add(
                f,
                "AMBIGUOUS",
                item=claim,
                spec_value=claim,
                detail=f"not found as text; may be one of {len(unidentified)} graphic marks not yet identified",
            )
        else:
            d.add(f, "NOT_ON_ARTWORK", item=claim, spec_value=claim, detail="claim not found on the artwork")


def _barcode(d: _D, f: SpecField) -> None:
    bc = d.model.barcode
    el = next(iter(d.elements("barcode")), None)
    if bc.matches_spec is True:
        d.match(f.key)
    elif bc.matches_spec is False:
        d.add(
            f,
            "DIFF",
            el,
            spec_value=f.value,
            artwork_value=bc.upc_a or bc.raw_text,
            detail="decoded barcode differs",
        )
    else:
        d.add(f, "AMBIGUOUS", el, spec_value=f.value, detail="barcode not decoded")


# ------------------------------------------------------------------------------------------ ingredients


def _name(i: Ingredient) -> str:
    return normalize(i.name)


def _pair_items(spec_items: list[Ingredient], art_items: list[Ingredient]):
    pairs, used = [], set()
    for exact in (True, False):
        for s in spec_items:
            if any(p[0] is s for p in pairs):
                continue
            for a in art_items:
                if id(a) in used:
                    continue
                sn, an = _name(s), _name(a)
                ok = (
                    sn == an
                    if exact
                    else (sn in an or an in sn or difflib.SequenceMatcher(None, sn, an).ratio() >= NEAR_MATCH)
                )
                if ok:
                    pairs.append((s, a))
                    used.add(id(a))
                    break
    return pairs


def _lis_members(seq: list[int]) -> set[int]:
    """Indices of a longest increasing subsequence (items outside it are 'out of order')."""
    if not seq:
        return set()
    best = [1] * len(seq)
    prev = [-1] * len(seq)
    for i in range(len(seq)):
        for j in range(i):
            if seq[j] < seq[i] and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
    i = max(range(len(seq)), key=lambda k: best[k])
    out = set()
    while i != -1:
        out.add(i)
        i = prev[i]
    return out


def _carried_qualifier(
    long: Ingredient, short: Ingredient, short_list: list[Ingredient]
) -> Ingredient | None:
    """The earlier item whose leading qualifier may apply to `short`, if `long` is `short` plus that qualifier.

    "Dried Strawberries, Blueberries" can mean dried blueberries. Walk back from `short` over single-word items
    (bare nouns that belong to the same run) until one starts with the qualifier.
    """
    ln, sn = _name(long), _name(short)
    if not ln.endswith(" " + sn):
        return None
    qualifier = ln[: -len(sn)].strip()
    for prev in reversed([i for i in short_list if i.pos < short.pos]):
        if _name(prev).startswith(qualifier + " "):
            return prev
        if len(prev.name.split()) > 1:
            break
    return None


def _ingredients(d: _D, f: SpecField) -> None:
    els = d.elements("ingredients")
    if not els:
        d.add(f, "NOT_ON_ARTWORK", spec_value=f.value, detail="no ingredient list on the artwork")
        return
    e = els[0]
    if normalize(e.text, f.strip_prefix) == normalize(f.value, f.strip_prefix):
        d.match(f.key)
        return
    spec_items = parse_ingredients(f.value).items
    art_items = e.ingredients.items if e.ingredients else parse_ingredients(e.text).items
    pairs = _pair_items(spec_items, art_items)
    paired_spec = {id(s) for s, _ in pairs}
    paired_art = {id(a) for _, a in pairs}

    def add(kind, item, sv, av, detail):
        d.add(f, kind, e, item=item, spec_value=sv, artwork_value=av, detail=detail)

    spec_names = {}
    for s in spec_items:
        if id(s) not in paired_spec:
            first = spec_names.get(_name(s))
            if first is not None:
                add(
                    "DIFF",
                    s.name,
                    s.raw,
                    None,
                    f"listed twice in the content sheet (positions {first} and {s.pos})",
                )
            else:
                add(
                    "NOT_ON_ARTWORK",
                    s.name,
                    s.raw,
                    None,
                    f"content-sheet item {s.pos} is not in the artwork list",
                )
        spec_names.setdefault(_name(s), s.pos)
    for a in art_items:
        if id(a) not in paired_art:
            add("NOT_IN_SPEC", a.name, None, a.raw, f"artwork item {a.pos} is not in the content-sheet list")
    for s, a in pairs:  # one row per paired item, listing every aspect that differs
        aspects = []
        carried = None
        if _name(s) != _name(a):
            long, short, short_list = (
                (s, a, art_items) if len(_name(s)) > len(_name(a)) else (a, s, spec_items)
            )
            carried = _carried_qualifier(long, short, short_list)
            if carried is None:
                aspects.append("name")
        if s.percent != a.percent:
            aspects.append(f"percentage ({s.percent_text or 'none'} vs {a.percent_text or 'none'})")
        ss, asub = [_name(x) for x in s.sub_items], [_name(x) for x in a.sub_items]
        if ss != asub:
            aspects.append("sub-ingredients")
        if (s.qualifier or "") != (a.qualifier or ""):
            aspects.append("qualifier")
        note = ""
        if carried is not None:
            long, short = (s, a) if len(_name(s)) > len(_name(a)) else (a, s)
            qualifier = long.name[: -len(short.name)].strip()
            note = f"'{qualifier}' may carry over from '{carried.name}' to '{short.name}'"
        if aspects:
            add(
                "DIFF",
                s.name,
                s.raw,
                a.raw,
                "differs in " + ", ".join(aspects) + (f"; {note}" if note else ""),
            )
        elif carried is not None:
            add("AMBIGUOUS", s.name, s.raw, a.raw, note + "; confirm which is meant")
    ordered = sorted(pairs, key=lambda p: p[0].pos)
    keep = _lis_members([a.pos for _, a in ordered])
    for k, (s, a) in enumerate(ordered):
        if k not in keep:
            add(
                "DIFF",
                s.name,
                f"position {s.pos}",
                f"position {a.pos}",
                "order differs relative to the other items",
            )
    if not any(x.field == f.key for x in d.res.diffs):
        d.match(f.key)


# ---------------------------------------------------------------------------------------------- nutrients


def _nutrients(d: _D) -> None:
    if not d.spec.nutrients:
        return
    panels = d.elements("nutrition_panel_us")
    if not panels:
        d.add(
            None,
            "NOT_ON_ARTWORK",
            field="nutrition",
            detail="content sheet has nutrients but no US nutrition panel was found",
        )
        return
    e = panels[0]
    basis_note = ""
    if d.spec.nutrients[0].basis_status == "AMBIGUOUS":
        basis_note = f" (spec basis '{d.spec.nutrients[0].basis_label}' is AMBIGUOUS)"
    seen = set()
    for n in d.spec.nutrients:
        fld = SpecField(key="nutrition", label=n.name, value=n.amount_text, cell=n.cell)
        row = e.nutrition.row(n.canonical) if n.canonical else None
        if row is None:
            d.add(
                fld,
                "NOT_ON_ARTWORK",
                e,
                field="nutrition",
                item=n.name,
                spec_value=n.amount_text,
                detail="nutrient not on the panel" + basis_note,
            )
            continue
        seen.add(n.canonical)
        sv = f"{n.amount_text}" + (
            f" {n.percent_text}" if n.percent_text and n.percent_text not in ("—", "-") else ""
        )
        av = f"{row.amount_text}{row.unit or ''}" + (f" {row.percent:g}%" if row.percent is not None else "")
        problems = []
        if n.amount != row.amount:
            problems.append("amount")
        if n.unit and row.unit and n.unit.lower() != row.unit.lower():
            problems.append("unit")
        if n.percent != row.percent:
            problems.append("%DV")
        if problems:
            d.add(
                fld,
                "DIFF",
                e,
                field="nutrition",
                item=n.name,
                spec_value=sv,
                artwork_value=av,
                detail=f"{', '.join(problems)} differ" + basis_note,
            )
        else:
            d.match(f"nutrition:{n.canonical}")
    for row in e.nutrition.rows:
        if row.nutrient and row.nutrient not in seen:
            d.add(
                None,
                "NOT_IN_SPEC",
                e,
                field="nutrition",
                item=row.label,
                artwork_value=f"{row.amount_text}{row.unit or ''}",
                detail="nutrient on the panel but not in the content sheet",
            )


# -------------------------------------------------------------------------------------------------- main

MODES = {
    "text": _text,
    "contains": _contains,
    "words_on_pdp": _words_on_pdp,
    "quantity": _quantity,
    "servings": _servings,
    "serving_size": _serving_size,
    "claims": _claims,
    "barcode": _barcode,
    "ingredients": _ingredients,
}


def diff_spec(spec: SpecModel, cp: ClassifiedPack, model: PackModel) -> DiffResult:
    d = _D(spec, cp, model)
    done = set()
    for f in spec.fields:
        if f.compare in MODES and f.key not in done:
            done.add(f.key)
            MODES[f.compare](d, f)
    _nutrients(d)
    # artwork content the sheet should describe but has no field for
    cfg = load_rules("spec_fields.yaml")
    described = {f.artwork_kind for f in spec.fields if f.artwork_kind}
    for kind in cfg.get("artwork_kinds_expected_in_spec", []):
        if kind in described:
            continue
        for e in cp.of_kind(kind):
            d.add(
                None,
                "NOT_IN_SPEC",
                e,
                field=kind,
                artwork_value=e.text,
                detail=f"artwork has '{kind}' but the content sheet has no such field",
            )
    for n, x in enumerate(d.res.diffs, start=1):
        x.id = f"d{n:03d}"
    return d.res
