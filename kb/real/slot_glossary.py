"""mirror of part 2 common/schemas.py + agent/slot_config.py, 2026-11-12

READ-ONLY MIRROR. Part 2 owns the slot schema (`Slots`, `ExtractedSlots`, `REQUIRED`, `QUESTIONS`); /classify receives
slots as a plain dict and this repo defines no Slots model (CLAUDE.md). This file only copies the keys, allowed values
and part 2's question labels as data so the classifier prompt and the decision table (classify_rules.yaml) can use
them. When part 2 changes their schema, update this copy — never extend it here. Changing it changes every prompt.

Undetermined = null (never stated / not answered after 3 asks) or "unknown" (the user picked 모름).
`purpose_relation` is NOT a part 2 slot: it is classify-internal (CLASSIFY_INTERNAL_SLOTS), never in the request,
so it is always undetermined and always branches (part 3 resolves it).
"""
from collections.abc import Mapping

# Slots: scalar keys → {value: part 2 question label}. "unknown" = 모름.
SLOT_VALUES: dict[str, dict[str, str]] = {
    "data_origin": {"our_member": "우리 회원 정보", "third_party": "타사에서 받은 정보", "unknown": "모름"},
    "counterparty": {"domestic_vendor": "국내 업체", "foreign_vendor": "해외 업체", "internal_dept": "사내 부서",
                     "none": "안 넘김", "unknown": "모름"},
    "counterparty_use": {"delegated_only": "맡긴 일만 함", "own_use": "자기 용도로도 씀", "unknown": "모름"},
    "purpose": {"service": "서비스 제공", "marketing": "마케팅", "event": "이벤트·경품", "analytics": "통계·분석",
                "legal": "법령 의무", "unknown": "모름"},
    "data_items": {"general": "이름·연락처 등 일반", "sensitive": "민감정보", "unique_id": "고유식별정보",
                   "financial": "결제·신용정보", "unknown": "모름"},
    "storage": {"domestic_no_train": "국내 보관·학습 안 함", "foreign": "해외 보관", "ai_training": "AI 학습에 사용",
                "unknown": "모름"},
}
# Slots: list keys → allowed items, with defaults as in Slots (issue_type [], law_area ["pipa"])
LIST_SLOT_VALUES: dict[str, tuple[str, ...]] = {
    "issue_type": ("제공/위탁", "마케팅", "민감정보", "국외·AI", "보관·파기"),
    "law_area": ("pipa", "network", "safety_notice"),
}
LIST_SLOT_DEFAULTS: dict[str, list[str]] = {"issue_type": [], "law_area": ["pipa"]}

# agent/slot_config.py REQUIRED: slots part 2 asks for, per issue_type
REQUIRED: dict[str, tuple[str, ...]] = {
    "제공/위탁": ("data_origin", "counterparty", "counterparty_use"),
    "마케팅": ("counterparty", "purpose"),
    "민감정보": ("data_items",),
    "국외·AI": ("counterparty", "storage"),
    "보관·파기": ("purpose", "data_items"),
}

# What a key means (our wording for the prompt, from part 2's questions)
SLOT_MEANING: dict[str, str] = {
    "data_origin": "개인정보의 출처",
    "counterparty": "개인정보를 넘기는 상대",
    "counterparty_use": "받는 상대가 그 정보를 쓰는 방식",
    "purpose": "이용 목적",
    "data_items": "개인정보 항목의 종류",
    "storage": "보관 위치·AI 학습 이용 여부",
}

# Not part 2's: classify-internal, never in the request → always undetermined → always branches
CLASSIFY_INTERNAL_SLOTS: dict[str, dict[str, str]] = {
    "purpose_relation": {"covered": "당초 수집 목적에 이미 포함", "related": "당초 목적과 합리적으로 관련(추가적 이용)",
                         "unrelated": "당초 목적과 관련 없음"},
}

# Part 2 free-text slots (names, details): no value list, so only their presence can be tested (rule `present_any`).
# Never rendered into the prompt.
FREE_TEXT_SLOTS: tuple[str, ...] = ("counterparty_name", "sub_vendor_name", "purpose_detail")

UNDETERMINED = frozenset({None, "", "unknown"})


def all_branch_slots() -> dict[str, dict[str, str]]:
    """Slots a branch or a decision rule may use: part 2 scalar slots + classify-internal ones."""
    return {**SLOT_VALUES, **CLASSIFY_INTERNAL_SLOTS}


def is_determined(slots: Mapping, key: str) -> bool:
    if key in CLASSIFY_INTERNAL_SLOTS:
        return False
    return slots.get(key) not in UNDETERMINED


def render() -> str:
    lines = [f"- {k}: {SLOT_MEANING[k]}. 값: " + "; ".join(f"{v} = {lab}" for v, lab in vals.items())
             for k, vals in SLOT_VALUES.items()]
    lines += [f"- {k}: 값 목록 {', '.join(v)}" for k, v in LIST_SLOT_VALUES.items()]
    lines += [f"- {k} (판정 내부 슬롯, 입력에 없음 — 항상 미정): " + "; ".join(f"{v} = {lab}" for v, lab in vals.items())
              for k, vals in CLASSIFY_INTERNAL_SLOTS.items()]
    lines.append('- 슬롯 값이 null이거나 "unknown"이면 미정이다(null = 언급 없음·답 없음, unknown = 사용자가 "모름" 선택).')
    return "\n".join(lines)
