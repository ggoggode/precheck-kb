from fastapi import APIRouter, Body, Depends

from kb import service
from kb.deps import get_job_service
from kb.ports import JobService
from schemas import ErrorResponse, JobAccepted, LawSyncRequest

router = APIRouter(prefix="/kb", tags=["kb"])


@router.post("/laws/sync", status_code=202, response_model=JobAccepted, responses={400: {"model": ErrorResponse}})
def sync_laws(req: LawSyncRequest | None = Body(None), jobs: JobService = Depends(get_job_service)) -> JobAccepted:
    """더미: law_codes를 무시하고 메모리 job만 만든다(status=done, changed_articles 고정)."""
    return service.sync_laws(req, jobs)
