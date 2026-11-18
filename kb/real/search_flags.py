"""Search flags for PgRepository. v3 default (2026-11-13): A on, cap1 (max_per_article=1), E2 on; B, C, D, G off.
v3.1 (2026-11-13): core.yaml PARAGRAPH keys bypass cap1 — every listed paragraph of a type enters (one in the 조's
quota slot, the rest appended after the quota: SearchHits.uncapped, domain.append_reserved exempt).
A off too → the v1 baseline path. Read from the environment (KB_SEARCH_*) or passed explicitly (scripts/eval_search.py).
Without slots v3 behaves exactly like v2.1 + cap1 (E2 and the paragraph choice are slot-driven).

A citation_expansion  top-N non-law hits → their cited_articles (조) → law/decree chunks of those articles
                      as an extra ranking (most-cited article first), fused with the vector ranking by RRF.
B term_expansion      query_tags → statute terms (data/dicts/statute_terms.yaml) appended to the query, used for
                      the law/decree rankings only (vector, and BM25 when C is on). query_tags stay the baseline ones.
C hybrid              BM25 over kiwipiepy morphemes (in-memory, one index per source_type) + vector, fused by RRF.
D slot_enrichment     part-2 slots → candidate processing types (slot_candidate_types) → a SECOND query made only of
                      those types' statute terms (slot_query; the original query is not changed), embedded and run on
                      law/decree only, fused with the normal rankings by RRF. No slots / no mapped type → no-op.
E tag_injection       for each candidate type (same mapping) the top TAG_INJECT_ARTICLES law/decree ARTICLES whose chunks
                      are tagged with that type (data/tags → processing_types), by cosine to the query, one chunk each,
                      returned as SearchHits.reserved: appended after the k-quota by the service (domain.append_reserved)
                      unless the article is already in the result. No slots → no-op.
E2 core_first         E, but each candidate type first injects its core articles (data/tags/core.yaml, human-reviewed;
                      article key → the paragraph chosen by `paragraph_key`, paragraph key → that chunk), then fills up
                      to TAG_INJECT_ARTICLES articles per type with tagged ones by cosine. Implies E.
G guide_injection     per candidate type the best (cosine) GUIDE chunk tagged with that type, also via reserved. Types
                      with no tagged guide chunk are skipped (PgRepository.tagged_guide_counts reports them).
paragraph choice      with slots, whenever max_per_article is set (cap1) or an article is injected: inside one 조 the
                      chunk whose tags match a candidate type, then its obligated party (core.yaml `party`), then rank
                      (`prefer_paragraphs` swaps rank values inside the article; article positions do not move).
reuse candidate       slot mapping: purpose ∈ {marketing, analytics} and data_origin ≠ third_party → collect_use +
                      extra_purpose are candidate types too (`reuse_candidate`); core.yaml `reuse_extra` then applies.
max_per_article       chunks per 조 for law/decree in the real repository. v3 default 1 ("cap1": one chunk per 조);
                      None or 2 = the contract constant (domain.MAX_PER_ARTICLE = 2, v2.1 behaviour).
Evidence.score is always cosine similarity to the query; the fused RRF value (Σ 1/(rrf_k + rank)) only orders
results and is returned as SearchHits.rank. A alone runs on pgvector top-N + one extra query (no new deps).
kiwipiepy / rank_bm25 are dev-only dependencies (requirements-dev.txt), imported only when C is on.
"""
import os
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import yaml

from kb.domain import article_of
from schemas import Evidence

_TRUE = {"1", "true", "on", "yes"}
DEFAULT_TERMS_PATH = Path(__file__).parents[2] / "data" / "dicts" / "statute_terms.yaml"
DEFAULT_CORE_PATH = Path(__file__).parents[2] / "data" / "tags" / "core.yaml"


@dataclass(frozen=True)
class SearchSettings:
    citation_expansion: bool = True    # A (v2 default)
    term_expansion: bool = False       # B
    hybrid: bool = False               # C
    slot_enrichment: bool = False      # D
    tag_injection: bool = False        # E
    core_first: bool = True            # E2 (implies E) — v3 default
    guide_injection: bool = False      # G
    max_per_article: int | None = 1    # v3 default cap1; None = contract default (2)
    pool: int = 50                     # per-source depth of each ranking before fusion
    citation_top_n: int = 10           # non-law hits whose cited_articles are expanded (A)
    rrf_k: int = 60
    terms_path: Path = DEFAULT_TERMS_PATH
    core_path: Path = DEFAULT_CORE_PATH

    @property
    def any(self) -> bool:
        return self.citation_expansion or self.term_expansion or self.hybrid or self.slot_enrichment

    @property
    def fused(self) -> bool:
        return self.citation_expansion or self.hybrid or self.slot_enrichment

    @property
    def injects(self) -> bool:
        """E or E2: law/decree articles guaranteed per candidate type."""
        return self.tag_injection or self.core_first

    @property
    def label(self) -> str:
        on = [n for n, f in (("A", self.citation_expansion), ("B", self.term_expansion), ("C", self.hybrid),
                             ("D", self.slot_enrichment), ("E2" if self.core_first else "E", self.injects),
                             ("G", self.guide_injection)) if f]
        return "+".join(on) or "baseline"

    @classmethod
    def baseline(cls) -> "SearchSettings":
        """v1: vector only, every flag off, no per-조 cap beyond the contract."""
        return cls(citation_expansion=False, **cls.V21_KNOBS)

    # knobs that turn v3 back into v2.1 (frozen eval labels, legacy flag labels)
    V21_KNOBS = {"core_first": False, "max_per_article": None}

    @classmethod
    def v21(cls, **flags) -> "SearchSettings":
        """v2.1 (A, contract cap 2, no injection) with explicit flag overrides."""
        return cls(**{**cls.V21_KNOBS, **flags})

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "SearchSettings":
        def flag(name: str, default: bool = False) -> bool:
            raw = env.get(name, "").strip().lower()
            return default if raw == "" else raw in _TRUE
        return cls(citation_expansion=flag("KB_SEARCH_CITATION_EXPANSION", default=True),
                   term_expansion=flag("KB_SEARCH_TERM_EXPANSION"),
                   hybrid=flag("KB_SEARCH_HYBRID"),
                   slot_enrichment=flag("KB_SEARCH_SLOT_ENRICHMENT"),
                   tag_injection=flag("KB_SEARCH_TAG_INJECTION"),
                   core_first=flag("KB_SEARCH_CORE_FIRST", default=True),
                   guide_injection=flag("KB_SEARCH_GUIDE_INJECTION"),
                   max_per_article=int(env["KB_SEARCH_MAX_PER_ARTICLE"]) if env.get("KB_SEARCH_MAX_PER_ARTICLE") else 1,
                   terms_path=Path(env.get("KB_SEARCH_TERMS_PATH") or DEFAULT_TERMS_PATH),
                   core_path=Path(env.get("KB_SEARCH_CORE_PATH") or DEFAULT_CORE_PATH))


def rrf(rankings: Iterable[Sequence[str]], k: int) -> dict[str, float]:
    """Reciprocal rank fusion: Σ over rankings of 1/(k + rank), rank from 1. Absent → contributes 0."""
    out: dict[str, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking, start=1):
            out[cid] = out.get(cid, 0.0) + 1.0 / (k + rank)
    return out


@cache
def load_terms(path: Path) -> dict[str, list[str]]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return {str(k): [str(t) for t in (v or [])] for k, v in (data.get("terms") or {}).items()}


def expand_query(query: str, tags: Sequence[str], terms: Mapping[str, Sequence[str]]) -> str:
    """Append each tag's statute terms once, in tag order. No tags / no terms → the query unchanged."""
    extra: list[str] = []
    for tag in tags:
        extra += [t for t in terms.get(str(tag), []) if t not in extra]
    return " ".join([query, *extra]) if extra else query


# ---- D / E: slots → candidate types → statute-term query / tagged articles ----
TAG_INJECT_ARTICLES = 2  # E: articles guaranteed per candidate type


REUSE_PURPOSES = ("marketing", "analytics")
TRANSFER_COUNTERPARTIES = ("domestic_vendor", "foreign_vendor")  # a vendor is involved → provide/entrust candidates
COUNTERPARTY_RELATIONS = ("vendor", "sub_vendor", "seller", "third_party")  # part 2 counterparty_relation: a counterparty exists
# same list as kb/real/classify_rules.yaml text_only.re_entrust_stated (tests/real/test_search_flags.py keeps them equal)
RE_ENTRUST_PHRASES = ("재위탁", "다시 위탁", "다시 맡", "재수탁", "하위 수탁", "하위 위탁")


def reuse_candidate(slots: Mapping[str, object] | None) -> bool:
    """Reuse rule (2026-11-12 night): purpose ∈ REUSE_PURPOSES and data_origin ≠ third_party → the request may reuse
    data collected for another purpose → collect_use + extra_purpose become candidate types."""
    return bool(slots) and slots.get("purpose") in REUSE_PURPOSES and slots.get("data_origin") != "third_party"


def entrusted_counterparty(slots: Mapping[str, object] | None) -> bool:
    """v3.2: part 2's counterparty_relation says the counterparty is our 수탁사 (vendor) or its sub-vendor → the
    entruster's standing duties apply whatever the question asks (core.yaml `entrusted_extra`)."""
    return bool(slots) and slots.get("counterparty_relation") in ("vendor", "sub_vendor")


def slot_candidate_types(slots: Mapping[str, object] | None, query: str = "") -> list[str]:
    """Processing types the part-2 slots imply, first-seen order. D2 mapping (2026-11-12, replaces the first D
    mapping that read counterparty_use: it dropped provide for delegated_only and pushed PIPA:17 out):
    issue_type 제공/위탁 or counterparty ∈ {domestic_vendor, foreign_vendor} → provide, entrust (always; the slot value
    decides the branch, not the retrieval; the counterparty clause is v3, 2026-11-13: a SaaS/vendor request whose
    issue_type is only 국외·AI still needs the entrust core PIPA:26:1); issue_type 마케팅 or purpose=marketing → ad_message;
    issue_type 국외·AI or counterparty=foreign_vendor → cross_border; storage=ai_training → provide;
    reuse_candidate → collect_use, extra_purpose (added the same night). No slots → [].
    v3.2 (2026-11-19, part 2's new slots; callers pass slot_compat.effective_slots): counterparty_relation names a
    counterparty → provide, entrust; storage=foreign or storage_location=foreign → cross_border;
    counterparty_relation=sub_vendor or a re-entrust phrase in the query (the classify table's text_only list) →
    entrust, re_entrust — until now nothing mapped to re_entrust, so its core PIPA:26:6 was never injected."""
    if not slots:
        return []
    out: list[str] = []

    def add(*types: str) -> None:
        out.extend(t for t in types if t not in out)
    issue = set(slots.get("issue_type") or [])
    relation = slots.get("counterparty_relation")
    if "제공/위탁" in issue or slots.get("counterparty") in TRANSFER_COUNTERPARTIES or relation in COUNTERPARTY_RELATIONS:
        add("provide", "entrust")
    if "마케팅" in issue or slots.get("purpose") == "marketing":
        add("ad_message")
    if "국외·AI" in issue or slots.get("counterparty") == "foreign_vendor" \
            or "foreign" in (slots.get("storage"), slots.get("storage_location")):
        add("cross_border")
    if slots.get("storage") == "ai_training":
        add("provide")
    if relation == "sub_vendor" or any(p in query for p in RE_ENTRUST_PHRASES):
        add("entrust", "re_entrust")
    if reuse_candidate(slots):
        add("collect_use", "extra_purpose")
    return out


# ---- E2 / paragraph choice: core articles and obligated parties per type (data/tags/core.yaml) ----
@dataclass(frozen=True)
class CoreArticles:
    core: dict[str, list[str]]         # type → article or paragraph keys injected first
    reuse_extra: dict[str, list[str]]  # type → keys added only when reuse_candidate(slots)
    party: dict[str, str]              # type → obligated party preferred inside an article
    status: str = "draft"
    # v3.2: type → keys added only when entrusted_counterparty(slots) (part 2 says the counterparty is our 수탁사)
    entrusted_extra: dict[str, list[str]] = field(default_factory=dict)

    def keys_for(self, ptype: str, reuse: bool, entrusted: bool = False) -> list[str]:
        keys = list(self.core.get(ptype, []))
        if reuse:
            keys += [k for k in self.reuse_extra.get(ptype, []) if k not in keys]
        if entrusted:
            keys += [k for k in self.entrusted_extra.get(ptype, []) if k not in keys]
        return keys

    @property
    def all_keys(self) -> list[str]:
        out: list[str] = []
        for d in (self.core, self.reuse_extra, self.entrusted_extra):
            for ks in d.values():
                out += [k for k in ks if k not in out]
        return out


@cache
def load_core(path: Path) -> CoreArticles:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}

    def lists(section: str) -> dict[str, list[str]]:
        return {str(k): [str(x) for x in (v or [])] for k, v in (data.get(section) or {}).items()}
    return CoreArticles(lists("core"), lists("reuse_extra"),
                        {str(k): str(v) for k, v in (data.get("party") or {}).items()}, str(data.get("status", "draft")),
                        lists("entrusted_extra"))


def paragraph_key(e: Evidence, types: Sequence[str], party: Mapping[str, str],
                  core_keys: Collection[str] = ()) -> tuple[int, int, int]:
    """Preference of a chunk inside its 조 for the candidate `types`: (its paragraph is a core key of a candidate
    type, tag matches a candidate type, its obligated party matches that type's party). Higher is better;
    (0, 0, 0) when nothing matches."""
    is_core = int(bool(e.article_key) and e.article_key in core_keys)
    tags = {str(t) for t in e.processing_types}
    parties = {str(p) for p in e.obligated_parties}
    matched = [t for t in types if t in tags]
    if not matched:
        return (is_core, 0, 0)
    return (is_core, 1, int(any(party.get(t) in parties for t in matched)))


def prefer_paragraphs(candidates: Sequence[Evidence], rank: Mapping[str, float] | None, types: Sequence[str],
                      party: Mapping[str, str], core_keys: Collection[str] = ()) -> dict[str, float] | None:
    """Paragraph choice: inside each law/decree 조 with several chunks, hand the article's rank values out in
    preference order (paragraph_key desc, then the old rank) so cap1 keeps the preferred paragraph. The set of rank
    values per article, hence every article's position, is unchanged. No types → rank unchanged."""
    if not types:
        return dict(rank) if rank is not None else None
    key = (lambda e: rank.get(e.chunk_id, e.score or 0.0)) if rank is not None else (lambda e: e.score or 0.0)
    groups: dict[str, list[Evidence]] = {}
    for e in candidates:
        if e.source_type.value in ("law", "decree") and e.article_key:
            groups.setdefault(article_of(e.article_key), []).append(e)
    out = {e.chunk_id: key(e) for e in candidates}
    for chunks in groups.values():
        if len(chunks) < 2:
            continue
        values = sorted((key(e) for e in chunks), reverse=True)
        chunks.sort(key=lambda e: (paragraph_key(e, types, party, core_keys), key(e), e.chunk_id), reverse=True)
        for e, v in zip(chunks, values):
            out[e.chunk_id] = v
    return out


def slot_query(types: Sequence[str], terms: Mapping[str, Sequence[str]]) -> str | None:
    """The second query: the statute terms of `types`, each once, in type order. None when nothing maps."""
    words: list[str] = []
    for t in types:
        words += [w for w in terms.get(str(t), []) if w not in words]
    return " ".join(words) or None


def cited_article_ranking(hits: Sequence[Evidence], top_n: int) -> list[str]:
    """Article keys (조) cited by the first top_n hits: most-cited first, ties in first-seen order."""
    counts: Counter[str] = Counter()
    first: dict[str, int] = {}
    for e in hits[:top_n]:
        for key in dict.fromkeys(article_of(a) for a in e.cited_articles):  # count once per hit
            counts[key] += 1
            first.setdefault(key, len(first))
    return sorted(counts, key=lambda a: (-counts[a], first[a]))


# ---- C: BM25 ----
_KEEP_TAGS = ("NN", "NR", "SL", "SH", "SN", "VV", "VA", "XR")


@cache
def _kiwi():
    try:
        from kiwipiepy import Kiwi
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("KB_SEARCH_HYBRID needs kiwipiepy and rank_bm25 (requirements-dev.txt)") from e
    return Kiwi()


def tokenize(text: str) -> list[str]:
    """Content morphemes (nouns, numbers, foreign words, verb/adjective stems), lowercased."""
    return [t.form.lower() for t in _kiwi().tokenize(text) if t.tag.startswith(_KEEP_TAGS)]


class Bm25Index:
    """One BM25Okapi per source_type over (chunk_id, source_type, text) rows."""

    def __init__(self, docs: Iterable[tuple[str, str, str]]):
        from rank_bm25 import BM25Okapi

        grouped: dict[str, tuple[list[str], list[list[str]]]] = {}
        for cid, stype, text in docs:
            ids, toks = grouped.setdefault(stype, ([], []))
            ids.append(cid)
            toks.append(tokenize(text) or ["∅"])
        self._by_type = {t: (ids, BM25Okapi(toks)) for t, (ids, toks) in grouped.items()}

    def rank(self, query: str, source_type: str, allowed: Mapping[str, object] | set[str]) -> list[str]:
        """chunk_ids of source_type with a positive BM25 score, best first, restricted to `allowed`."""
        if source_type not in self._by_type:
            return []
        ids, bm = self._by_type[source_type]
        scores = bm.get_scores(tokenize(query))
        order = sorted(range(len(ids)), key=lambda i: -scores[i])
        return [ids[i] for i in order if scores[i] > 0 and ids[i] in allowed]
