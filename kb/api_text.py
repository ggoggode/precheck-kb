"""OpenAPI 설명 문구. 계약만 설명한다. 더미 동작은 kb/dummy/* 모듈 docstring에 적는다."""
PROVISIONAL = "[provisional] 법령 API 확인 후 형식이 바뀔 수 있다."

APP = (
    "PreCheck 1번 파트: 공개 법령·안내서·사례 KB의 근거 검색과 처리 유형 판정 API. "
    "[provisional] 표시된 history·related는 형식이 바뀔 수 있다."
)
SEARCH = (
    "근거 검색. status가 current·pending인 근거만 대상으로, filters.source_types로 거른 뒤 "
    "source_type별 검색 순위(실제 모드: 벡터 + 인용 확장의 RRF, 더미: score)로 top_k_per_source개를 고른다. "
    "law·decree는 한 조당 최대 2개이고, 넘치는 청크는 건너뛰어 다음 조로 채운다. 응답은 소스별 순위를 교차 배치한다"
    "(각 소스 1위들, 그다음 2위들 …). 같은 자리끼리는 law > decree > notice > guide > qa > decision·dispute·precedent, "
    "그다음 순위, chunk_id 순이다. score는 질의와의 코사인 유사도라 응답은 score 순이 아니다. "
    "판정하지 않는다(query_tags는 판정 결과가 아니다)."
)
CLASSIFY = (
    "처리 유형·이탈 요인·법적 요구사항·분기 판정. 가능/불가는 말하지 않는다. "
    "근거가 없으면 insufficient_evidence. 입력 근거에 없는 인용은 제거하고, 인용이 남지 않은 쟁점은 insufficient로 옮긴다. "
    "evidence_strength는 남은 인용 근거로 규칙에 따라 계산한다."
)
GET_CHUNK = "청크 원문 조회. 모든 status를 반환한다. 검색 맥락이 없으므로 score=null. 없는 chunk_id는 404."
RELATED = f"{PROVISIONAL} 위임 조문·안내서 절·사례. 관련 근거가 없으면 빈 목록, 없는 청크는 404."
HISTORY = f"{PROVISIONAL} 조 단위 개정 이력. 항 키(PIPA:17:1)는 조 키(PIPA:17)로 자른다. 최신순. 없는 키는 404."
LIST_DOCUMENTS = "문서(안내서·질의응답·사례) 목록과 버전. source_type이 있으면 그 값으로 거른다."
UPLOAD_DOCUMENT = "문서 업로드. 비동기 적재 job을 만들고 202로 document_id·job_id를 돌려준다. 진행 상태는 GET /kb/jobs/{job_id}."
UPLOAD_SOURCE_TYPE = "guide|qa|decision|dispute|precedent. law·decree·notice는 400"
EXCLUDE_IDS = "쉼표로 구분한 문자열"
SYNC_LAWS = "법령 동기화. 비동기 적재 job을 만들고 202로 job_id를 돌려준다. body를 생략하면 등록된 법령 전체가 대상이다."
GET_JOB = "적재 job 상태. stage는 status가 running·failed일 때만, changed_articles는 law_sync에서만 값이 있다. 없는 job_id는 404."
