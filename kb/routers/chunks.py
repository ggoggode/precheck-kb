from fastapi import APIRouter, Depends

from kb import api_text, service
from kb.deps import get_repository
from kb.ports import EvidenceRepository
from schemas import ErrorResponse, Evidence, HistoryEntry, Related

router = APIRouter(prefix="/kb", tags=["kb"])

@router.get("/chunks/{chunk_id}", response_model=Evidence, description=api_text.GET_CHUNK, responses={404: {"model": ErrorResponse}})
def get_chunk(chunk_id: str, repo: EvidenceRepository = Depends(get_repository)) -> Evidence:
    return service.get_chunk(chunk_id, repo)


@router.get(
    "/chunks/{chunk_id}/related",
    response_model=Related,
    summary="[provisional] Get related chunks",
    description=api_text.RELATED,
    responses={404: {"model": ErrorResponse}},
)
def get_related(chunk_id: str, repo: EvidenceRepository = Depends(get_repository)) -> Related:
    return service.get_related(chunk_id, repo)


@router.get(
    "/articles/{article_key}/history",
    response_model=list[HistoryEntry],
    summary="[provisional] Get article history",
    description=api_text.HISTORY,
    responses={404: {"model": ErrorResponse}},
)
def get_history(article_key: str, repo: EvidenceRepository = Depends(get_repository)) -> list[HistoryEntry]:
    return service.get_history(article_key, repo)
