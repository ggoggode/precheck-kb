"""PgRepository: EvidenceRepository on Postgres + pgvector (KB_MODE=real).

status is never stored; it is computed per query from as_of (default: today):
  repealed   chunk or document flagged is_repealed
  superseded chunk/document flagged is_superseded, or a newer version of the same doc_code is in force at as_of
  pending    in-force date (chunk.effective_date → document effective_date → published_date) is after as_of
  current    otherwise
search: cosine distance on chunk_embeddings for the active embedder model, current/pending only,
  top_k_per_source per source_type in SQL (kb.domain re-applies the same contract rule). score = 1 − distance.
  slots are ignored in v1. query_tags = processing_types found on the top QUERY_TAG_TOP_N candidates overall
  (first-seen order); a retrieval hint, not a classification.
related: reverse lookups over cited_articles of the chunk's article (law/decree chunks only), current only,
  RELATED_LIMIT each; cases one chunk per case document and only when outcome and decision_date are set.
history: one entry per document version that has the article, newest first; versions without amended_date
  are skipped (HistoryEntry.amended_date is required).
"""
from collections.abc import Iterable
from datetime import date

from kb.domain import article_of
from kb.ports import Embedder, SearchHits
from schemas import (
    DocumentInfo,
    Evidence,
    HistoryEntry,
    ProcessingType,
    Related,
    SearchRequest,
    SourceType,
)
from schemas.kb import RelatedCase

QUERY_TAG_TOP_N = 5
RELATED_LIMIT = 5

_EVIDENCE_COLS = ("chunk_id, text, source_type, source_title, law_area, article, article_key, section_path, "
                  "effective_date, amended_date, published_date, decision_date, cited_articles, "
                  "processing_types, obligated_parties, outcome, url")

# chunk rows (alias c) joined with their document (alias d) and computed status; %(as_of)s is the reference date.
_STATUSED = f"""
SELECT c.*, CASE
    WHEN c.is_repealed OR d.is_repealed THEN 'repealed'
    WHEN c.is_superseded OR d.is_superseded OR EXISTS (
        SELECT 1 FROM kb.documents n
        WHERE n.doc_code = d.doc_code AND n.document_id <> d.document_id
          AND coalesce(n.effective_date, n.published_date) > coalesce(d.effective_date, d.published_date)
          AND coalesce(n.effective_date, n.published_date) <= %(as_of)s) THEN 'superseded'
    WHEN coalesce(c.effective_date, d.effective_date, d.published_date) > %(as_of)s THEN 'pending'
    ELSE 'current' END AS status
FROM kb.chunks c JOIN kb.documents d USING (document_id)
"""

_DOC_STATUS = """
SELECT d.*, CASE
    WHEN d.is_repealed THEN 'repealed'
    WHEN d.is_superseded OR EXISTS (
        SELECT 1 FROM kb.documents n
        WHERE n.doc_code = d.doc_code AND n.document_id <> d.document_id
          AND coalesce(n.effective_date, n.published_date) > coalesce(d.effective_date, d.published_date)
          AND coalesce(n.effective_date, n.published_date) <= %(as_of)s) THEN 'superseded'
    WHEN coalesce(d.effective_date, d.published_date) > %(as_of)s THEN 'pending'
    ELSE 'current' END AS status
FROM kb.documents d
"""


def _vector(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


class PgRepository:
    def __init__(self, database_url: str, embedder: Embedder):
        self._url = database_url
        self.embedder = embedder

    # psycopg connection per call: the API is low-traffic and this keeps the class free of pool state.
    def _rows(self, sql: str, params: dict | tuple) -> list[dict]:
        import psycopg
        from psycopg.rows import dict_row

        from kb.real.db_url import to_psycopg_url

        with psycopg.connect(to_psycopg_url(self._url), row_factory=dict_row) as conn:
            return conn.execute(sql, params).fetchall()

    @staticmethod
    def _evidence(r: dict) -> Evidence:
        fields = {k: r[k] for k in Evidence.model_fields if k in r}
        return Evidence(**fields)

    def search(self, req: SearchRequest) -> SearchHits:
        f = req.filters
        as_of = (f.as_of if f and f.as_of else None) or date.today()
        types = [t.value for t in f.source_types] if f and f.source_types else None
        [qvec] = self.embedder.embed([req.query])
        rows = self._rows(f"""
            WITH s AS ({_STATUSED}), ranked AS (
                SELECT s.*, 1 - (e.embedding <=> %(q)s::vector) AS score,
                       row_number() OVER (PARTITION BY s.source_type ORDER BY e.embedding <=> %(q)s::vector) AS rn
                FROM s JOIN kb.chunk_embeddings e ON e.chunk_id = s.chunk_id AND e.model = %(model)s
                WHERE s.status IN ('current', 'pending')
                  AND (%(types)s::text[] IS NULL OR s.source_type = ANY(%(types)s::text[])))
            SELECT {_EVIDENCE_COLS}, status, score FROM ranked WHERE rn <= %(k)s ORDER BY score DESC""",
            {"as_of": as_of, "q": _vector(qvec), "model": self.embedder.model, "types": types,
             "k": req.top_k_per_source})
        evidences = [self._evidence(r) for r in rows]
        tags: list[ProcessingType] = []
        for e in evidences[:QUERY_TAG_TOP_N]:
            tags += [p for p in e.processing_types if p not in tags]
        return SearchHits(query_tags=tags, candidates=evidences)

    def get_chunk(self, chunk_id: str) -> Evidence | None:
        rows = self._rows(f"SELECT * FROM ({_STATUSED}) s WHERE chunk_id = %(id)s",
                          {"as_of": date.today(), "id": chunk_id})
        return self._evidence(rows[0]) if rows else None

    def source_types(self, chunk_ids: Iterable[str]) -> dict[str, SourceType]:
        ids = list(chunk_ids)
        if not ids:
            return {}
        rows = self._rows("SELECT chunk_id, source_type FROM kb.chunks WHERE chunk_id = ANY(%(ids)s)", {"ids": ids})
        return {r["chunk_id"]: SourceType(r["source_type"]) for r in rows}

    def list_documents(self, source_type: SourceType | None) -> list[DocumentInfo]:
        rows = self._rows(f"""SELECT * FROM ({_DOC_STATUS}) x
                              WHERE %(t)s::text IS NULL OR source_type = %(t)s::text
                              ORDER BY doc_code, version DESC""",
                          {"as_of": date.today(), "t": source_type.value if source_type else None})
        return [DocumentInfo(**{k: r[k] for k in DocumentInfo.model_fields}) for r in rows]

    def history(self, article: str) -> list[HistoryEntry] | None:
        key = article_of(article)
        rows = self._rows(f"""
            SELECT DISTINCT ON (document_id) version, effective_date, amended_date, status, chunk_id
            FROM ({_STATUSED}) s
            WHERE article_key = %(k)s OR article_key LIKE %(k)s || ':%%'
            ORDER BY document_id, chunk_id""", {"as_of": date.today(), "k": key})
        if not rows:
            return None
        entries = [HistoryEntry(**r) for r in rows if r["amended_date"] and r["effective_date"]]
        return sorted(entries, key=lambda h: h.effective_date, reverse=True)

    def related(self, chunk_id: str) -> Related:
        rows = self._rows("SELECT source_type, article_key FROM kb.chunks WHERE chunk_id = %(id)s", {"id": chunk_id})
        if not rows or rows[0]["source_type"] not in ("law", "decree") or not rows[0]["article_key"]:
            return Related()
        params = {"as_of": date.today(), "k": article_of(rows[0]["article_key"]), "self": chunk_id,
                  "n": RELATED_LIMIT}
        base = f"SELECT * FROM ({_STATUSED}) s WHERE status = 'current' AND %(k)s = ANY(cited_articles)"
        delegated = self._rows(f"{base} AND source_type = 'decree' AND chunk_id <> %(self)s "
                               f"ORDER BY chunk_id LIMIT %(n)s", params)
        guides = self._rows(f"{base} AND source_type = 'guide' ORDER BY chunk_id LIMIT %(n)s", params)
        cases = self._rows(f"""
            SELECT * FROM (SELECT DISTINCT ON (document_id) * FROM ({base}
                AND source_type IN ('decision', 'dispute', 'precedent')
                AND outcome IS NOT NULL AND decision_date IS NOT NULL) x
              ORDER BY document_id, chunk_id) y
            ORDER BY decision_date DESC LIMIT %(n)s""", params)
        return Related(
            delegated=[r["chunk_id"] for r in delegated],
            guide_sections=[r["chunk_id"] for r in guides],
            cases=[RelatedCase(chunk_id=r["chunk_id"], source_type=r["source_type"], outcome=r["outcome"],
                               decision_date=r["decision_date"]) for r in cases])
