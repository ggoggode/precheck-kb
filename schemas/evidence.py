from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from schemas.enums import LawArea, Outcome, Party, ProcessingType, SourceType, Status


class Evidence(BaseModel):
    """검색·조회 결과의 근거 청크.

    chunk_id: {base}[:{part}][@v{version}]. 예: "PIPA:17:1@v2023-09-15", "GUIDE_UNIFIED:3-2:p01@v2025-07",
      "QA:015@v2024-12", "PREC:2016do13263:s2" (사례는 버전 없음; part = h판시사항·s판결요지·r이유 순번)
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
    status: Status = Field(description="근거 버전의 상태. 값의 의미는 Status 스키마(schemas.enums.Status)를 따른다.")
    processing_types: list[ProcessingType] = []
    obligated_parties: list[Party] = []
    outcome: Outcome | None = None
    score: float | None = None
    url: str | None = None
