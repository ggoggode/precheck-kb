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
  3. evidence_strength from the cited chunks' source_types (domain.evidence_strength); undefined combination → weak.
  4. legal requirement code kept only if its article (조) is the article of a cited law/decree evidence.
  5. risk_factors deduplicated; insufficient_topics → insufficient(no_evidence); status ok iff issues remain.
"""
import json
import logging

from pydantic import ValidationError

from kb import domain
from kb.ports import ChatModel, EvidenceRepository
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
    ProcessingType,
    RiskFactor,
    SourceType,
)
from schemas.evidence import Evidence

log = logging.getLogger("kb.classifier")
_META = ("text", "source_type", "source_title", "article_key", "section_path", "status")
_EVIDENCE_FIELDS = set(Evidence.model_fields)


def _dedup(xs):
    return list(dict.fromkeys(xs))


def _nonempty(t) -> str:
    if not isinstance(t, str) or not t.strip():
        raise ValueError("empty topic")
    return t.strip()


class LLMClassifier:
    """classify-v1.x: the LLM outputs types and branches; code validates and resolves known slots."""

    prompt_version = PROMPT_VERSION
    system: str | None = None  # None → classify_prompt.SYSTEM
    schema_name = SCHEMA_NAME

    def __init__(self, chat: ChatModel, repo: EvidenceRepository):
        self.chat, self.repo = chat, repo
        self.last_stats: dict = {}  # per call: dropped elements, evidences without text, usage (eval reads it)
        self._aliases: dict[str, str] = {}  # alias → chunk_id of the current call

    # ---- prompt input ----
    def evidence_views(self, req: ClassifyRequest) -> list[EvidenceView]:
        views, seen = [], set()
        for ref in req.evidences_with_labels:
            if ref.chunk_id in seen:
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

        self.finish(result, views)
        result.insufficient += [Insufficient(topic=t, reason=InsufficientReason.no_evidence) for t in topics]
        if not result.issues:
            result.status = ClassifyStatus.insufficient_evidence
        return result

    @staticmethod
    def finish(result: ClassifyResult, views: list[EvidenceView]) -> None:
        """Shared tail: evidence_strength by rule (undefined → weak); requirement code kept only if its 조 is a
        cited law/decree evidence's 조."""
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
