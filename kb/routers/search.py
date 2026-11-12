from fastapi import APIRouter, Depends

from kb import api_text, service
from kb.deps import get_repository
from kb.ports import EvidenceRepository
from schemas import ErrorResponse, SearchRequest, SearchResponse

router = APIRouter(tags=["search"])


@router.post("/search", response_model=SearchResponse, description=api_text.SEARCH, responses={400: {"model": ErrorResponse}})
def search(req: SearchRequest, repo: EvidenceRepository = Depends(get_repository)) -> SearchResponse:
    return service.search(req, repo)
