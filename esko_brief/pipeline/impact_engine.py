"""Change requests -> brief rows and questions, by fixed rules (rules/impacts.yaml). No LLM here.

The result is a pure function of (pack, content sheet, changes, answers): answering a question rebuilds it.
Numbers in a row come from the email, the artwork, the content sheet, calculators.py or a user answer.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from esko_brief.model.elements import ClassifiedPack, Ingredient, LogicalElement
from esko_brief.model.pack_model import PackModel
from esko_brief.model.parsers.ingredients import parse_ingredients
from esko_brief.model.parsers.net_qty import parse_quantities
from esko_brief.pipeline import calculators as calc
from esko_brief.pipeline.auditor import audit
from esko_brief.pipeline.email_parser import ChangeRequest
from esko_brief.pipeline.questions import DESIGNER, Questions
from esko_brief.rules_loader import load_rules
from esko_brief.spec.spec_reader import SpecField, SpecModel
from esko_brief.text_norm import normalize, words

TBD = "TBD"
CONFLICT_CHECKS = ("claim_vegan", "claim_sugar", "allergen_may_contain")
CLAIM_KINDS = ("claim_badge", "claim_text", "dietary", "mark")

Confidence = Literal["CERTAIN", "AI_SUGGESTED", "NEEDS_ANSWER"]


class BriefRow(BaseModel):
    n: int = 0
    key: str  # stable across rebuilds
    element: str
    current: str
    new: str
    location: str
    reason: str
    source: str
    confidence: Confidence
    status: Literal["PENDING", "ACCEPTED", "EDITED", "REJECTED"] = "PENDING"
    deferred: bool = False  # left for the designer to confirm
    element_ids: list[str] = Field(default_factory=list)
    question_ids: list[str] = Field(default_factory=list)
    change_ids: list[str] = Field(default_factory=list)


def _title(text: str) -> str:
    return " ".join(w[:1].upper() + w[1:] for w in text.split())


def _slug(text: str) -> str:
    return "_".join(words(text))[:40] or "x"


def _line(text: str | None) -> str:
    return " ".join((text or "").split())


def _walk(items: list[Ingredient]):
    for i in items:
        yield i
        yield from _walk(i.sub_items)


def _stems(text: str) -> set[str]:
    """Words with a plural "s" removed, so singular and plural names match."""
    return {w[:-1] if len(w) > 2 and w.endswith("s") and not w.endswith("ss") else w for w in words(text)}


def match_items(items: list[Ingredient], name: str) -> list[Ingredient]:
    """Ingredients whose name contains every word of `name`. An exact name wins over partial ones."""
    want = _stems(name)
    hits = [i for i in _walk(items) if want and want <= _stems(i.name)]
    exact = [i for i in hits if normalize(i.name) == normalize(name)]
    return exact or hits


class Engine:
    def __init__(
        self,
        model: PackModel,
        cp: ClassifiedPack,
        spec: SpecModel | None,
        changes: list[ChangeRequest],
        questions: Questions,
    ):
        self.model, self.cp, self.spec, self.changes, self.q = model, cp, spec, changes, questions
        self.rows: dict[str, BriefRow] = {}
        self.targets: dict[str, str] = {}  # change id -> matched ingredient name

    # ---------------------------------------------------------------------------------------- helpers

    def visible(self, *kinds: str) -> list[LogicalElement]:
        return [e for e in self.cp.elements if e.visible and (not kinds or e.kind in kinds)]

    def field(self, key: str) -> SpecField | None:
        return self.spec.get(key) if self.spec else None

    def sheet_location(self, f: SpecField) -> str:
        return f"Content sheet, {f.cell} ({f.label})"

    def row(
        self,
        change: ChangeRequest,
        topic: str,
        *,
        element: str,
        current: str,
        new: str,
        reason: str,
        el: LogicalElement | None = None,
        location: str | None = None,
        questions: tuple[str, ...] = (),
        rule: str | None = None,
        confidence: Confidence = "CERTAIN",
    ) -> BriefRow:
        key = f"{change.id}.{topic}"
        answers = [self.q.items[qid] for qid in questions]
        deferred = any(a.answer == DESIGNER for a in answers)
        if any(a.answer is None for a in answers) or deferred or new.startswith(TBD):
            confidence = "NEEDS_ANSWER"
        elif el is not None and el.confidence != "RULE" and confidence == "CERTAIN":
            confidence = "AI_SUGGESTED"
        source = [f'Email: "{_line(change.email_quote)}"', f"rule impacts.{change.kind}.{rule or topic}"]
        source += [f"user answer {a.id} = {a.answer}" for a in answers if a.answer]
        row = BriefRow(
            key=key,
            element=element,
            current=_line(current) or "(none)",
            new=new,
            location=location or (f"{el.panel_name} ({el.id})" if el else "Not on the artwork"),
            reason=reason,
            source="; ".join(source),
            confidence=confidence,
            deferred=deferred,
            element_ids=[el.id] if el else [],
            question_ids=list(questions),
            change_ids=[change.id],
        )
        self.rows[key] = row
        for qid in questions:
            self.q.blocks(qid, key)
        return row

    def answered(self, qid: str, fallback: str = TBD) -> str:
        a = self.q.items[qid].answer
        if a == DESIGNER:
            return f"{TBD}: designer to confirm"
        return a or fallback

    # ------------------------------------------------------------------------------------- net quantity

    def quantity(self, text: str | None):
        found = parse_quantities(text or "")
        return found[0] if found else None

    def new_grams(self, c: ChangeRequest) -> float | None:
        q = self.quantity(c.new_value)
        return calc.to_grams(q.value, q.unit) if q else None

    def old_quantity(self, c: ChangeRequest):
        """The quantity being replaced: from the email, else the single mass printed on the artwork."""
        stated = self.quantity(c.old_value)
        if stated:
            return stated
        printed = [q for e in self.visible("net_qty") for q in e.quantities if calc.to_grams(q.value, q.unit)]
        metric = [q for q in printed if q.system == "metric"] or printed
        return metric[0] if len({calc.to_grams(q.value, q.unit) for q in metric}) == 1 else None

    def old_grams(self, c: ChangeRequest) -> float | None:
        q = self.old_quantity(c)
        return calc.to_grams(q.value, q.unit) if q else None

    def old_label(self, c: ChangeRequest) -> str:
        if c.old_value:
            return c.old_value
        q = self.old_quantity(c)
        return f"{q.raw} (read from the artwork)" if q else "the current value"

    def declaration(self, c: ChangeRequest) -> str | None:
        """Dual declaration with the unit the email did not give computed. Format and rounding unverified."""
        q, grams = self.quantity(c.new_value), self.new_grams(c)
        if grams is None:
            return None
        return calc.net_wt_statement(grams, _line(c.new_value), q.system == "metric")

    def no_format(self, c: ChangeRequest) -> str | None:
        """Why no statement can be proposed for this mass, or None when one can."""
        if self.new_grams(c) is None or self.declaration(c) is not None:
            return None
        return load_rules("impacts.yaml")["why"]["net_over_limit"]

    def net_statements(self, c: ChangeRequest) -> None:
        old_g = self.old_grams(c)
        els = [
            e
            for e in self.visible("net_qty")
            if old_g is None or any(calc.to_grams(q.value, q.unit) == old_g for q in e.quantities)
        ]
        unsupported = self.no_format(c)
        proposal = None if unsupported else self.declaration(c) or c.new_value
        qid = f"{c.id}.net_format"
        self.q.ask(
            qid,
            f"{'Provide' if unsupported else 'Confirm'} the new net quantity statement for '{c.new_value}'.",
            "net_over_limit" if unsupported else "net_format",
            default=proposal,
        )
        reason = f"Net quantity changes from {self.old_label(c)} to {c.new_value}."
        if unsupported:
            reason += f" {unsupported}"
        if not els:
            self.row(
                c,
                "net_statement",
                element="Net quantity statement",
                current=f"no statement showing {c.old_value or 'a quantity'} was found",
                new=self.answered(qid),
                reason=reason,
                questions=(qid,),
            )
        for e in els:
            self.row(
                c,
                f"net_statement.{e.id}",
                element="Net quantity statement",
                current=e.text,
                new=self.answered(qid),
                reason=reason,
                el=e,
                questions=(qid,),
                rule="net_statements",
            )

    def net_on_pdp(self, c: ChangeRequest) -> None:
        pdp = [p for p in self.model.panels if p.is_pdp]
        if not pdp or any(e.panel_id == pdp[0].id for e in self.visible("net_qty")):
            return
        qid = f"{c.id}.pdp"
        a = self.q.ask(
            qid,
            "Add the net quantity statement to the front panel as well?",
            "pdp",
            default="yes",
            options=["yes", "no", DESIGNER],
        )
        if a == "no":
            return
        fmt = f"{c.id}.net_format"
        statement = self.answered(fmt)
        reason = "No net quantity statement on the front panel today (21 CFR 101.7, unverified)."
        if unsupported := self.no_format(c):
            reason += f" {unsupported}"
        self.row(
            c,
            "net_on_pdp",
            element="Net quantity on principal display panel",
            current="(none)",
            new=statement if a == "yes" else self.answered(qid) if a == DESIGNER else TBD,
            location=f"{pdp[0].name} (principal display panel)",
            reason=reason,
            questions=(qid, fmt),
        )

    def servings(self, c: ChangeRequest) -> None:
        grams = self.new_grams(c)
        for e in self.visible("nutrition_panel_us"):
            t = e.nutrition
            if t is None or t.servings_per_container is None:
                continue
            usable = calc.to_grams(t.serving_size_amount, t.serving_size_unit)
            qids: tuple[str, ...] = ()
            if usable is None:
                qid = f"{c.id}.serving_size_g"
                printed = _line(t.serving_size_text) or "nothing"
                self.q.ask(
                    qid,
                    f"What is the serving size in grams? The pack prints '{printed}'.",
                    "serving_size",
                    numeric=True,
                )
                qids = (qid,)
                a = self.q.items[qid].answer
                if a and a != DESIGNER:
                    usable = float(a.replace(",", "."))
                    # the printed size has no usable unit: the answer is what the label should say
                    self.row(
                        c,
                        "serving_size",
                        element="Serving size",
                        current=printed,
                        new=f"{usable:g}g",
                        reason=f"The pack prints '{printed}' without a usable unit; the answer gives the serving size "
                        "in grams. Household measure and format to confirm (21 CFR 101.9(b), unverified).",
                        el=e,
                        questions=qids,
                    )
            count = calc.servings(grams, usable)
            new = (
                TBD
                if count is None
                else f"{calc.round_half_up(count, 1):g} (computed; confirm label rounding)"
            )
            self.row(
                c,
                "servings",
                element="Servings per container",
                current=f"{t.servings_per_container:g}",
                new=new,
                reason="Servings depend on the net quantity."
                + (f" {grams:g} g / {usable:g} g." if grams and usable else "")
                + " Any per-container nutrition values must follow.",
                el=e,
                questions=qids,
            )

    def sheet_quantity(self, c: ChangeRequest) -> None:
        f = self.field("net_quantity")
        if f:
            new, qids = _line(c.new_value), ()
            q, grams = self.quantity(c.new_value), self.new_grams(c)
            if q and q.system == "us":
                new, qids = f"{calc.round_pct(grams)} g ({new})", (f"{c.id}.net_format",)
                if self.q.items[qids[0]].answer is None:
                    new = f"{TBD}: {new} to confirm"
            self.row(
                c,
                "sheet_quantity",
                element="Content sheet: net quantity",
                current=f.value,
                new=new,
                location=self.sheet_location(f),
                reason="The content sheet must match the new pack.",
                questions=qids,
            )

    def ids_with_quantity(self, c: ChangeRequest) -> None:
        old, new, grams = self.old_quantity(c), self.quantity(c.new_value), self.new_grams(c)
        if not (self.spec and old and new and grams):
            return
        # the identifier keeps its own unit
        if new.unit == old.unit:
            number = f"{new.value:g}"
        else:
            number = f"{calc.round_half_up(grams / calc.to_grams(1, old.unit)):g}"
        pattern = re.compile(rf"(?<![\d.]){re.escape(f'{old.value:g}')}(?=\s*{old.unit}(?![a-z]))", re.I)
        for f in self.spec.fields:
            if f.compare != "none" or not pattern.search(f.value) or " " in f.value.strip():
                continue
            proposal = pattern.sub(number, f.value)
            cell = f.cell.split("!")[-1]
            qid = f"{c.id}.id_{cell}"
            self.q.ask(qid, f"Should '{f.label}' {f.value} become {proposal}?", "id", default=proposal)
            self.row(
                c,
                f"id_{cell}",
                element=f"Content sheet: {f.label}",
                current=f.value,
                new=self.answered(qid),
                location=self.sheet_location(f),
                reason="The identifier contains the old quantity.",
                questions=(qid,),
                rule="ids_with_quantity",
            )

    def carton_size(self, c: ChangeRequest) -> None:
        old_g = self.old_grams(c)
        grams = self.new_grams(c)
        change = ""
        if old_g and grams:
            change = f" The fill changes by {calc.round_pct(100 * (grams - old_g) / old_g):+d}%."
        qid = f"{c.id}.carton"
        self.q.ask(
            qid,
            f"Does the current carton (dieline) still fit?{change}",
            "carton",
            options=["keep current dieline", "new dieline needed", DESIGNER],
        )
        self.row(
            c,
            "carton",
            element="Carton dieline",
            current="current dieline",
            new=self.answered(qid),
            location="Whole pack",
            reason=f"Net quantity changes.{change}",
            questions=(qid,),
            rule="carton_size",
        )

    # --------------------------------------------------------------------------------------- ingredients

    def ingredient_list(self) -> LogicalElement | None:
        return next((e for e in self.visible("ingredients") if e.ingredients), None)

    def find_item(self, c: ChangeRequest, name: str | None = None) -> Ingredient | None:
        """The listed ingredient the change refers to; asks when it is not exactly one."""
        el = self.ingredient_list()
        if el is None:
            return None
        name = name or c.old_value
        hits = match_items(el.ingredients.items, name)
        if len(hits) == 1:
            return hits[0]
        names = [i.name for i in (hits or el.ingredients.items)]
        qid = f"{c.id}.which_ingredient"
        a = self.q.ask(
            qid,
            f"Which listed ingredient does '{name}' mean?",
            "target",
            options=names,
        )
        return next((i for i in _walk(el.ingredients.items) if a and normalize(i.name) == normalize(a)), None)

    def organic_question(self, c: ChangeRequest) -> str | None:
        """The question id when the pack makes an organic claim, else None."""
        if not c.new_value or "organic" in words(c.new_value):
            return None
        if not any(re.search(r"\borganic\b", e.text, re.I) for e in self.visible(*CLAIM_KINDS)):
            return None
        qid = f"{c.id}.organic"
        self.q.ask(
            qid,
            f"Is the {c.new_value} certified organic, as the pack's organic claim implies?",
            "organic",
            default="yes",
            options=["yes", "no", DESIGNER],
        )
        return qid

    def new_name(self, c: ChangeRequest) -> tuple[str, str]:
        """(name of the incoming ingredient, note for the reason) given the organic answer."""
        name = _title(c.new_value)
        qid = self.organic_question(c)
        answer = self.q.items[qid].answer if qid else None
        if answer == "yes":
            return f"Organic {name}", " Confirmed certified organic."
        if answer == "no":
            return name, " Not certified organic: review the pack's organic claim."
        if answer == DESIGNER:
            return name, " Organic status: designer to confirm."
        return name, ""

    def source_conflict(self, c: ChangeRequest, printed: Ingredient) -> tuple[str | None, str, str]:
        """(question id, confirmed current text, note) when artwork and content sheet disagree today."""
        sheet = next(iter(self.sheet_items(c, printed.name if c.kind == "percentage_change" else None)), None)
        if sheet is None or sheet.percent == printed.percent:
            return None, printed.raw, ""
        qid = f"{c.id}.source_conflict"
        a = self.q.ask(
            qid,
            f"Which is correct today: artwork '{printed.raw}' or content sheet '{sheet.raw}'?",
            "conflict",
            default="artwork",
            options=["artwork", "content sheet", DESIGNER],
        )
        note = f" The sources disagree today: artwork '{printed.raw}', content sheet '{sheet.raw}'."
        if a == "artwork":
            return qid, printed.raw, note + " Confirmed: the artwork is right, the sheet is wrong."
        if a == "content sheet":
            return qid, sheet.raw, note + " Confirmed: the sheet is right, the print is wrong today."
        return qid, printed.raw, note

    def sheet_missing(self, c: ChangeRequest, item: Ingredient) -> None:
        f = self.field("ingredients")
        if f is None or self.sheet_items(c):
            return
        qid = f"{c.id}.sheet_missing"
        a = self.q.ask(
            qid,
            f"The content sheet ingredient list does not contain '{item.name}', although the artwork does. "
            "Should the sheet be updated?",
            "conflict",
            options=["update the content sheet", "leave the content sheet", DESIGNER],
        )
        if a and a != "leave the content sheet":
            incoming = self.new_name(c)[0] if c.new_value else None
            self.row(
                c,
                "sheet_missing",
                element="Content sheet: ingredient list",
                current=f"'{item.name}' is not listed",
                new=self.answered(qid)
                if a == DESIGNER
                else f"add {incoming}"
                if incoming
                else "check the list",
                location=self.sheet_location(f),
                reason="The content sheet disagrees with the artwork.",
                questions=(qid,),
                rule="sheet_missing",
            )

    def ingredient_item(self, c: ChangeRequest) -> None:
        el = self.ingredient_list()
        new_name, organic_note = self.new_name(c) if c.new_value else (None, "")
        organic = self.organic_question(c)
        extra = (organic,) if organic else ()
        if el is None:
            self.clarify(c, "No ingredient list was found on the artwork.")
            return
        if c.kind == "ingredient_add":
            qid = f"{c.id}.percent"
            a = self.q.ask(qid, f"What percentage of the recipe is {c.new_value}?", "percent", numeric=True)
            new = f"{new_name} ({a.rstrip('% ')}%)" if a and a != DESIGNER else new_name
            self.row(
                c,
                "ingredient_item",
                element=f"Ingredients: add {new_name}",
                current="(not listed)",
                new=new,
                el=el,
                reason="New ingredient; its position in the list follows its weight." + organic_note,
                questions=(qid, *extra),
            )
            return
        item = self.find_item(c)
        if item is None:
            qid = f"{c.id}.which_ingredient"
            self.row(
                c,
                "ingredient_item",
                element="Ingredients",
                current=f"'{c.old_value}' not matched to one ingredient",
                new=TBD,
                el=el,
                reason="The ingredient to change is not identified.",
                questions=(qid,) if qid in self.q.items else (),
            )
            return
        self.targets[c.id] = item.name
        self.sheet_missing(c, item)
        where = f"item {item.pos} of the list"
        if c.kind == "ingredient_remove":
            self.row(
                c,
                "ingredient_item",
                element=f"Ingredients: {item.name}",
                current=item.raw,
                new="(remove)",
                el=el,
                reason=f"Removed from the recipe ({where}).",
            )
            return
        source_qid, current, conflict_note = self.source_conflict(c, item)
        qids = [*extra] + ([source_qid] if source_qid else [])
        new = new_name
        if item.percent is not None:
            qid = f"{c.id}.percent"
            now = parse_ingredients(current).items[0].percent_text or item.percent_text
            a = self.q.ask(
                qid,
                f"What percentage of the recipe is {c.new_value}? ({item.name} is {now} today.)",
                "percent",
                numeric=True,
            )
            qids.append(qid)
            new = f"{new_name} ({TBD if not a or a == DESIGNER else a.rstrip('% ')}%)"
        self.row(
            c,
            "ingredient_item",
            element=f"Ingredients: {item.name}",
            current=item.raw,
            new=new,
            el=el,
            reason=f"Recipe change ({where}). Confirm the order by weight still holds."
            + organic_note
            + conflict_note,
            questions=tuple(qids),
        )

    def sheet_items(self, c: ChangeRequest, name: str | None = None) -> list[Ingredient]:
        f = self.field("ingredients")
        return match_items(parse_ingredients(f.value).items, name or c.old_value) if f else []

    def ingredient_sheet(self, c: ChangeRequest) -> None:
        f = self.field("ingredients")
        item = next(iter(self.sheet_items(c)), None)
        if item is None:
            return
        new, organic_note = self.new_name(c) if c.new_value else ("(remove)", "")
        pct = self.q.items.get(f"{c.id}.percent")
        qids = [q for q in (f"{c.id}.organic", f"{c.id}.source_conflict") if q in self.q.items]
        if c.new_value and (item.percent is not None or pct):
            given = pct.answer if pct and pct.answer != DESIGNER else None
            new += f" ({given.rstrip('% ') if given else TBD}%)"
            if pct:
                qids.append(pct.id)
        current, conflict_note = item.raw, ""
        name = self.targets.get(c.id)
        el = self.ingredient_list()
        printed = next((i for i in _walk(el.ingredients.items) if i.name == name), None) if el else None
        if printed:
            qid, confirmed, conflict_note = self.source_conflict(c, printed)
            if qid and self.q.items[qid].answer not in (None, DESIGNER):
                current = f"{item.raw} (confirmed current value: {confirmed})"
        self.row(
            c,
            "ingredient_sheet0",
            element="Content sheet: ingredient list",
            current=current,
            new=new,
            location=self.sheet_location(f),
            reason="The content sheet must match the new recipe." + organic_note + conflict_note,
            questions=tuple(qids),
            rule="ingredient_sheet",
        )

    def sweetener_field(self, c: ChangeRequest) -> None:
        f = self.field("nutritive_sweetener")
        if not f or not c.old_value:
            return
        parts = [p.strip() for p in f.value.split(",") if p.strip()]
        want = _stems(c.old_value)
        if not any(want <= _stems(p) for p in parts):
            return
        new = [_title(c.new_value) if want <= _stems(p) and c.new_value else p for p in parts]
        if not c.new_value:
            new = [p for p in parts if not want <= _stems(p)]
        self.row(
            c,
            "sweetener",
            element="Content sheet: nutritive sweetener",
            current=f.value,
            new=", ".join(new) or "(none)",
            location=self.sheet_location(f),
            reason="The sweetener field names the changed ingredient.",
            rule="sweetener_field",
        )

    def organic_status(self, c: ChangeRequest) -> None:
        self.organic_question(c)  # normally asked already, with the rows it changes

    def contains_statement(self, c: ChangeRequest) -> str:
        """'Contains: ...' for the listed allergens in the recipe after this email's ingredient changes."""
        changes = [x for x in self.changes if x.kind.startswith("ingredient_")]
        names = []
        for e in self._apply(changes).elements:
            if e.visible and e.kind == "ingredients" and e.ingredients:
                names += [i.name for i in _walk(e.ingredients.items)]
        vocab = load_rules("vocabulary.yaml")["allergens"]
        found = [a for a, p in vocab.items() if any(re.search(p, n, re.I) for n in names)]
        return f"Contains: {', '.join(_title(a) for a in found)}."

    def allergens(self, c: ChangeRequest) -> None:
        stmt = next(iter(self.visible("allergen")), None)
        vocab = load_rules("vocabulary.yaml")["allergens"]
        hits = [a for a, p in vocab.items() if c.new_value and re.search(p, c.new_value, re.I)]
        qid = f"{c.id}.allergen"
        subject = c.new_value or f"removal of {c.old_value}"
        default = "no change"
        if hits:
            default = self.contains_statement(c)
            text = f"Confirm the allergen statement for {subject} ({', '.join(hits)})."
        else:
            text = f"Allergens: does the {subject} (or its supplier's process) change the statement?"
        answer = self.q.ask(qid, text, "allergen", default=default)
        item_row = self.rows.get(f"{c.id}.ingredient_item")
        if not hits and answer and answer.casefold() == "no change":
            if item_row:
                item_row.reason += " Allergens confirmed unchanged."
                item_row.source += f"; user answer {qid} = {answer}"
            return
        if not hits and not answer:
            return
        self.row(
            c,
            "allergen",
            element="Allergen statement",
            current=stmt.text if stmt else "(none)",
            new=self.answered(qid),
            el=stmt,
            reason=f"The new ingredient contains a listed allergen: {', '.join(hits)}. Review the existing "
            "'may contain' wording as well."
            if hits
            else "The user reports an allergen change.",
            questions=(qid,),
            rule="allergens",
        )

    def nutrition_values(self, c: ChangeRequest) -> None:
        # one row for the whole recipe change, however many ingredients move
        existing = next((r for r in self.rows.values() if r.key.endswith(".nutrition")), None)
        if existing:
            existing.change_ids.append(c.id)
            existing.source += f'; Email: "{_line(c.email_quote)}"'
            return
        panel = next(iter(self.visible("nutrition_panel_us")), None)
        qid = "recipe.nutrition"
        self.q.ask(qid, "Provide the new lab-analysed Nutrition Facts values.", "nutrition", min_values=3)
        self.row(
            c,
            "nutrition",
            element="Nutrition Facts values",
            current="current panel values",
            new=self.answered(qid),
            el=panel,
            reason="The recipe changes, so every nutrient value and %DV must be re-checked.",
            questions=(qid,),
            rule="nutrition_values",
        )

    def percentage_item(self, c: ChangeRequest) -> None:
        el = self.ingredient_list()
        item = self.find_item(c, c.target) if el else None
        if item is None:
            self.clarify(c, "The ingredient is not identified on the artwork.")
            return
        pct = c.new_value.strip().rstrip("% ").strip()
        source_qid, _, note = self.source_conflict(c, item)
        qids = (source_qid,) if source_qid else ()
        self.row(
            c,
            "percentage_item",
            element=f"Ingredients: {item.name}",
            current=item.raw,
            new=f"{item.name} ({pct}%)",
            el=el,
            reason="The share of this ingredient changes. Confirm the order by weight still holds." + note,
            questions=qids,
        )
        f = self.field("ingredients")
        sheet = next(iter(self.sheet_items(c, item.name)), None)
        if f and sheet:
            self.row(
                c,
                "percentage_sheet",
                element="Content sheet: ingredient list",
                current=sheet.raw,
                new=f"{sheet.name} ({pct}%)",
                location=self.sheet_location(f),
                reason="The content sheet must match the new recipe." + note,
                questions=qids,
                rule="percentage_item",
            )

    def mentioning(self, text: str, skip: tuple[str, ...]) -> list[SpecField]:
        want = _stems(text)
        fields = self.spec.fields if self.spec else []
        return [f for f in fields if f.key not in skip and want and want <= _stems(f.value)]

    def sheet_mentions(self, c: ChangeRequest) -> None:
        """Other content-sheet fields naming the ingredient: asked, a row only if something must change."""
        for f in self.mentioning(c.target, ("ingredients",)):
            cell = f.cell.split("!")[-1]
            qid = f"{c.id}.mention_{cell}"
            a = self.q.ask(
                qid,
                f"Content sheet '{f.label}' mentions {c.target}. Does it need a change?",
                "sheet_mention",
                default="no change",
            )
            if a and a.casefold() != "no change":
                self.row(
                    c,
                    f"mention_{cell}",
                    element=f"Content sheet: {f.label}",
                    current=f.value,
                    new=self.answered(qid),
                    location=self.sheet_location(f),
                    reason="The field mentions the changed ingredient.",
                    questions=(qid,),
                    rule="sheet_mentions",
                )

    def sheet_claim_mentions(self, c: ChangeRequest) -> None:
        claim = c.old_value or c.target
        if not claim or not self.spec:
            return
        wanted = normalize(claim).strip("\"' ")
        for f in self.spec.fields:
            if wanted not in normalize(f.value):
                continue
            separator = "; " if ";" in f.value else ", "
            parts = [p.strip() for p in re.split(r"[;,]", f.value) if p.strip()]
            kept = [p for p in parts if wanted not in normalize(p)]
            cell = f.cell.split("!")[-1]
            qid = f"{c.id}.sheet_claim_{cell}"
            self.q.ask(
                qid,
                f"Content sheet '{f.label}' also states '{claim}'. Remove it there too?",
                "sheet_mention",
                default=separator.join(kept) or "(remove)",
            )
            self.row(
                c,
                f"sheet_claim_{cell}",
                element=f"Content sheet: {f.label}",
                current=f.value,
                new=self.answered(qid),
                location=self.sheet_location(f),
                reason=f"The content sheet states the removed claim ('{claim}').",
                questions=(qid,),
                rule="sheet_claim_mentions",
            )

    # ----------------------------------------------------------------------------- copy, claims, barcode

    def containing(self, text: str, elements: list[LogicalElement]) -> list[LogicalElement]:
        want = normalize(text).strip("\"' ")
        return [e for e in elements if want and e.kind != "dieline_label" and want in normalize(e.text)]

    def unnamed_copy(self, c: ChangeRequest, new: str) -> None:
        """The email changes "the tagline" without quoting it: confirm or choose, never replace by kind."""
        lines: dict[str, list[LogicalElement]] = {}
        for e in self.visible("marketing_copy"):
            lines.setdefault(normalize(e.text), []).append(e)
        candidates = {_line(els[0].text): els for els in lines.values()}
        what = c.target or "line"
        chosen, answered = None, False
        if len(candidates) == 1:
            line = next(iter(candidates))
            qid = f"{c.id}.confirm_line"
            a = self.q.ask(
                qid,
                f"Replace '{line}' with '{new}'?",
                "which_line",
                default="yes",
                options=["yes", "no", DESIGNER],
            )
            if a == "no":
                return
            chosen, answered = line, a == "yes"
        else:
            qid = f"{c.id}.which_line"
            listed = self.field("marketing_copy")
            hint = f" The content sheet's marketing copy is '{_line(listed.value)}'." if listed else ""
            # the one candidate the content sheet names as marketing copy is offered, never applied unconfirmed
            sheet = normalize(listed.value) if listed else ""
            matches = [line for line in candidates if sheet and normalize(line) in sheet]
            a = self.q.ask(
                qid,
                f"Which line is the {what} to change to '{new}'?{hint}",
                "which_line",
                default=matches[0] if len(matches) == 1 else None,
                options=list(candidates),
            )
            if a in candidates:
                chosen, answered = a, True
            elif a is None and len(matches) == 1:
                chosen = matches[0]
        if chosen is None:
            self.row(
                c,
                "copy",
                element="Copy",
                current=f"the {what} (line not identified)",
                new=new,
                reason="The email does not quote the line it changes.",
                questions=(qid,),
                rule="copy_text",
            )
            return
        for e in candidates[chosen]:
            self.row(
                c,
                f"copy.{e.id}",
                element="Marketing copy",
                current=e.text,
                new=new,
                el=e,
                reason="The email changes this line without quoting it."
                + ("" if answered else " Confirm it is the right line."),
                questions=(qid,),
                rule="copy_text",
            )
        f = self.field("marketing_copy")
        if f and normalize(chosen) in normalize(f.value):
            self.row(
                c,
                "copy_sheet",
                element="Content sheet: marketing copy",
                current=f.value,
                new=new,
                location=self.sheet_location(f),
                reason="The content sheet must match the new copy.",
                questions=(qid,),
                rule="copy_text",
            )

    def copy_text(self, c: ChangeRequest) -> None:
        new = c.new_value.strip() if c.new_value else "(remove)"
        if not c.old_value:
            self.unnamed_copy(c, new)
            return
        hits = self.containing(c.old_value, self.visible())
        reason = "The email replaces this line." if c.new_value else "The email removes this line."
        if not hits:
            qid = f"{c.id}.which_element"
            self.q.ask(qid, f"'{c.old_value}' was not found on the artwork. Where is it?", "target")
            self.row(
                c,
                "copy",
                element="Copy",
                current=f"'{c.old_value}' not found in the live text",
                new=new,
                location=self.answered(qid, "Not found on the artwork"),
                reason=reason + " It was not found, possibly outlined text.",
                questions=(qid,),
                rule="copy_text",
            )
        for e in hits:
            self.row(
                c,
                f"copy.{e.id}",
                element="Marketing copy" if e.kind == "marketing_copy" else "Copy",
                current=e.text,
                new=new,
                el=e,
                reason=reason,
                rule="copy_text",
            )
        f = self.field("marketing_copy")
        if f and normalize(c.old_value) in normalize(f.value):
            self.row(
                c,
                "copy_sheet",
                element="Content sheet: marketing copy",
                current=f.value,
                new=new,
                location=self.sheet_location(f),
                reason="The content sheet must match the new copy.",
                rule="copy_text",
            )

    def copy_new(self, c: ChangeRequest) -> None:
        qid = f"{c.id}.where"
        self.q.ask(qid, f"Where should '{c.new_value}' go?", "target")
        self.row(
            c,
            "copy_new",
            element="New copy",
            current="(none)",
            new=c.new_value,
            location=self.answered(qid),
            reason="New copy requested; the email gives no position.",
            questions=(qid,),
        )

    def claim_removed(self, c: ChangeRequest) -> None:
        text = c.old_value or c.target
        hits = self.containing(text, self.visible(*CLAIM_KINDS)) if text else []
        if not hits:
            self.clarify(c, "The claim was not found in the pack's text.")
        for e in hits:
            self.row(
                c,
                f"claim.{e.id}",
                element="Claim",
                current=e.text,
                new="(remove)",
                el=e,
                reason="The email removes this claim.",
                rule="claim_removed",
            )

    def claim_new(self, c: ChangeRequest) -> None:
        self.clarify(c, "A new claim needs approved wording, a position and substantiation.")

    def barcode(self, c: ChangeRequest) -> None:
        el = next(iter(self.visible("barcode")), None)
        new = c.new_value or "Placeholder, leave empty: TBD (awaiting GS1)"
        printed = self.row(
            c,
            "barcode",
            element="Barcode",
            current=self.model.barcode.upc_a or self.model.barcode.raw_text or "current barcode",
            new=new,
            el=el,
            reason="New barcode requested." if c.new_value else "The new barcode is not available yet.",
        )
        f = self.field("upc")
        if f:
            self.row(
                c,
                "barcode_sheet",
                element="Content sheet: UPC",
                current=f.value,
                new=new,
                location=self.sheet_location(f),
                confidence=printed.confidence,  # one instruction, one confidence
                reason="The content sheet must not keep the old code.",
                rule="barcode",
            )

    def clarify(self, c: ChangeRequest, why: str | None = None) -> None:
        qid = f"{c.id}.clarify"
        a = self.q.ask(qid, f'What exactly should change for: "{_line(c.email_quote)}"?', "clarify")
        if a:
            self.row(
                c,
                "clarified",
                element=_line(c.target) or "As described",
                current="(see artwork)",
                new=self.answered(qid),
                location="To be located",
                reason=why or "Clarified by the user.",
                questions=(qid,),
                rule="clarify",
            )

    # ----------------------------------------------------------------------------------------- conflicts

    def _apply(self, changes: list[ChangeRequest]) -> ClassifiedPack:
        """A copy of the pack with the ingredient changes applied, for re-running the claim checks."""
        cp = self.cp.model_copy(deep=True)
        el = next((e for e in cp.elements if e.visible and e.kind == "ingredients" and e.ingredients), None)
        if el is None:
            return cp
        items = el.ingredients.items
        for c in changes:
            if c.kind == "ingredient_add":
                items.append(Ingredient(pos=len(items) + 1, name=_title(c.new_value), raw=c.new_value))
                continue
            name = self.targets.get(c.id)
            for item in list(_walk(items)):
                if name and item.name == name:
                    if c.kind == "ingredient_remove":
                        if item in items:
                            items.remove(item)
                        else:
                            item.name = ""
                    else:
                        item.name, item.sub_items = _title(c.new_value), []
        return cp

    def _claim_findings(self, cp: ClassifiedPack) -> dict:
        return {f.check: f for f in audit(self.model, cp) if f.check in CONFLICT_CHECKS}

    def conflicts(self) -> None:
        changes = [c for c in self.changes if c.kind.startswith("ingredient_")]
        if not changes:
            return
        before = self._claim_findings(self.cp)
        final = self._claim_findings(self._apply(changes))
        for c in changes:
            row = self.rows.get(f"{c.id}.ingredient_item")
            if row is None:
                continue
            old = self.targets.get(c.id)
            new = _title(c.new_value) if c.new_value else None
            for check in CONFLICT_CHECKS:
                was, now = before.get(check), final.get(check)
                title = load_rules("checks.yaml")["checks"][check]["title"]
                in_was = bool(old and was and old.casefold() in was.explanation.casefold())
                in_now = bool(new and now and new.casefold() in now.explanation.casefold())
                if in_now:
                    verb = "Still conflicts" if was else "Introduces a conflict"
                    row.reason += f" {verb} ({title.lower()}): {new} is also caught. {now.explanation}"
                elif in_was and now is None:
                    row.reason += f" Resolves: {title.lower()}."
                elif in_was:
                    row.reason += f" Partly resolves ({title.lower()}); what remains: {now.explanation}"
        for check, f in final.items():
            if check == "allergen_may_contain":
                continue
            # ask about a claim only when an ingredient this email brings in is caught by it; conflicts that
            # remain for other reasons are noted on the ingredient rows and stay in the audit list
            related = [
                c
                for c in changes
                if c.new_value and _title(c.new_value).casefold() in f.explanation.casefold()
            ]
            if not related:
                continue
            claims = [e for e in self.cp.elements if e.id in f.evidence and e.kind in CLAIM_KINDS]
            for e in claims:
                label = _line(e.text) or e.identified_as or e.kind
                qid = f"claim.{check}.{_slug(label)}"
                self.q.ask(
                    qid,
                    f"Keep, change or remove '{label}'?",
                    "claim",
                    options=["keep", "remove", DESIGNER],
                )
                new = self.answered(qid)
                reason = f.explanation
                if self.q.items[qid].answer == "keep":
                    new = "keep (conflict unresolved)"
                    reason = f"Kept at the user's request, but the conflict remains. {f.explanation}"
                self.row(
                    related[0],
                    f"{check}.{e.id}",
                    element="Claim / mark",
                    current=label,
                    new=new,
                    el=e,
                    reason=reason,
                    questions=(qid,),
                    rule=check,
                )

    # ----------------------------------------------------------------------------------------------- run

    def run(self) -> list[BriefRow]:
        effects = load_rules("impacts.yaml")["changes"]
        for c in self.changes:
            for name in effects[c.kind]["effects"]:
                getattr(self, name)(c)
        self.conflicts()
        rows = list(self.rows.values())
        for n, r in enumerate(rows, start=1):
            r.n = n
        return rows
