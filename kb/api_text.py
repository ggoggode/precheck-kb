"""OpenAPI 설명 문구. 라우터에 두지 않고 여기 모은다.

일부 문구는 더미 동작을 설명한다(fixture, 메모리 job). 실제 구현으로 바꿀 때 다시 쓴다.
OpenAPI가 바뀌므로 그때 승인을 받는다.
"""
PROVISIONAL = "[provisional] 법령 API 확인 후 형식이 바뀔 수 있다."

SEARCH = "fixture를 status(current|pending)와 source_types로 거르고 source_type별 score 내림차순 top_k_per_source개. as_of는 무시."
CLASSIFY = "fixture 반환. 허용 동작: 빈 근거, counterparty_use 확정, 인용 검증(+evidence_strength 재계산)."
GET_CHUNK = "fixture에서 조회. 모든 status를 반환한다. 검색 맥락이 없으므로 score=null."
RELATED = f"{PROVISIONAL} fixture가 없는 청크는 빈 목록, 없는 청크는 404."
HISTORY = f"{PROVISIONAL} 항 키(PIPA:17:1)는 조 키(PIPA:17)로 자른다. 최신순. 없는 키는 404."
LIST_DOCUMENTS = "fixture 문서 목록. source_type이 있으면 그 값으로 거른다."
UPLOAD_DOCUMENT = "더미: 파일을 저장하지 않고 메모리 job만 만든다(status=done)."
UPLOAD_SOURCE_TYPE = "guide|qa|decision|dispute|precedent. law·decree·notice는 400"
EXCLUDE_IDS = "쉼표로 구분한 문자열"
SYNC_LAWS = "더미: law_codes를 무시하고 메모리 job만 만든다(status=done, changed_articles 고정)."
GET_JOB = "메모리 저장소에서 조회. 서버 재시작 시 초기화되며 job_sample_failed만 남는다."
