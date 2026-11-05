from fastapi import APIRouter, Depends

from kb import service
from kb.deps import get_repository
from kb.ports import EvidenceRepository
from schemas import ErrorResponse, Evidence, HistoryEntry, Related

router = APIRouter(prefix="/kb", tags=["kb"])

PROVISIONAL = "[provisional] 법령 API 확인 후 형식이 바뀔 수 있다."


@router.get("/chunks/{chunk_id}", response_model=Evidence, responses={404: {"model": ErrorResponse}})
def get_chunk(chunk_id: str, repo: EvidenceRepository = Depends(get_repository)) -> Evidence:
    """fixture에서 조회. 모든 status를 반환한다. 검색 맥락이 없으므로 score=null."""
    return service.get_chunk(chunk_id, repo)


@router.get(
    "/chunks/{chunk_id}/related",
    response_model=Related,
    summary="[provisional] Get related chunks",
    description=f"{PROVISIONAL} fixture가 없는 청크는 빈 목록, 없는 청크는 404.",
    responses={404: {"model": ErrorResponse}},
)
def get_related(chunk_id: str, repo: EvidenceRepository = Depends(get_repository)) -> Related:
    return service.get_related(chunk_id, repo)


@router.get(
    "/articles/{article_key}/history",
    response_model=list[HistoryEntry],
    summary="[provisional] Get article history",
    description=f"{PROVISIONAL} 항 키(PIPA:17:1)는 조 키(PIPA:17)로 자른다. 최신순. 없는 키는 404.",
    responses={404: {"model": ErrorResponse}},
)
def get_history(article_key: str, repo: EvidenceRepository = Depends(get_repository)) -> list[HistoryEntry]:
    return service.get_history(article_key, repo)
