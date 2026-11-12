"""KB 조회·적재 모델. history·related는 [provisional]: 법령 API 확인 후 형식이 바뀔 수 있다."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from schemas.enums import JobKind, JobStage, JobStatus, LawArea, Outcome, SourceType, Status

# POST /kb/documents로 올릴 수 있는 source_type. law·decree·notice는 400 INVALID_INPUT.
UploadSourceType = Literal["guide", "qa", "decision", "dispute", "precedent"]


class DocumentInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    title: str
    source_type: SourceType
    law_area: LawArea
    version: str
    published_date: date
    status: Status


class HistoryEntry(BaseModel):
    """[provisional]"""

    model_config = ConfigDict(extra="forbid")

    version: str
    effective_date: date
    amended_date: date
    status: Status
    chunk_id: str


class RelatedCase(BaseModel):
    """[provisional]"""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    source_type: SourceType
    outcome: Outcome
    decision_date: date


class Related(BaseModel):
    """[provisional]"""

    model_config = ConfigDict(extra="forbid")

    delegated: list[str] = []
    guide_sections: list[str] = []
    cases: list[RelatedCase] = []


class LawSyncRequest(BaseModel):
    """body는 생략 가능하다. 생략하면 등록된 법령 전체가 대상이다."""

    model_config = ConfigDict(extra="forbid")

    law_codes: list[str] | None = None


class JobAccepted(BaseModel):
    job_id: str
    request_id: str


class DocumentAccepted(BaseModel):
    document_id: str
    job_id: str
    request_id: str


class Job(BaseModel):
    """stage는 status가 running·failed일 때만 값이 있다. changed_articles는 law_sync 전용."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    kind: JobKind
    status: JobStatus
    stage: JobStage | None = None
    chunk_count: int | None = None
    changed_articles: list[str] | None = None
    error: str | None = None
