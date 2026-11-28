"""LLM classifier: prompt input, strict schema shape, deterministic post-processing, OpenAIChat, wiring.
No network: a fake ChatModel returns canned JSON; OpenAIChat runs on httpx.MockTransport."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from kb import deps, service
from kb.dummy.repository import FixtureRepository
from kb.ports import ChatModel, ChatResult
from kb.real.classifier import LLMClassifier
from kb.real.classify_prompt import SYSTEM, output_schema
from kb.real.llm import LLMError, OpenAIChat
from schemas import ClassifyRequest

LAW17, LAW26, LAW15 = "PIPA:17:1@v2023-09-15", "PIPA:26:1@v2023-09-15", "PIPA:15:1@v2023-09-15"
GUIDE, PREC = "GUIDE_UNIFIED:3-2@v2025-07", "PREC:2016do13263:s2"


class FakeChat:
    model = "fake-chat"

    def __init__(self, out):
        self.out, self.calls = out, []

    def complete(self, messages, schema_name, schema):
        self.calls.append(messages)
        self.schemas = getattr(self, "schemas", []) + [schema]
        content = self.out if isinstance(self.out, str) else json.dumps(self.out, ensure_ascii=False)
        return ChatResult(content=content, model=self.model, usage={"prompt_tokens": 10, "completion_tokens": 5})


def out(issues=(), risks=(), reqs=(), topics=()):
    return {"issues": list(issues), "risk_factors": list(risks), "legal_requirements": list(reqs),
            "insufficient_topics": list(topics)}


def issue(type_, cites, reason="r", branches=()):
    return {"type": type_, "reason": reason, "cited_chunk_ids": list(cites), "branches": list(branches)}


BRANCHES = [{"slot": "counterparty_use", "value": "delegated_only", "type": "entrust"},
            {"slot": "counterparty_use", "value": "own_use", "type": "provide"}]


def req(slots=None, ids=(LAW15, LAW17, LAW26, GUIDE, PREC), **extra):
    return ClassifyRequest(query="경품 응모자 정보를 제휴사에 넘겨도 되나", slots=slots or {},
                           evidences_with_labels=[i if isinstance(i, dict) else {"chunk_id": i, **extra} for i in ids])


def run(o, r):
    clf = LLMClassifier(FakeChat(o), FixtureRepository())
    return clf, service.classify(r, clf, FixtureRepository())


def test_implements_port_and_schema_is_strict():
    _: ChatModel = FakeChat(out())

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False and set(node["required"]) == set(node["properties"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    schema = output_schema(["E1", "E2"])
    walk(schema)
    assert schema["properties"]["issues"]["items"]["properties"]["cited_chunk_ids"]["items"] == \
        {"type": "string", "enum": ["E1", "E2"]}
    assert schema["properties"]["legal_requirements"]["items"]["properties"]["cited_chunk_ids"]["items"]["enum"] == ["E1", "E2"]


def test_prompt_takes_text_from_kb_when_request_has_none_and_skips_unknown_ids():
    chat = FakeChat(out())
    clf = LLMClassifier(chat, FixtureRepository())
    clf.classify(req(ids=(LAW17, "NOPE:1", LAW17), label="binding"))
    system, user = chat.calls[0]
    assert system == {"role": "system", "content": SYSTEM}
    text = FixtureRepository().get_chunk(LAW17).text
    assert text in user["content"] and "NOPE:1" not in user["content"]
    assert LAW17 not in user["content"] and user["content"].count("[E1]") == 1  # aliases only, no chunk_id
    assert '라벨: {"label": "binding"}' in user["content"]
    assert clf.last_stats["evidences_shown"] == 1 and clf.last_stats["evidences_without_text"] == 1
    assert chat.schemas[0] == output_schema(["E1"])  # citation enum = the aliases shown in this call


def test_aliases_map_back_to_chunk_ids_in_prompt_order():
    o = out([issue("provide", ["E2", "E5", "E2"]), issue("collect_use", ["E1"])],
            reqs=[{"party": "provider", "code": "PIPA:17", "text": "동의", "cited_chunk_ids": ["E2"]}])
    chat = FakeChat(o)
    clf = LLMClassifier(chat, FixtureRepository())
    r = service.classify(req(), clf, FixtureRepository())  # ids = LAW15, LAW17, LAW26, GUIDE, PREC → E1..E5
    assert chat.schemas[0] == output_schema(["E1", "E2", "E3", "E4", "E5"])
    assert [(i.type, i.cited_chunk_ids) for i in r.issues] == [("provide", [LAW17, PREC]), ("collect_use", [LAW15])]
    assert r.issues[0].evidence_strength == "strong"  # law + case, from the mapped ids
    assert r.legal_requirements[0].cited_chunk_ids == [LAW17] and r.legal_requirements[0].code == "PIPA:17"


def test_unknown_alias_is_left_to_the_contract_filter():
    _, r = run(out([issue("provide", ["E9"], reason="제공"), issue("collect_use", ["E1"])]), req())
    assert [i.type for i in r.issues] == ["collect_use"]
    assert [(x.topic, x.reason) for x in r.insufficient] == [("제공", "citation_not_in_evidence")]


def test_no_evidence_with_text_means_no_call():
    chat = FakeChat(out([issue("provide", ["E1"])]))
    clf = LLMClassifier(chat, FixtureRepository())
    r = service.classify(req(ids=("NOPE:1", "NOPE:2")), clf, FixtureRepository())
    assert chat.calls == [] and r.status == "insufficient_evidence"
    assert [(x.topic, x.reason) for x in r.insufficient] == [("경품 응모자 정보를 제휴사에 넘겨도 되나", "no_evidence")]
    assert clf.last_stats["evidences_shown"] == 0 and clf.last_stats["evidences_without_text"] == 2


def test_request_text_wins_over_kb():
    chat = FakeChat(out())
    LLMClassifier(chat, FixtureRepository()).classify(req(ids=(LAW17,), text="요청 본문", source_type="law"))
    assert "본문: 요청 본문" in chat.calls[0][1]["content"]


def test_unknown_slot_keeps_branches_known_slot_resolves_by_rule():
    o = out([issue(None, [LAW17, LAW26, PREC], branches=BRANCHES)])
    _, unknown = run(o, req({"counterparty_use": "unknown"}))
    [i] = unknown.issues
    assert i.type is None and [b.type for b in i.branches] == ["entrust", "provide"]
    assert i.decided_by == "llm" and i.branches[0].if_ == {"counterparty_use": "delegated_only"}

    clf, known = run(o, req({"counterparty_use": "own_use"}))
    [i] = known.issues
    assert i.type == "provide" and i.branches == [] and i.decided_by == "llm"  # v1: stays llm, counted
    assert clf.last_stats["branch_resolved_by_code"] == 1


def test_typed_issue_drops_branches_and_same_types_merge():
    o = out([issue("provide", [LAW17], branches=BRANCHES), issue("provide", [PREC, LAW17])])
    _, r = run(o, req())
    [i] = r.issues
    assert i.branches == [] and i.cited_chunk_ids == [LAW17, PREC]


def test_invalid_elements_dropped_one_by_one():
    o = out([issue("not_a_type", [LAW17]), issue("collect_use", [LAW15])],
            risks=["minor", "made_up", "minor"],
            reqs=[{"party": "nobody", "code": None, "text": "x", "cited_chunk_ids": [LAW17]}])
    clf, r = run(o, req())
    assert [i.type for i in r.issues] == ["collect_use"] and r.risk_factors == ["minor"]
    assert r.legal_requirements == []
    assert clf.last_stats["dropped"] == {"issues": 1, "risk_factors": 1, "legal_requirements": 1}


def test_untyped_issue_without_branches_and_topics_become_insufficient():
    o = out([issue(None, [LAW17], reason="판단 불가 쟁점"), issue("collect_use", [LAW15])], topics=["국외 이전 여부"])
    _, r = run(o, req())
    assert [(x.topic, x.reason) for x in r.insufficient] == [("판단 불가 쟁점", "no_evidence"), ("국외 이전 여부", "no_evidence")]
    assert r.status == "ok"


def test_hallucinated_citation_goes_through_contract_rules():
    o = out([issue("provide", ["PIPA:99@v2099-01-01"], reason="제공"), issue("collect_use", [LAW15, GUIDE])])
    _, r = run(o, req())
    assert [i.type for i in r.issues] == ["collect_use"] and r.issues[0].evidence_strength == "strong"
    assert [(x.topic, x.reason) for x in r.insufficient] == [("제공", "citation_not_in_evidence")]


def test_all_citations_invalid_is_insufficient_evidence():
    _, r = run(out([issue("provide", ["X:1"])]), req())
    assert r.status == "insufficient_evidence" and r.issues == []


def test_legal_requirement_code_must_match_a_cited_law_article():
    reqs = [{"party": "provider", "code": "PIPA:17:2", "text": "동의", "cited_chunk_ids": [LAW17]},
            {"party": "provider", "code": "PIPA:17", "text": "동의", "cited_chunk_ids": [LAW17]},
            {"party": "entruster", "code": "PIPA:99", "text": "문서", "cited_chunk_ids": [LAW26]},
            {"party": "provider", "code": "PIPA:17", "text": "안내서만", "cited_chunk_ids": [GUIDE]}]
    _, r = run(out([issue("provide", [LAW17]), issue("entrust", [LAW26])], reqs=reqs), req())
    assert [lr.code for lr in r.legal_requirements] == ["PIPA:17:2", "PIPA:17", None, None]


# ---- shared tail (both families) ----
NET50 = "NETWORK_ACT:50:1@v2024-01-01"  # fixture tags: processing_types [ad_message], obligated_parties [all]


def test_tail_risk_filter_applies_to_v1():
    o = out([issue(None, [LAW17, LAW26], branches=BRANCHES)], risks=["recipient_own_purpose", "minor"])
    clf, r = run(o, req({"counterparty_use": "unknown"}))
    assert r.risk_factors == ["minor"] and clf.last_stats["dropped_risks"] == 1
    _, r = run(o, req({"counterparty_use": "own_use"}))
    assert r.risk_factors == ["recipient_own_purpose", "minor"]


def test_tail_requirement_tag_filter_and_party_override():
    reqs = [{"party": "provider", "code": "PIPA:26:1", "text": "위탁 문서", "cited_chunk_ids": [LAW26]},  # tag entruster
            {"party": "provider", "code": "PIPA:17", "text": "제공 동의", "cited_chunk_ids": [LAW17]},  # tagged provide only
            {"party": "provider", "code": None, "text": "안내서", "cited_chunk_ids": [GUIDE]}]  # tags provider+entruster
    clf, r = run(out([issue("entrust", [LAW26])], reqs=reqs), req())
    assert [(lr.code, lr.party) for lr in r.legal_requirements] == [("PIPA:26:1", "entruster"), (None, "provider")]
    assert clf.last_stats["party_overrides"] == 1 and clf.last_stats["dropped_requirements"] == 1


@pytest.mark.parametrize("slots,query", [
    ({"issue_type": ["마케팅"]}, "응모자 정보를 제휴사에 넘긴다"),
    ({"purpose": "marketing", "data_origin": "third_party"}, "응모자 정보를 제휴사에 넘긴다"),  # third_party: ad only
    ({}, "응모자에게 홍보 문자를 보낸다"),
])
def test_tail_ad_guarantee_adds_rule_issue_with_ad_tagged_evidence(slots, query):
    o = out([issue("collect_use", [LAW15])])
    chat = FakeChat(o)
    clf = LLMClassifier(chat, FixtureRepository())
    r = service.classify(ClassifyRequest(query=query, slots=slots, evidences_with_labels=[
        {"chunk_id": i} for i in (LAW15, NET50, LAW17)]), clf, FixtureRepository())
    assert [(i.type, i.decided_by, i.cited_chunk_ids) for i in r.issues] == \
        [("collect_use", "llm", [LAW15]), ("ad_message", "rule", [NET50])]
    assert r.issues[1].evidence_strength == "moderate" and clf.last_stats["ad_guaranteed"] == 1


def test_tail_ad_guarantee_not_triggered_or_already_present_or_no_evidence():
    clf, r = run(out([issue("collect_use", [LAW15])]), req({"purpose": "event"}))
    assert [i.type for i in r.issues] == ["collect_use"] and clf.last_stats["ad_guaranteed"] == 0
    o = out([issue("ad_message", [LAW15], reason="모델이 낸 광고 쟁점")])
    clf, r = run(o, req({"purpose": "marketing", "data_origin": "third_party"}))  # third_party: no reuse guarantee
    assert [(i.type, i.decided_by) for i in r.issues] == [("ad_message", "llm")] and clf.last_stats["ad_guaranteed"] == 0
    clf, r = run(o, req({"purpose": "marketing"}))  # v1.5: our/unknown-origin data → the reuse branch is added by rule
    assert [(i.type, i.decided_by) for i in r.issues] == [("ad_message", "llm"), (None, "rule")]
    assert clf.last_stats["ad_guaranteed"] == 0 and clf.last_stats["reuse_guaranteed"] == 1
    clf, r = run(out([issue("collect_use", [LAW15])]), req({"purpose": "marketing"}))  # no ad_message-tagged input
    assert [i.type for i in r.issues] == ["collect_use", None] and clf.last_stats["ad_guarantee_insufficient"] == 1
    assert clf.last_stats["reuse_guaranteed"] == 1  # the typed collect_use is the original collection → branch added
    assert ("광고·홍보 메시지 전송", "no_evidence") in [(x.topic, x.reason) for x in r.insufficient]


def test_unparseable_output_is_upstream_error_502(monkeypatch):
    from kb.main import app
    app.dependency_overrides[deps.get_classifier] = lambda: LLMClassifier(FakeChat("not json"), FixtureRepository())
    try:
        resp = TestClient(app).post("/classify", json={"query": "q", "slots": {},
                                                       "evidences_with_labels": [{"chunk_id": LAW17}]})
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 502 and resp.json()["error"]["code"] == "HTTP_ERROR"


def test_openapi_documents_502_for_classify():
    from kb.main import app
    assert "502" in app.openapi()["paths"]["/classify"]["post"]["responses"]


# ---- OpenAIChat ----
def _chat(handler) -> OpenAIChat:
    return OpenAIChat("m-1", "sk-test", httpx.Client(transport=httpx.MockTransport(handler)), retries=0)


def test_openai_chat_request_body_and_result():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"model": "m-1-2026", "usage": {"prompt_tokens": 7, "completion_tokens": 3},
                                         "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]})
    res = _chat(handler).complete([{"role": "user", "content": "hi"}], "s", {"type": "object"})
    assert seen["temperature"] == 0 and seen["model"] == "m-1"
    assert seen["response_format"] == {"type": "json_schema",
                                       "json_schema": {"name": "s", "strict": True, "schema": {"type": "object"}}}
    assert res == ChatResult(content="{}", model="m-1-2026", usage={"prompt_tokens": 7, "completion_tokens": 3})


@pytest.mark.parametrize("resp", [
    httpx.Response(401, text="bad key"),
    httpx.Response(200, json={"choices": [{"finish_reason": "length", "message": {"content": "{"}}]}),
    httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": None, "refusal": "no"}}]}),
])
def test_openai_chat_errors(resp):
    with pytest.raises(LLMError):
        _chat(lambda _r: resp).complete([], "s", {})


# ---- wiring ----
@pytest.fixture
def fresh_deps(monkeypatch):
    for k in ("KB_MODE", "CLASSIFIER_MODE", "CLASSIFY_MODEL", "CLASSIFY_VERSION", "OPENAI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    deps.get_classifier.cache_clear()
    deps.get_repository.cache_clear()
    yield monkeypatch
    deps.get_classifier.cache_clear()
    deps.get_repository.cache_clear()


def test_classifier_mode_default_dummy(fresh_deps):
    assert type(deps.get_classifier()).__name__ == "FixtureClassifier"


def test_classifier_mode_llm_needs_model_and_key(fresh_deps):
    fresh_deps.setenv("CLASSIFIER_MODE", "llm")
    with pytest.raises(RuntimeError, match="CLASSIFY_MODEL"):
        deps.get_classifier()
    fresh_deps.setenv("CLASSIFY_MODEL", "m-1")
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        deps.get_classifier()
    fresh_deps.setenv("OPENAI_API_KEY", "sk-test")
    clf = deps.get_classifier()
    assert type(clf).__name__ == "LLMClassifierV2" and clf.chat.model == "m-1"  # default CLASSIFY_VERSION=v2
    deps.get_classifier.cache_clear()
    fresh_deps.setenv("CLASSIFY_VERSION", "v1.1")
    assert type(deps.get_classifier()).__name__ == "LLMClassifier"
    deps.get_classifier.cache_clear()
    fresh_deps.setenv("CLASSIFY_VERSION", "v9")
    with pytest.raises(RuntimeError, match="CLASSIFY_VERSION"):
        deps.get_classifier()


def test_classifier_mode_unknown_fails(fresh_deps):
    fresh_deps.setenv("CLASSIFIER_MODE", "rules")
    with pytest.raises(RuntimeError, match="not supported"):
        deps.get_classifier()


def test_prompt_v11_has_glossary_and_party_tags():
    from kb.real import slot_glossary
    assert "classify-v1.7" == __import__("kb.real.classify_prompt", fromlist=["x"]).PROMPT_VERSION
    assert slot_glossary.render() in SYSTEM and "{SLOT_GLOSSARY}" not in SYSTEM
    assert "ad_message 쟁점 하나로 따로" in SYSTEM and "근거 id(E1, E2, …)로만 인용" in SYSTEM  # ads own issue; aliases
    for key in ("counterparty_use", "counterparty", "storage", "purpose", "data_items", "data_origin"):
        assert key in slot_glossary.SLOT_VALUES and "unknown" in slot_glossary.SLOT_VALUES[key]
    for gone in ("vendor_training_use", "server_location", "subprocessor"):  # provisional keys replaced
        assert gone not in SYSTEM
    chat = FakeChat(out())
    LLMClassifier(chat, FixtureRepository()).classify(req(ids=(LAW26,)))
    assert "의무 주체 태그: entruster" in chat.calls[0][1]["content"]
    chat = FakeChat(out())  # request field wins
    LLMClassifier(chat, FixtureRepository()).classify(req(ids=(LAW26,), obligated_parties=["all"]))
    assert "의무 주체 태그: all" in chat.calls[0][1]["content"]


def test_tail_reuse_guarantee_for_v1():
    o = out([issue("ad_message", [LAW17])])
    clf, r = run(o, req({"purpose": "analytics", "data_origin": "our_member"}, ids=(LAW15, LAW17)))
    assert [(i.type, i.decided_by) for i in r.issues] == [("ad_message", "llm"), (None, "rule")]
    assert r.issues[1].cited_chunk_ids == [LAW15] and clf.last_stats["reuse_guaranteed"] == 1
    assert {b.type for b in r.issues[1].branches} == {"collect_use", "extra_purpose"}
    assert all(list(b.if_) == ["purpose_relation"] for b in r.issues[1].branches)
    clf, r = run(o, req({"purpose": "analytics", "data_origin": "third_party"}, ids=(LAW15, LAW17)))
    assert [i.type for i in r.issues] == ["ad_message"] and clf.last_stats["reuse_guaranteed"] == 0
    clf, r = run(o, req({"purpose": "marketing", "data_origin": "our_member", "counterparty_use": "own_use"}, ids=(LAW15, LAW17)))
    assert [i.type for i in r.issues] == ["ad_message"] and clf.last_stats["reuse_guaranteed"] == 0  # v1.7: own_use skip


def test_tail_cross_border_guarantee_for_v1():
    law28 = {"chunk_id": "PIPA:28-8:1@v2023-09-15", "text": "국외 이전", "source_type": "law", "article_key": "PIPA:28-8:1",
             "processing_types": ["cross_border"], "obligated_parties": ["provider"], "status": "current"}
    o = out([issue("entrust", [LAW26])])
    clf, r = run(o, req({"counterparty": "foreign_vendor"}, ids=(LAW26, law28)))
    assert [(i.type, i.decided_by) for i in r.issues] == [("entrust", "llm"), ("cross_border", "rule")]
    assert r.issues[1].cited_chunk_ids == [law28["chunk_id"]] and clf.last_stats["cross_border_guaranteed"] == 1
    clf, r = run(o, req({"storage": "foreign"}, ids=(LAW26,)))
    assert [i.type for i in r.issues] == ["entrust"] and clf.last_stats["cross_border_guarantee_insufficient"] == 1
    clf, r = run(o, req({"counterparty": "domestic_vendor"}, ids=(LAW26, law28)))
    assert [i.type for i in r.issues] == ["entrust"] and clf.last_stats["cross_border_guaranteed"] == 0


def test_tail_adds_slot_ruled_risk_by_code_for_v1():
    o = out([issue(None, [LAW17, LAW26], branches=BRANCHES)], risks=["minor"])
    clf, r = run(o, req({"counterparty_use": "own_use"}))
    assert r.risk_factors == ["minor", "recipient_own_purpose"] and clf.last_stats["added_risks"] == 1
    clf, r = run(o, req({"storage": "ai_training"}))
    assert "recipient_own_purpose" in r.risk_factors and clf.last_stats["added_risks"] == 1
    clf, r = run(o, req({"counterparty_use": "delegated_only"}))
    assert r.risk_factors == ["minor"] and clf.last_stats["added_risks"] == 0


def test_openai_chat_retries_dropped_connection(monkeypatch):
    import kb.real.llm as llm_mod
    monkeypatch.setattr(llm_mod.time, "sleep", lambda _s: None)
    calls = {"n": 0}

    def flaky(request):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.", request=request)
        return httpx.Response(200, json={"model": "m-1", "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]})

    chat = OpenAIChat("m-1", "sk-test", httpx.Client(transport=httpx.MockTransport(flaky)), retries=1)
    assert chat.complete([{"role": "user", "content": "q"}], "s", {}).content == "{}"
    assert calls["n"] == 2

    def down(request):
        raise httpx.RemoteProtocolError("Server disconnected without sending a response.", request=request)

    chat = OpenAIChat("m-1", "sk-test", httpx.Client(transport=httpx.MockTransport(down)), retries=1)
    with pytest.raises(llm_mod.LLMError):
        chat.complete([{"role": "user", "content": "q"}], "s", {})
