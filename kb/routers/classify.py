from fastapi import APIRouter

from kb.errors import new_request_id
from kb.fixtures import classify_result, evidences
from kb.rules import evidence_strength
from schemas import (
    ClassifyRequest,
    ClassifyResponse,
    ClassifyStatus,
    DecidedBy,
    ErrorResponse,
    Insufficient,
    InsufficientReason,
    SourceType,
)

router = APIRouter(tags=["classify"])

RESOLVABLE = {"delegated_only", "own_use"}


@router.post(
    "/classify",
    response_model=ClassifyResponse,
    response_model_by_alias=True,
    responses={400: {"model": ErrorResponse}},
)
def classify(req: ClassifyRequest) -> ClassifyResponse:
    """fixture 반환. 허용 동작: 빈 근거, counterparty_use 확정, 인용 검증(+evidence_strength 재계산)."""
    rid = req.request_id or new_request_id()

    # 1. 근거 없음
    if not req.evidences_with_labels:
        return ClassifyResponse(
            status=ClassifyStatus.insufficient_evidence,
            insufficient=[Insufficient(topic=req.query, reason=InsufficientReason.no_evidence)],
            request_id=rid,
        )

    result = classify_result().model_copy(deep=True)

    # 2. counterparty_use가 확정값이면 type:null 쟁점을 해당 branch type으로 확정
    value = req.slots.get("counterparty_use")
    if value in RESOLVABLE:
        for issue in result.issues:
            if issue.type is not None:
                continue
            match = next((b for b in issue.branches if b.if_.get("counterparty_use") == value), None)
            if match:
                issue.type = match.type
                issue.branches = []
                issue.decided_by = DecidedBy.rule
                issue.reason = f"[DUMMY] counterparty_use={value}이므로 {match.type.value}로 확정한다."

    # 3. 인용 검증: 입력 근거에 없는 chunk_id는 인용에서 뺀다
    allowed = {e.chunk_id for e in req.evidences_with_labels}
    kept = []
    for issue in result.issues:
        issue.cited_chunk_ids = [c for c in issue.cited_chunk_ids if c in allowed]
        if issue.cited_chunk_ids:
            kept.append(issue)
        else:
            topic = issue.type.value if issue.type else "undetermined"
            result.insufficient.append(Insufficient(topic=topic, reason=InsufficientReason.citation_not_in_evidence))
    result.issues = kept

    # 3-1. 남은 인용의 source_type으로 evidence_strength 재계산 (입력 근거 우선, 없으면 fixture)
    types = _source_types(req)
    for issue in result.issues:
        strength = evidence_strength({types[c] for c in issue.cited_chunk_ids if c in types})
        if strength is not None:
            issue.evidence_strength = strength
    for lr in result.legal_requirements:
        lr.cited_chunk_ids = [c for c in lr.cited_chunk_ids if c in allowed]
    result.legal_requirements = [lr for lr in result.legal_requirements if lr.cited_chunk_ids]
    if not result.issues:
        result.status = ClassifyStatus.insufficient_evidence

    return ClassifyResponse(**result.model_dump(), request_id=rid)


def _source_types(req: ClassifyRequest) -> dict[str, SourceType]:
    types = {e.chunk_id: e.source_type for e in evidences()}
    for e in req.evidences_with_labels:
        raw = (e.model_extra or {}).get("source_type")
        if raw in SourceType._value2member_map_:
            types[e.chunk_id] = SourceType(raw)
    return types
