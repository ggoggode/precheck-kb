"""load stage: data/chunks/{doc}.jsonl (+ .documents.jsonl) → Postgres. Idempotent.

- Upsert documents and chunks by id. Chunks of a reloaded document that are no longer produced are deleted
  (their embeddings cascade), so re-chunking never leaves stale rows.
- Skip chunk_ids listed in data/eval/exclude_ids.txt (one per line, # comments).
- Embed only chunks with no (chunk_id, model) row or whose content_hash changed; batched. reembed=True redoes all.
"""
import json
from pathlib import Path

from db.migrate import to_psycopg_url
from ingest.manifest import Manifest

CHUNKS_DIR = Path("data/chunks")
EXCLUDE_PATH = Path("data/eval/exclude_ids.txt")
EMBED_BATCH = 64

DOC_COLS = ["document_id", "doc_code", "version", "title", "source_type", "law_area", "published_date",
            "effective_date", "url", "is_superseded", "is_repealed", "basis_date"]
CHUNK_COLS = ["chunk_id", "document_id", "doc_code", "version", "text", "embed_text", "content_hash",
              "source_type", "source_title", "law_area", "article", "article_key", "section_path",
              "effective_date", "amended_date", "published_date", "decision_date", "cited_articles",
              "cited_articles_old", "processing_types", "obligated_parties", "outcome", "url",
              "is_superseded", "is_repealed", "pending_provisions"]


def read_excludes(path: Path = EXCLUDE_PATH) -> set[str]:
    if not path.exists():
        return set()
    return {ln.split("#", 1)[0].strip() for ln in path.read_text(encoding="utf-8").splitlines()} - {""}


def _upsert_sql(table: str, cols: list[str], key: str, casts: dict[str, str] | None = None) -> str:
    casts = casts or {}
    vals = ", ".join(f"%({c})s{casts.get(c, '')}" for c in cols)
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != key)
    return (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({vals}) "
            f"ON CONFLICT ({key}) DO UPDATE SET {sets}, updated_at = now()")


def vector_literal(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def load_rows(conn, docs: list[dict], chunks: list[dict], embedder, *, excludes: set[str] = frozenset(),
              reembed: bool = False) -> dict:
    """Load one doc's documents + chunks in the current transaction. Returns counts."""
    from psycopg.types.json import Jsonb

    kept = [c for c in chunks if c["chunk_id"] not in excludes]
    with conn.cursor() as cur:
        for d in docs:
            cur.execute(_upsert_sql("kb.documents", DOC_COLS, "document_id"), d)
        for c in kept:
            cur.execute(_upsert_sql("kb.chunks", CHUNK_COLS, "chunk_id"),
                        {**c, "pending_provisions": Jsonb(c.get("pending_provisions") or [])})
        doc_ids = [d["document_id"] for d in docs]
        cur.execute("DELETE FROM kb.chunks WHERE document_id = ANY(%s) AND NOT (chunk_id = ANY(%s))",
                    (doc_ids, [c["chunk_id"] for c in kept]))
        deleted = cur.rowcount
        cur.execute(
            """SELECT c.chunk_id, c.embed_text, c.content_hash FROM kb.chunks c
               LEFT JOIN kb.chunk_embeddings e ON e.chunk_id = c.chunk_id AND e.model = %s
               WHERE c.document_id = ANY(%s) AND (%s OR e.chunk_id IS NULL OR e.content_hash <> c.content_hash)
               ORDER BY c.chunk_id""",
            (embedder.model, doc_ids, reembed))
        todo = cur.fetchall()
        for i in range(0, len(todo), EMBED_BATCH):
            batch = todo[i:i + EMBED_BATCH]
            vecs = embedder.embed([t[1] for t in batch])
            cur.executemany(
                """INSERT INTO kb.chunk_embeddings (chunk_id, model, content_hash, embedding)
                   VALUES (%s, %s, %s, %s::vector)
                   ON CONFLICT (chunk_id, model) DO UPDATE
                   SET content_hash = EXCLUDED.content_hash, embedding = EXCLUDED.embedding, created_at = now()""",
                [(cid, embedder.model, h, vector_literal(v)) for (cid, _, h), v in zip(batch, vecs)])
    return {"chunks": len(kept), "excluded": len(chunks) - len(kept), "deleted_stale": deleted,
            "embedded": len(todo)}


def read_doc(doc_code: str, chunks_dir: Path = CHUNKS_DIR) -> tuple[list[dict], list[dict]]:
    def rows(p: Path) -> list[dict]:
        return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()] if p.exists() else []
    return rows(chunks_dir / f"{doc_code}.documents.jsonl"), rows(chunks_dir / f"{doc_code}.jsonl")


def run(manifest: Manifest, *, doc: str | None, sample: bool, method: str | None = None, database_url: str,
        embedder, reembed: bool = False, chunks_dir: Path = CHUNKS_DIR, out=print) -> dict:
    import psycopg

    excludes = read_excludes()
    codes = list(dict.fromkeys(s.doc_code for s in manifest.select(doc=doc, sample=sample, method=method)
                               if s.method in ("law_api", "manual_download")))
    result = {}
    with psycopg.connect(to_psycopg_url(database_url)) as conn:
        for code in codes:
            docs, chunks = read_doc(code, chunks_dir)
            if not chunks:
                out(f"{code:12} no chunks file → run chunk first")
                continue
            with conn.transaction():
                counts = load_rows(conn, docs, chunks, embedder, excludes=excludes, reembed=reembed)
            result[code] = counts
            out(f"{code:12} " + " ".join(f"{k}={v}" for k, v in counts.items()) + f" model={embedder.model}")
    return result
