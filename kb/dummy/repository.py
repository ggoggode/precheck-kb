"""더미 EvidenceRepository. 실제 구현으로 교체할 때 제거한다.

- 원천: kb/data/*.json fixture. 원문과 날짜는 가짜다([DUMMY]).
- search: query·slots·as_of를 무시하고 fixture 전체를 후보로 돌려준다(status 필터·쿼터는 kb.domain이 적용).
  query_tags는 고정값이다.
- chunks·documents·history·related: fixture에서 조회한다. related fixture가 없는 청크는 빈 Related.
"""
from collections.abc import Iterable

from kb.dummy import fixtures
from kb.ports import SearchHits
from schemas import DocumentInfo, Evidence, HistoryEntry, ProcessingType, Related, SearchRequest, SourceType

# 더미 고정 태그. 판정 결과가 아니다.
QUERY_TAGS = [ProcessingType.collect_use, ProcessingType.provide, ProcessingType.entrust, ProcessingType.ad_message]


class FixtureRepository:
    def search(self, req: SearchRequest) -> SearchHits:
        # 더미: query·slots·as_of는 무시하고 fixture 전체를 후보로 돌려준다.
        return SearchHits(query_tags=list(QUERY_TAGS), candidates=list(fixtures.evidences()))

    def get_chunk(self, chunk_id: str) -> Evidence | None:
        return next((e for e in fixtures.evidences() if e.chunk_id == chunk_id), None)

    def source_types(self, chunk_ids: Iterable[str]) -> dict[str, SourceType]:
        wanted = set(chunk_ids)
        return {e.chunk_id: e.source_type for e in fixtures.evidences() if e.chunk_id in wanted}

    def list_documents(self, source_type: SourceType | None) -> list[DocumentInfo]:
        return [d for d in fixtures.documents() if source_type is None or d.source_type == source_type]

    def history(self, article: str) -> list[HistoryEntry] | None:
        return fixtures.history().get(article)

    def related(self, chunk_id: str) -> Related:
        return fixtures.related().get(chunk_id, Related())
