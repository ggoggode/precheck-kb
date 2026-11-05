from itertools import groupby

from fastapi import APIRouter

from kb.errors import new_request_id
from kb.fixtures import evidences
from schemas import ErrorResponse, ProcessingType, SearchRequest, SearchResponse, Status

router = APIRouter(tags=["search"])

# 더미: 고정 태그. 판정 결과가 아니다.
QUERY_TAGS = [ProcessingType.collect_use, ProcessingType.provide, ProcessingType.entrust, ProcessingType.ad_message]

# superseded·repealed는 검색에 노출하지 않는다. /kb/chunks/{id}와 history로만 접근.
SEARCHABLE_STATUSES = {Status.current, Status.pending}


@router.post("/search", response_model=SearchResponse, responses={400: {"model": ErrorResponse}})
def search(req: SearchRequest) -> SearchResponse:
    """fixture를 status(current|pending)와 source_types로 거르고 source_type별 score 내림차순 top_k_per_source개. as_of는 무시."""
    items = [e for e in evidences() if e.status in SEARCHABLE_STATUSES]
    if req.filters and req.filters.source_types:
        allowed = set(req.filters.source_types)
        items = [e for e in items if e.source_type in allowed]

    items.sort(key=lambda e: (e.source_type, -(e.score or 0.0)))
    picked = []
    for _, group in groupby(items, key=lambda e: e.source_type):
        picked.extend(list(group)[: req.top_k_per_source])

    return SearchResponse(query_tags=QUERY_TAGS, evidences=picked, request_id=req.request_id or new_request_id())
