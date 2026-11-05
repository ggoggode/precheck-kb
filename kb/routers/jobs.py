from fastapi import APIRouter, Depends

from kb import service
from kb.deps import get_job_service
from kb.ports import JobService
from schemas import ErrorResponse, Job

router = APIRouter(prefix="/kb", tags=["kb"])


@router.get(
    "/jobs/{job_id}",
    response_model=Job,
    response_model_exclude_none=False,
    responses={404: {"model": ErrorResponse}},
)
def get_job(job_id: str, jobs: JobService = Depends(get_job_service)) -> Job:
    """메모리 저장소에서 조회. 서버 재시작 시 초기화되며 job_sample_failed만 남는다."""
    return service.get_job(job_id, jobs)
