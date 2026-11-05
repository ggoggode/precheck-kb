from fastapi import APIRouter, Body

from kb import store
from kb.errors import new_request_id
from schemas import ErrorResponse, JobAccepted, JobKind, LawSyncRequest

router = APIRouter(prefix="/kb", tags=["kb"])


@router.post("/laws/sync", status_code=202, response_model=JobAccepted, responses={400: {"model": ErrorResponse}})
def sync_laws(req: LawSyncRequest | None = Body(None)) -> JobAccepted:
    """더미: law_codes를 무시하고 메모리 job만 만든다(status=done, changed_articles 고정)."""
    job = store.create_job(JobKind.law_sync)
    return JobAccepted(job_id=job.job_id, request_id=new_request_id())
