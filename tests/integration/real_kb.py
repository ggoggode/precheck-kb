"""Shared setup for real-repository integration tests: parse → chunk → load the ingest fixtures
(PIPA trimmed law + 2016do13263) into the *_test database with FakeEmbedder, plus a synthetic older PIPA
version (v2024-03-15) so superseded/pending/history paths have data. Returns a PgRepository."""
import io
import json
import shutil
from contextlib import redirect_stdout
from pathlib import Path

from db import migrate
from ingest import chunk, load, manifest, parse
from kb.real.embedder import FakeEmbedder
from kb.real.repository import PgRepository

FIXTURES = Path(__file__).parents[1] / "ingest" / "fixtures"
OLD = "2024-03-15"


def _src(doc_code, source_type, acquisition, **extra) -> manifest.Source:
    raw = {"doc_code": doc_code, "title": extra.pop("title", doc_code), "source_type": source_type,
           "in_sample": True, "acquisition": acquisition, "law_area": "pipa", **extra}
    return manifest.Source(doc_code, raw["title"], source_type, True, acquisition, raw)


def build_manifest(raw: Path) -> manifest.Manifest:
    return manifest.Manifest(defaults={"raw_dir": str(raw)}, sources=[
        _src("PIPA", "law", {"method": "law_api", "target": "law", "query": "개인정보 보호법"},
             title="개인정보 보호법", chunking={"unit": "article", "prefix": "개인정보 보호법 > {조 제목}"}),
        _src("PREC", "precedent", {"method": "law_api", "target": "prec", "query": "2016도13263"},
             title="대법원 2016도13263", chunk_id="PREC:2016do13263",
             tag_defaults={"processing_types": ["provide", "entrust"], "outcome": "violation"}),
    ])


def _older_version(chunks: list[dict], docs: list[dict], new: str) -> tuple[list[dict], list[dict]]:
    """Same articles as an earlier version: ids/dates rewritten, text marked so hashes differ."""
    def ver(s: str) -> str:
        return s.replace(f"@v{new}", f"@v{OLD}")
    old_docs = [{**d, "document_id": ver(d["document_id"]), "version": OLD, "effective_date": OLD,
                 "published_date": "2024-03-01"} for d in docs]
    old_chunks = [{**c, "chunk_id": ver(c["chunk_id"]), "document_id": ver(c["document_id"]), "version": OLD,
                   "effective_date": OLD, "amended_date": c["amended_date"] and "2023-03-14",
                   "text": "[구] " + c["text"], "embed_text": "[구] " + c["embed_text"],
                   "content_hash": "old-" + c["content_hash"]} for c in chunks]
    return old_chunks, old_docs


def load_fixture_kb(db_url: str, tmp: Path) -> PgRepository:
    import psycopg

    raw = tmp / "raw"
    (raw / "PIPA").mkdir(parents=True)
    (raw / "PREC").mkdir()
    shutil.copy(FIXTURES / "law_pipa.json", raw / "PIPA" / "2026-09-11.json")
    shutil.copy(FIXTURES / "prec_2016do13263.json", raw / "PREC" / "2016do13263.json")
    m = build_manifest(raw)
    quiet = lambda *_: None  # noqa: E731
    parse.run(m, doc=None, sample=True, out_dir=tmp / "parsed", out=quiet)
    chunk.run(m, doc=None, sample=True, parsed_dir=tmp / "parsed", out_dir=tmp / "chunks",
              tags_dir=tmp / "tags", out=quiet)

    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS kb CASCADE")
        conn.execute("DROP TABLE IF EXISTS public.schema_migrations")
    with redirect_stdout(io.StringIO()):
        migrate.migrate(db_url, out=io.StringIO())

    emb = FakeEmbedder(migrate.embed_dim())
    with psycopg.connect(db_url) as conn:
        for code in ("PIPA", "PREC"):
            docs, chunks = load.read_doc(code, tmp / "chunks")
            with conn.transaction():
                load.load_rows(conn, docs, chunks, emb)
        docs, chunks = load.read_doc("PIPA", tmp / "chunks")
        old_chunks, old_docs = _older_version(chunks, docs, docs[0]["version"])
        with conn.transaction():
            load.load_rows(conn, old_docs, old_chunks, emb)
    return PgRepository(db_url, emb)


def chunk_rows(tmp: Path, code: str) -> list[dict]:
    p = tmp / "chunks" / f"{code}.jsonl"
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
