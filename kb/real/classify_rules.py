"""Loads and validates the classify v2 decision table (kb/real/classify_rules.yaml). Invalid table → ValueError
at load (server startup in llm v2 mode). The table lives under kb/ because the runtime image ships only kb/ and schemas/."""
from dataclasses import dataclass
from pathlib import Path

import yaml

from kb.real import slot_glossary
from schemas import ProcessingType, RiskFactor

RULES_PATH = Path(__file__).with_name("classify_rules.yaml")


@dataclass(frozen=True)
class Rule:
    id: str
    candidates: frozenset[ProcessingType]
    slot: str
    map: dict[str, ProcessingType]
    always_branch: bool = False
    topic_keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class Guard:
    id: str
    types: frozenset[ProcessingType]
    keep_if_any: dict[str, frozenset[str]]
    drop_if_any: dict[str, frozenset[str]]
    branch_slot: str | None = None
    branch_value: str | None = None


@dataclass(frozen=True)
class TextOnly:
    id: str
    type: ProcessingType
    query_contains_any: tuple[str, ...]


@dataclass(frozen=True)
class AdGuarantee:
    """Shared tail: when triggered, an ad_message issue must exist (added by rule if the model gave none)."""

    issue_type_any: frozenset[str]
    purpose_any: frozenset[str]
    query_contains_any: tuple[str, ...]

    def triggered(self, query: str, slots: dict) -> bool:
        issue_types = slots.get("issue_type") or []
        return bool(set(issue_types if isinstance(issue_types, list) else []) & self.issue_type_any) \
            or slots.get("purpose") in self.purpose_any \
            or any(p in query for p in self.query_contains_any)


@dataclass(frozen=True)
class ReuseGuarantee:
    """Shared tail (v2.4 / v1.5): when triggered, the reuse question must be on the table — a branch on the rule's slot
    (purpose_relation always branches) or a typed issue of one of `satisfied_by_types` (extra_purpose: the model
    already called it out-of-purpose). Nothing of the kind → the rule's branch issue is added by rule. A typed
    collect_use alone does NOT satisfy it: that is the original collection, not the reuse (e2e 2026-11-13)."""

    purpose_any: frozenset[str]
    data_origin_not: frozenset[str]
    rule: Rule
    satisfied_by_types: frozenset[ProcessingType]
    counterparty_use_not: frozenset[str] = frozenset()  # v2.6 / v1.7: own_use provision is the recipient's marketing

    def triggered(self, slots: dict) -> bool:
        return slots.get("purpose") in self.purpose_any and slots.get("data_origin") not in self.data_origin_not \
            and slots.get("counterparty_use") not in self.counterparty_use_not

    def satisfied(self, issues) -> bool:
        return any(self.rule.slot in b.if_ for i in issues for b in i.branches) or \
            any(i.type in self.satisfied_by_types for i in issues)


@dataclass(frozen=True)
class TypeGuarantee:
    """Shared tail (v2.5 / v1.6, `cross_border_guarantee`; `re_entrust_guarantee`): when any listed slot
    holds one of its values, or any `present_any` free-text slot is filled, a typed issue of `type` must exist; the
    model omitted it → added by rule citing the input evidences tagged `type`."""

    type: ProcessingType
    slot_any: dict[str, frozenset[str]]
    present_any: tuple[str, ...] = ()

    def triggered(self, slots: dict) -> bool:
        return any(slots.get(slot) in vals for slot, vals in self.slot_any.items()) or \
            any(str(slots.get(slot) or "").strip() for slot in self.present_any)

    def satisfied(self, issues) -> bool:
        return any(i.type == self.type for i in issues)


@dataclass(frozen=True)
class RuleTable:
    rules: tuple[Rule, ...]
    guards: tuple[Guard, ...]
    text_only: tuple[TextOnly, ...]
    risk_requires_any: dict[RiskFactor, dict[str, frozenset[str]]]
    ad_guarantee: AdGuarantee | None = None
    reuse_guarantee: ReuseGuarantee | None = None
    cross_border_guarantee: TypeGuarantee | None = None
    re_entrust_guarantee: TypeGuarantee | None = None

    def rules_for(self, candidates: frozenset[ProcessingType]) -> list[Rule]:
        return [r for r in self.rules if r.candidates == candidates]


def _check_slot(where: str, slot: str, values) -> None:
    allowed = slot_glossary.all_branch_slots()
    if slot not in allowed:
        raise ValueError(f"{where}: unknown slot {slot!r}")
    bad = [v for v in values if v not in allowed[slot]]
    if bad:
        raise ValueError(f"{where}: slot {slot} has no value(s) {bad}")


def _conds(where: str, d: dict | None) -> dict[str, frozenset[str]]:
    out = {}
    for slot, vals in (d or {}).items():
        _check_slot(where, slot, vals)
        out[slot] = frozenset(vals)
    return out


def _types(where: str, vals) -> frozenset[ProcessingType]:
    try:
        return frozenset(ProcessingType(v) for v in vals)
    except ValueError as e:
        raise ValueError(f"{where}: {e}") from e


def load(path: Path = RULES_PATH) -> RuleTable:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rules = []
    for r in data.get("rules") or []:
        where = f"{path.name}:rules:{r.get('id')}"
        cands = _types(where, r["candidates"])
        if len(cands) < 2:
            raise ValueError(f"{where}: a rule needs ≥2 candidate types")
        _check_slot(where, r["slot"], r["map"].keys())
        mapped = {str(k): ProcessingType(v) for k, v in r["map"].items()}
        if not set(mapped.values()) <= cands:
            raise ValueError(f"{where}: map types must be candidates")
        rules.append(Rule(r["id"], cands, r["slot"], mapped, bool(r.get("always_branch")),
                          tuple(r.get("topic_keywords") or ())))
    for i, a in enumerate(rules):
        for b in rules[i + 1:]:
            if a.candidates == b.candidates and a.slot == b.slot:
                raise ValueError(f"{path.name}: rules {a.id} and {b.id} share candidates and slot")
    guards = []
    for g in data.get("guards") or []:
        where = f"{path.name}:guards:{g.get('id')}"
        types = _types(where, g.get("types") or [g["type"]])
        if g.get("branch_slot"):
            _check_slot(where, g["branch_slot"], [g["branch_value"]])
        guards.append(Guard(g["id"], types, _conds(where, g.get("keep_if_any")), _conds(where, g.get("drop_if_any")),
                            g.get("branch_slot"), g.get("branch_value")))
    text_only = [TextOnly(t["id"], ProcessingType(t["type"]), tuple(t["query_contains_any"]))
                 for t in data.get("text_only") or []]
    risks = {}
    for k, conds in (data.get("risk_requires_any") or {}).items():
        risks[RiskFactor(k)] = _conds(f"{path.name}:risk_requires_any:{k}", conds)
    ad = None
    if (a := data.get("ad_guarantee")) is not None:
        where = f"{path.name}:ad_guarantee"
        bad = [v for v in a.get("issue_type_any") or [] if v not in slot_glossary.LIST_SLOT_VALUES["issue_type"]]
        if bad:
            raise ValueError(f"{where}: issue_type has no value(s) {bad}")
        _check_slot(where, "purpose", a.get("purpose_any") or [])
        ad = AdGuarantee(frozenset(a.get("issue_type_any") or []), frozenset(a.get("purpose_any") or []),
                         tuple(a.get("query_contains_any") or []))
    reuse = None
    if (g := data.get("reuse_guarantee")) is not None:
        where = f"{path.name}:reuse_guarantee"
        _check_slot(where, "purpose", g.get("purpose_any") or [])
        _check_slot(where, "data_origin", g.get("data_origin_not") or [])
        rule = next((r for r in rules if r.id == g.get("rule")), None)
        if rule is None:
            raise ValueError(f"{where}: rule {g.get('rule')!r} is not in rules")
        sat = _types(where, g.get("satisfied_by_types") or [])
        if not sat <= rule.candidates:
            raise ValueError(f"{where}: satisfied_by_types must be candidates of rule {rule.id}")
        _check_slot(where, "counterparty_use", g.get("counterparty_use_not") or [])
        reuse = ReuseGuarantee(frozenset(g.get("purpose_any") or []), frozenset(g.get("data_origin_not") or []), rule, sat,
                               frozenset(g.get("counterparty_use_not") or []))
    cross = _type_guarantee(path, data, "cross_border_guarantee", "cross_border")
    re_entrust = _type_guarantee(path, data, "re_entrust_guarantee", "re_entrust")
    return RuleTable(tuple(rules), tuple(guards), tuple(text_only), risks, ad, reuse, cross, re_entrust)


def _type_guarantee(path: Path, data: dict, key: str, default_type: str) -> TypeGuarantee | None:
    if (c := data.get(key)) is None:
        return None
    where = f"{path.name}:{key}"
    conds = _conds(where, c.get("slot_any"))
    present = tuple(c.get("present_any") or [])
    bad = [s for s in present if s not in slot_glossary.FREE_TEXT_SLOTS]
    if bad:
        raise ValueError(f"{where}: present_any must be free-text slots {slot_glossary.FREE_TEXT_SLOTS}, got {bad}")
    if not conds and not present:
        raise ValueError(f"{where}: slot_any or present_any must name at least one slot")
    return TypeGuarantee(ProcessingType(c.get("type", default_type)), conds, present)
