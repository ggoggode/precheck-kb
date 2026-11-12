"""classify v2: decision table (load validation) and deterministic post-processing. No network (fake ChatModel)."""
import json

import pytest
import yaml

from kb import service
from kb.dummy.repository import FixtureRepository
from kb.ports import ChatResult
from kb.real import classify_rules
from kb.real.classifier_v2 import LLMClassifierV2
from kb.real.classify_prompt_v2 import OUTPUT_SCHEMA, SYSTEM
from schemas import ClassifyRequest

LAW17, LAW26, LAW15 = "PIPA:17:1@v2023-09-15", "PIPA:26:1@v2023-09-15", "PIPA:15:1@v2023-09-15"
NET50, GUIDE = "NETWORK_ACT:50:1@v2024-01-01", "GUIDE_UNIFIED:3-2@v2025-07"
SLOTS0 = {"issue_type": [], "data_origin": None, "counterparty": None, "counterparty_use": None, "purpose": None,
          "data_items": None, "storage": None, "law_area": ["pipa"]}


class FakeChat:
    model = "fake"

    def __init__(self, out):
        self.out, self.calls = out, []

    def complete(self, messages, schema_name, schema):
        self.calls.append((messages, schema_name, schema))
        return ChatResult(content=json.dumps(self.out, ensure_ascii=False), model="fake", usage={})


def act(cands, cites=(LAW17, LAW26), slot=None, activity="이전", reason="r"):
    return {"activity": activity, "candidate_types": list(cands), "deciding_slot": slot,
            "cited_chunk_ids": list(cites), "reason": reason}


def out(acts=(), risks=(), reqs=(), topics=()):
    return {"activities": list(acts), "risk_factors": list(risks), "legal_requirements": list(reqs),
            "insufficient_topics": list(topics)}


def run(o, query="회원 정보를 넘긴다", ids=(LAW15, LAW17, LAW26, NET50, GUIDE), **slots):
    clf = LLMClassifierV2(FakeChat(o), FixtureRepository())
    refs = [i if isinstance(i, dict) else {"chunk_id": i} for i in ids]
    req = ClassifyRequest(query=query, slots={**SLOTS0, **slots}, evidences_with_labels=refs)
    return clf, service.classify(req, clf, FixtureRepository())


def branches(issue):
    return sorted((k, v, b.type.value) for b in issue.branches for k, v in b.if_.items())


def test_real_table_loads_and_prompt_uses_v2_schema():
    t = classify_rules.load()
    assert {r.id for r in t.rules} == {"transfer", "vendor_training", "reuse"}
    clf, _ = run(out())
    _, name, schema = clf.chat.calls[0]
    assert name == "classify_v2" and schema is OUTPUT_SCHEMA and clf.chat.calls[0][0][0]["content"] == SYSTEM
    assert "vendor_training_use" not in SYSTEM and "foreign_vendor" in SYSTEM


@pytest.mark.parametrize("value,expect_type", [("own_use", "provide"), ("delegated_only", "entrust")])
def test_known_slot_decided_by_rule(value, expect_type):
    clf, r = run(out([act(["provide", "entrust"], slot="counterparty_use")]), counterparty_use=value)
    [i] = r.issues
    assert i.type == expect_type and i.branches == [] and i.decided_by == "rule"
    assert clf.last_stats["decided_by_rule"] == 1


@pytest.mark.parametrize("value", [None, "unknown"])
def test_undetermined_slot_branches_by_rule(value):
    _, r = run(out([act(["entrust", "provide"], slot="counterparty_use")]), counterparty_use=value)
    [i] = r.issues
    assert i.type is None and i.decided_by == "rule"
    assert branches(i) == [("counterparty_use", "delegated_only", "entrust"), ("counterparty_use", "own_use", "provide")]


def test_same_pair_rules_split_by_deciding_slot_then_known_slot():
    o = out([act(["provide", "entrust"], slot="storage")])
    _, r = run(o, counterparty_use="own_use", storage="ai_training")
    assert r.issues[0].type == "provide"
    _, r = run(o, storage="unknown")
    assert branches(r.issues[0]) == [("storage", "ai_training", "provide"), ("storage", "domestic_no_train", "entrust")]
    # no deciding_slot: the one rule whose slot is determined
    _, r = run(out([act(["provide", "entrust"])]), storage="domestic_no_train")
    assert r.issues[0].type == "entrust"
    # no deciding_slot, both undetermined, two rules → unmatched → insufficient
    clf, r = run(out([act(["provide", "entrust"], activity="업체 이전"), act(["collect_use"], cites=(LAW15,))]))
    assert clf.last_stats["table_unmatched"] == 1 and ("업체 이전", "no_evidence") in [(x.topic, x.reason) for x in r.insufficient]


def test_reuse_always_branches_even_if_slot_given():
    _, r = run(out([act(["collect_use", "extra_purpose"], cites=(LAW15,), slot="purpose_relation")]),
               purpose="marketing")
    [i] = r.issues
    assert i.type is None and {b.type.value for b in i.branches} == {"collect_use", "extra_purpose"}
    assert [k for b in i.branches for k in b.if_] == ["purpose_relation"] * 3


def test_cross_border_guard():
    o = out([act(["cross_border"], slot="storage", activity="국외 이전")])
    _, r = run(o, counterparty="foreign_vendor", storage="unknown")
    assert r.issues[0].type == "cross_border" and r.issues[0].decided_by == "rule"
    _, r = run(o, counterparty="domestic_vendor", storage="unknown")
    assert r.issues[0].type is None and branches(r.issues[0]) == [("storage", "foreign", "cross_border")]
    clf, r = run(out([act(["cross_border"]), act(["collect_use"], cites=(LAW15,))]),
                 counterparty="domestic_vendor", storage="domestic_no_train")
    assert [i.type for i in r.issues] == ["collect_use"] and clf.last_stats["guard_dropped"] == 1


def test_internal_dept_drops_transfer_candidates():
    clf, r = run(out([act(["provide", "entrust"], slot="counterparty_use"), act(["collect_use"], cites=(LAW15,))]),
                 counterparty="internal_dept", counterparty_use="own_use")
    assert [i.type for i in r.issues] == ["collect_use"] and clf.last_stats["guard_dropped"] == 2


def test_re_entrust_needs_query_text():
    o = out([act(["re_entrust"], cites=(LAW26,))])
    _, r = run(o, query="업체가 다른 업체에 처리를 다시 맡긴다")
    assert r.issues[0].type == "re_entrust" and r.issues[0].decided_by == "llm"
    clf, r = run(o, query="업체에 맡긴다")
    assert r.issues == [] and clf.last_stats["guard_dropped"] == 1


def test_single_candidate_on_unknown_slot_counted():
    clf, r = run(out([act(["entrust"], slot="counterparty_use")]), counterparty_use=None)
    assert r.issues[0].type == "entrust" and r.issues[0].decided_by == "llm"
    assert clf.last_stats["single_candidate_on_unknown_slot"] == 1


def test_branch_topics_removed_from_insufficient():
    o = out([act(["provide", "entrust"], slot="counterparty_use")],
            topics=["counterparty_use가 미정이라 판정 불가", "카드사가 자기 용도로 쓰는지 불명확", "국외 이전 여부 근거 없음"])
    clf, r = run(o, counterparty_use="unknown")
    assert [x.topic for x in r.insufficient] == ["국외 이전 여부 근거 없음"] and clf.last_stats["dropped_topics"] == 2


def test_requirements_filtered_by_final_types_and_risks_by_slots():
    reqs = [{"party": "provider", "code": "PIPA:17", "text": "제공 동의", "cited_chunk_ids": [LAW17]},
            {"party": "entruster", "code": "PIPA:26", "text": "위탁 문서", "cited_chunk_ids": [LAW26]},
            {"party": "all", "code": None, "text": "태그 없는 근거", "cited_chunk_ids": ["DEC:PIPC-2024-015"]}]
    o = out([act(["provide", "entrust"], slot="counterparty_use")], risks=["recipient_own_purpose", "minor"], reqs=reqs)
    untagged = {"chunk_id": "DEC:PIPC-2024-015", "processing_types": []}  # request field wins over KB tags
    clf, r = run(o, ids=(LAW17, LAW26, untagged), counterparty_use="delegated_only")
    assert [lr.code for lr in r.legal_requirements] == ["PIPA:26", None]  # PIPA:17 tagged provide only → dropped
    assert r.risk_factors == ["minor"] and clf.last_stats["dropped_requirements"] == 1 and clf.last_stats["dropped_risks"] == 1
    _, r = run(o, ids=(LAW17, LAW26), counterparty_use="unknown")  # branch types count
    assert {lr.code for lr in r.legal_requirements} == {"PIPA:17", "PIPA:26"} and r.risk_factors == ["minor"]
    _, r = run(o, ids=(LAW17, LAW26), counterparty_use="own_use")
    assert "recipient_own_purpose" in r.risk_factors


def test_invalid_activity_dropped_alone():
    o = out([act([]), act(["nope"]), {**act(["provide"]), "deciding_slot": "made_up"}, act(["collect_use"], cites=(LAW15,))])
    clf, r = run(o)
    assert [i.type for i in r.issues] == ["collect_use"] and clf.last_stats["dropped"] == {"activities": 3}


@pytest.mark.parametrize("patch,msg", [
    ({"rules": [{"id": "x", "candidates": ["provide", "entrust"], "slot": "nope", "map": {}}]}, "unknown slot"),
    ({"rules": [{"id": "x", "candidates": ["provide", "entrust"], "slot": "storage", "map": {"cloud": "provide"}}]}, "no value"),
    ({"rules": [{"id": "x", "candidates": ["provide", "teleport"], "slot": "storage", "map": {}}]}, "teleport"),
    ({"rules": [{"id": "a", "candidates": ["provide", "entrust"], "slot": "storage", "map": {}},
                {"id": "b", "candidates": ["entrust", "provide"], "slot": "storage", "map": {}}]}, "share"),
    ({"rules": [{"id": "x", "candidates": ["provide", "entrust"], "slot": "storage", "map": {"foreign": "cross_border"}}]},
     "must be candidates"),
])
def test_table_validation(tmp_path, patch, msg):
    p = tmp_path / "t.yaml"
    p.write_text(yaml.safe_dump(patch, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError, match=msg):
        classify_rules.load(p)
