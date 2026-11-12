"""LLM classifier v2: the LLM lists activities + candidate types; the decision table decides (kb/real/classify_rules.yaml).

Post-processing, in order (all deterministic):
  1. parse; each activity validated alone (candidate types ∈ enum, non-empty; deciding_slot ∈ slot glossary | null)
  2. per activity:
     a. text_only types (re_entrust): kept only if the query contains one of the table's phrases → issue, decided_by=llm
     b. guards: drop_if_any matches → those candidates dropped (guard_dropped). keep_if_any matches → issue,
        decided_by=rule; else branch_slot undetermined → type=null + branch {branch_slot: branch_value} (rule);
        else dropped
     c. one candidate left → issue, decided_by=llm (single_candidate_on_unknown_slot when the activity named an
        undetermined deciding_slot and the type belongs to some rule)
     d. ≥2 left → rule with the same candidate set: by deciding_slot, else the only rule whose slot is determined,
        else the only rule. Determined slot value in map (and not always_branch) → that type; otherwise type=null +
        branches over the map. decided_by=rule. No rule → insufficient(no_evidence, topic=activity), table_unmatched
  3. same-type issues merge (citations union)
  4. LLM insufficient topics that mention a branch slot key or the rule's topic_keywords are removed
  5. legal requirements dropped when their cited chunks carry processing_types tags and none is an issue or branch type
  6. risk factors kept only if the table's risk_requires_any condition holds (dropped_risks)
  7. shared tail (LLMClassifier.finish): evidence_strength, requirement code check; status
Then kb.service applies the contract rules (citation filter, strength recompute).
"""
from dataclasses import dataclass

from kb.real import classify_rules, slot_glossary
from kb.real.classifier import LLMClassifier, _dedup, _nonempty
from kb.real.classify_prompt import EvidenceView
from kb.real.classify_prompt_v2 import OUTPUT_SCHEMA, PROMPT_VERSION, SCHEMA_NAME, SYSTEM
from schemas import (
    Branch,
    ClassifyRequest,
    ClassifyResult,
    ClassifyStatus,
    DecidedBy,
    EvidenceStrength,
    Insufficient,
    InsufficientReason,
    Issue,
    LegalRequirement,
    ProcessingType,
    RiskFactor,
)


@dataclass
class Activity:
    activity: str
    candidates: list[ProcessingType]
    deciding_slot: str | None
    cited: list[str]
    reason: str


def _activity(d: dict) -> Activity:
    cands = _dedup(ProcessingType(t) for t in d["candidate_types"])
    if not cands:
        raise ValueError("no candidate types")
    slot = d.get("deciding_slot")
    if slot is not None and slot not in slot_glossary.all_branch_slots():
        raise ValueError(f"unknown deciding_slot {slot}")
    return Activity(str(d["activity"]).strip(), cands, slot,
                    _dedup(str(c) for c in d.get("cited_chunk_ids") or []), str(d["reason"]).strip())


def _matches(slots: dict, conds: dict[str, frozenset[str]]) -> bool:
    return any(slots.get(k) in vals for k, vals in conds.items())


class LLMClassifierV2(LLMClassifier):
    prompt_version = PROMPT_VERSION
    system, schema_name, output_schema = SYSTEM, SCHEMA_NAME, OUTPUT_SCHEMA

    def __init__(self, chat, repo, table: classify_rules.RuleTable | None = None):
        super().__init__(chat, repo)
        self.table = table or classify_rules.load()

    def _issue_of(self, a: Activity, type_, decided_by: DecidedBy, branches=()) -> Issue:
        return Issue(type=type_, reason=a.reason or a.activity, decided_by=decided_by, cited_chunk_ids=list(a.cited),
                     evidence_strength=EvidenceStrength.weak, branches=list(branches))

    def postprocess(self, raw: dict, req: ClassifyRequest, views: list[EvidenceView]) -> ClassifyResult:
        st = self.last_stats
        st.setdefault("dropped", {})
        for k in ("decided_by_rule", "table_unmatched", "guard_dropped", "single_candidate_on_unknown_slot",
                  "dropped_requirements", "dropped_risks", "dropped_topics"):
            st[k] = 0
        slots = dict(req.slots)
        acts = self._valid("activities", raw.get("activities"), _activity)
        risks = _dedup(self._valid("risk_factors", raw.get("risk_factors"), RiskFactor))
        reqs = self._valid("legal_requirements", raw.get("legal_requirements"), lambda d: LegalRequirement(
            party=d["party"], code=d.get("code"), text=str(d["text"]).strip(),
            cited_chunk_ids=_dedup(str(c) for c in d.get("cited_chunk_ids") or [])))
        topics = self._valid("insufficient_topics", raw.get("insufficient_topics"), _nonempty)

        issues: list[Issue] = []
        insufficient: list[Insufficient] = []
        branch_keywords: set[str] = set()
        rule_types = {t for r in self.table.rules for t in r.candidates}
        for a in acts:
            cands = list(a.candidates)
            for t in self.table.text_only:
                if t.type in cands:
                    cands.remove(t.type)
                    if any(p in req.query for p in t.query_contains_any):
                        issues.append(self._issue_of(a, t.type, DecidedBy.llm))
                    else:
                        st["guard_dropped"] += 1
            for g in self.table.guards:
                hit = [t for t in cands if t in g.types]
                if not hit:
                    continue
                cands = [t for t in cands if t not in g.types]
                if g.drop_if_any and _matches(slots, g.drop_if_any):
                    st["guard_dropped"] += len(hit)
                elif not g.keep_if_any:
                    cands += hit  # drop-only guard that did not fire: candidates stay
                elif _matches(slots, g.keep_if_any):
                    issues += [self._issue_of(a, t, DecidedBy.rule) for t in hit]
                elif g.branch_slot and not slot_glossary.is_determined(slots, g.branch_slot):
                    issues += [self._issue_of(a, None, DecidedBy.rule,
                                              [Branch.model_validate({"if": {g.branch_slot: g.branch_value}, "type": t})])
                               for t in hit]
                    branch_keywords.add(g.branch_slot)
                else:
                    st["guard_dropped"] += len(hit)
            if len(cands) == 1:
                t = cands[0]
                if len(a.candidates) == 1 and a.deciding_slot and t in rule_types \
                        and not slot_glossary.is_determined(slots, a.deciding_slot):
                    st["single_candidate_on_unknown_slot"] += 1
                issues.append(self._issue_of(a, t, DecidedBy.llm))
            elif len(cands) >= 2:
                rule = self._pick_rule(frozenset(cands), a.deciding_slot, slots)
                if rule is None:
                    st["table_unmatched"] += 1
                    insufficient.append(Insufficient(topic=a.activity, reason=InsufficientReason.no_evidence))
                    continue
                value = slots.get(rule.slot)
                if not rule.always_branch and slot_glossary.is_determined(slots, rule.slot) and value in rule.map:
                    issues.append(self._issue_of(a, rule.map[value], DecidedBy.rule))
                else:
                    issues.append(self._issue_of(a, None, DecidedBy.rule, [
                        Branch.model_validate({"if": {rule.slot: v}, "type": t}) for v, t in rule.map.items()]))
                    branch_keywords |= {rule.slot, *rule.topic_keywords}

        merged: list[Issue] = []
        for issue in issues:
            same = next((m for m in merged if issue.type is not None and m.type == issue.type), None)
            if same:
                same.cited_chunk_ids = _dedup(same.cited_chunk_ids + issue.cited_chunk_ids)
                if issue.decided_by == DecidedBy.rule:
                    same.decided_by = DecidedBy.rule
            else:
                merged.append(issue)
        st["decided_by_rule"] = sum(i.decided_by == DecidedBy.rule for i in merged)

        kept_topics = [t for t in topics if not any(k in t for k in branch_keywords)]
        st["dropped_topics"] = len(topics) - len(kept_topics)

        final_types = {i.type.value for i in merged if i.type} | {b.type.value for i in merged for b in i.branches}
        tags = {v.chunk_id: set(v.processing_types) for v in views}
        kept_reqs = []
        for lr in reqs:
            cited_tags = set().union(*(tags.get(c, set()) for c in lr.cited_chunk_ids)) if lr.cited_chunk_ids else set()
            if cited_tags and not cited_tags & final_types:
                st["dropped_requirements"] += 1
            else:
                kept_reqs.append(lr)
        kept_risks = [r for r in risks
                      if r not in self.table.risk_requires_any or _matches(slots, self.table.risk_requires_any[r])]
        st["dropped_risks"] = len(risks) - len(kept_risks)

        result = ClassifyResult(status=ClassifyStatus.ok, issues=merged, risk_factors=kept_risks,
                                legal_requirements=kept_reqs, insufficient=insufficient)
        self.finish(result, views)
        result.insufficient += [Insufficient(topic=t, reason=InsufficientReason.no_evidence) for t in kept_topics]
        if not result.issues:
            result.status = ClassifyStatus.insufficient_evidence
        return result

    def _pick_rule(self, cands, deciding_slot, slots):
        rules = self.table.rules_for(cands)
        if not rules:
            return None
        by_slot = [r for r in rules if r.slot == deciding_slot]
        if by_slot:
            return by_slot[0]
        known = [r for r in rules if slot_glossary.is_determined(slots, r.slot)]
        if len(known) == 1:
            return known[0]
        return rules[0] if len(rules) == 1 else None
