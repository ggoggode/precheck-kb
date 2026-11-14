"""교체 지점(seam). 실제 구현은 이 Protocol을 구현하고 kb/deps.py에서 연결한다."""
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import BinaryIO, Protocol

from schemas import (
    ClassifyRequest,
    ClassifyResult,
    DocumentInfo,
    Evidence,
    HistoryEntry,
    Issue,
    Job,
    LawArea,
    LawSyncRequest,
    ProcessingType,
    Related,
    SearchRequest,
    SourceType,
)


@dataclass(frozen=True)
class SearchHits:
    query_tags: list[ProcessingType]
    candidates: list[Evidence]  # 계약 규칙(domain.select_search_results)을 적용하기 전 후보
    # 정렬 순위(chunk_id → 클수록 앞). None이면 score로 정렬. Evidence.score(코사인)와 따로 둔다
    rank: dict[str, float] | None = None
    # 실험 플래그(기본 비활성): reserved = 할당량 뒤에 덧붙일 보장 근거(E, domain.append_reserved),
    # max_per_article = 조당 청크 수 상한(None = 계약 기본값 domain.MAX_PER_ARTICLE)
    reserved: list[Evidence] = field(default_factory=list)
    max_per_article: int | None = None
    # v3.1: reserved chunks that bypass the one-per-조 rule when appended (core.yaml paragraph keys: every listed
    # paragraph enters, domain.append_reserved exempt)
    uncapped: frozenset[str] = frozenset()


@dataclass(frozen=True)
class DocumentUpload:
    filename: str | None
    file: BinaryIO
    title: str
    source_type: SourceType
    law_area: LawArea
    published_date: date
    source_url: str | None
    exclude_ids: str | None


class EvidenceRepository(Protocol):
    def search(self, req: SearchRequest) -> SearchHits: ...
    def get_chunk(self, chunk_id: str) -> Evidence | None: ...
    def source_types(self, chunk_ids: Iterable[str]) -> dict[str, SourceType]: ...
    def list_documents(self, source_type: SourceType | None) -> list[DocumentInfo]: ...
    def history(self, article: str) -> list[HistoryEntry] | None: ...  # None = 없는 조
    def related(self, chunk_id: str) -> Related: ...  # 청크 존재 여부는 호출 쪽에서 확인


class Embedder(Protocol):
    """Text → vector. `model` is the chunk_embeddings.model key; vectors have length `dim`."""

    model: str
    dim: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class ChatResult:
    content: str  # the model's JSON text
    model: str  # model id the API reports
    usage: dict[str, int]  # prompt_tokens, completion_tokens (as the API reports them)


class ChatModel(Protocol):
    """One chat completion with a strict JSON-schema response format. `model` is the requested model id."""

    model: str

    def complete(self, messages: list[dict[str, str]], schema_name: str, schema: dict) -> ChatResult: ...


class Classifier(Protocol):
    def classify(self, req: ClassifyRequest) -> ClassifyResult: ...  # 인용 검증·강도 재계산 전 결과
    def no_evidence_topic(self, req: ClassifyRequest) -> str: ...
    def issue_topic(self, issue: Issue) -> str: ...


class JobService(Protocol):
    def sync_laws(self, req: LawSyncRequest | None) -> Job: ...
    def upload_document(self, upload: DocumentUpload) -> tuple[str, Job]: ...  # (document_id, job)
    def get(self, job_id: str) -> Job | None: ...
