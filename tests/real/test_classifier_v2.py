"""classify v2: decision table (load validation) and deterministic post-processing. No network (fake ChatModel)."""
import json

import pytest
import yaml

from kb import service
from kb.dummy.repository import FixtureRepository
from kb.ports import ChatResult
from kb.real import classify_rules
from kb.real.classifier_v2 import LLMClassifierV2
from kb.real.classify_prompt_v2 import PROMPT_VERSION, SYSTEM, output_schema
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


def act(cands, cites=(LAW17, LAW26), slot=None, activity="이전", reason="r", new_collection=False):
    return {"activity": activity, "candidate_types": list(cands), "deciding_slot": slot, "new_collection": new_collection,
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
    msgs, name, schema = clf.chat.calls[0]
    shown = clf.last_stats["evidences_shown"]
    assert name == "classify_v2" and schema == output_schema([f"E{i}" for i in range(1, shown + 1)])
    assert msgs[0]["content"] == SYSTEM and PROMPT_VERSION == "classify-v2.6"
    assert "new_collection" in schema["properties"]["activities"]["items"]["properties"]
    assert t.reuse_guarantee.counterparty_use_not == {"own_use"}
    assert t.cross_border_guarantee and t.cross_border_guarantee.type == "cross_border" \
        and t.cross_border_guarantee.slot_any == {"counterparty": {"foreign_vendor"}, "storage": {"foreign"}}
    assert t.reuse_guarantee and t.reuse_guarantee.rule.id == "reuse" and "analytics" in t.reuse_guarantee.purpose_any
    assert t.ad_guarantee and "마케팅" in t.ad_guarantee.issue_type_any and "광고 문자" in t.ad_guarantee.query_contains_any
    assert "vendor_training_use" not in SYSTEM and "foreign_vendor" in SYSTEM
    assert "[ad_message] 활동 하나로 따로" in SYSTEM and "근거 id(E1, E2, …)로만 인용" in SYSTEM
    assert LAW17 not in msgs[1]["content"] and "[E1]" in msgs[1]["content"]


def test_aliases_mapped_back_before_the_table():
    o = out([act(["provide", "entrust"], cites=("E2", "E3"), slot="counterparty_use")],
            reqs=[{"party": "entruster", "code": "PIPA:26", "text": "문서", "cited_chunk_ids": ["E3"]}])
    _, r = run(o, ids=(LAW15, LAW17, LAW26), counterparty_use="delegated_only")
    [i] = r.issues
    assert i.type == "entrust" and i.cited_chunk_ids == [LAW17, LAW26] and i.evidence_strength == "moderate"
    assert r.legal_requirements[0].cited_chunk_ids == [LAW26] and r.legal_requirements[0].code == "PIPA:26"


def test_branch_issues_from_the_same_rule_merge():
    o = out([act(["provide", "entrust"], cites=(LAW17,), slot="counterparty_use", activity="맡긴다", reason="첫 이유"),
             act(["entrust", "provide"], cites=(LAW26, GUIDE), slot="counterparty_use", activity="넘긴다", reason="둘째"),
             act(["collect_use", "extra_purpose"], cites=(LAW15,), slot="purpose_relation")])
    clf, r = run(o, counterparty_use="unknown")
    assert len(r.issues) == 2 and clf.last_stats["merged_branch_issues"] == 1
    transfer = next(i for i in r.issues if "counterparty_use" in i.branches[0].if_)
    assert transfer.reason == "첫 이유" and transfer.cited_chunk_ids == [LAW17, LAW26, GUIDE]
    assert transfer.evidence_strength == "strong" and transfer.decided_by == "rule"  # strength from the union
    assert branches(transfer) == [("counterparty_use", "delegated_only", "entrust"), ("counterparty_use", "own_use", "provide")]
    # guard branches merge by guard + type
    o = out([act(["cross_border"], cites=(LAW26,), activity="국외 서버"), act(["cross_border"], cites=(LAW17,), activity="국외 업체")])
    clf, r = run(o, counterparty="domestic_vendor", storage="unknown")
    [i] = r.issues
    assert i.type is None and i.cited_chunk_ids == [LAW26, LAW17] and clf.last_stats["merged_branch_issues"] == 1


def test_branch_issues_over_the_same_candidate_pair_merge_across_rules():
    """v2.4: the SaaS shape — one [provide, entrust] activity on counterparty_use (null) and one on storage (unknown)
    become ONE type=null issue whose branches keep both slots' conditions; citations union."""
    o = out([act(["provide", "entrust"], cites=(LAW17,), slot="counterparty_use", activity="SaaS에 넘긴다", reason="첫"),
             act(["provide", "entrust"], cites=(LAW26, GUIDE), slot="storage", activity="AI 학습에 쓸 수도", reason="둘")])
    clf, r = run(o, counterparty="foreign_vendor", counterparty_use=None, storage="unknown")
    [i] = r.issues
    assert i.type is None and i.decided_by == "rule" and i.reason == "첫" and i.cited_chunk_ids == [LAW17, LAW26, GUIDE]
    assert branches(i) == [("counterparty_use", "delegated_only", "entrust"), ("counterparty_use", "own_use", "provide"),
                           ("storage", "ai_training", "provide"), ("storage", "domestic_no_train", "entrust")]
    assert clf.last_stats["merged_branch_issues"] == 1
    # a different pair never merges with it
    o = out([act(["provide", "entrust"], cites=(LAW17,), slot="counterparty_use"),
             act(["collect_use", "extra_purpose"], cites=(LAW15,), slot="purpose_relation")])
    clf, r = run(o, counterparty_use="unknown")
    assert len(r.issues) == 2 and clf.last_stats["merged_branch_issues"] == 0
    # a resolved rule and a branching rule on the same pair stay apart (typed issue + branch issue)
    o = out([act(["provide", "entrust"], cites=(LAW17,), slot="counterparty_use"),
             act(["provide", "entrust"], cites=(LAW26,), slot="storage")])
    _, r = run(o, counterparty_use="own_use", storage="unknown")
    assert sorted((str(i.type), len(i.branches)) for i in r.issues) == [("None", 2), ("provide", 0)]


def test_tail_reuse_guarantee_adds_purpose_relation_branch_by_rule():
    """v2.4: purpose marketing/analytics on own (or unknown-origin) data with no reuse issue → the reuse rule's
    purpose_relation branch is added by rule, citing the input evidences tagged collect_use / extra_purpose."""
    reqs = [{"party": "provider", "code": "PIPA:15", "text": "수집 동의", "cited_chunk_ids": [LAW15]}]
    o = out([act(["ad_message"], cites=(NET50,), activity="광고 문자")], reqs=reqs,
            topics=["당초 수집 목적과의 관련성 근거 없음", "국외 이전 여부 근거 없음"])
    clf, r = run(o, query="구매 이력을 분석해 맞춤형 광고 문자를 보낸다", purpose="marketing", data_origin=None)
    assert [(i.type, i.decided_by) for i in r.issues] == [("ad_message", "llm"), (None, "rule")]
    reuse = r.issues[1]
    assert reuse.cited_chunk_ids == [LAW15] and reuse.evidence_strength == "moderate"  # LAW15 tagged collect_use
    assert branches(reuse) == [("purpose_relation", "covered", "collect_use"), ("purpose_relation", "related", "collect_use"),
                               ("purpose_relation", "unrelated", "extra_purpose")]
    assert clf.last_stats["reuse_guaranteed"] == 1 and clf.last_stats["ad_guaranteed"] == 0
    assert [lr.code for lr in r.legal_requirements] == ["PIPA:15"]  # kept: collect_use is now a branch type
    assert [x.topic for x in r.insufficient] == ["국외 이전 여부 근거 없음"] and clf.last_stats["dropped_topics"] == 1
    # not triggered: third-party data, or another purpose; not added twice when the model gave the reuse activity
    clf, r = run(out([act(["ad_message"], cites=(NET50,))]), purpose="marketing", data_origin="third_party")
    assert [i.type for i in r.issues] == ["ad_message"] and clf.last_stats["reuse_guaranteed"] == 0
    clf, r = run(out([act(["ad_message"], cites=(NET50,))]), purpose="event")
    assert clf.last_stats["reuse_guaranteed"] == 0
    o = out([act(["ad_message"], cites=(NET50,)), act(["collect_use", "extra_purpose"], cites=(LAW15,), slot="purpose_relation")])
    clf, r = run(o, purpose="analytics", data_origin="our_member")
    assert len(r.issues) == 2 and clf.last_stats["reuse_guaranteed"] == 0
    clf, r = run(out([act(["extra_purpose"], cites=(LAW15,))]), purpose="analytics")  # typed extra_purpose = decided
    assert clf.last_stats["reuse_guaranteed"] == 0
    # a typed collect_use alone is the ORIGINAL collection (e2e 2026-11-13 ads shape) → the branch is still added
    o = out([act(["collect_use"], cites=(LAW15,), activity="주문 처리 목적으로 수집"), act(["ad_message"], cites=(NET50,))])
    clf, r = run(o, purpose="marketing")
    assert [i.type for i in r.issues] == ["collect_use", "ad_message", None] and clf.last_stats["reuse_guaranteed"] == 1
    # no evidence tagged collect_use / extra_purpose → insufficient topic
    clf, r = run(out([act(["ad_message"], cites=(NET50,))]), ids=(NET50, GUIDE), purpose="marketing")
    assert clf.last_stats["reuse_guarantee_insufficient"] == 1
    assert ("보유 개인정보의 재이용(수집 목적과의 관련성)", "no_evidence") in [(x.topic, x.reason) for x in r.insufficient]


def test_original_collection_of_held_data_is_dropped_v26():
    """v2.6 policy: a lone collect_use activity with data_origin=our_member and new_collection=false is the original
    collection → dropped (counted); a new collection (flag true) or data_origin ≠ our_member keeps it."""
    o = out([act(["collect_use"], cites=(LAW15,), activity="회원 연락처를 수집한다"),
             act(["provide", "entrust"], slot="counterparty_use")])
    clf, r = run(o, data_origin="our_member", counterparty_use="delegated_only")
    assert [(i.type, i.decided_by) for i in r.issues] == [("entrust", "rule")] and clf.last_stats["dropped_original_collection"] == 1
    clf, r = run(o, data_origin=None, counterparty_use="delegated_only")
    assert [i.type for i in r.issues] == ["collect_use", "entrust"] and clf.last_stats["dropped_original_collection"] == 0
    o2 = out([act(["collect_use"], cites=(LAW15,), activity="응모 폼으로 정보를 새로 받는다", new_collection=True)])
    clf, r = run(o2, data_origin="our_member")
    assert [i.type for i in r.issues] == ["collect_use"] and clf.last_stats["dropped_original_collection"] == 0
    # the reuse pair is a branch, never dropped; everything dropped → insufficient_evidence
    o3 = out([act(["collect_use", "extra_purpose"], cites=(LAW15,), slot="purpose_relation")])
    clf, r = run(o3, data_origin="our_member", purpose="analytics")
    assert [i.type for i in r.issues] == [None]
    clf, r = run(out([act(["collect_use"], cites=(LAW15,))]), data_origin="our_member")
    assert r.status == "insufficient_evidence" and clf.last_stats["dropped_original_collection"] == 1


def test_reuse_guarantee_skips_own_use_provision_v26():
    o = out([act(["provide", "entrust"], slot="counterparty_use"), act(["ad_message"], cites=(NET50,))])
    clf, r = run(o, purpose="marketing", data_origin="our_member", counterparty_use="own_use")
    assert [i.type for i in r.issues] == ["provide", "ad_message"] and clf.last_stats["reuse_guaranteed"] == 0
    clf, r = run(o, purpose="marketing", data_origin="our_member", counterparty_use="delegated_only")
    assert [i.type for i in r.issues] == ["entrust", "ad_message", None] and clf.last_stats["reuse_guaranteed"] == 1


LAW28 = {"chunk_id": "PIPA:28-8:1@v2023-09-15", "text": "국외 이전", "source_type": "law", "article_key": "PIPA:28-8:1",
         "processing_types": ["cross_border"], "obligated_parties": ["provider"], "status": "current"}


def test_tail_cross_border_guarantee_adds_typed_issue_by_rule():
    """v2.5: counterparty=foreign_vendor or storage=foreign with no cross_border issue → a typed cross_border issue is
    added by rule, citing the input evidences tagged cross_border (the core PIPA:28-8:1 when /search injected it)."""
    o = out([act(["provide", "entrust"], cites=(LAW17, LAW26), slot="counterparty_use", activity="SaaS 처리")])
    clf, r = run(o, ids=(LAW15, LAW17, LAW26, LAW28), counterparty="foreign_vendor", storage="unknown")
    assert [(i.type, i.decided_by) for i in r.issues] == [(None, "rule"), ("cross_border", "rule")]
    assert r.issues[1].cited_chunk_ids == [LAW28["chunk_id"]] and r.issues[1].evidence_strength == "moderate"
    assert clf.last_stats["cross_border_guaranteed"] == 1
    clf, r = run(o, ids=(LAW15, LAW17, LAW26, LAW28), counterparty="domestic_vendor", storage="foreign")
    assert [i.type for i in r.issues][-1] == "cross_border" and clf.last_stats["cross_border_guaranteed"] == 1
    # not triggered (domestic vendor, storage unknown); not added twice when the model gave it (guard resolves it)
    clf, r = run(o, ids=(LAW15, LAW17, LAW26, LAW28), counterparty="domestic_vendor")
    assert [i.type for i in r.issues] == [None] and clf.last_stats["cross_border_guaranteed"] == 0
    o2 = out([act(["cross_border"], cites=(LAW28["chunk_id"],), activity="국외 이전")])
    clf, r = run(o2, ids=(LAW15, LAW17, LAW26, LAW28), counterparty="foreign_vendor")
    assert [(i.type, i.decided_by) for i in r.issues] == [("cross_border", "rule")] and clf.last_stats["cross_border_guaranteed"] == 0
    # no evidence tagged cross_border → insufficient topic
    clf, r = run(o, counterparty="foreign_vendor")
    assert clf.last_stats["cross_border_guarantee_insufficient"] == 1
    assert ("개인정보의 국외 이전", "no_evidence") in [(x.topic, x.reason) for x in r.insufficient]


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
               purpose="analytics")  # a determined slot; marketing would also trigger the ad guarantee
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


def test_ad_guarantee_runs_before_the_requirement_filter():
    reqs = [{"party": "provider", "code": "NETWORK_ACT:50", "text": "수신 동의", "cited_chunk_ids": [NET50]}]
    o = out([act(["collect_use", "extra_purpose"], cites=(LAW15,), slot="purpose_relation", activity="광고에 재이용")], reqs=reqs)
    clf, r = run(o, query="구매 이력으로 맞춤형 광고 문자를 보낸다", purpose="marketing")
    assert [(i.type, i.decided_by) for i in r.issues] == [(None, "rule"), ("ad_message", "rule")]
    assert [(lr.code, lr.party) for lr in r.legal_requirements] == [("NETWORK_ACT:50", "all")]  # kept + party from tag
    assert clf.last_stats["ad_guaranteed"] == 1 and clf.last_stats["party_overrides"] == 1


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
    ({"ad_guarantee": {"issue_type_any": ["광고"]}}, "issue_type has no value"),
    ({"ad_guarantee": {"purpose_any": ["ads"]}}, "no value"),
    ({"reuse_guarantee": {"purpose_any": ["marketing"], "rule": "nope"}}, "not in rules"),
    ({"cross_border_guarantee": {"slot_any": {"counterparty": ["mars"]}}}, "no value"),
    ({"rules": [{"id": "reuse", "candidates": ["collect_use", "extra_purpose"], "slot": "purpose_relation", "map": {"covered": "collect_use"}}],
      "reuse_guarantee": {"purpose_any": ["marketing"], "rule": "reuse", "counterparty_use_not": ["mars"]}}, "no value"),
    ({"cross_border_guarantee": {"slot_any": {}}}, "at least one slot"),
    ({"reuse_guarantee": {"purpose_any": ["marketing"], "data_origin_not": ["mars"], "rule": "reuse"}}, "no value"),
    ({"rules": [{"id": "reuse", "candidates": ["collect_use", "extra_purpose"], "slot": "purpose_relation", "map": {}}],
      "reuse_guarantee": {"rule": "reuse", "satisfied_by_types": ["provide"]}}, "must be candidates"),
])
def test_table_validation(tmp_path, patch, msg):
    p = tmp_path / "t.yaml"
    p.write_text(yaml.safe_dump(patch, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError, match=msg):
        classify_rules.load(p)


def test_tail_adds_slot_ruled_risk_by_code():
    o = out([act(["provide", "entrust"], slot="counterparty_use")], risks=["minor"])
    clf, r = run(o, ids=(LAW17, LAW26), counterparty_use="own_use")
    assert r.risk_factors == ["minor", "recipient_own_purpose"] and clf.last_stats["added_risks"] == 1
    clf, r = run(o, ids=(LAW17, LAW26), counterparty_use="unknown")
    assert r.risk_factors == ["minor"] and clf.last_stats["added_risks"] == 0
    o = out([act(["provide", "entrust"], slot="counterparty_use")], risks=["recipient_own_purpose"])
    clf, r = run(o, ids=(LAW17, LAW26), counterparty_use="own_use")
    assert r.risk_factors == ["recipient_own_purpose"] and clf.last_stats["added_risks"] == 0  # already there → not twice


LAW26_6 = {"chunk_id": "PIPA:26:6@v2023-09-15", "text": "재위탁 동의", "source_type": "law", "article_key": "PIPA:26:6",
           "processing_types": ["re_entrust"], "obligated_parties": ["entrustee"], "status": "current"}


def test_tail_re_entrust_guarantee_adds_typed_issue_when_sub_vendor_named():
    o = out([act(["entrust"], cites=(LAW26,), activity="배송 업무 위탁")])
    ids = (LAW15, LAW17, LAW26, LAW26_6)
    clf, r = run(o, ids=ids, counterparty="domestic_vendor", counterparty_use="delegated_only",
                 sub_vendor_name="오메가물류")
    assert [(i.type, i.decided_by) for i in r.issues][-1] == ("re_entrust", "rule")
    assert r.issues[-1].cited_chunk_ids == [LAW26_6["chunk_id"]]
    assert clf.last_stats["re_entrust_guaranteed"] == 1
    # no sub-vendor → not triggered; empty string counts as absent
    for sub in (None, "", "  "):
        clf, r = run(o, ids=ids, counterparty="domestic_vendor", counterparty_use="delegated_only", sub_vendor_name=sub)
        assert "re_entrust" not in [i.type for i in r.issues] and clf.last_stats["re_entrust_guaranteed"] == 0
    # no evidence tagged re_entrust → insufficient topic
    clf, r = run(o, counterparty="domestic_vendor", sub_vendor_name="오메가물류")
    assert clf.last_stats["re_entrust_guarantee_insufficient"] == 1


def test_re_entrust_guarantee_is_loaded_from_the_table():
    t = classify_rules.load()
    assert t.re_entrust_guarantee and t.re_entrust_guarantee.type == "re_entrust"
    assert t.re_entrust_guarantee.present_any == ("sub_vendor_name",)


NET50_TAGGED = {"chunk_id": NET50, "text": "광고성 정보 전송", "source_type": "law", "article_key": "NETWORK_ACT:50",
                "processing_types": ["ad_message"], "obligated_parties": ["all"], "status": "current"}


def test_service_notice_is_not_an_ad():
    o = out([act(["entrust"], cites=(LAW26,), activity="알림 발송 위탁"),
             act(["ad_message"], cites=(NET50,), activity="알림 문자 전송")])
    ids = (LAW15, LAW17, LAW26, NET50_TAGGED)
    clf, r = run(o, query="문자 업체로 배송 출발 알림을 보내요", ids=ids,
                 issue_type=["제공/위탁"], counterparty="domestic_vendor", counterparty_use="delegated_only", purpose="service")
    assert "ad_message" not in [i.type for i in r.issues]
    clf, r = run(o, query="문자 업체로 배송 알림이랑 홍보 문자를 보내요", ids=ids,
                 issue_type=["제공/위탁"], counterparty="domestic_vendor", counterparty_use="delegated_only", purpose="service")
    assert "ad_message" in [i.type for i in r.issues]


def test_pair_rule_picked_when_determined_slots_agree():
    o = out([act(["provide", "entrust"], cites=(LAW17, LAW26), activity="업무 위탁")])
    clf, r = run(o, counterparty="domestic_vendor", counterparty_use="delegated_only", storage="domestic_no_train")
    assert [i.type for i in r.issues] == ["entrust"]
    clf, r = run(o, counterparty="domestic_vendor", counterparty_use="delegated_only", storage="foreign")
    assert "entrust" in [i.type for i in r.issues]
    clf, r = run(o, counterparty="domestic_vendor", counterparty_use="delegated_only", storage="ai_training")
    assert "entrust" not in [i.type for i in r.issues] and "provide" not in [i.type for i in r.issues]
