"""LLM client and the AI_SUGGESTED steps, with a fake provider. No test here touches the network."""

import json

import pdf_factory as F
import pytest
from pydantic import BaseModel, SecretStr

from esko_brief.config import Settings
from esko_brief.llm.client import Image, LLMClient, LLMError, LLMUnavailable, ProviderResult, Text
from esko_brief.model.element_llm import failed_guard, merge_logo_lockups
from esko_brief.model.elements import ClassifiedPack, LogicalElement
from esko_brief.pipeline.classify import classify


class Answer(BaseModel):
    word: str


class Fake:
    """Returns queued results; records the requests."""

    def __init__(self, *results):
        self.results = list(results)
        self.requests = []

    def complete(self, model, system, parts, schema, effort):
        self.requests.append({"model": model, "system": system, "parts": parts, "effort": effort})
        result = self.results.pop(0)
        return result(parts) if callable(result) else result


def ok(payload, stop="end_turn"):
    return ProviderResult(json.dumps(payload) if not isinstance(payload, str) else payload, stop, 100, 50)


def client(tmp_path, provider=None, **kw):
    settings = Settings(cache_dir=tmp_path / "llm", **kw)
    return LLMClient(settings, provider)


def ask(c, text="hi", parts=None):
    return c.complete_json("classify", "sys", parts or [Text(text)], Answer, "v1")


def test_cache_miss_then_hit(tmp_path):
    fake = Fake(ok({"word": "a"}))
    c = client(tmp_path, fake)
    obj, meta = ask(c)
    assert obj.word == "a" and not meta.cached and meta.cost_usd > 0
    obj2, meta2 = ask(client(tmp_path, Fake()))  # a second client, no queued answers
    assert obj2.word == "a" and meta2.cached
    assert fake.requests[0]["effort"] == "low" and fake.requests[0]["model"] == "claude-sonnet-5-5"


def test_images_are_part_of_the_cache_key(tmp_path):
    fake = Fake(ok({"word": "one"}), ok({"word": "two"}))
    c = client(tmp_path, fake)
    first, _ = ask(c, parts=[Image(b"png-1")])
    second, _ = ask(c, parts=[Image(b"png-2")])
    assert (first.word, second.word) == ("one", "two")


def test_offline_reads_cache_only(tmp_path):
    with pytest.raises(LLMUnavailable, match="OFFLINE"):
        ask(client(tmp_path, Fake(), offline=True))
    ask(client(tmp_path, Fake(ok({"word": "a"}))))
    obj, meta = ask(client(tmp_path, Fake(), offline=True))
    assert obj.word == "a" and meta.cached


def test_missing_key_is_unavailable(tmp_path):
    with pytest.raises(LLMUnavailable, match="no API key"):
        ask(client(tmp_path))


def test_one_retry_on_invalid_output_then_error(tmp_path):
    fake = Fake(ok("not json"), ok({"word": "fixed"}))
    obj, _ = ask(client(tmp_path, fake))
    assert obj.word == "fixed" and len(fake.requests) == 2
    assert "did not match" in fake.requests[1]["parts"][-1].text
    bad = Fake(ok({"nope": 1}), ok({"nope": 2}))
    with pytest.raises(LLMError):
        ask(client(tmp_path / "x", bad))
    assert len(bad.requests) == 2


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_refusal_and_truncation_are_unavailable_and_not_cached(tmp_path, stop):
    c = client(tmp_path, Fake(ok({"word": "a"}, stop=stop)))
    with pytest.raises(LLMUnavailable):
        ask(c)
    assert not [p for p in c.cache_dir.glob("*.json") if p.name != "spend.json"]


def test_budget_guard_stops_live_calls(tmp_path):
    c = client(tmp_path, Fake(ok({"word": "a"})), llm_budget_usd=0.0001)
    with pytest.raises(LLMUnavailable, match="budget"):
        ask(c)
    assert c.calls == 0


def test_spend_is_recorded(tmp_path):
    c = client(tmp_path, Fake(ok({"word": "a"})))
    ask(c)
    assert c.total_spent() == pytest.approx((100 * 2 + 50 * 10) / 1e6)


def test_key_never_stored_in_cache(tmp_path):
    c = client(tmp_path, Fake(ok({"word": "a"})), anthropic_api_key=SecretStr("sk-SECRET-123"))
    ask(c)
    for p in c.cache_dir.glob("*.json"):
        assert "SECRET" not in p.read_text()


# ------------------------------------------------------------------------------------- pipeline steps


def _pack(tmp_path):
    return F.text_layout_pdf(tmp_path / "p.pdf", [("Sunny Valley", 20), ("Net 9 units inside", 8)])


def test_text_answers_become_ai_suggested_and_bad_ids_are_ignored(tmp_path):
    pdf = _pack(tmp_path)

    def answer(parts):
        ids = [line.split()[1] for line in parts[0].text.splitlines() if line.startswith("id:")]
        assert ids == ["t1", "t2"]
        return ok(
            {
                "items": [
                    {"element_id": "t1", "kind": "product_name", "reason": "large word"},
                    {"element_id": "t2", "kind": "unsure", "reason": "no idea"},
                    {"element_id": "t99", "kind": "brand", "reason": "made up"},
                ]
            }
        )

    r = classify(pdf, use_cache=False, llm=client(tmp_path, Fake(answer)))
    by = {e.text: e for e in r.elements.elements}
    assert by["Sunny Valley"].confidence == "AI_SUGGESTED" and by["Sunny Valley"].kind == "product_name"
    assert by["Net 9 units inside"].confidence == "UNCLASSIFIED"
    codes = {w.code for w in r.elements.warnings}
    assert {"LLM_BAD_ID", "UNCLASSIFIED_ELEMENTS"} <= codes
    assert r.elements.stats["ai_suggested"] == 1


def test_unavailable_llm_keeps_rule_results_and_warns(tmp_path):
    r = classify(_pack(tmp_path), use_cache=False, llm=client(tmp_path))  # no key
    assert all(e.confidence != "AI_SUGGESTED" for e in r.elements.elements)
    assert "LLM_UNAVAILABLE" in {w.code for w in r.elements.warnings}


def test_vision_match_is_only_a_suggestion(tmp_path):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    oc = doc.add_ocg("Design")
    page.draw_circle((80, 80), 25, color=(0, 0, 0), fill=(0, 0.5, 0), oc=oc)
    pdf = tmp_path / "mark.pdf"
    doc.save(pdf)
    spec = F.spec_fields_xlsx(tmp_path / "s.xlsx", {"Claims": "Certified Round (round.org)"})

    def answer(parts):
        assert any(isinstance(p, Image) for p in parts)
        assert any("Certified Round" in p.text for p in parts if isinstance(p, Text))
        return ok(
            {
                "items": [
                    {
                        "region_id": "r1",
                        "kind": "certification_mark",
                        "label": "Certified Round (round.org)",
                        "reason": "circle with lettering",
                    }
                ]
            }
        )

    r = classify(pdf, spec, use_cache=False, llm=client(tmp_path, Fake(answer)))
    mark = next(e for e in r.elements.elements if e.identified_as)
    assert mark.confidence == "AI_SUGGESTED" and mark.mark_type == "certification_mark"
    assert [m.element_id for m in r.diff.suggested_matches] == [mark.id]
    assert not [d for d in r.diff.diffs if d.field == "claims"]
    assert not [m for m in r.diff.matches if m.startswith("claims")]


def test_diff_rows_resting_on_ai_classification_are_ambiguous(tmp_path):
    pdf = F.text_layout_pdf(tmp_path / "p.pdf", [("Sunny Valley, 12 Mill Road", 8)])
    spec = F.spec_fields_xlsx(tmp_path / "s.xlsx", {"Storage Instructions": "Keep cool."})
    wrong = ok({"items": [{"element_id": "t1", "kind": "manufacturer", "reason": "a name"}]})
    r = classify(pdf, spec, use_cache=False, llm=client(tmp_path, Fake(wrong)))
    rows = [d for d in r.diff.diffs if d.field == "manufacturer"]
    assert [(d.kind, d.artwork_confidence) for d in rows] == [("AMBIGUOUS", "AI_SUGGESTED")]
    assert "confirm first (would be NOT_IN_SPEC)" in rows[0].detail


@pytest.mark.parametrize(
    ("kind", "good", "bad"),
    [
        (
            "manufacturer",
            ["Distributed by Acme Foods", "Acme, Springfield, IL 62704", "12 Mill Road"],
            "ACME",
        ),
        ("net_qty", ["Net Wt 8.8 OZ", "250g", "1,5 L"], "Net weight inside"),
        ("ingredients", ["Oats, Salt", "Water (80%), Sugar"], "Made with oats"),
        ("allergen", ["Contains: Milk", "May contain nuts"], "Milk"),
    ],
)
def test_guards(kind, good, bad):
    for text in good:
        assert failed_guard(kind, text) is None, text
    assert failed_guard(kind, bad)


def test_unguarded_kind_passes():
    assert failed_guard("product_name", "Anything") is None


def test_rejected_suggestion_stays_unclassified_with_warning(tmp_path):
    pdf = F.text_layout_pdf(tmp_path / "p.pdf", [("Sunny Valley", 8)])
    wrong = ok({"items": [{"element_id": "t1", "kind": "manufacturer", "reason": "a name"}]})
    r = classify(pdf, use_cache=False, llm=client(tmp_path, Fake(wrong)))
    el = next(e for e in r.elements.elements if e.text == "Sunny Valley")
    assert (el.kind, el.confidence) == ("unclassified", "UNCLASSIFIED")
    warning = next(w for w in r.elements.warnings if w.code == "AI_SUGGESTION_REJECTED")
    assert warning.item_ids == [el.id]
    for part in (el.id, "manufacturer", "a name", "producer cue or address"):
        assert part in warning.message
    assert r.elements.stats["ai_suggested"] == 0


def _el(id, kind, bbox, text="", confidence="UNCLASSIFIED", **kw):
    return LogicalElement(
        id=id, kind=kind, confidence=confidence, text=text, bbox=bbox, union_bbox=bbox, panel_id="p1", **kw
    )


def test_text_next_to_a_logo_joins_the_lockup():
    cp = ClassifiedPack(
        pack_sha256="x",
        elements=[
            _el(
                "e1", "logo", (0, 0, 40, 30), confidence="AI_SUGGESTED", identified_as="A", graphic_ids=["g"]
            ),
            _el("e2", "unclassified", (0, 33, 40, 41), "Wordmark"),
            _el("e3", "unclassified", (0, 44, 40, 52), "Chained"),  # near e2, not near the graphic
            _el("e4", "net_qty", (42, 0, 60, 10), "5 g", confidence="RULE"),
        ],
    )
    cp.warn("AI_SUGGESTION_REJECTED", "x", ["e2"])
    merge_logo_lockups(cp)
    assert [e.id for e in cp.elements] == ["e1", "e3", "e4"]
    logo = cp.elements[0]
    assert logo.text == "Wordmark" and logo.bbox == (0, 0, 40, 41)
    assert not cp.warnings


def test_unproven_claim_alternative_is_ambiguous(tmp_path):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    page.draw_circle((80, 80), 25, color=(0, 0, 0), fill=(0, 0.5, 0), oc=doc.add_ocg("Design"))
    pdf = tmp_path / "mark.pdf"
    doc.save(pdf)
    spec = F.spec_fields_xlsx(tmp_path / "s.xlsx", {"Claims": "Scheme9 / round mark"})
    answer = ok(
        {"items": [{"region_id": "r1", "kind": "certification_mark", "label": "round mark", "reason": "r"}]}
    )
    r = classify(pdf, spec, use_cache=False, llm=client(tmp_path, Fake(answer)))
    assert len(r.diff.suggested_matches) == 1
    rows = [d for d in r.diff.diffs if d.field == "claims"]
    assert [(d.kind, d.item) for d in rows] == [("AMBIGUOUS", "scheme9")]
