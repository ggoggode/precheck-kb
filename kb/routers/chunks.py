from fastapi import APIRouter

from kb.errors import NotFoundError
from kb.fixtures import evidences, history, related
from schemas import ErrorResponse, Evidence, HistoryEntry, Related

router = APIRouter(prefix="/kb", tags=["kb"])

PROVISIONAL = "[provisional] 법령 API 확인 후 형식이 바뀔 수 있다."


def _find(chunk_id: str) -> Evidence:
    for e in evidences():
        if e.chunk_id == chunk_id:
            return e
    raise NotFoundError(f"chunk_id not found: {chunk_id}")


@router.get("/chunks/{chunk_id}", response_model=Evidence, responses={404: {"model": ErrorResponse}})
def get_chunk(chunk_id: str) -> Evidence:
    """fixture에서 조회. 모든 status를 반환한다. 검색 맥락이 없으므로 score=null."""
    return _find(chunk_id).model_copy(update={"score": None})


@router.get(
    "/chunks/{chunk_id}/related",
    response_model=Related,
    summary="[provisional] Get related chunks",
    description=f"{PROVISIONAL} fixture가 없는 청크는 빈 목록, 없는 청크는 404.",
    responses={404: {"model": ErrorResponse}},
)
def get_related(chunk_id: str) -> Related:
    _find(chunk_id)
    return related().get(chunk_id, Related())


@router.get(
    "/articles/{article_key}/history",
    response_model=list[HistoryEntry],
    summary="[provisional] Get article history",
    description=f"{PROVISIONAL} 항 키(PIPA:17:1)는 조 키(PIPA:17)로 자른다. 최신순. 없는 키는 404.",
    responses={404: {"model": ErrorResponse}},
)
def get_history(article_key: str) -> list[HistoryEntry]:
    article = ":".join(article_key.split(":")[:2])
    if article not in history():
        raise NotFoundError(f"article_key not found: {article_key}")
    return history()[article]
