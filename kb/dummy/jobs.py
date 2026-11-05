"""더미 JobService: 파일을 저장하지 않고 메모리에 job만 만든다. 서버를 재시작하면 초기화된다. 실제 구현 시 교체."""
import uuid

from kb.ports import DocumentUpload
from schemas import Job, JobKind, JobStage, JobStatus, LawSyncRequest

CHUNK_COUNT = 12
CHANGED_ARTICLES = ["PIPA:17", "PIPA:26"]
SAMPLE_FAILED = Job(
    job_id="job_sample_failed",
    kind=JobKind.document,
    status=JobStatus.failed,
    stage=JobStage.embed,
    error="[DUMMY] embedding service timeout",
)


class InMemoryJobService:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {SAMPLE_FAILED.job_id: SAMPLE_FAILED}

    def _create(self, kind: JobKind) -> Job:
        job = Job(
            job_id=f"job_{uuid.uuid4().hex}",
            kind=kind,
            status=JobStatus.done,
            chunk_count=CHUNK_COUNT,
            changed_articles=list(CHANGED_ARTICLES) if kind == JobKind.law_sync else None,
        )
        self._jobs[job.job_id] = job
        return job

    def sync_laws(self, req: LawSyncRequest | None) -> Job:
        return self._create(JobKind.law_sync)  # 더미: law_codes 무시

    def upload_document(self, upload: DocumentUpload) -> tuple[str, Job]:
        return f"DOC_{uuid.uuid4().hex[:12]}", self._create(JobKind.document)

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)
