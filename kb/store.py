"""적재 job의 메모리 저장소. 파일은 저장하지 않는다. 서버를 재시작하면 job은 초기화된다."""
import uuid

from schemas import Job, JobKind, JobStage, JobStatus

# 더미 고정값
CHUNK_COUNT = 12
CHANGED_ARTICLES = ["PIPA:17", "PIPA:26"]

SAMPLE_FAILED = Job(
    job_id="job_sample_failed",
    kind=JobKind.document,
    status=JobStatus.failed,
    stage=JobStage.embed,
    error="[DUMMY] embedding service timeout",
)

_jobs: dict[str, Job] = {}


def reset() -> None:
    _jobs.clear()
    _jobs[SAMPLE_FAILED.job_id] = SAMPLE_FAILED


def create_job(kind: JobKind) -> Job:
    job = Job(
        job_id=f"job_{uuid.uuid4().hex}",
        kind=kind,
        status=JobStatus.done,
        chunk_count=CHUNK_COUNT,
        changed_articles=list(CHANGED_ARTICLES) if kind == JobKind.law_sync else None,
    )
    _jobs[job.job_id] = job
    return job


def get_job(job_id: str) -> Job | None:
    return _jobs.get(job_id)


reset()
