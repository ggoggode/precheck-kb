from fastapi import APIRouter, Depends

from kb import api_text, service
from kb.deps import get_job_service
from kb.ports import JobService
from schemas import ErrorResponse, Job

router = APIRouter(prefix="/kb", tags=["kb"])


@router.get(
    "/jobs/{job_id}",
    response_model=Job,
    description=api_text.GET_JOB,
    responses={404: {"model": ErrorResponse}},
)
def get_job(job_id: str, jobs: JobService = Depends(get_job_service)) -> Job:
    return service.get_job(job_id, jobs)
