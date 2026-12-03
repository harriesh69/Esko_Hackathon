"""Pack-model cache keyed by PDF sha256 (+ spec, options, code fingerprint)."""

import pdf_factory as F

from esko_brief.pipeline import pack_cache


def test_second_run_is_a_cache_hit_with_identical_model(tmp_path):
    pdf = F.dieline_pdf(tmp_path / "carton.pdf")
    cache = tmp_path / "cache"
    m1, _, _, hit1 = pack_cache.build_pack_cached(pdf, cache_dir=cache)
    m2, _, ctx2, hit2 = pack_cache.build_pack_cached(pdf, cache_dir=cache)
    assert (hit1, hit2) == (False, True)
    assert m2.stats["cache"] == "hit"
    assert [b.text for b in m1.blocks] == [b.text for b in m2.blocks]
    assert [p.name for p in m1.panels] == [p.name for p in m2.panels]
    assert ctx2.art_doc is not None and ctx2.art_doc.page_count == 1


def test_no_cache_rebuilds(tmp_path):
    pdf = F.plain_text_pdf(tmp_path / "plain.pdf")
    cache = tmp_path / "cache"
    pack_cache.build_pack_cached(pdf, cache_dir=cache)
    _, _, _, hit = pack_cache.build_pack_cached(pdf, cache_dir=cache, use_cache=False)
    assert hit is False


def test_key_changes_with_pdf_spec_and_options(tmp_path):
    a = pack_cache.cache_key(b"pdf-a", None, True, False)
    assert a != pack_cache.cache_key(b"pdf-b", None, True, False)
    assert a != pack_cache.cache_key(b"pdf-a", b"spec", True, False)
    assert a != pack_cache.cache_key(b"pdf-a", None, False, False)
    assert a == pack_cache.cache_key(b"pdf-a", None, True, False)


def test_corrupt_cache_entry_is_rebuilt(tmp_path):
    pdf = F.plain_text_pdf(tmp_path / "plain.pdf")
    cache = tmp_path / "cache"
    pack_cache.build_pack_cached(pdf, cache_dir=cache)
    entry = next(cache.glob("*.json"))
    entry.write_text("{not json", encoding="utf-8")
    model, _, _, hit = pack_cache.build_pack_cached(pdf, cache_dir=cache)
    assert hit is False and model.blocks
