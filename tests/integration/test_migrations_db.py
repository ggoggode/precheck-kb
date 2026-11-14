import io

import psycopg
import pytest

from db import migrate

pytestmark = pytest.mark.db
DIM = 1536


@pytest.fixture
def migrated(fresh_db, monkeypatch):
    monkeypatch.setenv("EMBED_DIM", str(DIM))
    out = io.StringIO()
    applied = migrate.migrate(fresh_db, out=out)
    return fresh_db, applied, out.getvalue()


def test_applies_all(migrated):
    url, applied, _ = migrated
    assert applied == [m.version for m in migrate.discover(dim=DIM)]
    with psycopg.connect(url) as conn:
        tables = {r[0] for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'kb'")}
        assert tables == {"documents", "chunks", "chunk_embeddings", "ingest_jobs"}
        assert conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'").fetchone()


def test_second_run_is_noop(migrated):
    url, _, _ = migrated
    out = io.StringIO()
    assert migrate.migrate(url, out=out) == []
    assert "up to date" in out.getvalue()


def test_embedding_dim_and_hnsw_index(migrated):
    url, _, _ = migrated
    with psycopg.connect(url) as conn:
        typ = conn.execute(
            "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = 'kb.chunk_embeddings'::regclass AND attname = 'embedding'").fetchone()[0]
        assert typ == f"vector({DIM})"
        idx = conn.execute(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = 'kb' "
            "AND indexname = 'chunk_embeddings_hnsw_idx'").fetchone()[0]
        assert "hnsw" in idx and "vector_cosine_ops" in idx


def test_rejects_internal_source_type(migrated):
    url, _, _ = migrated
    with psycopg.connect(url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO kb.documents (document_id, doc_code, version, title, source_type, law_area, "
            "published_date) VALUES ('X@v1', 'X', '1', 't', 'internal', 'pipa', '2025-01-01')")


def test_changed_dim_warns(migrated, monkeypatch):
    url, _, _ = migrated
    monkeypatch.setenv("EMBED_DIM", "8")
    out = io.StringIO()
    assert migrate.migrate(url, out=out) == []
    assert "WARNING 002_kb_tables.sql changed" in out.getvalue()
