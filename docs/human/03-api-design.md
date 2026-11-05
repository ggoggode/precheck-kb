# 03. API 설계

계약의 기준은 `schemas/`이고, 요약은 [docs/agent/contract.md](../agent/contract.md)에 있다. 이 문서는 결정과 그 이유를 적는다. 대안이나 트레이드오프가 정해지지 않은 결정은 "미정 (TBD)"으로 표시했다.

## 엔드포인트 (10개)

| 엔드포인트 | 역할 |
|---|---|
| `POST /search` | 근거 검색. 판정하지 않는다 |
| `POST /classify` | 처리 유형·이탈 요인·법적 요구사항·분기 판정. 가능/불가는 말하지 않는다 |
| `GET /kb/chunks/{chunk_id}` | 청크 원문 조회 (모든 status, `score=null`) |
| `GET /kb/documents` | 문서(안내서·질의응답 등) 목록과 버전 |
| `POST /kb/documents` | 문서 업로드 (multipart) → 비동기 job |
| `POST /kb/laws/sync` | 법령 동기화 → 비동기 job. body 생략 가능(생략 = 등록된 법령 전체) |
| `GET /kb/jobs/{job_id}` | 적재 job 상태 |
| `GET /kb/articles/{article_key}/history` **[provisional]** | 조 단위 개정 이력 |
| `GET /kb/chunks/{chunk_id}/related` **[provisional]** | 위임 조문·안내서 절·사례 |
| `GET /health` | 헬스체크 |

### /search와 /classify 분리
- **이유**: 검색과 판정 사이에 2번 라벨링이 들어가므로 역할을 나눈다.
- **대안**: 엔드포인트 하나로 합침.
- **트레이드오프**: 2번이 두 단계 사이에서 라벨을 붙일 수 있다. 대신 호출이 두 번이다.

### /classify는 가능/불가를 말하지 않음
- **이유**: 가능/불가는 사내 현황을 아는 3번 소관이다.
- **대안**: 1번이 최종 판정까지 내림.
- **트레이드오프**: 소유권이 명확하다. 대신 한 단계를 더 거친다.

### /classify 입력 소유권
- `Slots`와 `LabeledEvidence`는 2번 소유라서 1번은 모델을 정의하지 않는다. `slots`는 dict로 받고, `evidences_with_labels`는 `chunk_id`만 필수다(`extra=allow`).
- 대안·트레이드오프: 미정 (TBD)

### /search는 current·pending만 반환
`superseded`·`repealed` 근거는 `/kb/chunks/{id}`와 history로만 접근한다.
- 대안·트레이드오프: 미정 (TBD)

### 비동기 적재 (laws/sync, documents → jobs)
- **이유**: 임베딩이 느리고, 실패했을 때 어느 단계(parse/chunk/embed)에서 실패했는지 기록해야 한다.
- **대안**: 동기 처리.
- **트레이드오프**: 느린 임베딩을 감당하고 실패 단계를 남길 수 있다. 대신 호출 쪽이 job을 폴링해야 한다.
- 업로드할 수 있는 source_type은 guide, qa, decision, dispute, precedent뿐이다. law, decree, notice를 올리면 400을 돌려준다.

### history·related는 [provisional]
- **이유**: 법령 API를 확인한 뒤 형식이 바뀔 수 있다. 조별 개정 데이터는 아직 검증되지 않았다. 또한 2번은 history 없이도 `cited_articles`와 `amended_date`로 개정 경고를 계산할 수 있다.
- **확정 조건**
  - history: 법령 API의 조별 개정 데이터를 검증하면 확정한다.
  - related: (1) 법령 API에서 위임 데이터(3단 비교)를 쓸 수 있고, (2) 사례 인용 추출이 쓸 만한 수준이 되면 확정한다. 우선순위 P2라 빠질 수 있다.
- **대안**: 두 API를 제외.
- **트레이드오프**: 지금 바로 쓸 수 있다. 대신 나중에 형식이 깨질 수 있다.

## 필드 결정

| 결정 | 이유 | 대안 | 트레이드오프 |
|---|---|---|---|
| chunk_id에 버전 | 3번 판단 이력이 chunk_id를 저장하므로, 개정 후에도 그때 본 원문을 가리켜야 함 | 버전 없는 ID + `is_current` | 3번 이력의 참조가 안정적 / 이전 버전을 계속 보관해야 함 |
| 사례(precedent, decision) ID에는 버전 없음 | 사례는 개정되지 않음 | 미정 (TBD) | 미정 (TBD) |
| `cited_articles` | 2번이 사례 결정일과 조문 개정일을 비교하는 재료 | history API로 조회 | 추가 호출이 없음 / 적재 시 추출이 필요 |
| 개정 비교는 조 단위 | 사례는 조를, 청크는 항을 가리킬 수 있음 | 항 단위 | 매칭이 견고함 / 다른 항이 바뀌어도 경고할 수 있음 |
| `status`는 1번이 `as_of` 기준으로 계산 | 2번과 계산 중복 방지 | 2번이 날짜로 계산 | 로직이 중복되지 않음 / 2번이 `as_of`를 넘겨야 함 |
| `query_tags` (이전 이름 `candidate_issues`) | 판정 결과로 오해되지 않게 | 미정 (TBD) | 미정 (TBD) |
| `legal_requirements` (이전 이름 `obligations`) | "법이 요구하는 것"이고, "우리가 할 조치"는 3번이 생성 | 미정 (TBD) | 미정 (TBD) |
| `evidence_strength` 규칙 계산 | LLM 확신도는 근거가 없어서 배제 | LLM 확신도 | 재현 가능 / 거칢 |
| `risk_factors`에서 처리 유형과 겹치는 값 제거 | 중복 원천 방지 | 모두 포함 | 원천이 하나 / 3번이 두 필드를 확인해야 함 |
| `branches`는 쟁점별 | 쟁점이 여러 개일 때 소속을 명확히 | 최상위에 둠 | 쟁점이 여러 개여도 모호하지 않음 / 구조가 중첩됨 |
| `decided_by`, `request_id` | 룰 vs LLM 비교 실험, 구간별 응답 시간 측정 | 미정 (TBD) | 미정 (TBD) |

`status` 정의: `current` 시행 중 · `pending` 시행 전 · `superseded` 새 버전으로 대체됨(개정 전 조문 버전, 이전 판 안내서 모두) · `repealed` 삭제 또는 폐지.

`evidence_strength` 규칙: strong = 법령 + (안내서 | 사례) · moderate = 법령만 | 안내서 + 사례 · weak = 사례 또는 질의응답만.

## 에러

형식은 `{"error": {"code", "message", "request_id"}}`다.
- 400 `INVALID_INPUT`: 검증 실패. FastAPI 기본값 422를 쓰지 않고, OpenAPI에서도 422를 뺐다.
  - **대안**: FastAPI 기본(422).
  - **트레이드오프**: 에러 형식이 하나로 통일된다. 대신 커스텀 핸들러가 필요하다.
- 404 `NOT_FOUND`: 없는 chunk_id, article_key, job_id.
- `HTTP_ERROR`: 그 밖의 HTTP 에러(예: 405)에 쓰는 대체 코드.

## 계약 규칙과 더미 전용 동작

**계약 규칙** (`kb/domain.py`): 실제 구현도 그대로 따른다.
- `/search`: status(current·pending) → source_types로 거름 → source_type별 score 내림차순 → `top_k_per_source`개씩.
- `/classify`
  - 근거가 비면 `insufficient_evidence`, `issues=[]`, `insufficient`에 `no_evidence` 1건.
  - 인용 검증: 입력에 없는 chunk_id를 인용에서 뺀다. 인용이 남지 않은 쟁점은 `insufficient`(`citation_not_in_evidence`)로 옮기고, 인용이 남지 않은 법적 요구사항은 버린다. 쟁점이 하나도 남지 않으면 `insufficient_evidence`.
  - 남은 인용 근거의 source_type으로 `evidence_strength`를 규칙대로 다시 계산한다. source_type은 입력 근거에 있으면 그 값, 없으면 저장소 값을 쓴다. 규칙이 정의하지 않은 조합이면 기존 값을 유지한다.
  - 결정 슬롯을 알면 쟁점의 type이 확정되고 branches가 없다. `type=null`과 branches는 슬롯을 모를 때만 나온다.
  - `insufficient.topic`은 사람이 읽을 수 있는 쟁점 설명(문자열)이다.
- history: 항 키는 조 키로 자른다.

**더미 전용 동작** (`kb/dummy/`): 실제 구현으로 교체할 때 제거한다.
- 조회는 fixture에서 읽는다. 검색 후보는 fixture 전체이고, `query_tags`는 고정값이며, `query`·`slots`·`as_of`는 무시한다.
- 판정은 `classify.json`을 돌려준다. `counterparty_use`가 `delegated_only`면 entrust, `own_use`면 provide로 fixture 분기를 확정한다(`decided_by=rule`, 고정 reason).
- topic 값: 근거가 없으면 query, 인용이 빠진 쟁점은 유형 이름 또는 `"undetermined"`.
- 적재는 파일을 저장하지 않고 메모리 job만 만든다(바로 done, chunk_count 고정, law_sync는 changed_articles 고정, law_codes 무시). 서버를 재시작하면 job은 초기화되고 실패 예시 `job_sample_failed`만 남는다.
