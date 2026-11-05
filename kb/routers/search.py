from fastapi import APIRouter, Depends

from kb import service
from kb.deps import get_repository
from kb.ports import EvidenceRepository
from schemas import ErrorResponse, SearchRequest, SearchResponse

router = APIRouter(tags=["search"])


@router.post("/search", response_model=SearchResponse, responses={400: {"model": ErrorResponse}})
def search(req: SearchRequest, repo: EvidenceRepository = Depends(get_repository)) -> SearchResponse:
    """fixture를 status(current|pending)와 source_types로 거르고 source_type별 score 내림차순 top_k_per_source개. as_of는 무시."""
    return service.search(req, repo)
