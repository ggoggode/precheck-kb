# 제안 — 합의 전: 1번 결과·2번 슬롯을 3번 입력으로 바꾸는 표 (2026-11-14, 1번 작성)

2번(precheck-session)·3번(precheck-action)에 보내는 제안이다. **합의된 것이 아니다.** 1번이 세 저장소를 읽고 만든 변환표이고, 코드에 없는 해석은 모두 **추정**으로 표시했다. 기준은 `INTEGRATION.md` §4, `openapi.json`, 2번 `common/schemas.py`·`agent/slot_config.py`, 3번 `app/schemas/{common,inputs}.py`·`app/judgment/{engine,rules,evidence}.py`. 변환기를 어느 파트가 갖는지는 §7-1에서 정한다. 1번은 자기 응답 형식을 바꾸지 않는다(1번 유형 영문 enum, slots dict, chunk_id 불투명).

목차: 1 슬롯 변환 · 2 처리 유형↔쟁점 · 3 위험 요인 · 4 insufficient · 5 null→unknown · 6 근거 id vs article_key · 7 팀 결정 항목 6개 · 8 예시(card_co_unknown)

## 1. 슬롯 변환 (2번 `Slots` → 3번 `Slots`)

2번 스칼라 슬롯은 `None`과 `"unknown"`이 모두 미정이다. 3번은 enum 기본값 `unknown`. 아래 "→" 오른쪽 값은 3번 enum 문자열.

| 3번 필드 | 2번 원천 | 변환 | 표시 |
|---|---|---|---|
| `data_source` | `data_origin` | `our_member → 자체 고객`, `third_party → 고객사`, 미정 → `unknown` | `third_party → 고객사`는 **추정**(2번 "타사에서 받은 정보"와 3번 "고객사(위탁받은 정보)"가 같은 뜻인지 확인 필요) |
| `counterparty` | `counterparty` + `counterparty_use` | `domestic_vendor`·`foreign_vendor` + `delegated_only → 수탁사`; + `own_use → 제3자`; `counterparty_use` 미정 → `unknown`; `internal_dept`·`none` → `unknown` | 추정. 3번 `입점 판매자`·`수탁사의 하위 업체`는 2번에 원천 없음(§7-1) |
| `counterparty_name`, `sub_vendor_name` | 없음 | 2번이 질문 텍스트에서 뽑거나 되묻기. 없으면 `null` | 3번 위탁·재위탁·제3자 제공 룰이 `counterparty_name` 없으면 되묻기(`rules.py:91,137,176`) |
| `purpose` | `counterparty_use` | `delegated_only → 업무 대행`, `own_use → 자기 목적`, 미정 → `unknown` | 이름이 같은 2번 `purpose`(service·marketing·event·analytics·legal)는 **이 필드가 아니다**(아래 `purpose_detail`) |
| `purpose_detail` | `purpose` | 2번 enum 값의 질문 라벨을 넣는다: `service → 서비스 제공`, `marketing → 마케팅`, `event → 이벤트·경품`, `analytics → 통계·분석`, `legal → 법령 의무`(`kb/real/slot_glossary.py:20-21`의 라벨). 미정 → `null` | 추정. 3번은 `purpose_detail`을 자유 텍스트로 동의 범위와 비교한다(`rules.py:185-200`) |
| `data_items` | `data_items` | 라벨을 리스트 한 개로: `general → ["이름·연락처 등 일반"]`, `sensitive → ["민감정보"]`, `unique_id → ["고유식별정보"]`, `financial → ["결제·신용정보"]`, 미정 → `[]` | 추정 |
| `ai_training` | `storage` | `ai_training → 함`, `domestic_no_train → 안 함`, `foreign` → `unknown`, 미정 → `unknown` | 2번 `storage` 한 값이 3번 두 필드로 갈라진다(§7-1) |
| `storage_location` | `storage`, `counterparty` | `foreign → 해외`, `domestic_no_train → 국내`, `ai_training → unknown`; `storage` 미정이고 `counterparty = foreign_vendor`면 `해외` | 마지막 규칙은 **추정**(1번 판정표의 국외 이전 가드와 같은 조건, `classify_rules.yaml:34-38`) |
| `collection_channel` | 없음 | `null` | 3번은 광고성 정보 룰에서 없으면 되묻기(`rules.py:294`) |
| `our_role` | 없음 | 추정 규칙: `data_origin = our_member`이고 `counterparty_use = delegated_only → 위탁자`, `own_use → 제공자`; `data_origin = third_party → 수탁자`; 그 외 `unknown` | **추정**이며 2번에 슬롯을 추가하는 쪽이 안전(§7-1). 3번은 `unknown`이면 즉시 되묻기(`engine.py:58-59`) |

2번 `issue_type[]`·`law_area[]`는 3번에 자리가 없다. 1번 `/search`·`/classify`에는 그대로 넣는다.

## 2. 처리 유형 ↔ 3번 쟁점

| 1번 `issues[].type` | 3번 `Issue` | 비고 |
|---|---|---|
| `provide` | `제3자 제공` | |
| `entrust` | `위탁` | |
| `re_entrust` | `재위탁` | 1번은 질의에 재위탁·하위 수탁 등의 낱말이 있을 때만 낸다 |
| `cross_border` | `국외 이전` | |
| `ad_message` | `광고성 정보` | |
| `extra_purpose` | `목적 외 이용` | 3번 룰은 항상 판단 불가 + `purpose_detail` 되묻기(`rules.py:314-319`) |
| `collect_use` | (없음) | 쟁점은 넣지 않고 그 요구사항(`PIPA:15`·`PIPA:22:1` 등)만 `obligations`로. **추정** |
| (없음) | `AI 학습 활용` | 1번 유형이 아니다. 조건(추정): 분기 `{"storage": "ai_training"} → provide`가 있거나 확정 `provide`가 `storage = ai_training`에서 나왔거나(위험 `recipient_own_purpose` 동반), 슬롯 `storage = ai_training`. 3번은 위탁·재위탁 쟁점이 있고 `ai_training ≠ unknown`이면 스스로 파생하기도 한다(`engine.py:81-83`) |
| `type: null` + `branches` | (없음) | 확정 전에는 넣을 수 없다. 처리 방법은 §7-2 |

`legal_requirements[].text` → 3번 `obligations[]`(문자열). `party`·`code`·`cited_chunk_ids`는 버려지므로, 필요하면 `"[provider PIPA:17] …"`처럼 앞에 붙인다(추정).

## 3. 위험 요인

| 1번 `risk_factors[]` | 3번 `RiskFactor` | 비고 |
|---|---|---|
| `sensitive_data` | `민감정보` | 3번: 판단 불가 + 담당자 검토(`rules.py:332-336`) |
| `minor` | `만 14세 미만` | 같음 |
| `regulated_sector` | `특례 업종` | 같음 |
| `recipient_own_purpose` | (없음) | 쟁점 `제3자 제공` + `purpose = 자기 목적`으로 이미 표현됨. 버림(추정) |
| `no_ad_consent`, `bundled_consent` | (없음) | 3번 `warnings` 또는 `obligations` 문장으로(추정) |
| (없음) | `해외 보관` | 1번 쟁점 `cross_border` 또는 슬롯 `storage = foreign`에서 켠다(추정) |
| (없음) | `AI 학습`, `AI 활용` | 슬롯 `storage = ai_training`에서 `AI 학습`을 켠다(추정). `AI 활용`은 원천 없음 |
| (없음, `unique_id` 후보) | (없음) | 고유식별정보는 양쪽 enum에 없다. 2번 `data_items = unique_id`를 3번 `data_items`에 넣는 것으로 대신(§1) |

## 4. `insufficient` 변환 규칙

1번: `status: ok | insufficient_evidence`, `insufficient[]: {topic, reason: no_evidence | citation_not_in_evidence}`. 근거 부족 ≠ 판단 불가(`INTEGRATION.md` §4). `status: ok`이면서 `insufficient`에 주제가 올 수 있다.
3번: `classification.insufficient: list[str]`, 비어 있지 않으면 최종 판정을 판단 불가 이상으로 올린다(`engine.py:153-158`).

제안(추정):
- `status == "insufficient_evidence"` → 3번 `insufficient = [topic …]`, 쟁점 없음. 3번 결과는 판단 불가가 되는데, 사용자 메시지는 "근거 부족(재검색·사내 자료 필요)"로 구분해 보여 주면 좋다.
- `status == "ok"`이고 `insufficient`가 있음 → 3번 `insufficient`에는 넣지 않고 `warnings`(또는 질문 본문 끝)에 "1번이 근거를 찾지 못한 주제: …"로 붙인다. 넣으면 판정 가능한 건이 판단 불가로 바뀐다.
- 이 규칙을 3번이 받아들이지 않으면 §7-4.

## 5. `null` → `unknown`

- 1번·2번: `null`과 `"unknown"`은 둘 다 미정(`kb/domain.py:135`). 2번은 `None`만 되묻고 `"unknown"`(사용자가 "모름" 선택)은 답한 것으로 친다(`slot_config.py:73`).
- 3번: enum 필드는 `Optional`이 아니라서 `None`을 넣으면 검증 오류가 날 것(추정, 실행해 보지 않음). 자유 텍스트 필드(`*_name`, `purpose_detail`, `collection_channel`)만 `null` 허용.
- 규칙: 변환기는 모든 2번 미정 스칼라를 3번 `"unknown"`으로, 리스트 `data_items`는 `[]`로 보낸다. 2번 `"unknown"`(모름)과 `null`(안 물음/안 답함)의 차이는 3번에서 사라진다. 이 차이가 3번 되묻기에 필요하면 §7-1에서 같이 정한다.

## 6. 근거 id vs `article_key`

- 1번 `chunk_id`: `PIPA:26:6@v2026-09-11`, `PIPA:28-8:1@v2026-09-11`, `NETWORK_ACT:50@v2026-10-02`, `GUIDE_UNIFIED:6:j01a@v2025-07`, `PREC:2016do13263:s2`. **불투명 문자열, 파싱 금지**(버전이 바뀌면 id도 바뀜).
- 1번 `article_key`(법령·시행령 청크만): `PIPA:26:6`, `PIPA:28-8:1`, `NETWORK_ACT:50`. 조로 자르는 함수 `article_of("PIPA:26:1") == "PIPA:26"`(`INTEGRATION.md` §4, `kb/domain.py:75-77`).
- 1번 `/classify` 응답에서 조·항 키가 보이는 곳은 `legal_requirements[].code`만(예 `PIPA:22:1`). `issues[].cited_chunk_ids`에는 조 키가 없다.
- 3번 템플릿 id: `PIPA-26-6`, `PIPA-28-8-1`, `ICNA-50-1`(`evidence.py:11-23`), 문서 정규식 `PIPA|ICNA`-하이픈(`documents.py:21`). 지금은 1번 id와 교집합이 항상 비어 "인용하지 않은 조문" 경고가 쌓이고, 근거를 안 넘기면 템플릿 id를 검증 없이 쓴다(`evidence.py:73-74`).

제안(추정):
1. 3번 `CONDITION_EVIDENCE`의 키를 1번 `article_key` 표기로 바꾼다: `PIPA:26:6`, `PIPA:28-8:1`, `NETWORK_ACT:50`(ICNA → NETWORK_ACT).
2. 2번이 3번 `EvidenceWithLabel`에 `article_key`(1번 `/search` 응답 그대로)를 추가해 넘긴다. `chunk_id`는 표시·원문 조회용(`GET /kb/chunks/{chunk_id}`)으로만.
3. 3번은 `article_of(템플릿 키) ∈ {article_of(e.article_key)}`로 대조한다(조 단위). 항까지 맞춰야 하는 조건(`PIPA:26:6`의 재위탁 동의 등)은 항 키가 같은지도 본다.
4. 1번 `issues[]`에 조 키 목록을 더하는 것은 위 1~3으로 안 될 때만(§7-6).

## 7. 팀 결정이 필요한 항목 6개

각 항목에 선택지만 적고, 1번 의견은 한 줄.

**7-1. 슬롯 스키마 (A-1).** 3번 필수에 가까운 `our_role`·`counterparty_name`·`purpose_detail`과 `입점 판매자`·`하위 업체` 구분, `storage` 한 값 → 두 값.
- (a) 2번 `Slots`에 `our_role`, `counterparty_name`, `sub_vendor_name` 등을 추가하고 `storage`를 `storage_location`+`ai_training`으로 나눈다. 1번은 미러(`slot_glossary.py`) 갱신, 판정표는 홀드아웃-2 뒤에만 바꿀 수 있다.
- (b) 2번은 그대로 두고 변환기(§1)가 추정 규칙으로 채운다. 3번이 `our_role`·`counterparty_name`을 되물으면 2번이 그 질문을 그대로 전달한다.
- (c) 3번이 `our_role` unknown·`counterparty_name` 없음을 되묻기 대신 "판단 불가 + missing"으로 바꿔 요청이 한 번에 끝나게 한다.
- 1번 의견: (a) 이름 필드, (b) `our_role` 추정 규칙은 위험하므로 (a)에 포함.

**7-2. `type: null` + `branches` 소비 (A-3).**
- (a) 분기 슬롯이 2번 슬롯(`counterparty_use`·`storage`)이면 2번이 되묻고, 채운 뒤 같은 근거로 `/classify`를 다시 부른다(`decided_by: rule`, 결정적).
- (b) 변환기가 분기를 풀지 않고 두 유형(예 `제3자 제공`+`위탁`)을 모두 3번 쟁점에 넣어 3번이 더 심한 판정을 택한다(`most_severe`).
- (c) 3번이 사내 자료(위탁 계약의 목적·AI 학습 조항)로 분기를 정한다. 3번 `Classification`에 분기 구조를 추가해야 한다.
- 1번 의견: (a), 사용자가 "모름"이면 (c), 그래도 못 정하면 (b).

**7-3. `purpose_relation` 소유 (A-5).** 1번은 항상 분기(`covered | related | unrelated`)로 남긴다.
- (a) 3번이 `third_party_consent`·`marketing_consent` 조회로 세 값 중 하나를 정하고 `collect_use`(covered·related) 또는 `extra_purpose`(unrelated)로 룰을 돈다.
- (b) 지금처럼 3번 `목적 외 이용` 룰이 항상 판단 불가 + `purpose_detail` 되묻기(담당자 판단).
- (c) 2번이 사용자에게 "당초 수집 목적에 포함되나요?"를 되물어 슬롯처럼 채운다(1번은 그 값을 쓰지 않고 분기로만 남기므로 변환기가 푼다).
- 1번 의견: (a).

**7-4. `insufficient` 해석 (A-6).**
- (a) §4 제안대로 변환기가 `status`에 따라 `insufficient`와 `warnings`로 나눈다.
- (b) 3번 `Classification`에 `status`를 추가해 3번이 "근거 부족"을 판단 불가와 다른 결과로 낸다.
- (c) 지금처럼 `insufficient`가 있으면 전부 판단 불가.
- 1번 의견: (a), 가능하면 (b).

**7-5. 3번 "AI 학습 활용" vs 1번 provide + recipient_own_purpose (A-8).** 1번은 `storage = ai_training`을 "상대가 자기 목적으로 쓰는 제공"으로 본다. 3번은 위탁 계약의 `ai_training_allowed`로 가능/조건부/불가를 정한다.
- (a) 변환기가 `storage = ai_training`일 때 1번 `provide`를 3번 `제3자 제공`으로 보내지 않고 `위탁` + `AI 학습 활용` + `ai_training = 함`으로 보낸다(3번 룰과 맞음).
- (b) 1번 `provide`를 그대로 `제3자 제공`으로 보내고, `AI 학습 활용`은 슬롯으로만 켠다(3번 제3자 제공 룰이 `counterparty_name`·동의 범위를 본다).
- (c) 3번이 `AI 학습 활용` 룰을 "제3자 제공의 한 경우"로 재정의한다.
- 1번 의견: (a). 1번은 `AI 학습`을 처리 유형으로 추가하지 않는다.

**7-6. 근거 id 기준 (A-9).**
- (a) §6 제안: 3번 템플릿을 `article_key` 표기로, 2번이 `article_key`를 넘기고, 3번이 조 단위로 대조.
- (b) 3번이 1번 `chunk_id`에서 `@v…`와 part를 떼어 쓴다(1번 계약 위반: id 파싱 금지).
- (c) 1번이 `issues[]`에 `cited_articles[]`(조 키)를 추가한다(계약 변경, fixture 재생성).
- 1번 의견: (a).

## 8. 예시 — `card_co_unknown`: 1번 응답 → 3번 입력

출처 `tests/fixtures/shared/card_co_unknown.classify.json`(classify-v2.6, 2026-11-13). 질의: 제휴 카드사와 공동 경품 이벤트, 응모자 정보를 카드사에 넘기고 홍보 문자 발송.

2번 slots(요청 그대로):
```json
{"issue_type": ["제공/위탁", "마케팅"], "data_origin": null, "counterparty": "domestic_vendor",
 "counterparty_use": "unknown", "purpose": "event", "data_items": null, "storage": null, "law_area": ["pipa", "network"]}
```

1번 응답(요약): `status: ok`; issues `collect_use`(llm, `PIPA:15`), **`type: null` 분기** `{counterparty_use: own_use} → provide`, `{counterparty_use: delegated_only} → entrust`(rule, 인용 `PIPA:17`·안내서 2건·판례), `ad_message`(llm, `NETWORK_ACT:50`); `risk_factors: []`; `legal_requirements` code `PIPA:15`, `PIPA:17`, `PIPA:22:1`(provider), `NETWORK_ACT:50`(all); `insufficient: []`.

§1~§5를 그대로 적용한 3번 `JudgeRequest`(모든 변환은 추정):
```json
{
  "session_id": "fixture-card_co_unknown",
  "question": "제휴 카드사와 공동 경품 이벤트를 열어 응모자 정보를 받고, 응모자에게 이벤트 홍보 문자를 보내려 한다. 응모자 정보를 카드사에 넘겨도 되나?",
  "slots": {
    "our_role": "unknown",
    "data_source": "unknown",
    "counterparty": "unknown",
    "counterparty_name": null,
    "sub_vendor_name": null,
    "purpose": "unknown",
    "purpose_detail": "이벤트·경품",
    "data_items": [],
    "ai_training": "unknown",
    "storage_location": "unknown",
    "collection_channel": null
  },
  "classification": {
    "issues": ["광고성 정보"],
    "risk_factors": [],
    "obligations": [
      "[provider PIPA:15] 개인정보를 수집할 때는 정보주체의 동의를 받거나 법적 근거가 있어야 하며, 수집 목적 등을 알려야 한다.",
      "[provider PIPA:17] 개인정보를 제3자에게 제공할 때는 정보주체의 동의를 받거나 법적 근거가 있어야 하며, 제공받는 자와 이용 목적 등을 알려야 한다.",
      "[provider PIPA:22:1] 개인정보 처리에 관한 동의는 각각의 동의 사항을 구분하여 명확하게 받아야 한다.",
      "[all NETWORK_ACT:50] 영리목적 광고성 정보 전송 시 수신자의 명시적인 사전 동의를 받아야 한다."
    ],
    "insufficient": []
  },
  "evidences": [
    {"chunk_id": "PIPA:17@v2026-09-11", "article_key": "PIPA:17", "title": "개인정보 보호법 제17조", "text": "…", "binding": "의무", "timing_warning": null},
    {"chunk_id": "NETWORK_ACT:50@v2026-10-02", "article_key": "NETWORK_ACT:50", "title": "정보통신망법 제50조", "text": "…", "binding": "의무", "timing_warning": null},
    {"chunk_id": "GUIDE_UNIFIED:2-3:p06@v2025-07", "article_key": null, "title": "개인정보 처리 통합 안내서", "text": "…", "binding": "권고", "timing_warning": null},
    {"chunk_id": "PREC:2016do13263:s2", "article_key": null, "title": "대법원 2016도13263", "text": "…", "binding": "참고", "timing_warning": "이 사례(2017-04-07) 이후 PIPA:17 개정됨, 재확인 필요"}
  ]
}
```
- `issues`에 `제3자 제공`/`위탁`이 **없다**: `counterparty_use`가 미정이라 1번이 분기로 남겼고, 변환기는 분기를 풀지 못한다(§7-2). `collect_use`는 3번 쟁점이 없어 요구사항만 남겼다(§2).
- `article_key`는 3번 `EvidenceWithLabel`에 아직 없는 필드다(§6 제안 2). `binding`은 2번 `mandatory→의무, recommended→권고, reference→참고`로 바꿨다(추정).
- 이 입력을 3번에 넣으면 `our_role = unknown`이라 **즉시 `need_info`**("우리 회사가 위탁자인지 수탁자인지", `engine.py:58-59`)로 끝난다. 쟁점 룰까지 가지 못한다.

같은 질의에서 2번이 `counterparty_use`를 되물어 `own_use`를 받고 `/classify`를 다시 부른 경우(`card_co_own_use.classify.json`): 1번 두 번째 쟁점이 `provide`(rule)로 확정되고 `risk_factors: ["recipient_own_purpose"]`. 변환(추정): `issues: ["제3자 제공", "광고성 정보"]`, `risk_factors: []`(`recipient_own_purpose`는 버림, §3), slots `our_role: 제공자`, `counterparty: 제3자`, `purpose: 자기 목적`, `data_source`는 `data_origin`이 여전히 null이면 `unknown`. 3번은 그래도 `counterparty_name`(카드사 이름)이 없어 되묻기(`rules.py:176-178`)로 끝난다 → §7-1.
