"""OpenAPI 설명 문구. 계약만 설명한다. 오프라인 모드(fixture) 동작은 kb/dummy/* 모듈 docstring에 적는다.
Swagger에는 "dummy"/"더미"를 쓰지 않는다. 아직 고정 예시를 돌려주는 엔드포인트는 FIXED로 그렇다고 밝힌다."""
PROVISIONAL = "[provisional] 법령 API 확인 후 형식이 바뀔 수 있다."

FIXED = "현재 고정 예시 응답이다(실제 {what}은 구현 예정)."

APP = (
    "PreCheck 1번 파트: 공개 법령·안내서·사례 KB의 근거 검색과 처리 유형 판정 API. "
    "검색·청크·관련 근거·개정 이력·문서 목록은 Postgres + pgvector에 적재한 공개 자료를 조회한다. "
    "판정(/classify)은 CLASSIFIER_MODE=llm이면 LLM 판정(CLASSIFY_VERSION=v2 판정표 기본)이고, 그 외에는 고정 예시 응답이다. "
    "법령 동기화(/kb/laws/sync → /kb/jobs)는 실제 적재 job이고, 문서 업로드(/kb/documents)는 아직 고정 예시 응답이다. "
    "[provisional] 표시된 history·related는 형식이 바뀔 수 있다. 다른 파트와의 연동 규칙은 저장소의 INTEGRATION.md."
)
SEARCH = (
    "근거 검색. status가 current·pending인 근거만 대상으로, filters.source_types로 거른 뒤 "
    "source_type별 검색 순위(벡터 검색 + 인용 확장의 RRF)로 top_k_per_source개를 고른다. "
    "law·decree는 한 조당 하나(실제 저장소 기본값, 검색 v3; 계약 상한은 2)이고, 넘치는 청크는 건너뛰어 다음 조로 채운다. "
    "slots가 있으면 슬롯이 가리키는 처리 유형의 핵심 조(data/tags/core.yaml)를 할당량 뒤에 보장하고 조 안에서는 핵심 항을 고른다"
    "(핵심 항이 여럿인 조는 그 항을 모두 넣는다). "
    "고른 근거 전체를 검색 순위 순으로 돌려주며, "
    "동점이면 law > decree > notice > guide > qa > decision·dispute·precedent, 그다음 chunk_id 순이다. "
    "score는 질의와의 코사인 유사도라 응답이 score 순이 아닐 수 있다(인용 확장으로 들어온 조문은 score가 낮아도 앞에 올 수 있음). "
    "판정하지 않는다(query_tags는 판정 결과가 아니다)."
)
CLASSIFY = (
    "처리 유형·이탈 요인·법적 요구사항·분기 판정. 가능/불가는 말하지 않는다. "
    "근거가 없으면 insufficient_evidence. 입력 근거에 없는 인용은 제거하고, 인용이 남지 않은 쟁점은 insufficient로 옮긴다. "
    "라벨 is_valid=false인 근거는 인용 대상에서 뺀다(전부 false면 근거 없음). "
    "evidence_strength는 남은 인용 근거로 규칙에 따라 계산한다. "
    "CLASSIFIER_MODE=llm이면 LLM이 근거를 읽고 판정한다(CLASSIFY_VERSION=v2: 유형·분기는 판정표가 슬롯 값으로 결정, decided_by=rule; "
    "v1: 모델이 직접, decided_by=llm). LLM 호출 실패·응답 불량은 502(HTTP_ERROR). "
    "그 외 모드에서는 " + FIXED.format(what="판정") + " 인용 검증과 evidence_strength 재계산은 어느 모드에서나 적용된다. "
    "type=null + branches는 조건부(슬롯 값에 따라 유형이 갈림), insufficient_evidence는 근거 부족이지 판단 불가가 아니다."
)
GET_CHUNK = "청크 원문 조회. 모든 status를 반환한다. 검색 맥락이 없으므로 score=null. 없는 chunk_id는 404."
RELATED = f"{PROVISIONAL} 위임 조문·안내서 절·사례. 관련 근거가 없으면 빈 목록, 없는 청크는 404."
HISTORY = f"{PROVISIONAL} 조 단위 개정 이력. 항 키(PIPA:17:1)는 조 키(PIPA:17)로 자른다. 최신순. 없는 키는 404."
LIST_DOCUMENTS = "문서(안내서·질의응답·사례) 목록과 버전. source_type이 있으면 그 값으로 거른다."
UPLOAD_DOCUMENT = ("문서 업로드. 비동기 적재 job을 만들고 202로 document_id·job_id를 돌려준다. 진행 상태는 GET /kb/jobs/{job_id}. "
                   + FIXED.format(what="파싱·적재") + " 파일은 KB에 들어가지 않는다.")
UPLOAD_SOURCE_TYPE = "guide|qa|decision|dispute|precedent. law·decree·notice는 400"
EXCLUDE_IDS = "쉼표로 구분한 문자열"
SYNC_LAWS = (
    "법령 동기화. 비동기 적재 job을 만들고 202로 job_id를 돌려준다. body를 생략하면 등록된 법령 전체(PIPA·PIPA_DECREE·NETWORK_ACT)가 대상이고, "
    "등록되지 않았거나 법령이 아닌 코드는 400. 단계는 fetch(법령 API) → parse → chunk → embed(적재+임베딩, 법령마다 한 트랜잭션). "
    "law_sync는 한 번에 하나만 돈다: 진행 중(queued·running) job이 있으면 새 job을 만들지 않고 그 job_id를 돌려준다. "
    "같은 판을 다시 동기화하면 changed_articles=[]이고 임베딩 호출이 없다. 실패한 job은 KB를 바꾸지 않는다(그 법령의 트랜잭션은 롤백, 앞서 끝난 법령은 유지). "
    "오프라인 모드에서는 고정 예시 응답이다."
)
GET_JOB = (
    "적재 job 상태. stage는 status가 running·failed일 때만 값이 있다(fetch|parse|chunk|embed). "
    "chunk_count는 job이 그 법령에 대해 upsert한 청크 수(법령의 청크 파일에 든 모든 판). "
    "changed_articles는 law_sync에서만: 적재 전 KB의 최신 판과 비교해 본문 해시가 달라진 조 키(새 조·사라진 조 포함, 처음 적재는 전부). "
    "error는 실패 단계의 메시지(URL·키 없음). 없는 job_id는 404. 서버가 재시작되면 진행 중이던 job은 failed로 남는다. "
    "오프라인 모드의 job은 메모리에만 있어 재시작하면 사라진다."
)
