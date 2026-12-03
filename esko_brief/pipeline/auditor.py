"""Audit of the CURRENT artwork (no email involved): rule-driven checks producing one list of Findings.

Check metadata, tolerances and word lists live in rules/checks.yaml and rules/vocabulary.yaml; arithmetic in
calculators.py. Severity is decided in one place (_Audit.add). A finding is REVIEW whenever it rests on
AI-suggested / unclassified / ambiguous evidence or on an assumed input.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from esko_brief.model.elements import ClassifiedPack, Ingredient, LogicalElement
from esko_brief.model.pack_model import PackModel
from esko_brief.pipeline import calculators as calc
from esko_brief.rules_loader import load_rules
from esko_brief.spec.spec_diff import DiffResult
from esko_brief.spec.spec_reader import SpecModel

Severity = Literal["ERROR", "WARNING", "REVIEW"]
_ORDER = {"ERROR": 0, "WARNING": 1, "REVIEW": 2}
NUTRITION_KINDS = ("nutrition_panel_us", "nutrition_table_eu", "nutrition_strip_eu")
CLAIM_KINDS = ("claim_badge", "claim_text", "dietary")


class Finding(BaseModel):
    id: str = ""
    check: str
    severity: Severity
    title: str
    evidence: list[str]  # element ids, "spec:<field>", "panel:<id>"
    explanation: str
    rule_ref: str | None = None
    verified: bool = False
    review_reasons: list[str] = Field(default_factory=list)
    related_diffs: list[str] = Field(default_factory=list)


def _uncertain(*elements: LogicalElement) -> list[str]:
    return [f"{e.id} is {e.confidence}" for e in elements if e.confidence != "RULE"]


class _Audit:
    def __init__(self, model: PackModel, cp: ClassifiedPack, spec: SpecModel | None):
        self.model, self.cp, self.spec = model, cp, spec
        self.cfg = load_rules("checks.yaml")
        self.vocab = load_rules("vocabulary.yaml")
        self.tol = self.cfg["tolerances"]
        self.findings: list[Finding] = []

    def add(
        self, check: str, evidence: list[str], explanation: str, review: list[str] | None = None
    ) -> Finding:
        c = self.cfg["checks"][check]
        review = list(dict.fromkeys(review or []))
        if review or c["basis"] == "comparison":
            severity = "REVIEW"
        elif c["basis"] == "logic":
            severity = "ERROR"
        elif c["basis"] == "regulatory" and c["verified"]:
            severity = c["severity"]
        else:
            severity = "WARNING"
        if c["cfr"] and not c["verified"]:
            explanation += " (rule unverified)"
        f = Finding(
            check=check,
            severity=severity,
            title=c["title"],
            evidence=list(dict.fromkeys(evidence)),
            explanation=explanation,
            rule_ref=c["cfr"],
            verified=c["verified"],
            review_reasons=review,
        )
        self.findings.append(f)
        return f

    # ---------------------------------------------------------------------------------------- helpers

    def visible(self, *kinds: str) -> list[LogicalElement]:
        return [e for e in self.cp.of_kind(*kinds) if e.visible]

    def us_pack(self) -> list[str]:
        """[] when the pack is known to be for the US, else the reason it is not known."""
        if any(e.confidence == "RULE" for e in self.cp.of_kind("nutrition_panel_us")):
            return []
        country = self.spec.get("country") if self.spec else None
        if country and re.search(self.cfg["us_country"], country.value, re.I):
            return []
        return ["not established that this is a US pack"]

    def ingredient_names(self) -> list[tuple[str, LogicalElement]]:
        def walk(items: list[Ingredient]):
            for i in items:
                yield i.name
                yield from walk(i.sub_items)

        return [
            (n, e) for e in self.visible("ingredients") if e.ingredients for n in walk(e.ingredients.items)
        ]

    def matching_ingredients(self, group: str) -> list[tuple[str, LogicalElement]]:
        v = self.vocab[group]
        out = []
        for name, e in self.ingredient_names():
            clean = re.sub(v["exclude"], " ", name, flags=re.I)
            if any(re.search(t, clean, re.I) for t in v["terms"]):
                out.append((name, e))
        return out

    def claims(self, claim: str) -> list[LogicalElement]:
        """Elements making the claim. Rule-identified ones win; AI ones count only when nothing else does."""
        pattern = self.vocab["claims"][claim]
        hits = [
            e
            for e in self.cp.elements
            if e.visible
            and (e.kind in CLAIM_KINDS or e.kind == "mark")
            and re.search(pattern, " ".join(f"{e.text} {e.identified_as or ''}".split()), re.I)
        ]
        return sorted(hits, key=lambda e: e.confidence != "RULE")

    def us_rows(self, key: str):
        for e in self.visible("nutrition_panel_us"):
            row = e.nutrition.row(key) if e.nutrition else None
            if row is not None and row.amount is not None:
                yield e, row

    # ----------------------------------------------------------------------------------------- claims

    def claim_check(self, check: str, claim_elements, against, extra_evidence, extra_text) -> None:
        if not claim_elements or not (against or extra_text):
            return
        core = [e for e in claim_elements if e.confidence == "RULE"] or claim_elements
        parts = []
        if against:
            parts.append("ingredients include " + ", ".join(dict.fromkeys(n for n, _ in against)))
        parts += extra_text
        sources = [e for _, e in against]
        self.add(
            check,
            [e.id for e in claim_elements] + [e.id for e in sources] + extra_evidence,
            f"The pack states '{' '.join(core[0].text.split()) or core[0].identified_as}', but "
            + "; ".join(parts)
            + ".",
            _uncertain(core[0], *sources[:1]),
        )

    def check_claims(self) -> None:
        extra_e, extra_t = [], []
        for e, row in self.us_rows("cholesterol"):
            if row.amount > 0:
                extra_e.append(e.id)
                extra_t.append(f"the nutrition panel declares {row.amount:g}{row.unit or ''} cholesterol")
        self.claim_check(
            "claim_vegan", self.claims("vegan"), self.matching_ingredients("animal_derived"), extra_e, extra_t
        )

        sweet = self.matching_ingredients("sweeteners")
        if not sweet:
            return
        claims = self.claims("no_added_sugar")
        zero = [(e, row) for e, row in self.us_rows("added_sugars") if row.amount == 0]
        if claims:
            self.claim_check(
                "claim_sugar",
                claims,
                sweet,
                [e.id for e, _ in zero],
                ["the nutrition panel declares 0g added sugars"] if zero else [],
            )
        elif zero:
            e = zero[0][0]
            names = ", ".join(dict.fromkeys(n for n, _ in sweet))
            self.add(
                "claim_sugar",
                [e.id, sweet[0][1].id],
                f"The panel declares 0g added sugars, but ingredients include {names}.",
                _uncertain(e, sweet[0][1]),
            )

    def check_allergens(self) -> None:
        ingredients = self.ingredient_names()
        for stmt in self.visible("allergen"):
            if not stmt.allergens:
                continue
            may = " | ".join(stmt.allergens.may_contain)
            contains = " | ".join(stmt.allergens.contains)
            hits, sources = [], []
            for allergen, pattern in self.vocab["allergens"].items():
                found = [(n, e) for n, e in ingredients if re.search(pattern, n, re.I)]
                if found and re.search(pattern, may, re.I) and not re.search(pattern, contains, re.I):
                    hits.append(allergen)
                    sources.append(found[0][1])
            if hits:
                self.add(
                    "allergen_may_contain",
                    [stmt.id] + [e.id for e in sources],
                    f"{', '.join(hits)}: listed as ingredient(s) but declared only as 'may contain'.",
                    _uncertain(stmt, *sources),
                )

    # --------------------------------------------------------------------------------------- nutrition

    def tables(self):
        """(label, evidence, {nutrient: (amount, unit)}, review reasons) for every nutrient table."""
        for e in self.cp.of_kind(*NUTRITION_KINDS):
            t = e.nutrition
            if t is None:
                continue
            review = _uncertain(e)
            if e.kind == "nutrition_strip_eu" and not t.basis:
                review.append("the strip states no basis")
            if not e.visible:
                review.append("this table is not visible on the print")
            values = {r.nutrient: (r.amount, r.unit) for r in t.rows if r.nutrient and r.amount is not None}
            yield f"{e.kind} on {e.panel_name}", [e.id], values, review
        if self.spec and self.spec.nutrients:
            review = []
            if any(n.basis_status == "AMBIGUOUS" for n in self.spec.nutrients):
                review.append("the content sheet's nutrient basis is ambiguous")
            values = {
                n.canonical: (n.amount, n.unit)
                for n in self.spec.nutrients
                if n.canonical and n.amount is not None
            }
            yield "content-sheet nutrient table", ["spec:nutrition"], values, review

    def check_nutrient_tables(self) -> None:
        for label, evidence, v, review in self.tables():

            def g(key, values=v):
                amount, unit = values.get(key, (None, None))
                return calc.to_grams(amount, unit)

            slack = self.tol["nutrient_order_g"]
            problems = []
            for part, whole in (
                ("total_sugars", "total_carbohydrate"),
                ("added_sugars", "total_sugars"),
                ("saturated_fat", "total_fat"),
            ):
                parts = [g(part)]
                name = part
                if part == "saturated_fat" and g("trans_fat") is not None:
                    parts.append(g("trans_fat"))
                    name = "saturated_fat + trans_fat"
                if None in parts or g(whole) is None:
                    continue
                if sum(parts) > g(whole) + slack:
                    problems.append(f"{name} {sum(parts):g}g exceeds {whole} {g(whole):g}g")
            if problems:
                self.add("nutrient_order", evidence, f"{label}: " + "; ".join(problems) + ".", review)

            kcal = v.get("energy_kcal", (None, None))[0]
            estimate = calc.atwater_kcal(g("total_fat"), g("total_carbohydrate"), g("protein"))
            off = calc.relative_difference_pct(kcal, estimate)
            if off is not None and off > self.tol["atwater_pct"]:
                self.add(
                    "calories",
                    evidence,
                    f"{label}: {kcal:g} kcal declared; 9/4/4 estimate from fat, carbohydrate and protein is "
                    f"{estimate:.0f} kcal ({off:.0f}% apart, tolerance {self.tol['atwater_pct']}%).",
                    review,
                )

    def check_percent_dv(self) -> None:
        sources = []
        for e in self.visible("nutrition_panel_us"):
            rows = [(r.nutrient, r.amount, r.unit, r.percent) for r in e.nutrition.rows]
            sources.append((f"US panel on {e.panel_name}", [e.id], rows, _uncertain(e)))
        if self.spec and self.spec.nutrients and not self.us_pack():
            rows = [(n.canonical, n.amount, n.unit, n.percent) for n in self.spec.nutrients]
            review = []
            if any(n.basis_status == "AMBIGUOUS" for n in self.spec.nutrients):
                review.append("the content sheet's nutrient basis is ambiguous")
            sources.append(("content-sheet nutrient table", ["spec:nutrition"], rows, review))
        for label, evidence, rows, review in sources:
            wrong = []
            for nutrient, amount, unit, printed in rows:
                expected = calc.percent_dv(nutrient, amount, unit)
                if expected is None or printed is None:
                    continue
                if abs(printed - calc.round_pct(expected)) > self.tol["percent_dv_points"]:
                    wrong.append(
                        f"{nutrient} {amount:g}{unit}: {printed:g}% printed, {calc.round_pct(expected)}% computed"
                    )
            if wrong:
                self.add(
                    "percent_dv",
                    evidence,
                    f"{label}: " + "; ".join(wrong) + ". Daily values: rules/daily_values.yaml.",
                    review,
                )

    # ---------------------------------------------------------------------------- quantities and servings

    def net_grams(self) -> tuple[float, LogicalElement] | None:
        """Net mass from the artwork, preferring the metric declaration."""
        for system in ("metric", "us"):
            for e in self.visible("net_qty"):
                for q in e.quantities:
                    grams = calc.to_grams(q.value, q.unit)
                    if q.system == system and grams is not None:
                        return grams, e
        return None

    def check_serving_math(self) -> None:
        net = self.net_grams()
        for e in self.visible("nutrition_panel_us"):
            t = e.nutrition
            if net is None or t.servings_per_container is None or t.serving_size_amount is None:
                continue
            review = _uncertain(e, net[1])
            unit = t.serving_size_unit
            if unit is None:
                unit = "g"
                review.append("serving size has no unit; grams assumed")
            size = calc.to_grams(t.serving_size_amount, unit)
            if size is None:
                self.add(
                    "serving_math",
                    [e.id, net[1].id],
                    f"Serving size unit '{unit}' is not a mass, so servings cannot be checked against net quantity.",
                    review + ["serving size cannot be converted to grams"],
                )
                continue
            total = size * t.servings_per_container
            off = calc.relative_difference_pct(total, net[0])
            if off is not None and off > self.tol["serving_math_pct"]:
                self.add(
                    "serving_math",
                    [e.id, net[1].id],
                    f"{t.serving_size_amount:g} {unit} x {t.servings_per_container:g} servings = {total:g} g, "
                    f"but net quantity is {net[0]:g} g.",
                    review,
                )

    def check_net_qty(self) -> None:
        els = self.visible("net_qty")
        pdp = [p for p in self.model.panels if p.is_pdp]
        pdp_ids = {p.id for p in pdp}
        on_pdp = [e for e in els if e.panel_id in pdp_ids]
        problems = []
        if not els:
            problems.append("no net quantity statement was found in the live text")
        elif pdp and not on_pdp:
            where = ", ".join(dict.fromkeys(str(e.panel_name) for e in els))
            problems.append(f"not found on the principal display panel (only on: {where})")
        checked = on_pdp or els
        quantities = [q for e in checked for q in e.quantities]
        for system, name in (("metric", "metric"), ("us", "US customary")):
            if quantities and not any(q.system == system for q in quantities):
                problems.append(f"no {name} unit in the statement")
                if system == "us" and (net := self.net_grams()):
                    problems[-1] += (
                        f" ({net[0]:g} g is {calc.g_to_oz(net[0]):.2f} oz, computed, not rounded to label rules)"
                    )
        review = _uncertain(*checked)
        if not pdp:
            review.append("no principal display panel identified")
            problems.append("cannot tell whether it is on the principal display panel")
        if problems:
            evidence = [e.id for e in els] + [f"panel:{p.id}" for p in pdp]
            self.add("net_qty_pdp", evidence or ["panel:none"], _sentence("; ".join(problems)), review)

        for e in els:
            metric = [calc.to_grams(q.value, q.unit) for q in e.quantities if q.system == "metric"]
            us = [calc.to_grams(q.value, q.unit) for q in e.quantities if q.system == "us"]
            if not metric or not us or metric[0] is None or us[0] is None:
                continue
            off = calc.relative_difference_pct(us[0], metric[0])
            if off > self.tol["net_qty_units_pct"]:
                self.add(
                    "net_qty_agreement",
                    [e.id],
                    f"'{' '.join(e.text.split())}': the two declarations are {off:.1f}% apart.",
                    _uncertain(e),
                )

    # --------------------------------------------------------------------------------- pack-level checks

    def check_manufacturer(self) -> None:
        els = self.visible("manufacturer")
        review = self.us_pack()
        if not els:
            self.add(
                "manufacturer",
                ["panel:none"],
                "No manufacturer or distributor statement was found in the live text.",
                review + ["it may exist as outlined text or a graphic"],
            )
            return
        # the address may be a separate element: judge all statements together
        text = " ".join(" ".join(e.text.split()) for e in els)
        missing = []
        if not re.search(self.cfg["address"]["city_state"], text):
            missing.append("city and state")
        if not re.search(self.cfg["address"]["state_zip"], text):
            missing.append("state and ZIP code")
        if missing:
            self.add(
                "manufacturer",
                [e.id for e in els],
                f"'{text}' has no recognisable {' or '.join(missing)}.",
                review + _uncertain(*els),
            )

    def check_foreign_format(self) -> None:
        for e in self.cp.of_kind("nutrition_table_eu", "nutrition_strip_eu"):
            hidden = "" if e.visible else " It is hidden on the print but still in the file."
            self.add(
                "foreign_format",
                [e.id],
                f"EU-style {e.kind.rsplit('_', 2)[1]} on {e.panel_name}.{hidden}",
                self.us_pack() + _uncertain(e),
            )

    def check_hidden(self) -> None:
        for e in self.cp.elements:
            if e.kind == "dieline_label" or not e.text or e.visibility not in ("hidden", "partially_hidden"):
                continue
            first = " ".join(e.text.split())[:60]
            self.add(
                "hidden_content",
                [e.id],
                f"{e.visibility.replace('_', ' ').capitalize()} text on {e.panel_name}: '{first}'.",
            )

    # ------------------------------------------------------------------------------------- content sheet

    def check_spec_diff(self, diff: DiffResult) -> None:
        by_check = {f.check: f for f in reversed(self.findings)}
        for d in diff.diffs:
            # a diff that says what a specific check already found is attached to it, not repeated
            covering = None
            if d.field == "serving_size":
                covering = by_check.get("serving_math")
            elif d.kind == "NOT_ON_ARTWORK" and d.field in ("net_quantity", "manufacturer"):
                covering = by_check.get({"net_quantity": "net_qty_pdp"}.get(d.field, d.field))
            if covering:
                covering.related_diffs.append(d.id)
                continue
            evidence = [f"spec:{d.field}"] + ([d.artwork_element_id] if d.artwork_element_id else [])
            item = f" '{d.item}'" if d.item else ""
            values = f"sheet: {_short(d.spec_value)} | artwork: {_short(d.artwork_value)}"
            text = f"{d.kind} {d.field}{item}: {values}. {d.detail}".strip()
            mismatch = d.field == "upc" and d.kind == "DIFF" and d.artwork_confidence in (None, "RULE")
            f = self.add("barcode_mismatch" if mismatch else "spec_diff", evidence, text)
            f.related_diffs.append(d.id)


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + "."


def _short(value: str | None, n: int = 60) -> str:
    text = " ".join((value or "-").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def audit(
    model: PackModel, cp: ClassifiedPack, spec: SpecModel | None = None, diff: DiffResult | None = None
) -> list[Finding]:
    a = _Audit(model, cp, spec)
    a.check_claims()
    a.check_allergens()
    a.check_nutrient_tables()
    a.check_percent_dv()
    a.check_serving_math()
    a.check_net_qty()
    a.check_manufacturer()
    a.check_foreign_format()
    a.check_hidden()
    if diff:
        a.check_spec_diff(diff)
    findings = sorted(a.findings, key=lambda f: _ORDER[f.severity])  # stable: check order within a severity
    for n, f in enumerate(findings, start=1):
        f.id = f"f{n:03d}"
    return findings
