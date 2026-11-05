# 결정 기록

계약을 바꾸면 `schemas/` → `docs/agent/` → 이 파일 순서로 갱신한다. 새 결정은 표 아래에 추가한다. 뒤집힌 결정은 상태를 `폐기 (#새 번호)`로 바꾸고, 대체 결정을 새 행에 적는다.

- 상태: `확정` 적용됨 · `계획` 향후 구현 · `폐기` 대체됨
- 트레이드오프는 `+장점 / -단점`으로 적는다.
- "미정 (TBD)"은 아직 정해지지 않은 항목이다.
- 미정 칸이 있는 행 (35개): #1, #2, #9, #10, #14, #15, #16, #17, #18, #19, #20, #21, #22, #23, #24, #29, #30, #31, #32, #33, #34, #35, #36, #37, #38, #39, #40, #41, #42, #43, #44, #45, #46, #47, #48

| # | 날짜 | 결정 | 이유 | 대안 | 트레이드오프 | 상태 |
|---|---|---|---|---|---|---|
| 1 | 2026-11-04 | v2 전까지 fixture 더미 서버로 연동 | v1(고정 길이 청킹)은 메타데이터가 없어 외부에 노출하지 않음 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 2 | 2026-11-04 | 3파트 경계와 실패 상태 분리: 1번=근거 부족, 3번=판단 불가, 슬롯 unknown=branches(1번)/조건부(3번) | 미정 (TBD) | 미정 (TBD) | 미정 (TBD) | 확정 |
| 3 | 2026-11-04 | `/search`는 판정하지 않음(`/classify`와 분리) | 검색과 판정 사이에 2번 라벨링이 들어감 | 엔드포인트 하나 | +2번이 사이에서 라벨링 / -호출 2번 | 확정 |
| 4 | 2026-11-04 | 1번(`/classify`)은 가능/불가를 말하지 않음 | 사내 현황을 아는 3번 소관 | 1번이 최종 판정 | +소유권 명확(3번이 사내 현황을 앎) / -한 단계 추가 | 확정 |
| 5 | 2026-11-04 | chunk_id에 버전 포함 | 3번 판단 이력이 개정 후에도 그때 본 원문을 가리켜야 함 | 버전 없는 ID + `is_current` | +3번 이력의 참조가 안정적 / -이전 버전을 보관해야 함 | 확정 |
| 6 | 2026-11-04 | Evidence에 `cited_articles` | 2번이 사례 결정일과 조문 개정일을 비교하는 재료 | history API로 조회 | +추가 호출 없음 / -적재 시 추출 필요 | 확정 |
| 7 | 2026-11-04 | 개정 비교는 조 단위 | 사례는 조를, 청크는 항을 가리킬 수 있음 | 항 단위 | +견고한 매칭 / -다른 항이 바뀌어도 경고할 수 있음 | 확정 |
| 8 | 2026-11-04 | `status`는 1번이 `as_of` 기준으로 계산 | 2번과 계산 중복 방지 | 2번이 날짜로 계산 | +로직 중복 없음 / -2번이 `as_of`를 넘겨야 함 | 확정 |
| 9 | 2026-11-04 | `candidate_issues` → `query_tags` | 판정 결과로 오해되지 않게 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 10 | 2026-11-04 | `obligations` → `legal_requirements` | "법이 요구하는 것"이고, "우리가 할 조치"는 3번이 생성 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 11 | 2026-11-04 | `evidence_strength` 규칙 계산 | LLM 확신도는 근거가 없음 | LLM 확신도 | +재현 가능 / -거칢 | 확정 |
| 12 | 2026-11-04 | `risk_factors`에서 처리 유형과 겹치는 값 제거 | 중복 원천 방지 | 모두 포함 | +원천 하나 / -3번이 두 필드를 확인 | 확정 |
| 13 | 2026-11-04 | `branches`는 쟁점별, JSON 키 `"if"` | 쟁점이 여러 개일 때 소속을 명확히 | 최상위 | +쟁점이 여러 개여도 모호하지 않음 / -중첩 구조 | 확정 |
| 14 | 2026-11-04 | `decided_by`, `request_id`를 응답에 포함 | 룰 vs LLM 비교 실험, 구간별 응답 시간 측정 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 15 | 2026-11-04 | Slots·LabeledEvidence 모델을 정의하지 않음. slots=dict, evidences_with_labels는 chunk_id만 필수 | 다른 파트 소유 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 16 | 2026-11-04 | 검증 실패는 422 대신 400 `INVALID_INPUT` | 미정 (TBD) | FastAPI 기본(422) | +에러 형식 하나 / -커스텀 핸들러 | 확정 |
| 17 | 2026-11-04 | v1 범위만 구현: `/kb/documents`, `/kb/laws/sync`, `/kb/jobs`, `/kb/articles/*`, `/kb/chunks/*/related` 제외 | 11/22 마감 | 미정 (TBD) | 미정 (TBD) | 폐기 (#25) |
| 18 | 2026-11-04 | 검색 노드를 config 플래그로 on/off | 미정 (TBD) (노드별 이유·증명 방법·비용은 04 문서) | 미정 (TBD) | 미정 (TBD) | 계획 |
| 19 | 2026-11-04 | 빈 근거 → `insufficient=[{topic: query, reason: no_evidence}]` | 명세에 없어 구현에서 정했고, 감사 후 유지 확정 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 20 | 2026-11-04 | 정보통신망법 법령코드 `NETWORK`, `query_tags` 원소 타입 = processing_type | 구현 선택 | 미정 (TBD) | 미정 (TBD) | 법령코드 부분 폐기 (#21) |
| 21 | 2026-11-04 | 법령코드 `NETWORK` → `NETWORK_ACT` (chunk_id, article_key) | fixture 리뷰 요청 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 22 | 2026-11-04 | status 의미: superseded = 새 버전으로 대체(개정 전 조문·이전 판 안내서), repealed = 삭제·폐지 | fixture 리뷰에서 정의 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 23 | 2026-11-04 | `/search`는 current·pending만 반환. superseded·repealed는 `/kb/chunks/{id}`·history로만 | fixture 리뷰 요청 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 24 | 2026-11-04 | fixture에 결정문(decision, violation, PIPA:17 인용) 추가, ID `DEC:{의결번호}` | fixture 리뷰 요청 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 25 | 2026-11-04 | 계획 범위 전체(엔드포인트 10개)를 더미로 제공 | 팀이 3주 안에 계획 범위 전체를 구현하기로 함 | v1 범위만 | +모든 파트가 지금 연동 / -약속이 늘어남 → provisional 표시 | 확정 |
| 26 | 2026-11-04 | `source_type`에서 `internal` 제거. 사내 문서는 3번 DB | 사내 문서(제휴·위탁 현황, 동의 현황, 처리방침)는 3번 DB가 소유하는 구조화 조회 데이터 | 공유 KB | +소유권이 깔끔, KB 평가 오염 없음, 파이프라인 의존 없음 / -긴 사내 규정에 의미 검색이 필요하면 `/search`를 재사용해야 함 | 확정 |
| 27 | 2026-11-04 | history·related를 [provisional]로 표시 | 법령 API 확인 후 형식이 바뀔 수 있음. 조별 개정 데이터 미검증. 2번은 `cited_articles`·`amended_date`로 경고를 계산할 수 있음 | 제외 | +지금 사용 가능 / -나중에 깨질 수 있음 | 확정 |
| 28 | 2026-11-04 | 적재는 비동기 job(laws/sync, documents → jobs) | 임베딩이 느리고 실패 단계를 기록해야 함 | 동기 처리 | +느린 임베딩 대응, 실패 단계 기록 / -폴링 필요 | 확정 |
| 29 | 2026-11-04 | 버전 ID는 law, decree, notice, guide, qa만. 사례(precedent, decision)는 버전 없음 | 사례는 개정되지 않음 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 30 | 2026-11-04 | 더미 `/classify`에 인용 검증을 허용 동작으로 추가 | 계획된 인용 검증 동작. `cited_chunk_ids` ⊆ 입력 근거 불변식 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 31 | 2026-11-04 | OpenAPI에서 422 제거, 그 밖의 HTTP 에러는 `HTTP_ERROR` 대체 코드 | 감사 결과 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 32 | 2026-11-04 | 분기를 확정하면 `reason`도 확정된 유형으로 갱신 | 감사 결과 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 33 | 2026-11-04 | `docs/`와 `CLAUDE.md`를 커밋 대상으로(gitignore에서 제거) | 감사 결과 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 34 | 2026-11-04 | 런타임/개발 의존성 분리(`requirements-dev.txt`), Docker 베이스 이미지를 패치 버전(3.12.16)으로 고정 | 감사 결과 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 35 | 2026-11-04 | 설계 문서에서 프롬프트에 없는 근거를 삭제하고 대안·트레이드오프 열 추가 | 감사 결과 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 36 | 2026-11-05 | related의 `cases[].outcome`, `cases[].decision_date`를 null 불가로 변경 | 전체 범위 명세에 맞춤(재확인 중 발견) | 미정 (TBD) | 미정 (TBD) | 확정 |
| 37 | 2026-11-05 | `/classify` 인용 검증 후 남은 인용 근거의 source_type으로 `evidence_strength` 재계산(입력 근거 우선, 없으면 fixture). 규칙에 없는 조합은 fixture 값 유지 | 인용이 줄어도 strong이 남는 불변식 위반 해소(감사 후 결정) | 미정 (TBD) | 미정 (TBD) | 확정 |
| 38 | 2026-11-05 | `POST /kb/laws/sync` body 생략 허용. 생략 = 등록된 법령 전체 | 확인 후 유지 결정 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 39 | 2026-11-05 | 테스트를 `tests/contract`(구현 무관)와 `tests/dummy`(fixture 값, marker `dummy`)로 분리 | 자체 리뷰 결과(교체 시 계약 테스트가 깨짐) | 미정 (TBD) | 미정 (TBD) | 확정 |
| 40 | 2026-11-05 | 계약 규칙은 `kb/domain.py`, 교체 지점은 `kb/ports.py`(Protocol 3개), 구현 선택은 `kb/deps.py`(`KB_MODE`), 더미는 `kb/dummy/`. 라우터는 service 호출만 | 자체 리뷰 결과(교체 시 라우터 6개 수정 필요) | 미정 (TBD) | 미정 (TBD) | 확정 |
| 41 | 2026-11-05 | 계약: `type=null`과 branches는 결정 슬롯을 모를 때만, 슬롯을 알면 type 확정·branches 없음. fixture 분기 확정 방식은 더미 전용 | 자체 리뷰 답변 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 42 | 2026-11-05 | 계약: `insufficient.topic`은 사람이 읽을 수 있는 쟁점 설명(문자열). 구체 값(query, 유형 이름)은 더미 전용 | 자체 리뷰 답변 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 43 | 2026-11-05 | request_id는 `kb/observability.resolve_request_id` 한 곳에서. 구간 시간은 요청마다 JSON 로그 한 줄(응답 필드·계약 아님). 이후 `kb.request_logs`에 저장 | 자체 리뷰 답변 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 44 | 2026-11-05 | 저장소 매핑: chunks에 processing_types(text[])·obligated_parties(text[])·outcome(text), 위임은 article_versions.delegated_from, cited_articles는 chunk_citations | 스키마 설계에서 이미 결정됨(자체 리뷰 답변) | 미정 (TBD) | 미정 (TBD) | 확정 |
| 45 | 2026-11-05 | provisional 확정 조건: history = 법령 API 조별 개정 데이터 검증. related = 위임 데이터(3단 비교) 사용 가능 + 사례 인용 추출 사용 가능. related는 P2라 빠질 수 있음 | 자체 리뷰 답변 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 46 | 2026-11-05 | OpenAPI 설명 문구를 `kb/api_text.py`로 이동(문구는 유지). 더미 문구 수정은 OpenAPI 변경이라 보류 | API·OpenAPI를 바꾸지 않는다는 규칙 | 미정 (TBD) | 미정 (TBD) | 폐기 (#48) |
| 47 | 2026-11-05 | status 설명 문구를 `schemas/enums.py` 한 곳에 모음(OpenAPI 문구 유지), decisions에 미정 행 목록 추가, 문서 표현 정리(04 인용 검증, 02 actor 이름) | 자체 리뷰 결과 | 미정 (TBD) | 미정 (TBD) | 확정 |
| 48 | 2026-11-05 | OpenAPI 설명은 계약만 서술하고, 더미 동작은 `kb/dummy/*` 모듈 docstring으로 옮김. status 의미는 `Status` 스키마 한 곳에 두고 `Evidence.status`가 참조 | "OpenAPI 불변"은 API 형태(경로·메서드·필드·타입·필수 여부·상태 코드)만 가리킨다는 확인 | 미정 (TBD) | 미정 (TBD) | 확정 |
