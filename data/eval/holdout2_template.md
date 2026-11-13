# 홀드아웃-2 시나리오 작성 틀 (팀원용, 2026-11-13)

목적: 판정(`/classify`)을 **튜닝에 쓰지 않은** 문항으로 한 번만 측정한다. 작성자는 아래 틀대로 문항을 적고, 1번 파트가 `data/eval/classify_holdout2.jsonl`로 옮겨 **한 번만** 실행한다(실행 뒤에는 gold를 고치지 않고, 그 파일은 더 이상 홀드아웃이 아니다). 개발 문항(`classify_gold.jsonl`)·홀드아웃-1(`classify_holdout.jsonl`)과 같은 사례·같은 질의 꼴은 피한다.

## 정책 요약 (전체: `docs/human/07-classify-policy.md`)
- 쟁점(issues) = **이 요청으로 새로 수행하는** 처리 활동(제공·위탁·재위탁·국외 이전·광고 전송·보유 정보의 재이용·새 수집).
- 이미 보유한 개인정보의 **원래 수집은 쟁점이 아니다**. `collect_use`는 (1) 요청이 개인정보를 **새로 모을 때**(응모 폼·가입 폼·설문 새 항목) 또는 (2) `purpose_relation` 분기가 collect_use로 확정될 때만.
- 미정 슬롯(null/"unknown")은 `type: null` + `branches`로 남는다. `purpose_relation`(당초 목적과의 관련성)은 항상 분기.
- 규칙이 보장하는 쟁점: 광고 전송(마케팅 issue_type/purpose/광고 문구), 재이용(purpose 마케팅·분석 ∧ 우리 데이터 ∧ counterparty_use ≠ own_use), 국외 이전(해외 업체 또는 해외 보관).

## 문항 하나에 적을 것
| 필드 | 설명 | 값 범위 |
|---|---|---|
| 요청 문장 | 사용자가 실제로 물을 한두 문장(한국어). 묻는 활동 외에 같이 일어나는 활동도 문장에 드러나게 | 자유 |
| slots | 2번 Slots 모양 그대로. **미지정은 null**, `issue_type`은 목록(없으면 `[]`), `law_area`는 기본 `["pipa"]` | issue_type: 제공/위탁 · 마케팅 · 민감정보 · 국외·AI · 보관·파기 / data_origin: our_member · third_party · unknown / counterparty: domestic_vendor · foreign_vendor · internal_dept · none · unknown / counterparty_use: delegated_only · own_use · unknown / purpose: service · marketing · event · analytics · legal · unknown / data_items: general · sensitive · unique_id · financial · unknown / storage: domestic_no_train · foreign · ai_training · unknown |
| core 유형 | **반드시** 확정으로 나와야 하는 처리 유형 | collect_use · extra_purpose · provide · entrust · re_entrust · cross_border · ad_message |
| secondary 유형 | 나와도 **되는** 유형(없으면 비움) | 같음 |
| forbidden 유형 | 확정으로 **나오면 안 되는** 유형 | 같음 |
| 분기 슬롯 | 미정이라 분기로 남아야 하는 슬롯 하나와 값→유형(없으면 "없음"). 같은 쟁점에 함께 있어도 되는 다른 슬롯(allowed), 있어도 되는 추가 분기 슬롯(secondary) | counterparty_use · storage · purpose_relation |
| 필수 요구사항 | 꼭 나와야 하는 법령 조(조 키) + 의무 주체(선택) | 예 PIPA:17 provider, PIPA:26 entruster, PIPA:28-8 provider, NETWORK_ACT:50 all |
| 위험 요인(선택) | 꼭 있어야/없어야 하는 것 | sensitive_data · recipient_own_purpose · no_ad_consent · bundled_consent · minor · regulated_sector |
| 메모 | 왜 그렇게 기대하는지 한 줄 | 자유 |

## 채운 예시 (개발·홀드아웃-1에 없는 사례)
- 요청 문장: "오프라인 매장 추첨 이벤트 응모 폼으로 이름과 휴대전화 번호를 새로 받고, 당첨자에게 결과를 문자로 알리려 한다. 응모자 정보는 이벤트 끝나면 쓰지 않는다."
- slots: `{"issue_type": ["마케팅"], "data_origin": null, "counterparty": "none", "counterparty_use": null, "purpose": "event", "data_items": "general", "storage": null, "law_area": ["pipa", "network"]}`
- core 유형: collect_use(새 수집) · secondary: 없음 · forbidden: provide, entrust, ad_message(당첨 안내는 광고가 아님 — 모델이 광고로 보면 실패하도록 둔다)
- 분기 슬롯: 없음
- 필수 요구사항: PIPA:15 provider
- 위험 요인: 없음
- 메모: 응모 폼 = 새 수집이라 collect_use가 core. 안 넘기므로(counterparty none) 제공·위탁 금지.

## jsonl로 옮길 때 (1번 파트가 함)
```json
{"id": "HOLD2:…", "query": "…", "slots": {…}, "expect": {"status": "ok", "types_core": [...], "types_secondary": [...], "types_forbidden": [...], "branch": null 또는 {"slot": "...", "values": {"값": "유형"}, "allowed_slots": [...], "secondary_slots": [...]}, "risk_required": [...], "risk_forbidden": [...], "requirements": [{"article": "PIPA:15", "party": "provider"}]}, "note": "…"}
```
실행: `scripts/eval_e2e.py --online --no-cache --runs 3 --k 3 --max-per-article 1 --core-first --gold data/eval/classify_holdout2.jsonl --label holdout2-…` (유료, 문항 수 × 3회 × ≈ $0.005).
