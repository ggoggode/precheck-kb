"""Pure helpers behind the search experiment flags (kb/real/search_flags.py). No DB, no network."""
from pathlib import Path

import pytest

from kb.real import search_flags as sf
from kb.real.search_flags import SearchSettings
from schemas import Evidence


def ev(cid: str, cited: list[str]) -> Evidence:
    return Evidence(chunk_id=cid, text="t", source_type="guide", source_title="g", law_area="pipa",
                    status="current", published_date="2025-07-01", cited_articles=cited)


def test_settings_v2_default_is_citation_expansion_only():
    d = SearchSettings()
    assert (d.citation_expansion, d.term_expansion, d.hybrid) == (True, False, False) and d.label == "A"
    assert SearchSettings.from_env({}) == d
    assert SearchSettings.baseline().label == "baseline" and not SearchSettings.baseline().any
    off = SearchSettings.from_env({"KB_SEARCH_CITATION_EXPANSION": "false"})
    assert not off.any
    s = SearchSettings.from_env({"KB_SEARCH_HYBRID": "true", "KB_SEARCH_TERM_EXPANSION": "0"})
    assert (s.citation_expansion, s.term_expansion, s.hybrid) == (True, False, True)
    assert s.label == "A+C" and s.fused


def test_settings_slot_enrichment_flag_d():
    s = SearchSettings.from_env({"KB_SEARCH_SLOT_ENRICHMENT": "true"})
    assert s.slot_enrichment and s.label == "A+D" and s.fused and s.any
    d_only = SearchSettings(citation_expansion=False, slot_enrichment=True)
    assert d_only.label == "D" and d_only.fused  # D fuses even without A


def test_slot_candidate_types_follow_the_mapping():
    sc = sf.slot_candidate_types
    assert sc(None) == [] and sc({}) == []
    assert sc({"counterparty_use": "own_use"}) == ["provide"]
    assert sc({"counterparty_use": "delegated_only"}) == ["entrust"]
    assert sc({"counterparty_use": "unknown", "issue_type": ["제공/위탁"]}) == ["provide", "entrust"]
    assert sc({"counterparty_use": None, "issue_type": ["제공/위탁", "마케팅"]}) == ["provide", "entrust", "ad_message"]
    assert sc({"counterparty_use": None, "issue_type": ["마케팅"]}) == ["ad_message"]  # undetermined without 제공/위탁
    assert sc({"purpose": "marketing"}) == ["ad_message"]
    assert sc({"issue_type": ["국외·AI"]}) == ["cross_border"] == sc({"counterparty": "foreign_vendor"})
    assert sc({"storage": "ai_training", "counterparty_use": "own_use"}) == ["provide"]  # once
    assert sc({"counterparty": "foreign_vendor", "storage": "ai_training"}) == ["cross_border", "provide"]


def test_slot_query_joins_terms_once_or_none():
    terms = {"provide": ["제3자에게 제공", "제공받는 자"], "entrust": ["수탁자", "제공받는 자"]}
    assert sf.slot_query(["provide", "entrust"], terms) == "제3자에게 제공 제공받는 자 수탁자"
    assert sf.slot_query([], terms) is None and sf.slot_query(["ad_message"], terms) is None
    seeded = sf.load_terms(sf.DEFAULT_TERMS_PATH)
    assert sf.slot_query(sf.slot_candidate_types({"counterparty_use": "unknown", "issue_type": ["제공/위탁"]}), seeded)


def test_rrf_sums_reciprocal_ranks():
    fused = sf.rrf([["a", "b"], ["b", "c"]], k=60)
    assert fused["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert fused["a"] == pytest.approx(1 / 61) and fused["c"] == pytest.approx(1 / 62)
    assert max(fused, key=fused.get) == "b"


def test_expand_query_appends_terms_once_in_tag_order():
    terms = {"provide": ["제3자에게 제공", "제공받는 자"], "entrust": ["수탁자", "제공받는 자"]}
    assert sf.expand_query("넘겨도 되나", ["provide", "entrust"], terms) == "넘겨도 되나 제3자에게 제공 제공받는 자 수탁자"
    assert sf.expand_query("q", [], terms) == "q"
    assert sf.expand_query("q", ["ad_message"], terms) == "q"


def test_cited_article_ranking_counts_articles_once_per_hit():
    hits = [ev("g1", ["PIPA:17:1", "PIPA:17", "PIPA:15"]), ev("g2", ["PIPA:15"]), ev("g3", ["PIPA:22"])]
    assert sf.cited_article_ranking(hits, top_n=3) == ["PIPA:15", "PIPA:17", "PIPA:22"]
    assert sf.cited_article_ranking(hits, top_n=1) == ["PIPA:17", "PIPA:15"]


def test_seeded_terms_cover_every_processing_type():
    from schemas import ProcessingType

    terms = sf.load_terms(sf.DEFAULT_TERMS_PATH)
    assert set(terms) == {p.value for p in ProcessingType} and all(terms.values())
    assert Path(sf.DEFAULT_TERMS_PATH).name == "statute_terms.yaml"


def test_bm25_ranks_by_term_overlap():
    pytest.importorskip("kiwipiepy")
    pytest.importorskip("rank_bm25")
    idx = sf.Bm25Index([("l1", "law", "개인정보의 제3자 제공"), ("l2", "law", "영상정보처리기기의 설치"),
                        ("l3", "law", "개인정보 처리업무의 위탁"), ("g1", "guide", "제3자 제공")])
    assert idx.rank("고객 정보를 제3자에게 제공", "law", {"l1", "l2", "l3"})[0] == "l1"
    assert idx.rank("제3자 제공", "law", {"l2", "l3"}) == []  # l1 not allowed; others score 0
    assert idx.rank("x", "decree", {"l1"}) == []
