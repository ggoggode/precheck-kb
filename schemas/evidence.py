from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from schemas.enums import LawArea, Outcome, Party, ProcessingType, SourceType, Status


class Evidence(BaseModel):
    """검색·조회 결과의 근거 청크.

    chunk_id 예: "PIPA:17:1@v2023-09-15", "GUIDE_UNIFIED:3-2@v2025-07", "PREC:2016do13263"
    article_key: {법령코드}:{조}[:{항}], 가지 조문은 "PIPA:28-8"
    cited_articles: 조 단위 article_key 목록 (개정 비교는 조 단위)
    """

    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    text: str
    source_type: SourceType
    source_title: str
    law_area: LawArea
    article: str | None = None
    article_key: str | None = None
    section_path: str | None = None
    effective_date: date | None = None
    amended_date: date | None = None
    published_date: date | None = None
    decision_date: date | None = None
    cited_articles: list[str] = []
    status: Status = Field(
        description=(
            "current=유효한 최신 버전, pending=시행 전, "
            "superseded=새 버전으로 대체됨(개정 전 조문·이전 판 안내서), "
            "repealed=조문 삭제 또는 법령 폐지. /search는 current·pending만 반환"
        )
    )
    processing_types: list[ProcessingType] = []
    obligated_parties: list[Party] = []
    outcome: Outcome | None = None
    score: float | None = None
    url: str | None = None
