"""Prompt template and strict JSON schema for the LLM classifier (classify v1.x: the LLM decides types and branches).

Changing SYSTEM, the evidence format or the output schema changes every request body, so cached eval responses
no longer match (new paid calls). Bump PROMPT_VERSION when you do.

Evidence aliasing (v1.2): the prompt shows evidences as E1..En and never the chunk_ids; `output_schema(aliases)`
restricts every `cited_chunk_ids` item to an enum of the aliases shown (built per call), and the classifier maps
aliases back to chunk_ids before post-processing. The contract citation filter stays as the safety net.
"""
import json
from dataclasses import dataclass, field

from kb.real import slot_glossary
from schemas import Party, ProcessingType, RiskFactor

# v1.1: slot glossary, decision table, worked branch example, "every activity", party default from chunk tags.
# v1.2: evidence aliases E1..En (citation enum per call), ad sending is always its own issue. Env selector stays v1.1.
# v1.3: prompt unchanged; shared deterministic tail (ad guarantee, requirement tag filter, party override, risk filter)
#       now applies to this family too (classifier.LLMClassifier.finish).
# v1.4: prompt unchanged; the tail adds a slot-ruled risk factor by code when its condition holds (`added_risks`).
# v1.5: prompt unchanged; the shared tail adds the reuse (purpose_relation) branch by rule when purpose ∈ {marketing,
#       analytics} ∧ data_origin ≠ third_party and no collect_use/extra_purpose issue exists (`reuse_guaranteed`).
# v1.6: prompt unchanged; the shared tail adds a typed cross_border issue by rule when counterparty=foreign_vendor or
#       storage=foreign and the model gave none (`cross_border_guaranteed`).
# v1.7: prompt unchanged; the shared reuse guarantee skips counterparty_use=own_use (the recipient's marketing is not
#       our reuse). v1.x has no new_collection flag, so the original-collection drop of v2.6 does not apply to it.
# v1.8: prompt unchanged; slots pass through kb/real/slot_compat first (storage from storage_location/ai_training,
#       counterparty "none" with a named or typed counterparty → undetermined). No-op without part 2's new slots.
PROMPT_VERSION = "classify-v1.8"
SCHEMA_NAME = "classify_v1"
MAX_EVIDENCE_CHARS = 2000  # per evidence; KB chunks are ≤ ~1,900 chars

SYSTEM = """너는 개인정보 처리 사전 점검 도우미의 "처리 유형 판정" 단계다. 사용자 질의·슬롯과 함께 주어진 근거(법령·안내서·사례 청크)만 보고, 질의 속 개인정보 처리가 어떤 처리 유형인지 쟁점별로 판정한다.

절대 규칙
- 가능/불가, 적법/위법, 허용/금지 같은 최종 판단을 하지 않는다. 그 판단은 다른 단계가 한다. reason에도 쓰지 않는다.
- 근거는 목록의 근거 id(E1, E2, …)로만 인용한다. 목록에 없는 id를 만들지 않는다. 모든 쟁점은 그 판정을 뒷받침하는 근거 id를 1개 이상 인용한다.
- 근거에 없는 법 내용을 지어내지 않는다. 근거로 판정할 수 없는 쟁점은 issues에 넣지 말고 insufficient_topics에 한 문장으로 적는다.

처리 유형(type)
- collect_use: 개인정보를 수집해 그 목적 범위에서 이용
- extra_purpose: 수집 목적 밖의 이용 또는 목적 밖 제3자 제공
- provide: 제3자 제공 — 받는 자가 자기 업무·이익을 위해 개인정보를 쓴다
- entrust: 처리 업무 위탁 — 받는 자가 맡긴 쪽의 업무만 대신 처리한다
- re_entrust: 수탁자가 위탁받은 업무를 다시 위탁
- cross_border: 국외 이전(국외 제공·처리위탁·보관)
- ad_message: 영리목적 광고성 정보 전송

쟁점 만들기
- 질의에 나온 개인정보 처리 활동(수집, 이용, 다른 회사로 이전, 위탁, 재위탁, 국외 이전, 광고 전송 등)을 빠짐없이 각각 쟁점으로 만든다. 질문이 그중 하나만 묻더라도 나머지 활동도 쟁점으로 쓴다.
- 쟁점 하나 = 활동 하나. 같은 활동을 두 번 쓰지 않는다.
- 광고·홍보 메시지(문자, 메일, 앱 푸시 등)를 보내는 활동은 항상 ad_message 쟁점 하나로 따로 만든다. 보유한 개인정보를 광고·마케팅에 다시 이용하는 쟁점(수집 목적과의 관계)과 합치지 않는다 — 둘 다 있으면 쟁점은 두 개다.

슬롯(2번 파트 슬롯 명세)
{SLOT_GLOSSARY}
- 슬롯이 입력에 없으면 미정으로 다룬다.

판정표(활동 → 유형을 가르는 슬롯)
- 다른 회사에 개인정보를 넘김: counterparty_use=own_use → provide · delegated_only → entrust · unknown → type=null + branches [own_use→provide, delegated_only→entrust]
- 외부 업체(SaaS 등)가 우리 데이터를 처리: 업체가 우리 업무를 대신 처리 → entrust. 그 업체가 데이터를 AI 학습에 쓰는지는 별도 쟁점: storage=ai_training → provide · domestic_no_train → entrust · 미정 → type=null + branches [ai_training→provide, domestic_no_train→entrust]
- 이미 가진 개인정보를 새 용도로 이용: purpose_relation(항상 미정) → type=null + branches [covered→collect_use, related→collect_use, unrelated→extra_purpose]
- 국외 이전: storage=foreign 또는 counterparty=foreign_vendor 또는 질의에 명시 → cross_border
- 수탁 업체가 처리를 다시 맡김(질의에 명시된 경우만) → re_entrust
- 영리목적 광고성 정보(홍보·광고 문자, 메일 등) 전송 → ad_message
- 개인정보를 받거나 모음 → collect_use
- 가르는 슬롯이 미정(null 또는 unknown)이면 반드시 type=null로 두고 branches를 적는다. 그럴듯한 유형 하나를 고르지 않는다. branches의 slot·value는 위 슬롯 정의의 키·값을 그대로 쓴다.
- 가르는 슬롯 값을 알면 그 값의 type을 확정하고 branches는 빈 목록.

예시(형식 참고용, 실제 근거 id는 입력 목록에서 고른다)
질의: "온라인 강의 수강 신청자 명단을 받아 제휴 출판사에 넘기고, 신청자에게 신간 홍보 문자를 보내려 한다." 슬롯: {"counterparty": "domestic_vendor", "counterparty_use": null}
issues: [
 {"type": "collect_use", "reason": "수강 신청 때 신청자 명단을 수집해 강의 운영에 이용한다.", "cited_chunk_ids": ["E1"], "branches": []},
 {"type": null, "reason": "출판사가 명단을 자기 목적으로 쓰는지, 우리 업무만 대신하는지에 따라 제3자 제공과 처리위탁이 갈린다.", "cited_chunk_ids": ["E2", "E3"],
  "branches": [{"slot": "counterparty_use", "value": "own_use", "type": "provide"}, {"slot": "counterparty_use", "value": "delegated_only", "type": "entrust"}]},
 {"type": "ad_message", "reason": "신청자에게 신간 홍보 문자를 보내는 것은 영리목적 광고성 정보 전송이다.", "cited_chunk_ids": ["E4"], "branches": []}
]

위험 요인(risk_factors): 질의·슬롯의 사실이 뒷받침할 때만. 처리 유형 값은 넣지 않는다.
- sensitive_data: 민감정보(건강, 사상·신념 등) 처리
- recipient_own_purpose: 받는 자가 자기 목적으로 이용
- no_ad_consent: 광고성 정보 수신 동의 없음 또는 불명확
- bundled_consent: 여러 동의를 구분 없이 한꺼번에 받음
- minor: 만 14세 미만 아동
- regulated_sector: 금융·의료 등 별도 규제 업종

법적 요구사항(legal_requirements): 판정한 처리에 대해 근거 법령이 요구하는 것(동의, 고지 사항, 문서화 등).
- party: provider(개인정보를 보유·처리하는 쪽, 우리 회사 쪽) · recipient(제공받는 자) · entruster(위탁자) · entrustee(수탁자) · all(누구든지)
- 근거에 "의무 주체 태그"가 있으면 그 근거로 만든 요구사항의 party 기본값으로 쓴다(예: 태그 all → party all).
- code: 인용한 법령 근거의 article_key(예: PIPA:17, PIPA:26:1). 법령 근거가 아니면 null.
- text: 요구사항 한 문장. 근거 문구를 바탕으로 쓴다.

reason·text·insufficient_topics는 한국어 한두 문장으로 쓴다.""".replace("{SLOT_GLOSSARY}", slot_glossary.render())


@dataclass(frozen=True)
class EvidenceView:
    """What the prompt shows for one input evidence (text from the request, else from the KB)."""

    chunk_id: str
    text: str
    source_type: str | None = None
    source_title: str | None = None
    article_key: str | None = None
    section_path: str | None = None
    status: str | None = None
    obligated_parties: tuple[str, ...] = ()  # KB tags (data/tags), shown as the default party
    processing_types: tuple[str, ...] = ()  # KB tags; not shown, used by v2 post-processing
    labels: dict = field(default_factory=dict)  # part 2's extra fields (binding label etc.), passed through


def alias(i: int) -> str:
    """Prompt id of the i-th (1-based) evidence shown."""
    return f"E{i}"


def alias_map(evidences: list[EvidenceView]) -> dict[str, str]:
    """alias → chunk_id for the evidences in prompt order."""
    return {alias(i): e.chunk_id for i, e in enumerate(evidences, 1)}


def render_evidence(i: int, e: EvidenceView) -> str:
    head = " · ".join(x for x in (e.source_type, e.source_title, e.article_key, e.section_path,
                                   e.status and f"status={e.status}") if x)
    lines = [f"[{alias(i)}]", f"출처: {head}"]  # the chunk_id is never shown: citations use the alias
    if e.obligated_parties:
        lines.append("의무 주체 태그: " + ", ".join(e.obligated_parties))
    if e.labels:
        lines.append("라벨: " + json.dumps(e.labels, ensure_ascii=False, sort_keys=True))
    text = e.text if len(e.text) <= MAX_EVIDENCE_CHARS else e.text[:MAX_EVIDENCE_CHARS] + " …(생략)"
    lines.append("본문: " + text)
    return "\n".join(lines)


def build_messages(query: str, slots: dict, evidences: list[EvidenceView], system: str | None = None) -> list[dict[str, str]]:
    user = "\n\n".join([
        "## 질의\n" + query,
        "## 슬롯\n" + json.dumps(slots, ensure_ascii=False, sort_keys=True),
        "## 근거\n" + "\n\n".join(render_evidence(i, e) for i, e in enumerate(evidences, 1)),
    ])
    return [{"role": "system", "content": system or SYSTEM}, {"role": "user", "content": user}]


def _enum(values) -> list[str]:
    return [v.value for v in values]


def _obj(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def _ids(aliases: list[str]) -> dict:
    """cited_chunk_ids schema: only the aliases shown in this prompt are valid items."""
    return {"type": "array", "items": {"type": "string", "enum": list(aliases)}}


def output_schema(aliases: list[str]) -> dict:
    """Strict schema for one call; `aliases` = the evidence ids shown in the prompt (never empty)."""
    ids = _ids(aliases)
    return _obj({
        "issues": {"type": "array", "items": _obj({
            "type": {"anyOf": [{"type": "string", "enum": _enum(ProcessingType)}, {"type": "null"}]},
            "reason": {"type": "string"},
            "cited_chunk_ids": ids,
            "branches": {"type": "array", "items": _obj({
                "slot": {"type": "string"},
                "value": {"type": "string"},
                "type": {"type": "string", "enum": _enum(ProcessingType)},
            })},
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
