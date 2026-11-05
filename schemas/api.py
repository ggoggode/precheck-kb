from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from schemas.classify import ClassifyResult
from schemas.enums import ProcessingType, SourceType
from schemas.evidence import Evidence


# ---- /search ----
class SearchFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_types: list[SourceType] | None = None
    as_of: date | None = None


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    slots: dict[str, Any] | None = None  # Slots는 2번 파트 소유: dict로만 받는다
    filters: SearchFilters | None = None
    top_k_per_source: int = Field(default=3, ge=1, le=20)
    request_id: str | None = None


class SearchResponse(BaseModel):
    query_tags: list[ProcessingType]
    evidences: list[Evidence]
    request_id: str


# ---- /classify ----
class EvidenceRef(BaseModel):
    """evidences_with_labels 원소의 최소 입력 형태.

    LabeledEvidence 정의가 아니다(2번 파트 소유). chunk_id만 필수, 나머지 필드는 통과시킨다.
    """

    model_config = ConfigDict(extra="allow")

    chunk_id: str


class ClassifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    slots: dict[str, Any]  # Slots는 2번 파트 소유: dict로만 받는다
    evidences_with_labels: list[EvidenceRef]
    request_id: str | None = None


class ClassifyResponse(ClassifyResult):
    request_id: str


# ---- 에러 ----
class ErrorBody(BaseModel):
    code: str  # INVALID_INPUT | NOT_FOUND
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorBody
