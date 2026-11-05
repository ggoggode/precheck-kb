from fastapi import APIRouter, Body, Depends

from kb import api_text, service
from kb.deps import get_job_service
from kb.ports import JobService
from schemas import ErrorResponse, JobAccepted, LawSyncRequest

router = APIRouter(prefix="/kb", tags=["kb"])


@router.post("/laws/sync", status_code=202, response_model=JobAccepted, description=api_text.SYNC_LAWS, responses={400: {"model": ErrorResponse}})
def sync_laws(req: LawSyncRequest | None = Body(None), jobs: JobService = Depends(get_job_service)) -> JobAccepted:
    return service.sync_laws(req, jobs)
