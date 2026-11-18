"""PgRepository: EvidenceRepository on Postgres + pgvector (KB_MODE=real).

status is never stored; it is computed per query from as_of (default: today):
  repealed   chunk or document flagged is_repealed
  superseded chunk/document flagged is_superseded, or a newer version of the same doc_code is in force at as_of
  pending    in-force date (chunk.effective_date → document effective_date → published_date) is after as_of
  current    otherwise
search: cosine distance on chunk_embeddings for the active embedder model, current/pending only, top-N per
  source_type in SQL (kb.domain applies the quota/order rule with SearchHits.rank). score = 1 − distance.
  slots are ignored in v1. query_tags = processing_types found on the top QUERY_TAG_TOP_N candidates overall
  (first-seen order); a retrieval hint, not a classification.
  v2 default = citation expansion (flag A, _search_citation): pgvector top-`pool` per source, cited_articles of
  the top non-law hits → only those law/decree chunks fetched, per-source RRF. Evidence.score stays cosine;
  the fused value is SearchHits.rank (ordering only). A off → v1 baseline SQL. B or C on → _search_flagged
  (full scan experiment path). D (slot_enrichment, off): slots → candidate types → statute-term query embedded
  and run on law/decree only, one more ranking per law type in the RRF (both paths; chunks it adds get their
  cosine to the ORIGINAL query). `exclude` (chunk_ids, not in the port) is for scripts/eval_search.py.
related: reverse lookups over cited_articles of the chunk's article (law/decree chunks only), current only,
  RELATED_LIMIT each; cases one chunk per case document and only when outcome and decision_date are set.
history: one entry per document version that has the article, newest first; versions without amended_date
  are skipped (HistoryEntry.amended_date is required).
"""
from collections.abc import Collection, Iterable
from dataclasses import replace
from datetime import date

from kb.domain import LAW, article_of
from kb.ports import Embedder, SearchHits
from kb.real import search_flags, slot_compat
from kb.real.search_flags import SearchSettings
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
    def __init__(self, database_url: str, embedder: Embedder, settings: SearchSettings | None = None):
        self._url = database_url
        self.embedder = embedder
        self.settings = settings or SearchSettings()
        self._bm25: search_flags.Bm25Index | None = None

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

    def search(self, req: SearchRequest, exclude: Collection[str] = ()) -> SearchHits:
        st = self.settings
        req = req.model_copy(update={"slots": slot_compat.effective_slots(req.slots)})  # v3.2: part 2's new slots
        as_of, types = self._scope(req)
        [qvec] = self.embedder.embed([req.query])
        if st.term_expansion or st.hybrid:  # experiment path (full scan), any combination incl. A
            hits = self._search_flagged(req, qvec, exclude)
        elif st.citation_expansion or st.slot_enrichment:  # v2 default (A), and/or D
            hits = self._search_citation(req, qvec, as_of, types, exclude)
        else:
            rows = self._top_per_source(qvec, as_of, types, exclude, req.top_k_per_source)  # v1 baseline
            evidences = [self._evidence(r) for r in rows]
            hits = SearchHits(query_tags=self._query_tags(evidences), candidates=evidences)
        if st.injects or st.guide_injection or st.max_per_article is not None:  # experiment knobs read by service.search
            law_types = {t.value for t in LAW}
            wanted = sorted(law_types & set(types)) if types else sorted(law_types)
            ctypes = search_flags.slot_candidate_types(req.slots, req.query)
            core = search_flags.load_core(st.core_path)
            core_keys = self._core_keys(req, ctypes, core)
            reserved = self._tag_injection(req, qvec, as_of, wanted, exclude, ctypes, core, core_keys) if st.injects else []
            if st.guide_injection and (not types or "guide" in types):
                reserved += self._guide_injection(qvec, as_of, exclude, ctypes)
            candidates, rank = hits.candidates, hits.rank
            if st.core_first:  # a core paragraph whose 조 is already a candidate competes for that 조's slot
                candidates, rank = self._merge_core(candidates, rank, reserved)
            if st.max_per_article is not None and ctypes:  # paragraph choice inside each 조 (cap1)
                rank = search_flags.prefer_paragraphs(candidates, rank, ctypes, core.party, core_keys)
            # v3.1: every core.yaml PARAGRAPH key enters, even when its 조 already has a chunk (cap1 is per 조)
            uncapped = frozenset(e.chunk_id for e in reserved if e.article_key and e.article_key in core_keys
                                 and e.article_key != article_of(e.article_key))
            hits = replace(hits, candidates=candidates, rank=rank, reserved=reserved, max_per_article=st.max_per_article,
                           uncapped=uncapped)
        return hits

    @staticmethod
    def _core_keys(req: SearchRequest, ctypes: list[str], core: search_flags.CoreArticles) -> set[str]:
        reuse = search_flags.reuse_candidate(req.slots)
        entrusted = search_flags.entrusted_counterparty(req.slots)
        return {k for t in ctypes for k in core.keys_for(t, reuse, entrusted)}

    @staticmethod
    def _merge_core(candidates: list[Evidence], rank: dict[str, float] | None,
                    reserved: list[Evidence]) -> tuple[list[Evidence], dict[str, float] | None]:
        """E2: an injected law/decree chunk whose 조 is already among the candidates but which is not itself one
        joins the candidates with that 조's best rank value (prefer_paragraphs then decides the paragraph).
        Articles absent from the candidates stay reserved (appended after the quota)."""
        ids = {e.chunk_id for e in candidates}
        best: dict[str, float] = {}
        for e in candidates:
            if e.article_key and e.source_type.value in ("law", "decree"):
                v = rank.get(e.chunk_id, e.score or 0.0) if rank is not None else (e.score or 0.0)
                a = article_of(e.article_key)
                best[a] = max(best.get(a, v), v)
        out, new_rank = list(candidates), dict(rank) if rank is not None else None
        for e in reserved:
            a = article_of(e.article_key) if e.article_key else None
            if a in best and e.chunk_id not in ids and e.source_type.value in ("law", "decree"):
                out.append(e)
                ids.add(e.chunk_id)
                if new_rank is not None:
                    new_rank[e.chunk_id] = best[a]
        return out, new_rank

    def _tag_injection(self, req: SearchRequest, qvec: list[float], as_of: date, law_types: list[str],
                       exclude: Collection[str], ctypes: list[str], core: search_flags.CoreArticles,
                       core_keys: Collection[str] = ()) -> list[Evidence]:
        """E / E2: for each slot candidate type, up to TAG_INJECT_ARTICLES law/decree articles: E2 first the type's
        core keys (core.yaml; a paragraph key = that chunk, an article key = the chunk chosen by paragraph preference,
        then cosine), then (E and E2) the best-cosine articles whose chunks carry the type's tag, one chunk each.
        Type order, then article order; an article appears once — except core PARAGRAPH keys (v3.1): every listed
        paragraph is injected even when its 조 is already in (cap1 then keeps one in the quota and the service appends
        the others, SearchHits.uncapped)."""
        if not law_types or not ctypes:
            return []
        st = self.settings
        reuse = search_flags.reuse_candidate(req.slots)
        entrusted = search_flags.entrusted_counterparty(req.slots)
        out: list[Evidence] = []
        seen_articles: set[str] = set()
        seen_ids: set[str] = set()

        def pick(rows: list[dict], ptypes: list[str]) -> Evidence | None:
            """One chunk of one article: paragraph preference for `ptypes`, then cosine, then chunk_id."""
            evs = [self._evidence(r) for r in rows]
            if not evs:
                return None
            return max(evs, key=lambda e: (search_flags.paragraph_key(e, ptypes, core.party, core_keys), e.score or 0.0,
                                           e.chunk_id))

        for t in ctypes:
            n = 0
            if st.core_first:
                for key in core.keys_for(t, reuse, entrusted):
                    a = article_of(key)
                    if a in seen_articles and key == a:  # article key: one chunk per 조; paragraph keys all enter
                        continue
                    chunk = pick(self._key_rows(qvec, as_of, law_types, key, exclude), [t])
                    if chunk is None or chunk.chunk_id in seen_ids:
                        continue
                    if a not in seen_articles:
                        n += 1
                    seen_articles.add(a)
                    seen_ids.add(chunk.chunk_id)
                    out.append(chunk)
            if n >= search_flags.TAG_INJECT_ARTICLES:
                continue
            by_article: dict[str, list[dict]] = {}
            for r in self._tagged_rows(qvec, as_of, law_types, t, exclude):  # cosine order → article order
                if r["article_key"]:
                    by_article.setdefault(article_of(r["article_key"]), []).append(r)
            for a, rows in by_article.items():
                if a in seen_articles:
                    continue
                chunk = pick(rows, [t])
                seen_articles.add(a)
                seen_ids.add(chunk.chunk_id)
                out.append(chunk)
                n += 1
                if n >= search_flags.TAG_INJECT_ARTICLES:
                    break
        return out

    def _tagged_rows(self, qvec: list[float], as_of: date, types: list[str], tag: str, exclude: Collection[str]) -> list[dict]:
        """Searchable chunks of `types` tagged with `tag` (processing_types), cosine to the query, best first."""
        return self._rows(f"""
            WITH s AS ({_STATUSED})
            SELECT {", ".join("s." + c.strip() for c in _EVIDENCE_COLS.split(","))}, s.status,
                   1 - (e.embedding <=> %(q)s::vector) AS score
            FROM s JOIN kb.chunk_embeddings e ON e.chunk_id = s.chunk_id AND e.model = %(model)s
            WHERE s.status IN ('current', 'pending') AND s.source_type = ANY(%(types)s::text[])
              AND s.processing_types @> %(tag)s::text[]
              AND NOT (s.chunk_id = ANY(%(excl)s::text[]))
            ORDER BY score DESC, s.chunk_id""",
            {"as_of": as_of, "q": _vector(qvec), "model": self.embedder.model, "types": types,
             "tag": [tag], "excl": list(exclude)})

    def _key_rows(self, qvec: list[float], as_of: date, types: list[str], key: str, exclude: Collection[str]) -> list[dict]:
        """Searchable law/decree chunks of an article or paragraph key: article key → every chunk of that 조,
        paragraph key → that chunk. With cosine to the query."""
        return self._rows(f"""
            WITH s AS ({_STATUSED})
            SELECT {", ".join("s." + c.strip() for c in _EVIDENCE_COLS.split(","))}, s.status,
                   1 - (e.embedding <=> %(q)s::vector) AS score
            FROM s JOIN kb.chunk_embeddings e ON e.chunk_id = s.chunk_id AND e.model = %(model)s
            WHERE s.status IN ('current', 'pending') AND s.source_type = ANY(%(types)s::text[])
              AND (s.article_key = %(key)s
                   OR split_part(s.article_key, ':', 1) || ':' || split_part(s.article_key, ':', 2) = %(key)s)
              AND NOT (s.chunk_id = ANY(%(excl)s::text[]))""",
            {"as_of": as_of, "q": _vector(qvec), "model": self.embedder.model, "types": types,
             "key": key, "excl": list(exclude)})

    def _guide_injection(self, qvec: list[float], as_of: date, exclude: Collection[str], ctypes: list[str]) -> list[Evidence]:
        """G: per candidate type the best-cosine GUIDE chunk tagged with that type; types without one are skipped."""
        out: list[Evidence] = []
        for t in ctypes:
            rows = self._tagged_rows(qvec, as_of, ["guide"], t, exclude)
            if rows and rows[0]["chunk_id"] not in {e.chunk_id for e in out}:
                out.append(self._evidence(rows[0]))
        return out

    def tagged_guide_counts(self) -> dict[str, int]:
        """Guide chunks per processing_types tag (report for G: types with 0 are skipped by the injection)."""
        rows = self._rows("""SELECT t, count(*) AS n FROM kb.chunks, unnest(processing_types) t
                             WHERE source_type = 'guide' GROUP BY t ORDER BY t""", ())
        return {r["t"]: r["n"] for r in rows}

    def missing_core_keys(self) -> list[str]:
        """core.yaml keys (article or paragraph) with no law/decree chunk in the KB (any status)."""
        core = search_flags.load_core(self.settings.core_path)
        rows = self._rows("""SELECT DISTINCT article_key FROM kb.chunks
                             WHERE source_type IN ('law', 'decree') AND article_key IS NOT NULL""", ())
        keys = {r["article_key"] for r in rows}
        articles = {article_of(k) for k in keys}
        return [k for k in core.all_keys if k not in keys and k not in articles]

    def _top_per_source(self, qvec: list[float], as_of: date, types: list[str] | None, exclude: Collection[str],
                        k: int) -> list[dict]:
        """pgvector: the k nearest searchable chunks per source_type, cosine score, best first."""
        return self._rows(f"""
            WITH s AS ({_STATUSED}), ranked AS (
                SELECT s.*, 1 - (e.embedding <=> %(q)s::vector) AS score,
                       row_number() OVER (PARTITION BY s.source_type
                                          ORDER BY e.embedding <=> %(q)s::vector, s.chunk_id) AS rn
                FROM s JOIN kb.chunk_embeddings e ON e.chunk_id = s.chunk_id AND e.model = %(model)s
                WHERE s.status IN ('current', 'pending')
                  AND (%(types)s::text[] IS NULL OR s.source_type = ANY(%(types)s::text[]))
                  AND NOT (s.chunk_id = ANY(%(excl)s::text[])))
            SELECT {_EVIDENCE_COLS}, status, score FROM ranked WHERE rn <= %(k)s ORDER BY score DESC, chunk_id""",
            {"as_of": as_of, "q": _vector(qvec), "model": self.embedder.model, "types": types,
             "k": k, "excl": list(exclude)})

    def _article_chunks(self, qvec: list[float], as_of: date, types: list[str], articles: list[str],
                        exclude: Collection[str]) -> list[dict]:
        """Searchable chunks of `types` whose article (article_key cut to 조) is in `articles`, with cosine score."""
        return self._rows(f"""
            WITH s AS ({_STATUSED})
            SELECT {", ".join("s." + c.strip() for c in _EVIDENCE_COLS.split(","))}, s.status,
                   1 - (e.embedding <=> %(q)s::vector) AS score
            FROM s JOIN kb.chunk_embeddings e ON e.chunk_id = s.chunk_id AND e.model = %(model)s
            WHERE s.status IN ('current', 'pending') AND s.source_type = ANY(%(types)s::text[])
              AND split_part(s.article_key, ':', 1) || ':' || split_part(s.article_key, ':', 2) = ANY(%(arts)s::text[])
              AND NOT (s.chunk_id = ANY(%(excl)s::text[]))""",
            {"as_of": as_of, "q": _vector(qvec), "model": self.embedder.model, "types": types,
             "arts": articles, "excl": list(exclude)})

    def _chunks_by_id(self, qvec: list[float], as_of: date, ids: Collection[str]) -> list[dict]:
        """The given searchable chunks with their cosine score to `qvec` (D: chunks found by the slot query
        get the ORIGINAL query's cosine, so Evidence.score keeps one meaning)."""
        if not ids:
            return []
        return self._rows(f"""
            WITH s AS ({_STATUSED})
            SELECT {", ".join("s." + c.strip() for c in _EVIDENCE_COLS.split(","))}, s.status,
                   1 - (e.embedding <=> %(q)s::vector) AS score
            FROM s JOIN kb.chunk_embeddings e ON e.chunk_id = s.chunk_id AND e.model = %(model)s
            WHERE s.status IN ('current', 'pending') AND s.chunk_id = ANY(%(ids)s::text[])""",
            {"as_of": as_of, "q": _vector(qvec), "model": self.embedder.model, "ids": list(ids)})

    def _slot_rankings(self, req: SearchRequest, as_of: date, law_types: list[str], exclude: Collection[str],
                       depth: int) -> dict[str, list[str]]:
        """D: slots → candidate types → statute-term query → pgvector top-`depth` per law type.
        {source_type: [chunk_id, ...]} best first; {} when the slots map to nothing or no law type is wanted."""
        types = search_flags.slot_candidate_types(req.slots, req.query)
        query = search_flags.slot_query(types, search_flags.load_terms(self.settings.terms_path))
        if not query or not law_types:
            return {}
        [svec] = self.embedder.embed([query])
        out: dict[str, list[str]] = {}
        for r in self._top_per_source(svec, as_of, law_types, exclude, depth):
            out.setdefault(r["source_type"], []).append(r["chunk_id"])
        return out

    def _search_citation(self, req: SearchRequest, qvec: list[float], as_of: date, types: list[str] | None,
                         exclude: Collection[str]) -> SearchHits:
        """A (v2 default): top-`pool` per source from pgvector; cited_articles of the top non-law hits → fetch
        only those law/decree chunks; per source RRF(vector ranking, citation ranking). D adds the slot-query
        ranking for law types to the same RRF. score stays cosine; the fused value is returned as `rank`."""
        st = self.settings
        law_types = {t.value for t in LAW}
        depth = max(st.pool, req.top_k_per_source)
        rows = self._top_per_source(qvec, as_of, types, exclude, depth)
        by_id = {r["chunk_id"]: self._evidence(r) for r in rows}
        vec: dict[str, list[str]] = {}
        for r in rows:
            vec.setdefault(r["source_type"], []).append(r["chunk_id"])
        tags = self._query_tags_from(vec, by_id, req.top_k_per_source)
        wanted = sorted(law_types & set(types)) if types else sorted(law_types)
        cited: list[str] = []
        if st.citation_expansion:
            nonlaw = [by_id[r["chunk_id"]] for r in rows if r["source_type"] not in law_types]
            cited = search_flags.cited_article_ranking(nonlaw, st.citation_top_n)
        if cited and wanted:
            for r in self._article_chunks(qvec, as_of, wanted, cited, exclude):
                by_id.setdefault(r["chunk_id"], self._evidence(r))
        slot_rank = self._slot_rankings(req, as_of, wanted, exclude, depth) if st.slot_enrichment else {}
        new_ids = [c for ids in slot_rank.values() for c in ids if c not in by_id]
        for r in self._chunks_by_id(qvec, as_of, new_ids):
            by_id.setdefault(r["chunk_id"], self._evidence(r))
        order = {a: i for i, a in enumerate(cited)}
        rank: dict[str, float] = {}
        for t in {e.source_type.value for e in by_id.values()}:
            rankings = [vec.get(t, [])[:depth]]
            if t in law_types and order:
                hits = [e for e in by_id.values() if e.source_type == t and e.article_key
                        and article_of(e.article_key) in order]
                hits.sort(key=lambda e: (order[article_of(e.article_key)], -(e.score or 0.0), e.chunk_id))
                rankings.append([e.chunk_id for e in hits[:depth]])
            if t in slot_rank:
                rankings.append(slot_rank[t][:depth])
            rank.update(search_flags.rrf(rankings, st.rrf_k))
        evidences = sorted((by_id[c] for c in rank), key=lambda e: (-rank[e.chunk_id], e.chunk_id))
        return SearchHits(query_tags=tags, candidates=evidences, rank=rank)

    def _query_tags_from(self, vec: dict[str, list[str]], by_id: dict[str, Evidence], k: int) -> list[ProcessingType]:
        """query_tags exactly as the baseline: top-k per source, then the first QUERY_TAG_TOP_N by score."""
        quota = sorted((by_id[c] for ids in vec.values() for c in ids[:k]),
                       key=lambda e: (-(e.score or 0.0), e.chunk_id))
        return self._query_tags(quota)

    @staticmethod
    def _scope(req: SearchRequest) -> tuple[date, list[str] | None]:
        f = req.filters
        as_of = (f.as_of if f and f.as_of else None) or date.today()
        return as_of, [t.value for t in f.source_types] if f and f.source_types else None

    @staticmethod
    def _query_tags(by_score: list[Evidence]) -> list[ProcessingType]:
        tags: list[ProcessingType] = []
        for e in by_score[:QUERY_TAG_TOP_N]:
            tags += [p for p in e.processing_types if p not in tags]
        return tags

    def _scored(self, qvec: list[float], as_of: date, types: list[str] | None, exclude: Collection[str],
                cols: str = f"{_EVIDENCE_COLS}, status") -> list[dict]:
        """Every searchable chunk with its cosine score, best first (full scan; ~1k chunks)."""
        return self._rows(f"""
            WITH s AS ({_STATUSED}), x AS (
                SELECT s.*, 1 - (e.embedding <=> %(q)s::vector) AS score
                FROM s JOIN kb.chunk_embeddings e ON e.chunk_id = s.chunk_id AND e.model = %(model)s
                WHERE s.status IN ('current', 'pending')
                  AND (%(types)s::text[] IS NULL OR s.source_type = ANY(%(types)s::text[]))
                  AND NOT (s.chunk_id = ANY(%(excl)s::text[])))
            SELECT {cols}, score FROM x ORDER BY score DESC, chunk_id""",
            {"as_of": as_of, "q": _vector(qvec), "model": self.embedder.model, "types": types,
             "excl": list(exclude)})

    def _bm25_index(self) -> search_flags.Bm25Index:
        if self._bm25 is None:  # built once per repository; restart after `ingest load`
            rows = self._rows("SELECT chunk_id, source_type, embed_text FROM kb.chunks", ())
            self._bm25 = search_flags.Bm25Index((r["chunk_id"], r["source_type"], r["embed_text"]) for r in rows)
        return self._bm25

    def _search_flagged(self, req: SearchRequest, qvec: list[float], exclude: Collection[str]) -> SearchHits:
        st = self.settings
        as_of, types = self._scope(req)
        law_types = {t.value for t in LAW}
        rows = self._scored(qvec, as_of, types, exclude)
        by_id = {r["chunk_id"]: self._evidence(r) for r in rows}
        vec: dict[str, list[str]] = {}
        for r in rows:
            vec.setdefault(r["source_type"], []).append(r["chunk_id"])
        tags = self._query_tags_from(vec, by_id, req.top_k_per_source)
        order_score = {c: e.score or 0.0 for c, e in by_id.items()}  # ordering; Evidence.score stays query cosine
        law_query = req.query
        if st.term_expansion:
            law_query = search_flags.expand_query(req.query, tags, search_flags.load_terms(st.terms_path))
            if law_query != req.query:  # B: law/decree rankings from the expanded query
                [lvec] = self.embedder.embed([law_query])
                for r in self._scored(lvec, as_of, sorted(law_types & set(vec)), exclude, cols="chunk_id"):
                    order_score[r["chunk_id"]] = r["score"]
                for t in law_types & set(vec):
                    vec[t].sort(key=lambda c: (-order_score[c], c))
        depth = max(st.pool, req.top_k_per_source)
        rankings = {t: [ids[:depth]] for t, ids in vec.items()}
        if st.hybrid:  # C
            idx = self._bm25_index()
            for t in rankings:
                rankings[t].append(idx.rank(law_query if t in law_types else req.query, t, by_id)[:depth])
        fused = {t: search_flags.rrf(r, st.rrf_k) for t, r in rankings.items()}
        if st.citation_expansion:  # A
            if st.hybrid:
                nonlaw = sorted((c for t, f in fused.items() if t not in law_types for c in f),
                                key=lambda c: (-fused[by_id[c].source_type][c], c))
            else:
                nonlaw = [r["chunk_id"] for r in rows if r["source_type"] not in law_types]
            cited = search_flags.cited_article_ranking([by_id[c] for c in nonlaw], st.citation_top_n)
            order = {a: i for i, a in enumerate(cited)}
            for t in law_types & set(vec):
                hits = [c for c in vec[t] if by_id[c].article_key and article_of(by_id[c].article_key) in order]
                hits.sort(key=lambda c: order[article_of(by_id[c].article_key)])  # stable: vector order within 조
                rankings[t].append(hits[:depth])
                fused[t] = search_flags.rrf(rankings[t], st.rrf_k)
        if st.slot_enrichment:  # D: every chunk is already in by_id (full scan) with the original-query cosine
            for t, ids in self._slot_rankings(req, as_of, sorted(law_types & set(vec)), exclude, depth).items():
                rankings[t].append([c for c in ids if c in by_id])
                fused[t] = search_flags.rrf(rankings[t], st.rrf_k)
        rank = {c: s for f in fused.values() for c, s in f.items()} if st.fused else order_score
        evidences = sorted((by_id[c] for c in rank), key=lambda e: (-rank[e.chunk_id], e.chunk_id))
        return SearchHits(query_tags=tags, candidates=evidences, rank=rank)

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
