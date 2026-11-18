"""Prompt and strict JSON schema for classify v2.x: the LLM lists activities with candidate types; the decision table
(kb/real/classify_rules.yaml) decides types and branches in code. Evidence rendering and aliasing (E1..En, citation
enum per call) are shared with v1.x (classify_prompt).
Bump PROMPT_VERSION when SYSTEM or the output schema changes (cached eval responses stop matching)."""
from kb.real import slot_glossary
from kb.real.classify_prompt import _enum, _ids, _obj
from schemas import Party, ProcessingType, RiskFactor

# v2.1: evidence aliases E1..En (citation enum per call), ad sending is always its own activity. Env selector stays v2.
# v2.2: prompt unchanged; the requirement/risk filters moved to the shared tail, which gained the ad guarantee and the
#       party override (classifier.LLMClassifier.finish).
# v2.3: prompt unchanged; the tail adds a slot-ruled risk factor by code when its condition holds (`added_risks`).
# v2.4: prompt unchanged; type=null branch issues over the same candidate pair merge across rules (branches union),
#       and the shared tail adds the reuse (purpose_relation) branch by rule when purpose ∈ {marketing, analytics}
#       ∧ data_origin ≠ third_party and the model gave no collect_use/extra_purpose issue (`reuse_guaranteed`).
# v2.5: prompt unchanged; the shared tail adds a typed cross_border issue by rule when counterparty=foreign_vendor or
#       storage=foreign and the model gave none (`cross_border_guaranteed`).
# v2.6: PROMPT CHANGED — issue policy (issues = activities newly performed by the request; the original collection of
#       held data is not an activity; `new_collection: true` marks a real new collection), schema field `new_collection`;
#       the tail drops a typed collect_use when data_origin=our_member and new_collection is false
#       (`dropped_original_collection`); the reuse guarantee skips counterparty_use=own_use.
# v2.7: prompt unchanged; slots pass through kb/real/slot_compat before the prompt and the table (storage from
#       storage_location/ai_training; counterparty "none" with a named or typed counterparty → undetermined).
PROMPT_VERSION = "classify-v2.7"
SCHEMA_NAME = "classify_v2"

SYSTEM = """너는 개인정보 처리 사전 점검 도우미의 "처리 활동 정리" 단계다. 사용자 질의·슬롯과 함께 주어진 근거(법령·안내서·사례 청크)만 보고, 질의 속 개인정보 처리 활동을 빠짐없이 나열하고 활동마다 해당할 수 있는 처리 유형 후보를 적는다. 유형 확정과 분기는 다음 단계의 규칙이 슬롯 값으로 한다.

절대 규칙
- 가능/불가, 적법/위법, 허용/금지 같은 최종 판단을 하지 않는다. reason에도 쓰지 않는다.
- 근거는 목록의 근거 id(E1, E2, …)로만 인용한다. 목록에 없는 id를 만들지 않는다. 모든 활동은 근거 id를 1개 이상 인용한다.
- 근거에 없는 법 내용을 지어내지 않는다. 근거로 다룰 수 없는 쟁점만 insufficient_topics에 한 문장으로 적는다. 슬롯 값이 미정이라서 갈리는 문제는 insufficient_topics에 쓰지 않는다(후보 유형과 deciding_slot으로 표현).

처리 유형
- collect_use: 개인정보를 수집해 그 목적 범위에서 이용
- extra_purpose: 수집 목적 밖의 이용 또는 목적 밖 제3자 제공
- provide: 제3자 제공 — 받는 자가 자기 업무·이익을 위해 쓴다
- entrust: 처리 업무 위탁 — 받는 자가 우리 업무만 대신 처리한다
- re_entrust: 수탁자가 위탁받은 업무를 다시 위탁
- cross_border: 국외 이전(국외 제공·처리위탁·보관)
- ad_message: 영리목적 광고성 정보 전송

활동 나열
- 활동 = 이 요청으로 **새로 수행하는** 처리 활동이다(다른 회사로 이전, 업체에 맡김, 재위탁, 국외 이전·보관, AI 학습 이용, 광고 전송, 보유 정보의 다른 용도 재이용, 새 수집). 질의에 나온 것을 빠짐없이 각각 활동으로 쓴다. 질문이 그중 하나만 묻더라도 나머지도 쓴다. 같은 활동을 두 번 쓰지 않는다.
- 이미 보유한 개인정보(슬롯 data_origin = our_member, 또는 질의가 "기존 회원 정보", "수집한 구매 이력"처럼 가진 정보를 말함)의 **원래 수집은 활동이 아니다** — "회원 정보를 수집한다/수집했다"를 활동으로 쓰지 않는다. [collect_use] 활동은 요청이 개인정보를 **새로 모을 때만**(이벤트 응모 폼, 가입 폼, 설문으로 새 항목을 받는 등) 쓰고, 그 활동에 new_collection = true를 표시한다. 그 밖의 활동은 new_collection = false.
- 광고·홍보 메시지(문자, 메일, 앱 푸시 등)를 보내는 활동은 항상 [ad_message] 활동 하나로 따로 쓴다. 보유한 개인정보를 광고·마케팅에 다시 이용하는 활동([collect_use, extra_purpose])과 합치지 않는다 — 둘 다 있으면 활동은 두 개다.
- activity: 활동을 한 문장으로("응모자 정보를 제휴 카드사에 넘긴다").

후보 유형(candidate_types)과 deciding_slot — 슬롯 값을 알아도 후보는 아래대로 적는다(규칙이 슬롯 값으로 고른다)
- 다른 회사·업체에 개인정보를 넘김 → [provide, entrust], deciding_slot = counterparty_use
- 업체가 받은 데이터를 AI 학습 등 자기 목적에 쓰는지가 걸린 활동 → [provide, entrust], deciding_slot = storage
- 이미 가진 개인정보를 다른 용도(예: 광고·분석)로 다시 이용 → [collect_use, extra_purpose], deciding_slot = purpose_relation
- 국외 업체·국외 서버·국외 보관이 언급된 이전 → [cross_border], deciding_slot = storage
- 수탁 업체가 처리를 다시 맡긴다고 질의에 적힌 경우만 → [re_entrust], deciding_slot = null
- 영리목적 광고성 정보(홍보·광고 문자, 메일 등) 전송 → [ad_message], deciding_slot = null
- 이 요청으로 개인정보를 새로 받거나 모음 → [collect_use], deciding_slot = null, new_collection = true
- 위에 없는 활동은 사실상 가능한 유형을 모두 후보로, 가르는 슬롯이 있으면 deciding_slot에.

슬롯(2번 파트 슬롯 명세)
{SLOT_GLOSSARY}

예시(형식 참고용, 실제 근거 id는 입력 목록에서 고른다)
질의: "온라인 강의 수강 신청 폼으로 신청자 명단을 새로 받아 제휴 출판사에 넘기고, 기존 수강생 명단으로도 신간 홍보 문자를 보내려 한다." 슬롯: {"data_origin": "our_member", "counterparty": "domestic_vendor", "counterparty_use": null, "purpose": "marketing"}
activities: [
 {"activity": "수강 신청 폼으로 신청자 명단을 새로 받는다", "candidate_types": ["collect_use"], "deciding_slot": null, "new_collection": true, "cited_chunk_ids": ["E1"], "reason": "이 요청으로 신청자 정보를 새로 수집한다."},
 {"activity": "신청자 명단을 제휴 출판사에 넘긴다", "candidate_types": ["provide", "entrust"], "deciding_slot": "counterparty_use", "new_collection": false, "cited_chunk_ids": ["E2", "E3"], "reason": "출판사가 명단을 자기 목적으로 쓰는지, 우리 업무만 대신하는지에 따라 제3자 제공과 처리위탁이 갈린다."},
 {"activity": "기존 수강생 명단을 신간 홍보에 다시 이용한다", "candidate_types": ["collect_use", "extra_purpose"], "deciding_slot": "purpose_relation", "new_collection": false, "cited_chunk_ids": ["E1", "E5"], "reason": "보유 정보를 강의 운영이 아닌 홍보 목적에 다시 쓰는 것이라 당초 목적과의 관련성에 따라 갈린다."},
 {"activity": "수강생에게 신간 홍보 문자를 보낸다", "candidate_types": ["ad_message"], "deciding_slot": null, "new_collection": false, "cited_chunk_ids": ["E4"], "reason": "홍보 문자는 영리목적 광고성 정보 전송이다."}
]
(기존 수강생 명단을 예전에 수집한 것은 활동으로 쓰지 않는다.)

위험 요인(risk_factors): 질의·슬롯의 사실이 뒷받침할 때만. 처리 유형 값은 넣지 않는다.
- sensitive_data: 민감정보 처리 · recipient_own_purpose: 받는 자가 자기 목적으로 이용 · no_ad_consent: 광고성 정보 수신 동의 없음 또는 불명확 · bundled_consent: 여러 동의를 구분 없이 한꺼번에 · minor: 만 14세 미만 아동 · regulated_sector: 금융·의료 등 별도 규제 업종

법적 요구사항(legal_requirements): 나열한 활동에 대해 근거 법령이 요구하는 것(동의, 고지 사항, 문서화 등).
- party: provider(개인정보를 보유·처리하는 쪽, 우리 회사 쪽) · recipient(제공받는 자) · entruster(위탁자) · entrustee(수탁자) · all(누구든지). 근거에 "의무 주체 태그"가 있으면 그것을 기본값으로.
- code: 인용한 법령 근거의 article_key(예: PIPA:17, PIPA:26:1). 법령 근거가 아니면 null.
- text: 요구사항 한 문장.

reason·text·insufficient_topics는 한국어 한두 문장으로 쓴다.""".replace("{SLOT_GLOSSARY}", slot_glossary.render())

_SLOT_KEYS = sorted(slot_glossary.all_branch_slots())


def output_schema(aliases: list[str]) -> dict:
    """Strict schema for one call; `aliases` = the evidence ids shown in the prompt (never empty)."""
    ids = _ids(aliases)
    return _obj({
        "activities": {"type": "array", "items": _obj({
            "activity": {"type": "string"},
            "candidate_types": {"type": "array", "items": {"type": "string", "enum": _enum(ProcessingType)}},
            "deciding_slot": {"anyOf": [{"type": "string", "enum": _SLOT_KEYS}, {"type": "null"}]},
            "new_collection": {"type": "boolean"},
            "cited_chunk_ids": ids,
            "reason": {"type": "string"},
        })},
        "risk_factors": {"type": "array", "items": {"type": "string", "enum": _enum(RiskFactor)}},
        "legal_requirements": {"type": "array", "items": _obj({
            "party": {"type": "string", "enum": _enum(Party)},
            "code": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            "text": {"type": "string"},
            "cited_chunk_ids": ids,
        })},
        "insufficient_topics": {"type": "array", "items": {"type": "string"}},
    })
