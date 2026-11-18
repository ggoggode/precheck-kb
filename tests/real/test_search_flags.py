"""Pure helpers behind the search experiment flags (kb/real/search_flags.py). No DB, no network."""
from pathlib import Path

import pytest

from kb.real import search_flags as sf
from kb.real.search_flags import SearchSettings
from schemas import Evidence


def ev(cid: str, cited: list[str]) -> Evidence:
    return Evidence(chunk_id=cid, text="t", source_type="guide", source_title="g", law_area="pipa",
                    status="current", published_date="2025-07-01", cited_articles=cited)


def test_settings_v3_default_is_citation_expansion_cap1_core_first():
    d = SearchSettings()
    assert (d.citation_expansion, d.term_expansion, d.hybrid, d.slot_enrichment) == (True, False, False, False)
    assert d.core_first and d.injects and not d.tag_injection and not d.guide_injection and d.max_per_article == 1
    assert d.label == "A+E2"
    assert SearchSettings.from_env({}) == d
    # env overrides keep working: E2 off and the contract cap give v2.1 back
    v21 = SearchSettings.from_env({"KB_SEARCH_CORE_FIRST": "false", "KB_SEARCH_MAX_PER_ARTICLE": "2"})
    assert not v21.core_first and v21.max_per_article == 2 and v21.label == "A"
    assert SearchSettings.v21() == SearchSettings(core_first=False, max_per_article=None) and SearchSettings.v21().label == "A"
    assert SearchSettings.baseline().label == "baseline" and not SearchSettings.baseline().any
    assert not SearchSettings.baseline().core_first and SearchSettings.baseline().max_per_article is None
    off = SearchSettings.from_env({"KB_SEARCH_CITATION_EXPANSION": "false"})
    assert not off.any
    s = SearchSettings.from_env({"KB_SEARCH_HYBRID": "true", "KB_SEARCH_TERM_EXPANSION": "0"})
    assert (s.citation_expansion, s.term_expansion, s.hybrid) == (True, False, True)
    assert s.label == "A+C+E2" and s.fused


def test_settings_slot_enrichment_flag_d_and_e_and_cap():
    s = SearchSettings.from_env({"KB_SEARCH_SLOT_ENRICHMENT": "true"})
    assert s.slot_enrichment and s.label == "A+D+E2" and s.fused and s.any
    d_only = SearchSettings.v21(citation_expansion=False, slot_enrichment=True)
    assert d_only.label == "D" and d_only.fused  # D fuses even without A
    e = SearchSettings.from_env({"KB_SEARCH_TAG_INJECTION": "1", "KB_SEARCH_MAX_PER_ARTICLE": "1", "KB_SEARCH_CORE_FIRST": "0"})
    assert e.tag_injection and e.max_per_article == 1 and e.label == "A+E"
    e2 = SearchSettings.from_env({"KB_SEARCH_CORE_FIRST": "1", "KB_SEARCH_GUIDE_INJECTION": "true"})
    assert e2.core_first and e2.injects and not e2.tag_injection and e2.guide_injection and e2.label == "A+E2+G"
    assert SearchSettings(core_first=True, tag_injection=True).label == "A+E2"
    plain = SearchSettings.v21()
    assert not plain.injects and not plain.guide_injection and not plain.core_first and plain.max_per_article is None


def test_slot_candidate_types_follow_the_d2_mapping():
    sc = sf.slot_candidate_types
    assert sc(None) == [] and sc({}) == []
    # D2: 제공/위탁 → provide + entrust whatever counterparty_use says (the slot value decides the branch, not retrieval)
    for use in ("own_use", "delegated_only", "unknown", None):
        assert sc({"counterparty_use": use, "issue_type": ["제공/위탁"]}) == ["provide", "entrust"]
    assert sc({"counterparty_use": "own_use"}) == []  # no issue_type → nothing
    assert sc({"issue_type": ["제공/위탁", "마케팅"]}) == ["provide", "entrust", "ad_message"]
    assert sc({"issue_type": ["마케팅"]}) == ["ad_message"]
    assert sc({"issue_type": ["국외·AI"]}) == ["cross_border"]
    assert sc({"storage": "ai_training", "issue_type": ["제공/위탁"]}) == ["provide", "entrust"]  # provide once
    # v3 (2026-11-13): a vendor counterparty implies provide + entrust even without issue_type 제공/위탁, so a SaaS
    # request (issue_type 국외·AI only) gets the entrust core PIPA:26:1 and the provide core PIPA:17 injected
    assert sc({"counterparty": "foreign_vendor"}) == ["provide", "entrust", "cross_border"]
    assert sc({"counterparty": "domestic_vendor"}) == ["provide", "entrust"]
    assert sc({"counterparty": "foreign_vendor", "storage": "ai_training"}) == ["provide", "entrust", "cross_border"]
    for cp in ("internal_dept", "none", "unknown", None):
        assert sc({"counterparty": cp}) == []
    assert sc({"issue_type": ["국외·AI"], "counterparty": "foreign_vendor", "storage": "unknown"}) == \
        ["provide", "entrust", "cross_border"]  # the SaaS gold slots
    # reuse candidate: purpose marketing/analytics on our own (or unknown-origin) data → collect_use + extra_purpose
    assert sc({"purpose": "marketing"}) == ["ad_message", "collect_use", "extra_purpose"]
    assert sc({"purpose": "analytics", "data_origin": "our_member"}) == ["collect_use", "extra_purpose"]
    assert sc({"purpose": "marketing", "data_origin": "third_party"}) == ["ad_message"]
    assert not sf.reuse_candidate({"purpose": "event"}) and not sf.reuse_candidate(None)


def test_slot_candidate_types_v32_reads_part2_extension_slots_and_re_entrust_phrases():
    sc = sf.slot_candidate_types
    for rel in ("vendor", "seller", "third_party"):
        assert sc({"counterparty_relation": rel}) == ["provide", "entrust"]
    assert sc({"counterparty_relation": "unknown"}) == [] and sc({"counterparty_relation": None}) == []
    # re-entrust: the relation slot or the phrase in the query (same phrases as the classify table)
    assert sc({"counterparty_relation": "sub_vendor"}) == ["provide", "entrust", "re_entrust"]
    assert sc({"issue_type": ["제공/위탁"]}, "수탁사가 재위탁 동의를 요청했다") == ["provide", "entrust", "re_entrust"]
    assert sc({"law_area": ["pipa"]}, "업체가 다른 업체에 처리를 다시 맡긴다") == ["entrust", "re_entrust"]
    assert sc({"issue_type": ["제공/위탁"]}, "택배사에 주소를 전달한다") == ["provide", "entrust"]
    assert sc(None, "재위탁") == [] and sc({}, "재위탁") == []  # no slots → no injection (QA eval path unchanged)
    assert sc({"storage_location": "foreign"}) == ["cross_border"] and sc({"storage": "foreign"}) == ["cross_border"]
    from kb.real import classify_rules
    table = classify_rules.load()
    assert tuple(table.text_only[0].query_contains_any) == sf.RE_ENTRUST_PHRASES


def test_core_articles_file_is_valid_and_covers_every_type():
    from schemas import Party, ProcessingType
    core = sf.load_core(sf.DEFAULT_CORE_PATH)
    assert core.status in ("draft", "reviewed")
    assert set(core.core) == {t.value for t in ProcessingType} == set(core.party)
    assert set(core.party.values()) <= {p.value for p in Party}
    for k in core.all_keys:  # article (PIPA:17, PIPA:28-8) or paragraph (PIPA:26:1) keys only
        parts = k.split(":")
        assert 2 <= len(parts) <= 3 and parts[0].isupper() and parts[1].replace("-", "").isdigit(), k
    assert core.keys_for("entrust", reuse=False) == ["PIPA:26:1"]
    # v3.2: the entruster's standing duties (공개, 교육·감독) only when part 2 says the counterparty is our 수탁사
    assert core.keys_for("entrust", reuse=False, entrusted=True) == ["PIPA:26:1", "PIPA:26:2", "PIPA:26:4"]
    assert sf.entrusted_counterparty({"counterparty_relation": "vendor"}) and sf.entrusted_counterparty({"counterparty_relation": "sub_vendor"})
    assert not sf.entrusted_counterparty({"counterparty_relation": "seller"}) and not sf.entrusted_counterparty({"counterparty": "domestic_vendor"}) and not sf.entrusted_counterparty(None)
    assert core.keys_for("re_entrust", reuse=False) == ["PIPA:26:6"]
    assert core.keys_for("cross_border", reuse=False) == ["PIPA:28-8:1"]
    assert core.keys_for("extra_purpose", reuse=False) == ["PIPA:18:1", "PIPA:18:2"]  # 18:1 rule, 18:2 exceptions
    assert core.keys_for("collect_use", reuse=False) == ["PIPA:15"]
    assert core.keys_for("collect_use", reuse=True) == ["PIPA:15", "PIPA_DECREE:14-2"]


def _law(cid, key, tags=(), parties=(), score=0.5):
    return Evidence(chunk_id=cid, text="t", source_type="law", source_title="l", law_area="pipa", status="current",
                    article_key=key, effective_date="2026-09-11", score=score, processing_types=list(tags),
                    obligated_parties=list(parties))


def test_paragraph_choice_prefers_type_then_party_then_rank_inside_an_article():
    party = {"entrust": "entruster", "provide": "provider"}
    p5 = _law("PIPA:26:5@v", "PIPA:26:5", ["entrust"], ["entrustee"], 0.9)
    p1 = _law("PIPA:26:1@v", "PIPA:26:1", ["entrust"], ["entruster"], 0.7)
    p6 = _law("PIPA:26:6@v", "PIPA:26:6", ["re_entrust"], ["entrustee"], 0.8)
    a17 = _law("PIPA:17@v", "PIPA:17", ["provide"], ["provider"], 0.6)
    rank = {"PIPA:26:5@v": 3.0, "PIPA:26:1@v": 1.0, "PIPA:26:6@v": 2.0, "PIPA:17@v": 2.5}
    assert sf.paragraph_key(p1, ["entrust"], party) == (0, 1, 1) and sf.paragraph_key(p5, ["entrust"], party) == (0, 1, 0)
    assert sf.paragraph_key(p6, ["entrust"], party) == (0, 0, 0)
    assert sf.paragraph_key(p6, ["entrust"], party, core_keys={"PIPA:26:6"}) == (1, 0, 0)  # core key beats tags
    out = sf.prefer_paragraphs([p5, p1, p6, a17], rank, ["provide", "entrust"], party)
    # 26:1 takes the article's best value, 26:5 the second, 26:6 the third; PIPA:17 untouched; value set unchanged
    assert out == {"PIPA:26:1@v": 3.0, "PIPA:26:5@v": 2.0, "PIPA:26:6@v": 1.0, "PIPA:17@v": 2.5}
    assert sf.prefer_paragraphs([p5, p1], rank, [], party) == rank  # no candidate types → unchanged
    assert sf.prefer_paragraphs([p5, p1], None, ["entrust"], party) == {"PIPA:26:1@v": 0.9, "PIPA:26:5@v": 0.7}
    # several (type, party) matches inside one 조 (26:1..26:4 in the KB): the core paragraph wins the article's slot
    p3 = _law("PIPA:26:3@v", "PIPA:26:3", ["entrust", "ad_message"], ["entruster"], 0.95)
    out = sf.prefer_paragraphs([p5, p1, p3], {"PIPA:26:5@v": 3.0, "PIPA:26:1@v": 1.0, "PIPA:26:3@v": 2.0},
                               ["entrust"], party, core_keys={"PIPA:26:1"})
    assert out == {"PIPA:26:1@v": 3.0, "PIPA:26:3@v": 2.0, "PIPA:26:5@v": 1.0}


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


def test_append_reserved_skips_picked_chunks_and_articles():
    from kb.domain import append_reserved

    def law(cid, key):
        return Evidence(chunk_id=cid, text="t", source_type="law", source_title="l", law_area="pipa", status="current",
                        article_key=key, effective_date="2026-09-11")
    picked = [law("PIPA:26:5@v1", "PIPA:26:5"), ev("G:1", [])]
    reserved = [law("PIPA:26:1@v1", "PIPA:26:1"), law("PIPA:17@v1", "PIPA:17"), law("PIPA:17@v1", "PIPA:17"), law("PIPA:15@v1", "PIPA:15")]
    out = append_reserved(picked, reserved)
    assert [e.chunk_id for e in out] == ["PIPA:26:5@v1", "G:1", "PIPA:17@v1", "PIPA:15@v1"]
    assert append_reserved(picked, []) == picked
    # v3.1: exempt chunks (core paragraph keys) enter although their 조 is already picked; a picked chunk never twice
    out = append_reserved(picked, reserved, exempt={"PIPA:26:1@v1", "PIPA:26:5@v1"})
    assert [e.chunk_id for e in out] == ["PIPA:26:5@v1", "G:1", "PIPA:26:1@v1", "PIPA:17@v1", "PIPA:15@v1"]
