"""PgRepository against the *_test database loaded from the ingest fixtures (FakeEmbedder)."""
from datetime import date

import pytest

from kb.deps import get_repository
from kb.main import app
from schemas import SearchFilters, SearchRequest, SourceType, Status
from tests.helpers import client
from tests.integration.real_kb import OLD, chunk_rows, load_fixture_kb

pytestmark = pytest.mark.db
NEW = "2026-09-11"


@pytest.fixture(scope="module")
def kb(db_url, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("kb")
    repo = load_fixture_kb(db_url, tmp)
    app.dependency_overrides[get_repository] = lambda: repo
    yield repo, tmp
    app.dependency_overrides.pop(get_repository, None)


def test_search_returns_current_only_with_cosine_scores_in_rank_order(kb):
    repo, _ = kb
    hits = repo.search(SearchRequest(query="개인정보를 제3자에게 제공", top_k_per_source=20))
    assert hits.candidates and hits.rank is not None  # v2 default: citation expansion
    assert {e.status for e in hits.candidates} == {Status.current}
    assert all(e.chunk_id.endswith(f"@v{NEW}") for e in hits.candidates if e.source_type == SourceType.law)
    assert all(0 <= e.score <= 1 for e in hits.candidates)
    order = [hits.rank[e.chunk_id] for e in hits.candidates]
    assert order == sorted(order, reverse=True)


def test_citation_expansion_injects_law_chunks_with_their_cosine(kb):
    from kb.real.repository import PgRepository
    from kb.real.search_flags import SearchSettings

    repo, _ = kb
    req = SearchRequest(query="개인정보를 제3자에게 제공", top_k_per_source=1)
    pool1 = PgRepository(repo._url, repo.embedder, SearchSettings(pool=1))  # vector keeps 1 per source
    hits = pool1.search(req)
    base = PgRepository(repo._url, repo.embedder, SearchSettings.baseline()).search(
        req.model_copy(update={"top_k_per_source": 20}))
    cosine = {e.chunk_id: e.score for e in base.candidates}
    laws = [e for e in hits.candidates if e.source_type == SourceType.law]
    assert len(laws) > 1  # more than the vector pool → injected from the precedent's cited_articles
    for e in laws:
        assert e.score == pytest.approx(cosine[e.chunk_id], abs=1e-6)  # score = cosine, not RRF


def test_search_quota_and_type_filter(kb):
    from kb import domain

    repo, _ = kb
    req = SearchRequest(query="경품 응모", top_k_per_source=2, filters=SearchFilters(source_types=[SourceType.precedent]))
    hits = repo.search(req)
    picked = domain.select_search_results(hits.candidates, req.filters, 2, hits.rank)
    assert len(picked) == 2 and {e.source_type for e in hits.candidates} == {SourceType.precedent}
    assert set(hits.query_tags) == {"provide", "entrust"}  # from the precedent tag_defaults


def test_as_of_before_new_version_makes_old_current_and_new_pending(kb):
    repo, _ = kb
    hits = repo.search(SearchRequest(query="개인정보", top_k_per_source=20,
                                     filters=SearchFilters(as_of=date(2025, 1, 1), source_types=[SourceType.law])))
    assert {e.chunk_id.rsplit("@v", 1)[1] for e in hits.candidates} == {OLD, NEW}
    assert {e.status for e in hits.candidates if e.chunk_id.endswith(f"@v{OLD}")} == {Status.current}
    assert {e.status for e in hits.candidates if e.chunk_id.endswith(f"@v{NEW}")} == {Status.pending}


def test_old_version_is_superseded_and_only_reachable_by_id(kb):
    repo, tmp = kb
    old_id = next(c["chunk_id"] for c in chunk_rows(tmp, "PIPA") if c["article_key"] == "PIPA:17").replace(NEW, OLD)
    assert repo.get_chunk(old_id).status == Status.superseded
    r = client.get(f"/kb/chunks/{old_id}")
    assert r.status_code == 200 and r.json()["status"] == "superseded" and r.json()["score"] is None


def test_repealed_article_status(kb):
    repo, tmp = kb
    rid = next(c["chunk_id"] for c in chunk_rows(tmp, "PIPA") if c["is_repealed"])
    assert repo.get_chunk(rid).status == Status.repealed


def test_history_newest_first_and_resolvable(kb):
    repo, _ = kb
    entries = repo.history("PIPA:17")
    assert [e.version for e in entries] == [NEW, OLD]
    assert [e.status for e in entries] == [Status.current, Status.superseded]
    assert all(repo.get_chunk(e.chunk_id) for e in entries)
    assert repo.history("PIPA:9999") is None


def test_related_cases_from_cited_articles(kb):
    repo, tmp = kb
    cid = next(c["chunk_id"] for c in chunk_rows(tmp, "PIPA") if c["article_key"] == "PIPA:17")
    rel = repo.related(cid)
    assert [c.chunk_id for c in rel.cases] == ["PREC:2016do13263:h1"]
    assert rel.cases[0].outcome == "violation" and rel.cases[0].decision_date == date(2017, 4, 7)
    assert repo.related("PREC:2016do13263:h1").cases == []  # non-law chunks: empty


def test_documents_status(kb):
    repo, _ = kb
    docs = {d.document_id: d.status for d in repo.list_documents(None)}
    assert docs[f"PIPA@v{NEW}"] == Status.current and docs[f"PIPA@v{OLD}"] == Status.superseded
    assert {d.source_type for d in repo.list_documents(SourceType.precedent)} == {SourceType.precedent}


def test_reload_is_idempotent_and_skips_embedding(kb, db_url):
    import psycopg

    from ingest import load
    repo, tmp = kb
    docs, chunks = load.read_doc("PREC", tmp / "chunks")
    with psycopg.connect(db_url) as conn, conn.transaction():
        counts = load.load_rows(conn, docs, chunks[:-1], repo.embedder, excludes={chunks[0]["chunk_id"]})
    assert counts["embedded"] == 0 and counts["deleted_stale"] == 2 and counts["excluded"] == 1
    with psycopg.connect(db_url) as conn, conn.transaction():
        counts = load.load_rows(conn, docs, chunks, repo.embedder)
    assert counts["embedded"] == 2 and counts["deleted_stale"] == 0


def test_flags_off_is_baseline_and_flagged_paths_run(kb):
    """All flags off → the v1 SQL path; each flag set returns contract-valid candidates; exclude holds out ids."""
    from kb import domain
    from kb.real.repository import PgRepository
    from kb.real.search_flags import SearchSettings

    repo, _ = kb
    req = SearchRequest(query="개인정보를 제3자에게 제공", top_k_per_source=3)
    base = domain.select_search_results(repo.search(req).candidates, None, 3, repo.search(req).rank)
    top = base[0].chunk_id
    assert top not in {e.chunk_id for e in repo.search(req, exclude=[top]).candidates}
    for flags in ({"citation_expansion": False}, {"term_expansion": True}, {"hybrid": True},
                  {"citation_expansion": True, "term_expansion": True, "hybrid": True}):
        flagged = PgRepository(repo._url, repo.embedder, SearchSettings(**flags))
        hits = flagged.search(req, exclude=[top])
        picked = domain.select_search_results(hits.candidates, None, 3, hits.rank)
        assert picked and top not in {e.chunk_id for e in hits.candidates}
        assert {e.status for e in picked} <= {Status.current, Status.pending}
        assert hits.query_tags == flagged.search(req, exclude=[top]).query_tags  # deterministic
