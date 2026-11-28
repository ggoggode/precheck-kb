"""LLM classifier (classify v1.x): one chat call with a strict JSON schema, then deterministic post-processing.

classify() returns the pre-verification result (port contract); kb.service then applies the contract rules
(domain.verify_citations → citation_not_in_evidence, domain.recompute_strength).
Evidences are shown to the model as aliases E1..En (never chunk_ids); the output schema is built per call so that
`cited_chunk_ids` items can only be those aliases, and post-processing maps them back to chunk_ids first. No evidence
with text → no call: insufficient_evidence (nothing could be cited).
Post-processing here, in order:
  1. parse JSON; each element validated against the schemas enums on its own — an invalid element is dropped
     (counted in `last_stats`), never the whole answer. Unparseable output → LLMError (502).
  2. issues: decided_by=llm, cited aliases → chunk_ids (unknown alias kept as is → contract filter), deduplicated,
     branches {slot, value, type} → Branch {"if": {slot: value}}.
     domain.resolve_branches: a known slot resolves type=null issues (decided_by stays llm in v1, counted in
     last_stats["branch_resolved_by_code"]); typed issues drop branches.
     type=null with no branches → insufficient(no_evidence, topic=reason). Issues with the same type merge.
  3. shared deterministic tail (`finish`, both families, table = kb/real/classify_rules.yaml):
     a. ad guarantee: slots.issue_type has 마케팅, or purpose=marketing, or the query has an ad phrase → an ad_message
        issue must exist; none from the model → added, decided_by=rule, citing the input evidences tagged ad_message
        (no such evidence → insufficient(no_evidence, topic=광고·홍보 메시지 전송))
     a3. cross-border guarantee (v2.5 / v1.6): counterparty=foreign_vendor or storage=foreign → a typed cross_border
         issue (added by rule citing cross_border-tagged input evidences; none → insufficient topic)
     a2. reuse guarantee (v2.4 / v1.5): purpose ∈ {marketing, analytics} and data_origin ≠ third_party → a
        purpose_relation branch or a typed extra_purpose issue must exist (a typed collect_use is the original
        collection, not the reuse); none → the reuse rule's purpose_relation branch issue is added, decided_by=rule,
        citing the input evidences tagged collect_use / extra_purpose (none → insufficient(no_evidence,
        topic=보유 개인정보의 재이용))
     b. legal requirements dropped when their cited chunks carry processing_types tags and none is an issue or branch type
     c. party override: the cited chunks' obligated_parties tags are one single value → party = that value
     d. risk factors kept only if the table's risk_requires_any condition holds
     e. evidence_strength from the cited chunks' source_types (domain.evidence_strength); undefined combination → weak
     f. legal requirement code kept only if its article (조) is the article of a cited law/decree evidence
  4. risk_factors deduplicated; insufficient_topics → insufficient(no_evidence); status ok iff issues remain.
"""
import json
import logging

from pydantic import ValidationError

from kb import domain
from kb.ports import ChatModel, EvidenceRepository
from kb.real import classify_rules
from kb.real.classify_prompt import PROMPT_VERSION, SCHEMA_NAME, EvidenceView, alias_map, build_messages, output_schema
from kb.real.llm import LLMError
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
    Party,
    ProcessingType,
    RiskFactor,
    SourceType,
)
from schemas.evidence import Evidence

log = logging.getLogger("kb.classifier")
_META = ("text", "source_type", "source_title", "article_key", "section_path", "status")
_EVIDENCE_FIELDS = set(Evidence.model_fields)
AD_TOPIC = "광고·홍보 메시지 전송"
AD_REASON = "질의·슬롯에 광고·홍보 메시지 전송이 있어 규칙이 추가한 쟁점이다. 영리목적 광고성 정보 전송에 해당한다."
REUSE_TOPIC = "보유 개인정보의 재이용(수집 목적과의 관련성)"
REUSE_REASON = ("슬롯에 마케팅·분석 목적이 있어 규칙이 추가한 쟁점이다. 이미 보유한 개인정보를 다른 용도로 다시 이용하는 활동으로, "
                "당초 수집 목적과의 관련성에 따라 수집·이용 범위 안인지 목적 외 이용인지 갈린다.")
CROSS_BORDER_TOPIC = "개인정보의 국외 이전"
CROSS_BORDER_REASON = ("슬롯에 해외 업체 또는 해외 보관이 있어 규칙이 추가한 쟁점이다. 개인정보를 국외의 상대에게 넘기거나 "
                       "국외에서 처리·보관하는 활동으로, 국외 이전 요건(동의·고지 등)이 적용된다.")
RE_ENTRUST_TOPIC = "개인정보 처리 업무의 재위탁"
RE_ENTRUST_REASON = ("슬롯에 재수탁 업체가 있어 규칙이 추가한 쟁점이다. 수탁자가 맡은 처리 업무를 다른 업체에 다시 맡기는 "
                     "재위탁으로, 위탁자의 동의가 필요하다.")
TAIL_COUNTERS = ("dropped_requirements", "dropped_risks", "added_risks", "party_overrides", "ad_guaranteed",
                 "ad_guarantee_insufficient", "reuse_guaranteed", "reuse_guarantee_insufficient",
                 "cross_border_guaranteed", "cross_border_guarantee_insufficient",
                 "re_entrust_guaranteed", "re_entrust_guarantee_insufficient")


def _dedup(xs):
    return list(dict.fromkeys(xs))


def _nonempty(t) -> str:
    if not isinstance(t, str) or not t.strip():
        raise ValueError("empty topic")
    return t.strip()


def _matches(slots: dict, conds: dict[str, frozenset[str]]) -> bool:
    return any(slots.get(k) in vals for k, vals in conds.items())


class LLMClassifier:
    """classify-v1.x: the LLM outputs types and branches; code validates and resolves known slots."""

    prompt_version = PROMPT_VERSION
    system: str | None = None  # None → classify_prompt.SYSTEM
    schema_name = SCHEMA_NAME

    def __init__(self, chat: ChatModel, repo: EvidenceRepository, table: classify_rules.RuleTable | None = None):
        self.chat, self.repo = chat, repo
        self.table = table or classify_rules.load()  # shared tail: ad guarantee + risk conditions (v2: rules too)
        self.last_stats: dict = {}  # per call: dropped elements, evidences without text, usage (eval reads it)
        self._aliases: dict[str, str] = {}  # alias → chunk_id of the current call

    # ---- prompt input ----
    def evidence_views(self, req: ClassifyRequest) -> list[EvidenceView]:
        views, seen = [], set()
        for ref in req.evidences_with_labels:
            if ref.chunk_id in seen or not domain.citable(ref):  # is_valid=false: not shown, not citable
                continue
            seen.add(ref.chunk_id)
            extra = dict(ref.model_extra or {})
            meta = {k: extra.get(k) for k in _META}
            parties = extra.get("obligated_parties")
            ptypes = extra.get("processing_types")
            if not meta["text"] or not meta["source_type"] or not isinstance(parties, list) \
                    or not isinstance(ptypes, list):
                chunk = self.repo.get_chunk(ref.chunk_id)
                if chunk is not None:
                    for k in _META:
                        meta[k] = meta[k] or (str(v.value) if hasattr(v := getattr(chunk, k), "value") else v)
                    if not isinstance(parties, list):
                        parties = [p.value for p in chunk.obligated_parties]
                    if not isinstance(ptypes, list):
                        ptypes = [t.value for t in chunk.processing_types]
            if not meta["text"]:
                continue  # neither the request nor the KB has the text: not shown, so not citable
            labels = {k: v for k, v in extra.items()
                      if k not in _EVIDENCE_FIELDS and isinstance(v, str | int | float | bool)}
            views.append(EvidenceView(chunk_id=ref.chunk_id, labels=labels,
                                      obligated_parties=tuple(str(p) for p in parties or ()),
                                      processing_types=tuple(str(t) for t in ptypes or ()),
                                      **{k: (str(v) if v is not None else None) for k, v in meta.items()}))
        return views

    def messages(self, req: ClassifyRequest) -> list[dict[str, str]]:
        return build_messages(req.query, req.slots, self.evidence_views(req), self.system)

    def output_schema(self, views: list[EvidenceView]) -> dict:
        """Per-call strict schema: citations may only be the aliases shown for `views`."""
        return output_schema(list(alias_map(views)))

    # ---- port ----
    def classify(self, req: ClassifyRequest) -> ClassifyResult:
        views = self.evidence_views(req)
        shown = len({e.chunk_id for e in req.evidences_with_labels})
        self.last_stats = {"evidences_shown": len(views), "evidences_without_text": shown - len(views),
                           "dropped": {}, "usage": {}, "model": None, "content": None}
        if not views:  # nothing the model could cite: no call
            return ClassifyResult(status=ClassifyStatus.insufficient_evidence,
                                  insufficient=[Insufficient(topic=self.no_evidence_topic(req),
                                                             reason=InsufficientReason.no_evidence)])
        res = self.chat.complete(build_messages(req.query, req.slots, views, self.system),
                                 self.schema_name, self.output_schema(views))
        try:
            raw = json.loads(res.content)
        except json.JSONDecodeError as e:
            raise LLMError(f"classifier output is not JSON: {e}") from e
        if not isinstance(raw, dict):
            raise LLMError("classifier output is not a JSON object")
        self.last_stats.update(usage=res.usage, model=res.model,
                               content=res.content)  # raw model JSON (eval re-postprocessing; not logged)
        return self.postprocess(raw, req, views)

    def no_evidence_topic(self, req: ClassifyRequest) -> str:
        return req.query

    def issue_topic(self, issue: Issue) -> str:
        return issue.reason

    # ---- deterministic post-processing ----
    def _valid(self, kind: str, items, build):
        out = []
        for item in items if isinstance(items, list) else []:
            try:
                out.append(build(item))
            except (ValidationError, ValueError, TypeError, KeyError, AttributeError):
                self.last_stats.setdefault("dropped", {})[kind] = self.last_stats["dropped"].get(kind, 0) + 1
        return out

    def cites(self, d: dict) -> list[str]:
        """Model citations → chunk_ids: aliases are mapped; anything else is kept as is (unknown alias or a raw
        chunk_id) and left to the contract citation filter."""
        return _dedup(self._aliases.get(str(c), str(c)) for c in d.get("cited_chunk_ids") or [])

    def _issue(self, d: dict) -> Issue:
        return Issue(
            type=ProcessingType(d["type"]) if d.get("type") is not None else None,
            reason=str(d["reason"]).strip(),
            decided_by=DecidedBy.llm,
            cited_chunk_ids=self.cites(d),
            evidence_strength=EvidenceStrength.weak,  # set in step 3
            branches=[Branch.model_validate({"if": {str(b["slot"]): str(b["value"])}, "type": b["type"]})
                      for b in d.get("branches") or []],
        )

    def _requirement(self, d: dict) -> LegalRequirement:
        return LegalRequirement(party=d["party"], code=d.get("code"), text=str(d["text"]).strip(),
                                cited_chunk_ids=self.cites(d))

    def postprocess(self, raw: dict, req: ClassifyRequest, views: list[EvidenceView]) -> ClassifyResult:
        self.last_stats.setdefault("dropped", {})
        self._aliases = alias_map(views)
        issues = self._valid("issues", raw.get("issues"), self._issue)
        risks = _dedup(self._valid("risk_factors", raw.get("risk_factors"), RiskFactor))
        reqs = self._valid("legal_requirements", raw.get("legal_requirements"), self._requirement)
        topics = self._valid("insufficient_topics", raw.get("insufficient_topics"), _nonempty)

        result = ClassifyResult(status=ClassifyStatus.ok, issues=issues, risk_factors=risks, legal_requirements=reqs)
        self.last_stats["branch_resolved_by_code"] = domain.resolve_branches(result, req.slots)
        kept: list[Issue] = []
        for issue in result.issues:
            if issue.type is None and not issue.branches:
                result.insufficient.append(Insufficient(topic=issue.reason, reason=InsufficientReason.no_evidence))
                continue
            if issue.type is None and any(domain.slot_known(req.slots, k) for b in issue.branches for k in b.if_):
                log.warning("classifier: known slot matched no branch (%s)", [b.if_ for b in issue.branches])
            same = next((k for k in kept if issue.type is not None and k.type == issue.type), None)
            if same:
                same.cited_chunk_ids = _dedup(same.cited_chunk_ids + issue.cited_chunk_ids)
            else:
                kept.append(issue)
        result.issues = kept

        self.finish(result, req, views)
        result.insufficient += [Insufficient(topic=t, reason=InsufficientReason.no_evidence) for t in topics]
        if not result.issues:
            result.status = ClassifyStatus.insufficient_evidence
        return result

    def finish(self, result: ClassifyResult, req: ClassifyRequest, views: list[EvidenceView]) -> None:
        """Shared deterministic tail (both families; module docstring step 3): ad guarantee, requirement tag filter,
        party override, risk filter, evidence_strength, requirement code check. Counters in last_stats."""
        st = self.last_stats
        for k in TAIL_COUNTERS:
            st[k] = 0
        slots = dict(req.slots)
        tags = {v.chunk_id: set(v.processing_types) for v in views}
        parties = {v.chunk_id: set(v.obligated_parties) for v in views}

        # a. ad guarantee
        ad = self.table.ad_guarantee
        if ad and ad.triggered(req.query, slots) and not any(i.type == ProcessingType.ad_message for i in result.issues):
            cites = [v.chunk_id for v in views if ProcessingType.ad_message.value in v.processing_types]
            if cites:
                result.issues.append(Issue(type=ProcessingType.ad_message, reason=AD_REASON, decided_by=DecidedBy.rule,
                                           cited_chunk_ids=cites, evidence_strength=EvidenceStrength.weak))
                st["ad_guaranteed"] = 1
            else:
                result.insufficient.append(Insufficient(topic=AD_TOPIC, reason=InsufficientReason.no_evidence))
                st["ad_guarantee_insufficient"] = 1

        # a2. reuse guarantee: a reuse issue (collect_use / extra_purpose, typed or as a branch) must exist
        rg = self.table.reuse_guarantee
        if rg and rg.triggered(slots) and not rg.satisfied(result.issues):
            reuse_types = {t.value for t in rg.rule.candidates}
            cites = [v.chunk_id for v in views if set(v.processing_types) & reuse_types]
            if cites:
                result.issues.append(Issue(
                    type=None, reason=REUSE_REASON, decided_by=DecidedBy.rule, cited_chunk_ids=cites,
                    evidence_strength=EvidenceStrength.weak,
                    branches=[Branch.model_validate({"if": {rg.rule.slot: v}, "type": t})
                              for v, t in rg.rule.map.items()]))
                st["reuse_guaranteed"] = 1
            else:
                result.insufficient.append(Insufficient(topic=REUSE_TOPIC, reason=InsufficientReason.no_evidence))
                st["reuse_guarantee_insufficient"] = 1

        # a3. slot-decided types (v2.5 / v1.6 cross_border; re_entrust): foreign vendor or foreign storage →
        # a typed cross_border issue; a sub-vendor name (re-entrustment request) → a typed re_entrust issue
        for guarantee, reason, topic, counter in (
            (self.table.cross_border_guarantee, CROSS_BORDER_REASON, CROSS_BORDER_TOPIC, "cross_border"),
            (self.table.re_entrust_guarantee, RE_ENTRUST_REASON, RE_ENTRUST_TOPIC, "re_entrust"),
        ):
            if not guarantee or not guarantee.triggered(slots) or guarantee.satisfied(result.issues):
                continue
            cites = [v.chunk_id for v in views if guarantee.type.value in v.processing_types]
            if cites:
                result.issues.append(Issue(type=guarantee.type, reason=reason, decided_by=DecidedBy.rule,
                                           cited_chunk_ids=cites, evidence_strength=EvidenceStrength.weak))
                st[f"{counter}_guaranteed"] = 1
            else:
                result.insufficient.append(Insufficient(topic=topic, reason=InsufficientReason.no_evidence))
                st[f"{counter}_guarantee_insufficient"] = 1

        # b. requirements whose tagged citations match no final type (issue types + branch types)
        final_types = {i.type.value for i in result.issues if i.type} | \
                      {b.type.value for i in result.issues for b in i.branches}
        kept = []
        for lr in result.legal_requirements:
            cited_tags = set().union(*(tags.get(c, set()) for c in lr.cited_chunk_ids)) if lr.cited_chunk_ids else set()
            if cited_tags and not cited_tags & final_types:
                st["dropped_requirements"] += 1
            else:
                kept.append(lr)
        result.legal_requirements = kept

        # c. party override from a single-valued obligated_parties tag
        for lr in result.legal_requirements:
            tagged = [parties[c] for c in lr.cited_chunk_ids if parties.get(c)]
            union = set().union(*tagged) if tagged else set()
            if len(union) == 1 and (p := next(iter(union))) in Party._value2member_map_ and lr.party != Party(p):
                lr.party = Party(p)
                st["party_overrides"] += 1

        # d. risk factors with a slot rule: kept iff the condition holds (dropped otherwise, added by code when the
        #    condition holds and the model left it out — v2.3 / v1.4)
        risks = [r for r in result.risk_factors
                 if r not in self.table.risk_requires_any or _matches(slots, self.table.risk_requires_any[r])]
        st["dropped_risks"] = len(result.risk_factors) - len(risks)
        added = [r for r, conds in self.table.risk_requires_any.items() if r not in risks and _matches(slots, conds)]
        st["added_risks"] = len(added)
        result.risk_factors = risks + added

        # e, f. strength and requirement code
        types = {v.chunk_id: SourceType(v.source_type) for v in views
                 if v.source_type in SourceType._value2member_map_}
        for issue in result.issues:
            strength = domain.evidence_strength({types[c] for c in issue.cited_chunk_ids if c in types})
            issue.evidence_strength = strength or EvidenceStrength.weak

        law_articles = {v.chunk_id: v.article_key for v in views
                        if v.article_key and types.get(v.chunk_id) in (SourceType.law, SourceType.decree)}
        for lr in result.legal_requirements:
            cited = {law_articles[c] for c in lr.cited_chunk_ids if c in law_articles}
            if lr.code and domain.article_of(lr.code) not in {domain.article_of(a) for a in cited}:
                lr.code = None
