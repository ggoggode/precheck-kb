from fastapi import APIRouter

from kb import store
from kb.errors import NotFoundError
from schemas import ErrorResponse, Job

router = APIRouter(prefix="/kb", tags=["kb"])


@router.get(
    "/jobs/{job_id}",
    response_model=Job,
    response_model_exclude_none=False,
    responses={404: {"model": ErrorResponse}},
)
def get_job(job_id: str) -> Job:
    """메모리 저장소에서 조회. 서버 재시작 시 초기화되며 job_sample_failed만 남는다."""
    job = store.get_job(job_id)
    if job is None:
        raise NotFoundError(f"job_id not found: {job_id}")
    return job
