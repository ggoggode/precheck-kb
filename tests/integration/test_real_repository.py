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


def test_search_returns_current_only_with_scores(kb):
    repo, _ = kb
    hits = repo.search(SearchRequest(query="개인정보를 제3자에게 제공", top_k_per_source=20))
    assert hits.candidates
    assert {e.status for e in hits.candidates} == {Status.current}
    assert all(e.chunk_id.endswith(f"@v{NEW}") for e in hits.candidates if e.source_type == SourceType.law)
    by_type: dict = {}
    for e in hits.candidates:
        assert 0 <= e.score <= 1
        by_type.setdefault(e.source_type, []).append(e.score)
    assert all(s == sorted(s, reverse=True) for s in by_type.values())


def test_search_quota_and_type_filter(kb):
    repo, _ = kb
    hits = repo.search(SearchRequest(query="경품 응모", top_k_per_source=2,
                                     filters=SearchFilters(source_types=[SourceType.precedent])))
    assert len(hits.candidates) == 2 and {e.source_type for e in hits.candidates} == {SourceType.precedent}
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
