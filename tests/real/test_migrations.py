"""Migration runner tests that need no database."""
import pytest

from db import migrate


def test_repo_migrations_are_ordered_and_rendered():
    migs = migrate.discover(dim=1536)
    assert [m.version for m in migs] == sorted(m.version for m in migs)
    assert migs[0].name == "001_init.sql"
    assert "CREATE EXTENSION IF NOT EXISTS vector" in migs[0].sql
    assert "CREATE SCHEMA IF NOT EXISTS kb" in migs[0].sql
    assert all("{{" not in m.sql for m in migs)
    assert any("vector(1536)" in m.sql for m in migs)


def test_v1_tables_only():
    sql = "\n".join(m.sql for m in migrate.discover(dim=8))
    tables = {line.split()[2] for line in sql.splitlines() if line.startswith("CREATE TABLE")}
    assert tables == {"kb.documents", "kb.chunks", "kb.chunk_embeddings", "kb.ingest_jobs"}  # 005: jobs (2026-11-14)
    assert "internal" not in sql
    assert "USING hnsw (embedding vector_cosine_ops)" in sql
    assert "PRIMARY KEY (chunk_id, model)" in sql


def test_checksum_depends_on_dim():
    a = {m.version: m.checksum for m in migrate.discover(dim=8)}
    b = {m.version: m.checksum for m in migrate.discover(dim=16)}
    assert a["001"] == b["001"]  # no placeholder
    assert a["002"] != b["002"]  # vector({{EMBED_DIM}})


@pytest.mark.parametrize("bad", ["1_x.sql", "001-x.sql", "001_X.sql"])
def test_rejects_bad_filename(tmp_path, bad):
    (tmp_path / bad).write_text("SELECT 1;")
    with pytest.raises(ValueError, match="bad migration filename"):
        migrate.discover(tmp_path, dim=8)


def test_rejects_duplicate_version(tmp_path):
    (tmp_path / "001_a.sql").write_text("SELECT 1;")
    (tmp_path / "001_b.sql").write_text("SELECT 1;")
    with pytest.raises(ValueError, match="duplicate"):
        migrate.discover(tmp_path, dim=8)


@pytest.mark.parametrize("value", ["0", "2001"])
def test_embed_dim_limit(monkeypatch, value):
    monkeypatch.setenv("EMBED_DIM", value)
    with pytest.raises(SystemExit, match="HNSW"):
        migrate.embed_dim()


def test_sqlalchemy_url_accepted():
    assert migrate.to_psycopg_url("postgresql+psycopg://u:p@h:5432/d") == "postgresql://u:p@h:5432/d"
    assert migrate.to_psycopg_url("postgresql://u:p@h/d") == "postgresql://u:p@h/d"
