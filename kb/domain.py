"""계약 규칙(도메인 로직). 더미와 실제 구현이 함께 쓴다. FastAPI·fixture에 의존하지 않는다.

docs/agent/contract.md "Contract rules"와 1:1로 대응한다.
"""
from collections.abc import Callable, Iterable, Mapping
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


# ---- search ----
def select_search_results(candidates: Iterable[Evidence], filters: SearchFilters | None, top_k_per_source: int) -> list[Evidence]:
    """status(current|pending) → source_types 필터 → source_type별 score 내림차순 top_k_per_source개."""
    items = [e for e in candidates if e.status in SEARCHABLE_STATUSES]
    if filters and filters.source_types:
        allowed = set(filters.source_types)
        items = [e for e in items if e.source_type in allowed]
    items.sort(key=lambda e: (e.source_type, -(e.score or 0.0)))
    picked: list[Evidence] = []
    for _, group in groupby(items, key=lambda e: e.source_type):
        picked.extend(list(group)[:top_k_per_source])
    return picked


# ---- article key ----
def article_of(article_key: str) -> str:
    """항 키(PIPA:17:1)를 조 키(PIPA:17)로 자른다. 개정 비교는 조 단위."""
    return ":".join(article_key.split(":")[:2])


# ---- classify ----
def no_evidence_result(topic: str) -> ClassifyResult:
    return ClassifyResult(
        status=ClassifyStatus.insufficient_evidence,
        insufficient=[Insufficient(topic=topic, reason=InsufficientReason.no_evidence)],
    )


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
