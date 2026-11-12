"""kb.domain.select_search_results: per-source quota by rank (or score), law/decree ≤ MAX_PER_ARTICLE per 조,
then one list ordered by rank across sources; ties by source priority, then chunk_id."""
from kb.domain import MAX_PER_ARTICLE, select_search_results
from schemas import Evidence, SearchFilters


def ev(cid: str, st: str, score: float, status: str = "current", article_key: str | None = None) -> Evidence:
    return Evidence(chunk_id=cid, text="t", source_type=st, source_title="s", law_area="pipa", status=status,
                    score=score, article_key=article_key)


def ids(items) -> list[str]:
    return [e.chunk_id for e in items]


def test_quota_per_source_then_score_desc_across_sources():
    cands = [ev("L1", "law", .5), ev("L2", "law", .4), ev("L3", "law", .9),
             ev("G1", "guide", .8), ev("G2", "guide", .1), ev("P1", "precedent", .6)]
    assert ids(select_search_results(cands, None, 2)) == ["L3", "G1", "P1", "L1", "G2"]


def test_ties_follow_source_rank_then_chunk_id():
    cands = [ev("P", "precedent", .5), ev("D", "decision", .5), ev("Q", "qa", .5), ev("G", "guide", .5),
             ev("N", "notice", .5), ev("R", "decree", .5), ev("L", "law", .5), ev("S", "dispute", .5)]
    assert ids(select_search_results(cands, None, 3)) == ["L", "R", "N", "G", "Q", "D", "P", "S"]


def test_status_and_type_filters_still_apply_before_ordering():
    cands = [ev("L", "law", .9, status="superseded"), ev("G", "guide", .2), ev("Q", "qa", .7)]
    assert ids(select_search_results(cands, SearchFilters(source_types=["guide", "law"]), 3)) == ["G"]


def test_rank_orders_results_but_score_is_untouched():
    # law L2 was injected by citation expansion: low cosine, high fused rank
    cands = [ev("L1", "law", .5), ev("L2", "law", .2), ev("L3", "law", .4), ev("G1", "guide", .6)]
    rank = {"L1": .02, "L2": .03, "L3": .01, "G1": .016}
    picked = select_search_results(cands, None, 2, rank)
    assert ids(picked) == ["L2", "L1", "G1"]
    assert [e.score for e in picked] == [.2, .5, .6]
    assert ids(select_search_results(cands, None, 2, None)) == ["G1", "L1", "L3"]  # no rank → score


def test_law_and_decree_capped_per_article_quota_filled_by_next_articles():
    assert MAX_PER_ARTICLE == 2
    law = [ev(f"L26-{i}", "law", .9 - i / 100, article_key=f"PIPA:26:{i}") for i in range(1, 6)]
    law += [ev("L17", "law", .5, article_key="PIPA:17"), ev("L22-1", "law", .4, article_key="PIPA:22:1")]
    dec = [ev(f"D9-{i}", "decree", .8 - i / 100, article_key=f"PIPA_DECREE:9:{i}") for i in range(1, 4)]
    picked = select_search_results(law + dec, None, 4)
    assert [e.chunk_id for e in picked if e.source_type == "law"] == ["L26-1", "L26-2", "L17", "L22-1"]
    assert [e.chunk_id for e in picked if e.source_type == "decree"] == ["D9-1", "D9-2"]  # only 2 left
    assert ids(picked) == ["L26-1", "L26-2", "D9-1", "D9-2", "L17", "L22-1"]  # score order across sources


def test_cap_ignores_other_sources_and_can_be_disabled_for_eval():
    guides = [ev(f"G{i}", "guide", .9 - i / 100, article_key="PIPA:26") for i in range(4)]
    assert len(select_search_results(guides, None, 4)) == 4
    law = [ev(f"L{i}", "law", .9 - i / 100, article_key="PIPA:26:1") for i in range(4)]
    assert len(select_search_results(law, None, 4)) == 2
    assert len(select_search_results(law, None, 4, max_per_article=None)) == 4
