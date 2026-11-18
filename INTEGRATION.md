# precheck-kb 연동 안내 (1번 파트 → 2번·3번 파트)

이 문서는 다른 파트가 1번(근거 검색·처리 유형 판정)을 붙일 때 필요한 것을 한 곳에 모은 것이다. 스키마(필드·타입)는 `schemas/`와 `openapi.json`이 기준이고, **스키마가 말하지 못하는 의미(chunk_id 형식, 분기·insufficient 해석, 라벨 규칙)는 이 문서가 기준**이다. 코드가 강제하는 규칙 목록은 `docs/agent/contract.md`(docs/는 커밋되지 않으므로 저장소 밖에서는 이 문서와 `openapi.json`만 보면 된다).

목차
1. 개요 — 지금 실제인 것과 고정 예시인 것
2. 실행
3. API별 요약 (요청·응답·에러 예시는 실제 데이터)
4. 연동 규칙
5. 공유 fixture 사용법
6. 파트별 체크리스트
7. 각 파트 Claude Code에 붙여 넣을 프롬프트

---

## 1. 개요

PreCheck는 B2C 커머스·멤버십 플랫폼용 개인정보 처리 사전 점검 도우미다. 1번 파트는 **공개 법령·안내서·사례 KB**에서 근거를 찾고(`/search`), 근거를 읽어 처리 유형·이탈 요인·법적 요구사항·분기를 판정한다(`/classify`). 1번은 **가능/불가를 말하지 않는다**. 그 판단은 3번 소관이다. KB에는 사내 문서가 없다(사내 문서는 3번 DB).

| 엔드포인트 | 상태 (2026-11-13, 최종 라운드) |
|---|---|
| `POST /search` | 실제. Postgres + pgvector, 청크 1,219개 = `/search`가 돌려줄 수 있는 현행 975개 + 과거 판 PIPA 2025-10-02 `superseded` 224개(`/search`에 나오지 않고 `/kb/chunks`·history에서만 보임) + 삭제 조문 `repealed` 20개(검색 제외)(개인정보보호법·시행령·정보통신망법 제50조대·통합 안내서·스팸 안내서·질의응답집·대법원 2016도13263). 검색 **v3.2** = 벡터 + 인용 확장(RRF) + 법령·시행령 **조당 1청크** + slots가 가리키는 처리 유형의 **핵심 조 보장**(`data/tags/core.yaml`, 할당량 뒤에 덧붙임; 핵심 **항**이 여럿인 조는 그 항을 모두 넣음) |
| `POST /classify` | 실제 (`CLASSIFIER_MODE=llm`). 기본 계열 v2 = LLM이 활동·후보 유형·결정 슬롯을 내고, 판정표(`kb/real/classify_rules.yaml`)가 슬롯 값으로 유형·분기를 결정 + 결정적 후처리. 프롬프트 `classify-v2.7`, 모델 `gpt-4.1-mini`. `CLASSIFIER_MODE`를 지정하지 않으면 **고정 예시 응답** |
| `GET /kb/chunks/{chunk_id}` | 실제 |
| `GET /kb/chunks/{chunk_id}/related` | 실제, **[provisional]** 형식이 바뀔 수 있음 (법령·시행령 청크만 결과가 있음) |
| `GET /kb/articles/{article_key}/history` | 실제, **[provisional]**. 법령 판이 하나씩이라 지금은 사실상 1건 |
| `GET /kb/documents` | 실제 |
| `POST /kb/laws/sync`, `GET /kb/jobs/{job_id}` | **실제**(2026-11-14, `KB_MODE=real`): 법령 API → 파서 → 청킹 → 적재를 서버 안에서 돌리는 비동기 job. 2·3번은 호출하지 않는다 |
| `POST /kb/documents` | **고정 예시 응답** (PDF 적재는 `python -m ingest`로 한다) |

> 2026-11-14 변경(추가만): job의 `stage` 열거형에 `fetch`(법령 API 호출 단계)가 들어갔다(`fetch | parse | chunk | embed`). 기존 값은 그대로이고 응답 모양도 같다. 2번·3번은 지금 jobs API(`/kb/laws/sync`, `/kb/jobs/{job_id}`, `POST /kb/documents`)를 호출하지 않으므로 할 일이 없다. 실제 법령 동기화는 같은 날 `KB_MODE=real`에 배선됐다(위 표). 인증은 없다(사내 네트워크 전제).
| `GET /health` | 실제 |

판정 품질(개발 문항 7 × 3회, gpt-4.1-mini): 고정 근거 21/21(classify-v2.6 측정; v2.7은 이 문항들에 같은 입력을 만든다), 질의+slots → /search(v3.2, k=3) → /classify(v2.7) 엔드투엔드 21/21, 근거 밖 인용 0. 개발 문항은 튜닝에 쓰였다. 별도 홀드아웃-1(6문항, 사용자 gold)은 classify-v2.5로 한 번만 실행해 **3/18**(공식) — 실패는 모두 모델이 보유 정보의 "원래 수집"을 확정 `collect_use` 쟁점으로 낸 것 → 이후 **쟁점 정책**(아래 §4, `docs/human/07-classify-policy.md`)을 정하고 v2.6에서 고쳤다(같은 문항 재실행 12/18은 튜닝 뒤라 홀드아웃 성능이 아님). 수치는 `docs/human/experiments.md`.

## 2. 실행

```bash
# 실제 모드 (.env: KB_MODE=real, DATABASE_URL, LAW_OC, OPENAI_API_KEY, CLASSIFY_MODEL)
make db-up && make migrate && make ingest-sample   # 최초 1회
make run                                           # http://localhost:8000/docs

# 오프라인 모드: DB·API 키 없이 10개 엔드포인트가 고정 예시 데이터로 계약대로 응답 (text가 [DUMMY]로 시작, 날짜 가짜)
KB_MODE=dummy .venv/bin/uvicorn kb.main:app --port 8000

# 도커 (이미지는 kb/·schemas/만 포함)
make docker-run
```

환경 변수
- `KB_MODE=real|dummy` — 지정하지 않으면 오프라인 모드.
- `CLASSIFIER_MODE=llm` — 실제 판정. `OPENAI_API_KEY`와 `CLASSIFY_MODEL`(기본값 없음, 예 `gpt-4.1-mini`)이 필요하고, 없으면 시작 시 실패한다. 지정하지 않으면 `/classify`는 고정 예시 응답.
- `CLASSIFY_VERSION=v2|v1.1` — llm 모드의 계열. 기본 v2(판정표). v1.1은 모델이 유형·분기를 직접 낸다.
- 판정 1회 = OpenAI chat completions 1회(strict JSON 스키마, temperature 0). 호출 실패·응답 불량은 502.
- 시간: LLM 호출 타임아웃 90초(`kb/real/llm.py`), 평소 판정 1회 3~4초(`docs/human/experiments.md`). 전송 오류·429·5xx는 1번이 최대 3회(1·2·4초 대기) 재시도하므로 최악의 경우 응답까지 수 분이 걸릴 수 있다. 호출 쪽 타임아웃은 120초 이상을 권장한다.

테스트는 `make test`(DB·네트워크 없음). 계약 테스트 `tests/contract/`는 오프라인 모드와 실제 저장소(`make test-db`) 둘 다로 돈다.

## 3. API별 요약

공통: 모든 응답에 `request_id`가 있다(요청의 `request_id`를 그대로 돌려주고, 없으면 서버가 만든다). 에러는 전부 `{"error": {"code", "message", "request_id"}}` 한 형태다. 422는 없고 입력 오류는 400이다.

### POST /search

요청 (fixture `tests/fixtures/shared/card_co_unknown.search.json`의 request):
```json
{
  "query": "제휴 카드사와 공동 경품 이벤트를 열어 응모자 정보를 받고, 응모자에게 이벤트 홍보 문자를 보내려 한다. 응모자 정보를 카드사에 넘겨도 되나?",
  "slots": {"issue_type": ["제공/위탁", "마케팅"], "data_origin": null, "counterparty": "domestic_vendor",
            "counterparty_use": "unknown", "purpose": "event", "data_items": null, "storage": null,
            "law_area": ["pipa", "network"]},
  "top_k_per_source": 3,
  "request_id": "fixture-card_co_unknown"
}
```
- `slots`: 2번의 Slots를 `model_dump()`한 dict를 그대로 넣는다. **v3부터 검색이 slots를 쓴다**: 슬롯이 가리키는 처리 유형(issue_type 제공/위탁 또는 counterparty가 업체 → 제공·위탁, 마케팅 또는 purpose=marketing → 광고, 국외·AI 또는 해외 업체 → 국외 이전, purpose가 마케팅·분석이고 data_origin이 타사 아님 → 수집·이용/목적 외 이용)의 핵심 조(예 PIPA:17·26:1·28-8:1·NETWORK_ACT:50·15·18:1)를 할당량 뒤에 보장하고, 한 조 안에서는 그 유형에 맞는 항을 고른다. slots를 비우면 보장 없이 순위대로만 나온다.
- `top_k_per_source`: 1~20, 기본 3. source_type마다 이 수만큼 고르므로 응답은 보통 `top_k × source_type 수`개 + 보장된 핵심 조(위 요청은 15 + 2 = 17개; 핵심 항이 둘인 조(PIPA:18:1·18:2)가 걸리면 +1). **`/classify` 입력용으로는 5를 권장한다**(7문항 평가: k=3 조 커버리지 0.893, k=5 1.000; 근거 17개 → 27개로 판정 비용 1.6배).
- `filters`: `{"source_types": [...], "as_of": "YYYY-MM-DD"}` 선택. `as_of`는 status 계산 기준일(기본 오늘).

응답 (같은 fixture, 첫 근거. `text`는 줄임):
```json
{
  "query_tags": ["ad_message", "provide", "entrust"],
  "evidences": [
    {
      "chunk_id": "NETWORK_ACT:50@v2026-10-02",
      "text": "제50조(영리목적의 광고성 정보 전송 제한)\n① 누구든지 전자적 전송매체를 이용하여 영리목적의 광고성 정보를 전송하려면 그 수신자의 명시적인 사전 동의를 받아야 한다. …",
      "source_type": "law",
      "source_title": "정보통신망 이용촉진 및 정보보호 등에 관한 법률",
      "law_area": "network",
      "article": "제50조",
      "article_key": "NETWORK_ACT:50",
      "section_path": "정보통신망 이용촉진 및 정보보호 등에 관한 법률 > 제6장 정보통신망의 안정성 확보 등 > 제50조(영리목적의 광고성 정보 전송 제한)",
      "effective_date": "2026-10-02",
      "amended_date": "2024-01-23",
      "published_date": "2026-09-29",
      "decision_date": null,
      "cited_articles": [],
      "status": "current",
      "processing_types": ["ad_message"],
      "obligated_parties": ["all"],
      "outcome": null,
      "score": 0.38026194998436225,
      "url": null
    }
  ],
  "request_id": "fixture-card_co_unknown"
}
```
- 이 요청의 전체 순서(chunk_id, source_type, score): `NETWORK_ACT:50@v2026-10-02` law 0.380 → `PIPA:26:1@v2026-09-11` law 0.328 → `PIPA:18:5@v2026-09-11` law 0.329 → `PIPA_DECREE:42-6:p02@v2026-11-10` decree 0.406 → `SPAM_GUIDE:QA-01-17@v2025-12` guide 0.500 → `QA:071@v2025-12` qa 0.485 → `PREC:2016do13263:r11` precedent 0.480 → … (17개). **score 순이 아니다** (4번 규칙 참고). law가 4개(할당량 3 + 슬롯이 가리키는 핵심 조 `PIPA:17` 보장 1)인 것이 v3의 모습이다.
- `query_tags`는 상위 후보의 processing_types를 모은 힌트일 뿐, 판정 결과가 아니다.
- 400 예: `{"error": {"code": "INVALID_INPUT", "message": "body.top_k_per_source: Input should be greater than or equal to 1", "request_id": "…"}}`

### POST /classify

요청 (fixture `card_co_unknown.classify.json`의 request. 근거 id는 gold에서 고른 것이라 위 /search 결과와 다르다):
```json
{
  "query": "제휴 카드사와 공동 경품 이벤트를 열어 … 응모자 정보를 카드사에 넘겨도 되나?",
  "slots": {"issue_type": ["제공/위탁", "마케팅"], "counterparty": "domestic_vendor", "counterparty_use": "unknown",
            "purpose": "event", "data_origin": null, "data_items": null, "storage": null, "law_area": ["pipa", "network"]},
  "evidences_with_labels": [
    {"chunk_id": "PIPA:15@v2026-09-11"}, {"chunk_id": "PIPA:17@v2026-09-11"}, {"chunk_id": "PIPA:22:1@v2026-09-11"},
    {"chunk_id": "PIPA:26:1@v2026-09-11"}, {"chunk_id": "NETWORK_ACT:50@v2026-10-02"},
    {"chunk_id": "GUIDE_UNIFIED:2-3:p06@v2025-07"}, {"chunk_id": "GUIDE_UNIFIED:6:j01a@v2025-07"},
    {"chunk_id": "SPAM_GUIDE:2:p04@v2025-12"}, {"chunk_id": "PREC:2016do13263:s2"}
  ],
  "request_id": "fixture-card_co_unknown"
}
```
- `evidences_with_labels` 항목은 **`chunk_id`만 필수**. 2번이 붙인 라벨 키(`is_valid`, `confidence`, `note` 등)는 그대로 보내도 된다(무시되거나, `is_valid`만 의미가 있다. 4번 참고). 원문 `text`를 보낼 필요는 없다. 1번이 KB에서 다시 읽는다.

응답 (같은 fixture, `counterparty_use=unknown`이라 제공/위탁이 분기로 남음):
```json
{
  "status": "ok",
  "issues": [
    {"type": "collect_use", "reason": "응모자 정보를 새로 수집하는 활동이다.", "decided_by": "llm",
     "cited_chunk_ids": ["PIPA:15@v2026-09-11"], "evidence_strength": "moderate", "branches": []},
    {"type": null,
     "reason": "개인정보를 다른 회사에 넘기는 행위로서, 받는 자가 자기 업무·이익을 위해 쓰는지 또는 우리 업무만 대신하는지에 따라 제3자 제공과 처리위탁으로 구분된다.",
     "decided_by": "rule",
     "cited_chunk_ids": ["PIPA:17@v2026-09-11", "GUIDE_UNIFIED:2-3:p06@v2025-07", "GUIDE_UNIFIED:6:j01a@v2025-07", "PREC:2016do13263:s2"],
     "evidence_strength": "strong",
     "branches": [{"if": {"counterparty_use": "own_use"}, "type": "provide"},
                  {"if": {"counterparty_use": "delegated_only"}, "type": "entrust"}]},
    {"type": "ad_message", "reason": "홍보 문자는 영리목적 광고성 정보 전송에 해당한다.", "decided_by": "llm",
     "cited_chunk_ids": ["NETWORK_ACT:50@v2026-10-02"], "evidence_strength": "moderate", "branches": []}
  ],
  "risk_factors": [],
  "legal_requirements": [
    {"party": "provider", "code": "PIPA:15", "text": "개인정보를 수집할 때는 정보주체의 동의를 받거나 법적 근거가 있어야 하며, 수집 목적 등을 알려야 한다.", "cited_chunk_ids": ["PIPA:15@v2026-09-11"]},
    {"party": "provider", "code": "PIPA:17", "text": "개인정보를 제3자에게 제공할 때는 정보주체의 동의를 받거나 법적 근거가 있어야 하며, 제공받는 자와 이용 목적 등을 알려야 한다.", "cited_chunk_ids": ["PIPA:17@v2026-09-11"]},
    {"party": "provider", "code": "PIPA:22:1", "text": "개인정보 처리에 관한 동의는 각각의 동의 사항을 구분하여 명확하게 받아야 한다.", "cited_chunk_ids": ["PIPA:22:1@v2026-09-11"]},
    {"party": "all", "code": "NETWORK_ACT:50", "text": "영리목적 광고성 정보 전송 시 수신자의 명시적인 사전 동의를 받아야 한다.", "cited_chunk_ids": ["NETWORK_ACT:50@v2026-10-02"]}
  ],
  "insufficient": [],
  "request_id": "fixture-card_co_unknown"
}
```
같은 질의에 `counterparty_use: "own_use"`를 넣으면(`card_co_own_use.classify.json`) 두 번째 쟁점이 `{"type": "provide", "decided_by": "rule", "branches": []}`로 확정되고 `risk_factors: ["recipient_own_purpose"]`가 붙는다.

다른 두 fixture에서 보이는 형태
- `saas_chatbot_overseas.classify.json`: `entrust`(llm), `re_entrust`(llm), `cross_border`(rule), 그리고 `storage`(unknown)가 미정이라 `[provide, entrust]` 쟁점 하나에 `{"if": {"storage": "ai_training"}, "type": "provide"}` / `{"if": {"storage": "domestic_no_train"}, "type": "entrust"}` 분기(이 fixture에서는 모델이 storage 활동만 내 counterparty_use 조건은 없음). 요구사항 party가 `entruster`·`entrustee`·`provider`로 갈린다. `status: ok`이면서 `insufficient`에 모델이 부족하다고 본 주제가 함께 올 수 있다.
- `purchase_history_ads.classify.json`: 쟁점은 둘뿐 — `purpose_relation` 분기 `covered → collect_use`, `related → collect_use`, `unrelated → extra_purpose`(원래 수집은 쟁점이 아님, §4 정책), 그리고 `ad_message` 쟁점은 규칙이 보장해 추가(`decided_by: "rule"`, reason이 "질의·슬롯에 광고·홍보 메시지 전송이 있어 규칙이 추가한 쟁점이다…"로 시작). 같은 꼴의 **재이용 보장**(classify-v2.4): purpose가 마케팅·분석이고 data_origin이 타사가 아닌데 모델이 재이용 활동을 빠뜨리면 `purpose_relation` 분기 쟁점을 규칙이 추가한다(`decided_by: "rule"`, reason "슬롯에 마케팅·분석 목적이 있어 규칙이 추가한 쟁점이다…"). **국외 이전 보장**(classify-v2.5): counterparty=foreign_vendor 또는 storage=foreign인데 확정 `cross_border` 쟁점이 없으면 규칙이 추가한다(`decided_by: "rule"`, reason "슬롯에 해외 업체 또는 해외 보관이 있어 규칙이 추가한 쟁점이다…", 인용 = cross_border 태그 근거).
- 분기 쟁점 하나에 **여러 슬롯의 조건**이 함께 올 수 있다(classify-v2.4): 예 SaaS 질의에서 `counterparty_use`도 `storage`도 미정이면 `[provide, entrust]` 쟁점 하나의 `branches`에 `{"counterparty_use": "own_use"} → provide`, `{"counterparty_use": "delegated_only"} → entrust`, `{"storage": "ai_training"} → provide`, `{"storage": "domestic_no_train"} → entrust`가 모두 들어간다. 각 분기의 `if`는 여전히 슬롯 하나다. 두 슬롯이 서로 다른 유형을 가리키면(예 delegated_only + ai_training) 3번이 사내 자료로 정한다(학습 이용이면 제공으로 본다).

근거가 없을 때 (`evidences_with_labels: []` 또는 전부 `is_valid: false`):
```json
{"status": "insufficient_evidence", "issues": [], "risk_factors": [], "legal_requirements": [],
 "insufficient": [{"topic": "<요청의 query 그대로>", "reason": "no_evidence"}], "request_id": "…"}
```
에러
- 400 `INVALID_INPUT`: 예 `"message": "body.evidences_with_labels: Field required"`
- 502 `HTTP_ERROR`: LLM 호출 실패·응답 불량(llm 모드). 전송 오류와 429·5xx는 1번이 3회 재시도한 뒤 502를 돌려준다. 그 이후의 재시도는 호출 쪽 몫이다(`decided_by: rule` 부분은 같은 답, `llm` 부분은 흔들릴 수 있다).

### GET /kb/chunks/{chunk_id}

`/search`의 Evidence 한 건과 같은 형태. 모든 status를 돌려주고 `score`는 null. 예 `GET /kb/chunks/PIPA:17@v2026-09-11` → `article_key "PIPA:17"`, `effective_date "2026-09-11"`, `amended_date "2023-03-14"`, `processing_types ["provide"]`, `obligated_parties ["provider"]`. 항 단위 청크 예 `PIPA:26:1@v2026-09-11` → `article_key "PIPA:26:1"`, `processing_types ["entrust"]`, `obligated_parties ["entruster"]`. 안내서 예 `GUIDE_UNIFIED:6:j01a@v2025-07` → `source_type "guide"`, `article_key null`, `cited_articles ["PIPA:17", "PIPA:26", "NETWORK_ACT:25", "NETWORK_ACT:24-2"]`. 판례 예 `PREC:2016do13263:s2` → `source_type "precedent"`, `outcome "violation"`, `decision_date "2017-04-07"`.

404: `{"error": {"code": "NOT_FOUND", "message": "chunk_id not found: NOPE:1", "request_id": "…"}}`

### GET /kb/chunks/{chunk_id}/related  [provisional]

법령·시행령 청크에만 내용이 있다. 예 `PIPA:17@v2026-09-11`:
```json
{"delegated": ["PIPA_DECREE:14-2@v2026-11-10", "PIPA_DECREE:15-2@v2026-11-10", "PIPA_DECREE:42-7@v2026-11-10"],
 "guide_sections": ["GUIDE_UNIFIED:2-1:…@v2025-07", "…"],
 "cases": [{"chunk_id": "PREC:2016do13263:h1", "source_type": "precedent", "outcome": "violation", "decision_date": "2017-04-07"}]}
```
각 목록 최대 5개, 현재(current) 버전만. 관련 근거가 없으면 빈 목록, 없는 청크는 404.

### GET /kb/articles/{article_key}/history  [provisional]

조 단위 개정 이력, 최신순. 항 키(`PIPA:17:1`)는 조(`PIPA:17`)로 잘라 조회한다. 예 `PIPA:17:1` → `[{"version": "2026-09-11", "effective_date": "2026-09-11", "amended_date": "2023-03-14", "status": "current", "chunk_id": "PIPA:17@v2026-09-11"}]`. 지금은 법령마다 판이 하나라 1건이다. 개정 경고에 쓰려면 `/search` 응답의 `amended_date`가 더 간단하다(4번 helper).

### GET /kb/documents

`?source_type=guide` 등으로 거른다. 예: `GUIDE_UNIFIED@v2025-07`(guide, published 2025-07-01), `NETWORK_ACT@v2026-10-02`, `PIPA@v2026-09-11`, `PIPA_DECREE@v2026-11-10`, `SPAM_GUIDE@v2025-12`, `QA@v2025-12`, `PREC:2016do13263`(version = 선고일). 각 항목 `{document_id, title, source_type, law_area, version, published_date, status}`.

## 4. 연동 규칙

### 식별자
- `chunk_id` = `{base}[:{part}][@v{version}]`. 예 `PIPA:17@v2026-09-11`(조 전체), `PIPA:26:1@v2026-09-11`(항), `PIPA_DECREE:42-6:p02@v2026-11-10`(시행령 조 안의 문단), `GUIDE_UNIFIED:6:j01a@v2025-07`, `SPAM_GUIDE:QA-01-17@v2025-12`, `QA:071@v2025-12`, `PREC:2016do13263:s2`(판례는 버전 없음). **불투명한 문자열로 다루고 파싱하지 말 것.** 버전이 바뀌면 id도 바뀐다.
- `article_key` = `{법령코드}:{조}[:{항}]`, 가지 조문은 `PIPA:28-8`, 항은 `PIPA:26:1`. 법령·시행령 청크에만 있고 안내서·QA·판례는 null.
- `cited_articles`(안내서·시행령·판례가 인용하는 조)는 **항상 조 단위**(`PIPA:17`, `NETWORK_ACT:24-2`). 그런데 검색 결과의 `article_key`에는 항이 붙을 수 있으므로 비교할 때는 조로 자른다.

```python
def article_of(key: str) -> str:          # "PIPA:26:1" -> "PIPA:26", "PIPA:28-8" -> "PIPA:28-8"
    return ":".join(key.split(":")[:2])

amended_map = {article_of(e.article_key): e.amended_date for e in evidences if e.article_key and e.amended_date}
cited_ok = {a for e in evidences for a in e.cited_articles} <= set(amended_map)  # 인용 조가 검색 결과에 있는지
```
(1번의 같은 함수: `kb.domain.article_of`)

### /search
- 응답 순서 = 검색 순위(벡터 + 인용 확장의 RRF). `score`는 질의와의 **코사인 유사도**라 순서와 다르다. 인용 확장으로 들어온 조문은 score가 낮아도 앞에 올 수 있다. **순서를 믿고 score로 재정렬하지 말 것.** score는 표시·임계값용으로만.
- source_type마다 `top_k_per_source`개. 법령·시행령은 **한 조당 1청크**(넘치면 다음 조로 채움; 계약 상한은 2이고 실제 서버 기본값이 1). slots가 있으면 슬롯이 가리키는 처리 유형의 핵심 조가 할당량 **뒤에** 덧붙으므로 law·decree는 `top_k_per_source`를 넘을 수 있다(이미 들어온 조는 다시 넣지 않음 — 단 `core.yaml`에 **항**으로 적힌 핵심 항은 모두 들어오므로 그 조만 청크가 둘일 수 있다: PIPA:18:1·18:2). 한 조 안의 항은 핵심 항 → 그 유형 태그 → 의무 주체 태그 → 순위로 고른다(예: 위탁이면 PIPA:26:1 위탁자 의무, 26:5 수탁자 의무가 아님). 서버 env `KB_SEARCH_CORE_FIRST=false`·`KB_SEARCH_MAX_PER_ARTICLE=2`면 이전 v2.1 동작. 동점은 law > decree > notice > guide > qa > 사례 순, 그다음 chunk_id.
- `status`는 `as_of` 기준으로 계산한다(기본 오늘). 검색은 `current`·`pending`만 돌려준다. `pending`은 시행 전 판이다.
- **과거 `as_of` 주의**(2026-11-14 확인, 동결 기간 동작 유지): `as_of`를 과거 날짜로 주면 그 날짜에 시행 중이던 판이 `current`, 그보다 뒤에 시행된 판은 **그 날짜에 아직 공포되지 않았더라도** `pending`으로 함께 돌아온다(status는 시행일만 보고 계산하며 공포일은 보지 않는다). 예: `as_of: 2026-01-15` → `PIPA:26:5@v2025-10-02`(current)와 `PIPA:63:2@v2026-09-11`(pending, 시행 2026-09-11)이 나란히. 호출 측은 `effective_date`가 `as_of`보다 훨씬 뒤인 `pending` 근거를 "그 시점의 예정 법령"으로 보지 말고 걸러내거나 참고용으로만 다룬다(`is_valid`는 current에만). 개인정보 보호법만 2판(2026-09-11 현행, 2025-10-02 superseded)이고 다른 법령은 1판이라 `as_of`가 오늘이면 이 상황은 생기지 않는다.
- 안내서·QA의 `published_date`는 월만 알아 일이 01이다. 안내서가 전제한 법 시행일은 아직 노출하지 않는다.
- `slots`는 2번 `Slots.model_dump()`를 그대로. `null` = 모름 = 미정이고, `"unknown"`도 같은 뜻이다.
- **2번의 확장 슬롯(2026-11-18)을 1번도 읽는다**(검색 v3.2 / classify-v2.7, `kb/real/slot_compat.py`; 요청·응답 형식은 그대로): `storage`가 미정이면 `storage_location`·`ai_training`에서 채운다(`foreign` → foreign, `yes` → ai_training, `domestic`+`no` → domestic_no_train). `counterparty`가 `none`인데 `counterparty_name`이나 `counterparty_relation`(vendor·sub_vendor·seller·third_party)이 있으면 미정으로 본다(제공·위탁 후보를 버리지 않음). `counterparty_relation`이 `sub_vendor`이거나 질의에 재위탁 문구가 있으면 검색이 재위탁 핵심 조문 `PIPA:26:6`을 넣고, `vendor`·`sub_vendor`이면 위탁자 의무 항 `PIPA:26:2`·`PIPA:26:4`를 더 넣는다. 확장 슬롯이 없는 요청의 결과는 v3.1 / v2.6과 같다(재위탁 문구가 있는 질의만 `PIPA:26:6`이 추가된다).

### /classify 입력
- `evidences_with_labels`: `chunk_id`만 필수. 2번 라벨 키는 그대로 보내도 된다.
- **`is_valid: false`인 근거는 절대 인용되지 않는다**(LLM에게도 보이지 않는다). 전부 false면 근거 없음과 같다. `is_valid`가 없거나 null이면 인용 가능.
- 입력에 없는 chunk_id를 인용하면 1번이 지운다. 인용이 남지 않은 쟁점은 `insufficient`(`citation_not_in_evidence`)로 옮기고, 요구사항은 버린다. `cited_chunk_ids`는 항상 입력 집합의 부분집합이라고 믿어도 된다.
- `evidence_strength`는 남은 인용 근거의 source_type으로 다시 계산한다: strong = 법령 + (안내서|사례), moderate = 법령만 | 안내서 + 사례, weak = 사례나 QA만.

### /classify 결과 읽기 (3번)
- **쟁점(issues) = 이 요청으로 새로 수행하는 처리 활동**(정책 2026-11-13, `docs/human/07-classify-policy.md`). 이미 보유한 개인정보의 **원래 수집은 쟁점이 아니다**: `data_origin=our_member`이고 요청에 새 수집이 없으면 `collect_use` 확정 쟁점은 나오지 않는다(모델이 내면 1번이 지운다). `collect_use`가 나오는 경우는 (1) 요청이 개인정보를 **새로 모을 때**(응모 폼·가입 폼 등), (2) `purpose_relation` 분기가 3번에서 collect_use로 확정될 때뿐이다. 규칙이 추가하는 보장 쟁점(광고·재이용·국외 이전)도 같은 틀이고, 재이용 보장은 상대가 자기 목적으로 쓰는 제공(`counterparty_use=own_use`)에서는 걸리지 않는다.
- `type`이 있고 `branches: []` → 확정된 처리 유형.
- **`type: null` + `branches`** → **조건부**. `branches[i].if`는 `{슬롯: 값}` 하나이고, 그 값일 때 `type`이 된다. 분기 슬롯은 요청 slots에서 미정(null/"unknown")이던 것이다. 값이 정해지면 다시 `/classify`를 불러도 되고(같은 근거, 슬롯만 채움), 3번이 분기표로 직접 풀어도 된다.
- **`purpose_relation`** (당초 수집 목적과의 관련성: `covered` | `related` | `unrelated`)은 2번 슬롯에 없는 판정 내부 슬롯이라 **항상 분기로 남는다**. 3번이 사내 자료로 확정한다. (`purchase_history_ads` fixture)
- `insufficient_evidence`는 "KB에 근거가 없다/인용이 안 됐다"이지 **"판단 불가"가 아니다**. `insufficient[].reason`: `no_evidence`(근거 없음) | `citation_not_in_evidence`(쟁점이 입력 밖 근거를 인용). `status: ok`여도 `insufficient`에 모델이 부족하다고 본 주제가 올 수 있다(`saas_chatbot_overseas`).
- `decided_by`: `rule` = 판정표가 슬롯 값으로 정했거나 규칙이 추가·확정한 것, `llm` = 모델 판단(후보가 하나뿐이거나 질의 문구로 판단). 같은 쟁점을 다시 불러도 `rule`은 같은 답이 나오고 `llm`은 흔들릴 수 있다.
- `legal_requirements[].party`: `provider` = 데이터를 가진 쪽(우리, 법령의 "개인정보처리자"), `recipient` = 제공받는 자, `entruster`/`entrustee` = 위탁자/수탁자, `all` = "누구든지"(정보통신망법 제50조). `code`는 인용한 법령 조·항 키(예 `PIPA:22:1`)이고 없으면 null.
- `risk_factors`: `sensitive_data | recipient_own_purpose | no_ad_consent | bundled_consent | minor | regulated_sector`. 질의·슬롯에 근거가 있을 때만 붙는다.
- 3번 매핑 제안: 모든 쟁점이 확정이고 insufficient 없음 → 사내 규정 대조 후 가능/불가; `type: null` 분기가 있음 → 조건부(분기 슬롯을 사용자에게 묻거나 사내 자료로 확정); `status: insufficient_evidence` → 근거 부족(1번 재검색 또는 사내 자료)이지 판단 불가가 아님; 판단 불가는 3번이 사내 자료로도 못 정할 때만.

### 기타
- 모든 날짜는 ISO `YYYY-MM-DD`. 열거형 값은 `schemas/enums.py`(= `openapi.json`의 components) 그대로.
- `request_id`를 넣어 보내면 1번 로그(`{"event": "request", "request_id": …, "stages": {…}}`)와 맞출 수 있다.
- 오프라인 모드(`KB_MODE=dummy`)의 `text`는 `[DUMMY]`로 시작한다. 그 모드의 내용은 법적 판단에 쓰지 말 것.

## 5. 공유 fixture 사용법

`tests/fixtures/shared/{scenario}.{search,classify}.json`, 시나리오 4개: `card_co_unknown`(카드사, counterparty_use=unknown), `card_co_own_use`(같은 질의, own_use), `saas_chatbot_overseas`, `purchase_history_ads`. 실제 KB(검색 v3.2)와 실제 LLM 판정(classify-v2.7, gpt-4.1-mini)의 HTTP 응답 그대로다(2026-11-19 재생성). 광고 fixture에는 정책대로 원래 수집 `collect_use` 확정 쟁점이 없다(purpose_relation 분기 + 광고 보장만).

```json
{"scenario": "card_co_unknown", "gold_id": "SCN:counterparty_unknown", "endpoint": "POST /classify",
 "request": {…그대로 보내면 되는 요청 본문…}, "response": {…HTTP 응답 본문…},
 "generated": {"date": "2026-11-19", "kb_mode": "real", "search_version": "v3.2", "classify_version": "classify-v2.7",
               "classify_model": "gpt-4.1-mini", "embed_model": "text-embedding-3-small"}}
```
- 1번 서버 없이 개발할 때 `response`를 그대로 mock으로 돌려주면 된다(`request`와 짝이 맞는다). 스키마 검증: `from schemas import SearchResponse, ClassifyResponse` 후 `model_validate(f["response"])`.
- `*.search.json`은 slots 포함, `top_k_per_source: 3`(15건 + 보장된 핵심 조 1~5건; 광고 시나리오 20건). `*.classify.json`의 근거 id는 gold가 고른 것이라 /search 결과와 다르다(검색 결과를 그대로 판정에 넣는 엔드투엔드 평가는 `make eval-e2e`, 결과는 `docs/human/experiments.md`).
- 재생성: `make fixtures ONLINE=1`(유료: 임베딩 4회 + 판정 4회). 판정 프롬프트나 검색 기본값이 바뀌면 1번이 다시 만든다. `generated.classify_version`으로 어느 판인지 확인.
- `tests/test_shared_fixtures.py`가 스키마와 계약 불변식(인용 ⊆ 입력, type=null ↔ branches, 분기 슬롯은 미정 슬롯)을 검사한다.

## 6. 파트별 체크리스트

### 2번 (에이전트·슬롯·라벨링)
- [ ] `nodes.py`의 `search()`를 `POST /search` 호출로 바꾼다. 본문 = `{"query", "slots": slots.model_dump(), "top_k_per_source": 5}`(판정 입력용 권장값; slots는 꼭 넣는다 — v3는 slots로 핵심 조를 보장한다). 응답 순서를 유지한다(score로 재정렬하지 않는다). law·decree는 `top_k_per_source`를 넘을 수 있다.
- [ ] 개정 경고는 조 단위: 위 `article_of`/`amended_map`으로 `amended_date`를 모은다. `history`는 지금 1건뿐이라 쓰지 않아도 된다.
- [ ] 라벨링 결과를 `POST /classify`의 `evidences_with_labels`로 넘긴다. `chunk_id` + 라벨 키. 걸러낼 근거는 빼거나 `is_valid: false`로.
- [ ] `/classify` 응답의 `type: null` 쟁점이 있으면 `branches[].if`의 슬롯 키가 사용자에게 되물을 슬롯이다. `purpose_relation`은 2번 슬롯이 아니므로 그대로 3번에 넘긴다.
- [ ] 슬롯 키·값은 `kb/real/slot_glossary.py`가 2번 `common/schemas.py`·`agent/slot_config.py`를 읽기 전용으로 미러한다. 2번에서 바뀌면 1번에 알린다(판정표가 값 이름을 본다).
- [ ] 400(`INVALID_INPUT`)·404·502를 처리한다. 502는 재시도 가능.

### 3번 (사내 규정 대조·최종 판단)
- [ ] `ClassifyResult`를 `from schemas import ClassifyResult`로 받는다(Slots·LabeledEvidence는 1번에 없다).
- [ ] `issues[].type` 확정 → 사내 규정 대조. `type: null` + `branches` → 조건부: 분기 슬롯을 확정한 뒤 해당 `type`으로 대조. `purpose_relation`은 3번이 확정한다.
- [ ] `status: insufficient_evidence` → "근거 부족". 판단 불가와 구분한다.
- [ ] `legal_requirements`는 `party`별로 묶어 보여준다. `provider`가 우리 쪽이다.
- [ ] `cited_chunk_ids`로 원문이 필요하면 `GET /kb/chunks/{chunk_id}`(2번이 이미 받은 근거를 넘겨주면 호출 불필요).
- [ ] `decided_by: llm` 쟁점은 재호출 시 달라질 수 있으므로 저장해 둔 결과로 판단한다.

## 7. 각 파트 Claude Code에 붙여 넣을 프롬프트

### 2번 세션용
```
1번 파트(precheck-kb) 연동. 기준 문서는 precheck-kb/INTEGRATION.md와 precheck-kb/openapi.json이고, 스키마는 precheck-kb/schemas/다. 실제 응답 예시는 precheck-kb/tests/fixtures/shared/*.json(request/response 짝).
할 일:
1. nodes.py의 search()를 POST /search 호출로 교체. 본문 {"query", "slots": slots.model_dump(), "top_k_per_source": 5, "request_id"}. slots는 꼭 넣는다(검색 v3가 슬롯이 가리키는 처리 유형의 핵심 조를 할당량 뒤에 보장한다; 그래서 law·decree는 top_k를 넘을 수 있다). 응답 evidences 순서를 그대로 쓰고 score로 재정렬하지 않는다(순서=검색 순위, score=코사인).
2. 개정 경고는 조 단위. article_of(key) = ":".join(key.split(":")[:2])로 article_key를 조로 자르고 amended_date를 모은다. cited_articles는 이미 조 단위.
3. 라벨링 후 POST /classify를 부른다. evidences_with_labels는 [{"chunk_id", ...라벨}]이며 chunk_id만 필수. 제외할 근거는 빼거나 is_valid:false(절대 인용되지 않음).
4. 응답에서 type:null + branches 쟁점의 if 키가 되물을 슬롯이다. purpose_relation은 2번 슬롯이 아니니 3번에 그대로 넘긴다. insufficient_evidence는 근거 부족이지 판단 불가가 아니다.
5. 에러는 {"error":{"code","message","request_id"}} 한 형태. 400 INVALID_INPUT, 404 NOT_FOUND, 502 HTTP_ERROR(LLM 실패, 재시도 가능). 422 없음.
서버 없이 개발하려면 fixture의 response를 mock으로 쓰고, 스키마 검증은 from schemas import SearchResponse, ClassifyResponse. 서버: precheck-kb에서 make run(실제) 또는 KB_MODE=dummy uvicorn kb.main:app(오프라인, text가 [DUMMY]로 시작).
```

### 3번 세션용
```
1번 파트(precheck-kb)의 판정 결과를 받아 최종 판단을 만든다. 기준 문서는 precheck-kb/INTEGRATION.md 4절 "/classify 결과 읽기"와 precheck-kb/openapi.json, 모델은 from schemas import ClassifyResult. 실제 예시: precheck-kb/tests/fixtures/shared/*.classify.json의 response.
규칙:
- issues[].type이 있고 branches가 비면 확정 유형. type:null + branches는 조건부: branches[i].if = {슬롯: 값} 하나, 그 값이면 type. 한 쟁점의 branches에 여러 슬롯(counterparty_use와 storage)의 조건이 함께 올 수 있다. purpose_relation(covered|related|unrelated) 분기는 항상 남으니 3번이 사내 자료로 확정한다(decided_by rule로 규칙이 추가한 것일 수도 있다).
- status가 insufficient_evidence면 "근거 부족"(no_evidence | citation_not_in_evidence)이지 판단 불가가 아니다. status ok여도 insufficient에 주제가 올 수 있다.
- 1번은 가능/불가를 말하지 않는다. 매핑: 전부 확정 + insufficient 없음 → 사내 규정 대조 후 가능/불가; 분기 있음 → 조건부; insufficient_evidence → 근거 부족; 판단 불가는 사내 자료로도 못 정할 때만.
- legal_requirements[].party: provider=우리 쪽(개인정보처리자), recipient, entruster/entrustee, all=누구든지. code는 조·항 키(PIPA:22:1) 또는 null.
- decided_by rule=판정표·규칙, llm=모델(재호출 시 흔들릴 수 있음). cited_chunk_ids는 항상 입력 근거의 부분집합. 원문은 GET /kb/chunks/{chunk_id}.
- 날짜는 ISO, 열거형은 openapi.json components 그대로.
```
