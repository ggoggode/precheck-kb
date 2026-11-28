"""LLM classifier v2: the LLM lists activities + candidate types; the decision table decides (kb/real/classify_rules.yaml).

Evidence aliasing (E1..En, citation enum per call, aliases mapped back first) is inherited from LLMClassifier.
Post-processing, in order (all deterministic):
  1. parse; each activity validated alone (candidate types ∈ enum, non-empty; deciding_slot ∈ slot glossary | null)
  2. per activity:
     a. text_only types (re_entrust): kept only if the query contains one of the table's phrases → issue, decided_by=llm
     b. guards: drop_if_any matches → those candidates dropped (guard_dropped). keep_if_any matches → issue,
        decided_by=rule; else branch_slot undetermined → type=null + branch {branch_slot: branch_value} (rule);
        else dropped
     c. one candidate left → issue, decided_by=llm (single_candidate_on_unknown_slot when the activity named an
        undetermined deciding_slot and the type belongs to some rule). v2.6: a lone collect_use with
        data_origin=our_member and new_collection=false is the original collection of held data → dropped
        (dropped_original_collection; docs/human/07-classify-policy.md)
     d. ≥2 left → rule with the same candidate set: by deciding_slot, else the only rule whose slot is determined,
        else the only rule. Determined slot value in map (and not always_branch) → that type; otherwise type=null +
        branches over the map. decided_by=rule. No rule → insufficient(no_evidence, topic=activity), table_unmatched
  3. merge: same-type issues; type=null branch issues over the SAME CANDIDATE PAIR, whichever rule produced them
     (v2.4: transfer + vendor_training branches of one [provide, entrust] activity pair become one issue whose
     branches keep every slot's conditions; v2.1–v2.3 merged only the same rule id), or the same guard + type:
     citations union, branches union, first reason kept; merged_branch_issues. Strength is recomputed in step 5
  4. LLM insufficient topics that mention a branch slot key or the rule's topic_keywords are removed (also for the
     reuse rule when the tail's reuse guarantee added its branch)
  5. shared tail (LLMClassifier.finish, both families): ad guarantee, reuse guarantee, requirement tag filter, party
     override, risk filter, evidence_strength, requirement code check; then status
Then kb.service applies the contract rules (citation filter, strength recompute).
"""
from dataclasses import dataclass

from kb.real import classify_rules, slot_glossary
from kb.real.classifier import LLMClassifier, _dedup, _matches, _nonempty
from kb.real.classify_prompt import EvidenceView, alias_map
from kb.real.classify_prompt_v2 import PROMPT_VERSION, SCHEMA_NAME, SYSTEM, output_schema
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
    new_collection: bool = False


class LLMClassifierV2(LLMClassifier):
    prompt_version = PROMPT_VERSION
    system, schema_name = SYSTEM, SCHEMA_NAME

    def __init__(self, chat, repo, table: classify_rules.RuleTable | None = None):
        super().__init__(chat, repo, table)

    def output_schema(self, views: list[EvidenceView]) -> dict:
        return output_schema(list(alias_map(views)))

    def _activity(self, d: dict) -> Activity:
        cands = _dedup(ProcessingType(t) for t in d["candidate_types"])
        if not cands:
            raise ValueError("no candidate types")
        slot = d.get("deciding_slot")
        if slot is not None and slot not in slot_glossary.all_branch_slots():
            raise ValueError(f"unknown deciding_slot {slot}")
        return Activity(str(d["activity"]).strip(), cands, slot, self.cites(d), str(d["reason"]).strip(),
                        bool(d.get("new_collection", False)))

    def _issue_of(self, a: Activity, type_, decided_by: DecidedBy, branches=()) -> Issue:
        return Issue(type=type_, reason=a.reason or a.activity, decided_by=decided_by, cited_chunk_ids=list(a.cited),
                     evidence_strength=EvidenceStrength.weak, branches=list(branches))

    def postprocess(self, raw: dict, req: ClassifyRequest, views: list[EvidenceView]) -> ClassifyResult:
        st = self.last_stats
        st.setdefault("dropped", {})
        for k in ("decided_by_rule", "table_unmatched", "guard_dropped", "single_candidate_on_unknown_slot",
                  "dropped_topics", "merged_branch_issues", "dropped_original_collection"):
            st[k] = 0
        self._aliases = alias_map(views)
        slots = dict(req.slots)
        acts = self._valid("activities", raw.get("activities"), self._activity)
        risks = _dedup(self._valid("risk_factors", raw.get("risk_factors"), RiskFactor))
        reqs = self._valid("legal_requirements", raw.get("legal_requirements"), self._requirement)
        topics = self._valid("insufficient_topics", raw.get("insufficient_topics"), _nonempty)

        # (issue, origin): origin = the rule/guard id that produced a type=null branch issue, else None
        issues: list[tuple[Issue, str | None]] = []
        insufficient: list[Insufficient] = []
        branch_keywords: set[str] = set()
        rule_types = {t for r in self.table.rules for t in r.candidates}
        for a in acts:
            cands = list(a.candidates)
            for t in self.table.text_only:
                if t.type in cands:
                    cands.remove(t.type)
                    if any(p in req.query for p in t.query_contains_any):
                        issues.append((self._issue_of(a, t.type, DecidedBy.llm), None))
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
                    issues += [(self._issue_of(a, t, DecidedBy.rule), None) for t in hit]
                elif g.branch_slot and not slot_glossary.is_determined(slots, g.branch_slot):
                    issues += [(self._issue_of(a, None, DecidedBy.rule,
                                               [Branch.model_validate({"if": {g.branch_slot: g.branch_value}, "type": t})]),
                                f"guard:{g.id}:{t.value}") for t in hit]
                    branch_keywords.add(g.branch_slot)
                else:
                    st["guard_dropped"] += len(hit)
            if len(cands) == 1:
                t = cands[0]
                if t == ProcessingType.collect_use and slots.get("data_origin") == "our_member" and not a.new_collection:
                    st["dropped_original_collection"] += 1  # v2.6 policy: the original collection of held data is no issue
                    continue
                if len(a.candidates) == 1 and a.deciding_slot and t in rule_types \
                        and not slot_glossary.is_determined(slots, a.deciding_slot):
                    st["single_candidate_on_unknown_slot"] += 1
                issues.append((self._issue_of(a, t, DecidedBy.llm), None))
            elif len(cands) >= 2:
                rule = self._pick_rule(frozenset(cands), a.deciding_slot, slots)
                if rule is None:
                    st["table_unmatched"] += 1
                    insufficient.append(Insufficient(topic=a.activity, reason=InsufficientReason.no_evidence))
                    continue
                value = slots.get(rule.slot)
                if not rule.always_branch and slot_glossary.is_determined(slots, rule.slot) and value in rule.map:
                    issues.append((self._issue_of(a, rule.map[value], DecidedBy.rule), None))
                else:
                    issues.append((self._issue_of(a, None, DecidedBy.rule, [
                        Branch.model_validate({"if": {rule.slot: v}, "type": t}) for v, t in rule.map.items()]),
                        "pair:" + ",".join(sorted(t.value for t in rule.candidates))))
                    branch_keywords |= {rule.slot, *rule.topic_keywords}

        merged: list[Issue] = []
        origins: dict[int, str | None] = {}  # id(issue) → origin, for the branch merge
        for issue, origin in issues:
            if issue.type is not None:
                same = next((m for m in merged if m.type == issue.type), None)
            elif origin is not None:
                same = next((m for m in merged if m.type is None and origins.get(id(m)) == origin), None)
                if same:
                    st["merged_branch_issues"] += 1
            else:
                same = None
            if same:
                same.cited_chunk_ids = _dedup(same.cited_chunk_ids + issue.cited_chunk_ids)
                have = {(k, v, b.type) for b in same.branches for k, v in b.if_.items()}
                same.branches += [b for b in issue.branches
                                  if not {(k, v, b.type) for k, v in b.if_.items()} <= have]
                if issue.decided_by == DecidedBy.rule:
                    same.decided_by = DecidedBy.rule
            else:
                merged.append(issue)
                origins[id(issue)] = origin
        st["decided_by_rule"] = sum(i.decided_by == DecidedBy.rule for i in merged)

        kept_topics = [t for t in topics if not any(k in t for k in branch_keywords)]
        st["dropped_topics"] = len(topics) - len(kept_topics)

        result = ClassifyResult(status=ClassifyStatus.ok, issues=merged, risk_factors=risks,
                                legal_requirements=reqs, insufficient=insufficient)
        self.finish(result, req, views)
        if st.get("reuse_guaranteed") and self.table.reuse_guarantee:  # the guaranteed branch answers those topics too
            rule = self.table.reuse_guarantee.rule
            kw = {rule.slot, *rule.topic_keywords}
            still = [t for t in kept_topics if not any(k in t for k in kw)]
            st["dropped_topics"] += len(kept_topics) - len(still)
            kept_topics = still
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
        known = [r for r in rules if slot_glossary.is_determined(slots, r.slot) and slots.get(r.slot) in r.map]
        if known and len({r.map[slots[r.slot]] for r in known}) == 1:
            return known[0]
        if known:
            return None
        return rules[0] if len(rules) == 1 else None
