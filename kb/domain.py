"""계약 규칙(도메인 로직). 실제 구현과 오프라인(fixture) 구현이 함께 쓴다. FastAPI·fixture에 의존하지 않는다.

docs/agent/contract.md "Contract rules"와 1:1로 대응한다.
"""
from collections.abc import Callable, Collection, Iterable, Mapping
from itertools import groupby

from schemas import (
    ClassifyResult,
    ClassifyStatus,
    EvidenceStrength,
    Insufficient,
    InsufficientReason,
    Issue,
    SearchFilters,
    SourceType,
    Status,
)
from schemas.api import EvidenceRef
from schemas.evidence import Evidence

SEARCHABLE_STATUSES = frozenset({Status.current, Status.pending})
LAW = frozenset({SourceType.law, SourceType.decree, SourceType.notice})
CASE = frozenset({SourceType.decision, SourceType.dispute, SourceType.precedent})
# score 동점일 때 응답 순서: 법령 > 시행령(> 고시) > 안내서 > 질의응답 > 사례(결정·분쟁조정·판례 같은 순위)
SOURCE_TIE_RANK = {
    SourceType.law: 0, SourceType.decree: 1, SourceType.notice: 2, SourceType.guide: 3, SourceType.qa: 4,
    SourceType.decision: 5, SourceType.dispute: 5, SourceType.precedent: 5,
}


# ---- search ----
# 법령·시행령 결과에서 한 조(article_key를 조로 자른 값)당 최대 청크 수. 넘치면 다음 조로 쿼터를 채운다
MAX_PER_ARTICLE = 2
DIVERSE_TYPES = frozenset({SourceType.law, SourceType.decree})


def select_search_results(candidates: Iterable[Evidence], filters: SearchFilters | None, top_k_per_source: int,
                          rank: Mapping[str, float] | None = None, *,
                          max_per_article: int | None = MAX_PER_ARTICLE) -> list[Evidence]:
    """status(current|pending) → source_types 필터 → source_type별 순위 내림차순으로 top_k_per_source개
    (law·decree는 조당 max_per_article개까지, 넘치면 다음 조) → 고른 근거 전체를 순위 내림차순으로 정렬
    (동점: SOURCE_TIE_RANK, 그다음 chunk_id).
    순위 = 저장소가 준 rank[chunk_id](실제 모드: RRF 융합 점수), 없으면 score. score 값은 바꾸지 않는다.
    max_per_article=None은 v2 동작(평가 재현용)."""
    def key(e: Evidence) -> float:
        if rank is not None and e.chunk_id in rank:
            return rank[e.chunk_id]
        return e.score or 0.0

    items = [e for e in candidates if e.status in SEARCHABLE_STATUSES]
    if filters and filters.source_types:
        allowed = set(filters.source_types)
        items = [e for e in items if e.source_type in allowed]
    items.sort(key=lambda e: (e.source_type, -key(e), e.chunk_id))
    picked: list[Evidence] = []
    for st, group in groupby(items, key=lambda e: e.source_type):
        per_article: dict[str, int] = {}
        n = 0
        for e in group:
            if n == top_k_per_source:
                break
            if max_per_article is not None and st in DIVERSE_TYPES and e.article_key:
                art = article_of(e.article_key)
                if per_article.get(art, 0) >= max_per_article:
                    continue
                per_article[art] = per_article.get(art, 0) + 1
            picked.append(e)
            n += 1
    picked.sort(key=lambda e: (-key(e), SOURCE_TIE_RANK[e.source_type], e.chunk_id))
    return picked


# ---- article key ----
def article_of(article_key: str) -> str:
    """항 키(PIPA:17:1)를 조 키(PIPA:17)로 자른다. 개정 비교는 조 단위."""
    return ":".join(article_key.split(":")[:2])


def append_reserved(picked: list[Evidence], reserved: Iterable[Evidence], exempt: Collection[str] = ()) -> list[Evidence]:
    """보장 근거(SearchHits.reserved, 검색 v3): 할당량으로 고른 목록 뒤에 덧붙인다. 이미 고른 청크, 또는 같은 조
    (article_key → 조)가 이미 있으면 건너뛴다. exempt(SearchHits.uncapped, v3.1: core.yaml의 항 키 청크)에 든 청크는
    조가 이미 있어도 덧붙인다(같은 청크만 건너뜀). reserved가 비면 그대로(계약 기본 동작)."""
    ids = {e.chunk_id for e in picked}
    articles = {article_of(e.article_key) for e in picked if e.article_key}
    out = list(picked)
    for e in reserved:
        a = article_of(e.article_key) if e.article_key else None
        if e.chunk_id in ids or (a and a in articles and e.chunk_id not in exempt):
            continue
        out.append(e)
        ids.add(e.chunk_id)
        if a:
            articles.add(a)
    return out


# ---- classify ----
def no_evidence_result(topic: str) -> ClassifyResult:
    return ClassifyResult(
        status=ClassifyStatus.insufficient_evidence,
        insufficient=[Insufficient(topic=topic, reason=InsufficientReason.no_evidence)],
    )


def citable(ref: EvidenceRef) -> bool:
    """입력 근거가 인용 가능한가: 2번이 붙인 라벨 is_valid가 false면 인용 대상이 아니다(보여주지도, 인용하지도 않음).
    다른 라벨은 통과만 시킨다."""
    return (ref.model_extra or {}).get("is_valid") is not False


def citable_ids(evidences: Iterable[EvidenceRef]) -> set[str]:
    return {e.chunk_id for e in evidences if citable(e)}


def verify_citations(result: ClassifyResult, input_ids: set[str], topic_of: Callable[[Issue], str]) -> ClassifyResult:
    """입력 근거에 없는 인용을 뺀다. 인용이 없는 쟁점 → insufficient, 인용이 없는 법적 요구사항 → 삭제.
    쟁점이 남지 않으면 insufficient_evidence."""
    kept = []
    for issue in result.issues:
        issue.cited_chunk_ids = [c for c in issue.cited_chunk_ids if c in input_ids]
        if issue.cited_chunk_ids:
            kept.append(issue)
        else:
            result.insufficient.append(Insufficient(topic=topic_of(issue), reason=InsufficientReason.citation_not_in_evidence))
    result.issues = kept
    for lr in result.legal_requirements:
        lr.cited_chunk_ids = [c for c in lr.cited_chunk_ids if c in input_ids]
    result.legal_requirements = [lr for lr in result.legal_requirements if lr.cited_chunk_ids]
    if not result.issues:
        result.status = ClassifyStatus.insufficient_evidence
    return result


UNKNOWN_SLOT_VALUES = frozenset({None, "", "unknown"})


def slot_known(slots: Mapping, key: str) -> bool:
    """A slot is known when present with a value other than None / "" / "unknown"."""
    return key in slots and slots[key] not in UNKNOWN_SLOT_VALUES


def resolve_branches(result: ClassifyResult, slots: Mapping) -> int:
    """Invariant "known slot → resolved type, no branches", in place: an issue with type=null whose branches all
    hang on one slot that is known gets the matching branch's type and branches=[] (decided_by unchanged).
    Issues with a type lose their branches. No matching branch → left unresolved (the caller logs it).
    Returns how many issues it resolved."""
    resolved = 0
    for issue in result.issues:
        if issue.type is not None:
            issue.branches = []
            continue
        keys = {k for b in issue.branches for k in b.if_}
        if len(keys) != 1 or not slot_known(slots, key := next(iter(keys))):
            continue
        match = next((b for b in issue.branches if str(b.if_[key]) == str(slots[key])), None)
        if match:
            issue.type, issue.branches = match.type, []
            resolved += 1
    return resolved


def evidence_strength(types: set[SourceType]) -> EvidenceStrength | None:
    """strong = 법령 + (안내서 | 사례) · moderate = 법령만 | 안내서 + 사례 · weak = 사례 또는 질의응답만.
    규칙이 정의하지 않은 조합(예: 안내서만, 법령 + 질의응답)은 None."""
    has_law, has_guide = bool(types & LAW), SourceType.guide in types
    has_case, has_qa = bool(types & CASE), SourceType.qa in types
    if has_law and (has_guide or has_case):
        return EvidenceStrength.strong
    if (has_law and not has_qa) or (has_guide and has_case and not has_law):
        return EvidenceStrength.moderate
    if not has_law and not has_guide and (has_case or has_qa):
        return EvidenceStrength.weak
    return None


def input_source_types(evidences: Iterable[EvidenceRef], fallback: Mapping[str, SourceType]) -> dict[str, SourceType]:
    """입력 근거의 source_type 필드를 우선하고, 없으면 fallback(저장소 조회값)을 쓴다."""
    types = dict(fallback)
    for e in evidences:
        raw = (e.model_extra or {}).get("source_type")
        if raw in SourceType._value2member_map_:
            types[e.chunk_id] = SourceType(raw)
    return types


def recompute_strength(result: ClassifyResult, types: Mapping[str, SourceType]) -> ClassifyResult:
    """남은 인용의 source_type으로 evidence_strength를 다시 계산. 규칙에 없는 조합은 기존 값 유지."""
    for issue in result.issues:
        strength = evidence_strength({types[c] for c in issue.cited_chunk_ids if c in types})
        if strength is not None:
            issue.evidence_strength = strength
    return result
