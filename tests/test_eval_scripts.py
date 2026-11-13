"""scripts/build_qa_gold.py ref resolution and scripts/eval_search.py metrics (pure functions only)."""
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[1] / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gold = _load("build_qa_gold")
ev = _load("eval_search")


def test_article_keys_resolve_bare_refs_and_aliases():
    assert gold.article_keys("§17, §22의2") == ["PIPA:17", "PIPA:22-2"]
    assert gold.article_keys("보호법 §15 §15") == ["PIPA:15"]
    assert gold.article_keys("정보통신망법 §50, 시행령 §9") == ["NETWORK_ACT:50", "PIPA_DECREE:9"]
    assert gold.article_keys("없음") == []
    with pytest.raises(ValueError):
        gold.article_keys("민법 §750")


def test_item_metrics_article_level():
    m = ev.item_metrics(["PIPA:63", "PIPA:17", "PIPA:22", "PIPA:1", "PIPA:2", "PIPA:26"], ["PIPA:17", "PIPA:26"])
    assert m == {"recall5": 0.5, "hit5": True, "rr": 0.5, "first_rank": 2}
    assert ev.item_metrics(["PIPA:1"], ["PIPA:17"]) == {"recall5": 0.0, "hit5": False, "rr": 0.0, "first_rank": None}


def test_settings_for_labels():
    assert not ev.settings_for("baseline").any
    s = ev.settings_for("A+B+C")
    assert s.citation_expansion and s.term_expansion and s.hybrid and s.label == "A+B+C"
    assert ev.settings_for("B").label == "B"  # A is the default but a label names exactly the flags on
    assert ev.settings_for("v2-default") == ev.SearchSettings.v21() and ev.canonical("v2-default") == "v2-default"
    assert ev.select_for("v2-default") == ev.LEGACY_SELECT == ev.select_for("A")
    assert ev.select_for("v2.1") == {}  # the contract constant (2)
    # flag labels stay v2.1-based (no cap, no injection) so their rows stay comparable; v3 = the current defaults
    assert not s.core_first and s.max_per_article is None
    assert ev.settings_for("v3") == ev.SearchSettings() and ev.select_for("v3") == {"max_per_article": 1}
    assert ev.settings_for("v2.1-cap1") == ev.SearchSettings.v21() and ev.select_for("v2.1-cap1") == {"max_per_article": 1}


def test_labels_are_canonical_and_validated():
    assert ev.canonical("B+A") == "A+B" and ev.canonical("baseline") == "baseline"
    for bad in ("X", "A+A", "A+", ""):
        with pytest.raises(ValueError):
            ev.canonical(bad)


def test_has_row_matches_label_exactly():
    text = "| 2026-11-11 | A ... | `data/eval/results/2026-11-11_A+B.json` |\n"
    assert ev.has_row("`data/eval/results/2026-11-12T091502_v2.1.json` |", "v2.1")
    assert not ev.has_row("`data/eval/results/2026-11-12T091502_v2x1.json` |", "v2.1")
    assert ev.has_row(text, "A+B")
    assert not ev.has_row(text, "A") and not ev.has_row(text, "B")
    assert ev.has_row("x `data/eval/results/2026-10-01_baseline.json` |", "baseline")


def test_merge_takes_gold_from_keys_and_question_from_pdf():
    pdf = [{"id": "QA:001", "question": "Q1?", "gold_article_keys": ["PIPA:2"], "source": "s1"},
           {"id": "QA:002", "question": "Q2?", "gold_article_keys": ["PIPA:15"], "source": "s2"}]
    keys = [{"id": "QA:001", "gold_article_keys": ["PIPA:2"], "source": "s1"},
            {"id": "SMOKE:001", "gold_article_keys": ["PIPA:17"], "source": "smoke"}]
    rows, problems = gold.merge(keys, pdf, "모음집")
    assert [r["id"] for r in rows] == ["QA:001", "SMOKE:001"]
    assert rows[0] == {"id": "QA:001", "question": "Q1?", "gold_article_keys": ["PIPA:2"], "source": "모음집 s1"}
    assert rows[1]["source"] == "smoke"
    assert rows[1]["question"] == gold.SMOKE["question"]
    assert problems == ["QA:002: in the PDF contents but not in the keys file"]
    _, problems = gold.merge([{"id": "QA:001", "gold_article_keys": ["PIPA:3"], "source": "s1"}], pdf[:1], "t")
    assert problems and "PIPA:3" in problems[0]
    assert all("question" not in r for r in gold.keys_only(pdf))


def test_committed_keys_file_has_no_question_text():
    rows = gold.read_jsonl(gold.KEYS_PATH)
    assert rows and all(set(r) == set(gold.KEY_FIELDS) for r in rows)
    assert rows[-1]["id"] == gold.SMOKE["id"] and len(rows) == 100
    assert rows[0]["source"] == "목차 1번 (본문 3쪽, §2)"  # no PDF title


def test_insert_row_goes_into_the_table_not_after_later_sections():
    text = "# t\n\n| 날짜 | x |\n|---|---|\n| 2026-11-11 | a |\n\n## 결론\n\n- note\n"
    out = ev.insert_row(text, "| 2026-11-12 | b |")
    assert out == "# t\n\n| 날짜 | x |\n|---|---|\n| 2026-11-11 | a |\n| 2026-11-12 | b |\n\n## 결론\n\n- note\n"
    assert ev.insert_row("# t\n", "| 2026-11-12 | b |") == "# t\n| 2026-11-12 | b |\n"
    two = "| 2026-11-11 | a |\n\n## 판정\n\n| 2026-11-12 | classify |\n"
    assert ev.insert_row(two, "| 2026-11-12 | b |") == "| 2026-11-11 | a |\n| 2026-11-12 | b |\n\n## 판정\n\n| 2026-11-12 | classify |\n"


class _CountingInner:
    model = "m"

    def __init__(self):
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        return [[0.0] for _ in texts]


def test_cached_embedder_offline_fails_on_miss_without_api(tmp_path, monkeypatch):
    cache = tmp_path / "q.json"
    cache.write_text('{"m\\thit": [1.0]}')
    monkeypatch.setattr(ev, "make_embedder", lambda: pytest.fail("API embedder created offline"))
    emb = ev.CachedEmbedder(cache, "m", 1)  # offline is the default
    assert emb.embed(["hit"]) == [[1.0]]
    with pytest.raises(SystemExit) as e:
        emb.embed(["hit", "miss"])
    assert e.value.code == 2 and emb.misses == 0
    assert cache.read_text() == '{"m\\thit": [1.0]}'


def test_cached_embedder_online_calls_api_on_miss(tmp_path, monkeypatch):
    inner = _CountingInner()
    monkeypatch.setattr(ev, "make_embedder", lambda: inner)
    emb = ev.CachedEmbedder(tmp_path / "q.json", "m", 1, offline=False)
    assert emb.embed(["a", "b"]) == [[0.0], [0.0]]
    assert emb.embed(["a"]) == [[0.0]] and inner.calls == 1 and emb.misses == 2


def test_eval_search_cli_defaults_offline():
    p = ev.build_parser()
    assert p.parse_args([]).online is False
    assert p.parse_args(["B", "--offline"]).online is False
    assert p.parse_args(["B", "--online"]).online is True
    with pytest.raises(SystemExit):
        p.parse_args(["--offline", "--online"])


# ---- eval_classify ----
ec = _load("eval_classify")


def test_eval_classify_cli_defaults_offline():
    p = ec.build_parser()
    assert p.parse_args([]).online is False and p.parse_args(["--online"]).online is True


# ---- eval_e2e ----
e2e = _load("eval_e2e")


def test_eval_e2e_cli_defaults_offline_and_flag_d():
    p = e2e.build_parser()
    a = p.parse_args([])
    assert a.online is False and a.slot_enrichment is False and a.k == 3 and a.runs == 1
    assert p.parse_args(["--online", "--slot-enrichment"]).slot_enrichment is True
    assert ev.settings_for("A+D").slot_enrichment and ev.canonical("D+A") == "A+D"


def test_eval_e2e_labels_and_coverage():
    from schemas import Evidence

    def law(cid, key, status="current"):
        return Evidence(chunk_id=cid, text="t", source_type="law", source_title="l", law_area="pipa", status=status,
                        article_key=key, effective_date="2026-09-11")
    guide = Evidence(chunk_id="G:1", text="t", source_type="guide", source_title="g", law_area="pipa", status="current",
                     published_date="2025-07-01")
    evs = [law("PIPA:26:1@v1", "PIPA:26:1"), guide, law("PIPA:17@v2", "PIPA:17", status="pending")]
    labels = e2e.simulate_labels(evs)
    assert labels == [{"chunk_id": "PIPA:26:1@v1", "is_valid": True, "binding": True},
                      {"chunk_id": "G:1", "is_valid": True, "binding": False},
                      {"chunk_id": "PIPA:17@v2", "is_valid": False, "binding": True}]
    cov = e2e.coverage(evs, ["PIPA:17", "PIPA:26", "NETWORK_ACT:50"])
    assert cov["coverage"] == round(2 / 3, 3) and cov["missing"] == ["NETWORK_ACT:50"]
    assert cov["gold_ranks"] == {"PIPA:17": 2, "PIPA:26": 1, "NETWORK_ACT:50": None}
    assert cov["chunk_coverage"] is None and cov["chunk_found"] == []
    # paragraph level: the exact article_key must be present (26:1 yes, 26:5 no); article level unchanged
    cov = e2e.coverage(evs, ["PIPA:26"], chunk_keys=["PIPA:26:1", "PIPA:26:5", "PIPA:17"])
    assert cov["coverage"] == 1.0 and cov["chunk_coverage"] == round(2 / 3, 3) and cov["chunk_missing"] == ["PIPA:26:5"]
    summ = e2e.coverage_summary({"a": {**cov, "n": 5, "extra": 1}, "b": {**cov, "coverage": 0.5, "chunk_coverage": None, "n": 3, "extra": 0}})
    assert summ == {"coverage_mean": 0.75, "items_full_coverage": 1, "chunk_coverage_mean": 0.667,
                    "evidences_per_request": 4.0, "extra_per_request": 0.5}


def test_cached_chat_offline_miss_exits_without_call(tmp_path, monkeypatch):
    chat = ec.CachedChat(tmp_path / "c.json", "m", offline=True, api_key="sk-x")
    monkeypatch.setattr(chat._api, "complete", lambda *a: pytest.fail("API called offline"))
    with pytest.raises(SystemExit) as e:
        chat.complete([{"role": "user", "content": "q"}], "s", {})
    assert e.value.code == 2 and not (tmp_path / "c.json").exists()


def test_cached_chat_online_caches_by_request_body(tmp_path, monkeypatch):
    from kb.ports import ChatResult
    calls = []
    chat = ec.CachedChat(tmp_path / "c.json", "m", offline=False, api_key="sk-x")
    monkeypatch.setattr(chat._api, "complete",
                        lambda *a: calls.append(a) or ChatResult(content="{}", model="m", usage={"prompt_tokens": 1}))
    msgs = [{"role": "user", "content": "q"}]
    assert chat.complete(msgs, "s", {}).content == "{}"
    again = ec.CachedChat(tmp_path / "c.json", "m", offline=True)  # reload from disk, offline
    assert again.complete(msgs, "s", {}).content == "{}" and len(calls) == 1
    with pytest.raises(SystemExit):
        again.complete([{"role": "user", "content": "other"}], "s", {})
    with pytest.raises(SystemExit):  # another model is another key
        ec.CachedChat(tmp_path / "c.json", "m2", offline=True).complete(msgs, "s", {})


def test_classify_score():
    from schemas import Branch, ClassifyResult, Issue
    res = ClassifyResult.model_validate({"status": "ok", "risk_factors": ["recipient_own_purpose"], "issues": [
        {"type": "collect_use", "reason": "r", "decided_by": "llm", "cited_chunk_ids": ["A"], "evidence_strength": "weak"},
        {"type": None, "reason": "r", "decided_by": "llm", "cited_chunk_ids": ["A"], "evidence_strength": "weak",
         "branches": [{"if": {"s": "x"}, "type": "entrust"}, {"if": {"s": "maybe"}, "type": "provide"}]}],
        "insufficient": [{"topic": "t", "reason": "no_evidence"}],
        "legal_requirements": [{"party": "provider", "code": "PIPA:17:1", "text": "t", "cited_chunk_ids": ["A"]}]})
    raw = res.model_copy(deep=True)
    raw.issues[0].cited_chunk_ids = ["A", "FAKE"]
    expect = {"status": "ok", "types_core": [], "types_secondary": ["collect_use", "ad_message"],
              "types_forbidden": ["provide"],
              "branch": {"slot": "s", "values": {"x": "entrust", "y": "provide"}},
              "risk_required": ["recipient_own_purpose"], "risk_forbidden": [],
              "requirements": [{"article": "PIPA:17", "party": "provider"},
                               {"article": "NETWORK_ACT:50", "party": "all", "bonus": True}]}
    m = ec.score(expect, res, raw, {"A"})
    assert m == {"status": True, "type_acc_core": True, "type_acc_full": False, "forbidden": True, "branch_exp": True, "branch_prod": True,
                 "branch_ok": True, "branch_exact": False, "risk": True, "req_recall": 1.0, "req_bonus": 0.0,
                 "oob_cite": 0.25, "insufficient": 1}
    assert ec.passed(m) is False  # oob citation before filtering
    expect["branch"] = None
    m2 = ec.score(expect, res, raw, {"A"})
    assert m2["branch_ok"] is False and m2["branch_exp"] is False
    # allowed_slots: conditions on another slot inside the same branch issue are ignored (classify-v2.4 merge)
    res.issues[1].branches.append(Branch.model_validate({"if": {"other": "v"}, "type": "provide"}))
    expect["branch"] = {"slot": "s", "values": {"x": "entrust", "maybe": "provide"}}
    assert ec.score(expect, res, raw, {"A"})["branch_ok"] is False
    expect["branch"]["allowed_slots"] = ["other"]
    m3 = ec.score(expect, res, raw, {"A"})
    assert m3["branch_ok"] is True and m3["branch_exact"] is True
    # holdout extension: any_slot + types (the issue may hang on one or several of the slots), secondary_slots
    # (an extra unresolved issue on those slots is allowed, not required)
    expect["branch"] = {"any_slot": ["s", "other"], "types": ["entrust", "provide"]}
    m4 = ec.score(expect, res, raw, {"A"})
    assert m4["branch_ok"] is True and m4["branch_exact"] is True
    assert ec.score({**expect, "branch": {"any_slot": ["other"], "types": ["entrust", "provide"]}}, res, raw, {"A"})["branch_ok"] is False
    assert ec.score({**expect, "branch": {"any_slot": ["s", "other"], "types": ["entrust"]}}, res, raw, {"A"})["branch_ok"] is False
    res.issues.append(Issue(type=None, reason="r", decided_by="rule", cited_chunk_ids=["A"], evidence_strength="weak",
                            branches=[Branch.model_validate({"if": {"purpose_relation": "covered"}, "type": "collect_use"})]))
    assert ec.score(expect, res, raw, {"A"})["branch_ok"] is False  # two unresolved issues
    expect["branch"]["secondary_slots"] = ["purpose_relation"]
    assert ec.score(expect, res, raw, {"A"})["branch_ok"] is True
    res.issues.pop()
    assert ec.score(expect, res, raw, {"A"})["branch_ok"] is True  # secondary is allowed, not required
    assert ec.cost_usd("gpt-4.1-mini", {"prompt_tokens": 1_000_000, "completion_tokens": 0}) == 0.4
    assert ec.cost_usd("unknown-model", {}) is None


def test_cached_chat_no_cache_always_calls_and_never_writes(tmp_path, monkeypatch):
    from kb.ports import ChatResult
    calls = []
    chat = ec.CachedChat(tmp_path / "c.json", "m", offline=False, api_key="sk-x", use_cache=False)
    monkeypatch.setattr(chat._api, "complete", lambda *a: calls.append(a) or ChatResult(content="{}", model="m", usage={}))
    msgs = [{"role": "user", "content": "q"}]
    chat.complete(msgs, "s", {})
    chat.complete(msgs, "s", {})
    assert len(calls) == 2 and chat.misses == 2 and not (tmp_path / "c.json").exists()
    with pytest.raises(SystemExit):
        ec.CachedChat(tmp_path / "c.json", "m", offline=True, api_key="sk-x", use_cache=False).complete(msgs, "s", {})
    with pytest.raises(SystemExit):
        ec.main(["--no-cache"])  # needs --online


def test_item_record_moves_raw_output_and_write_results_marks_partial(tmp_path):
    from schemas import ClassifyResult

    class Rec:
        raw = ClassifyResult(status="insufficient_evidence")
    res = ClassifyResult(status="insufficient_evidence")
    m = {k: True for k in ec.PASS_KEYS} | {"req_recall": 1.0, "oob_cite": 0.0}
    it = ec.item_record({"id": "a"}, 0, res, Rec(), {"usage": {"prompt_tokens": 1}, "content": "{\"x\": 1}"}, m, 12, "gpt-4.1-mini")
    assert it["raw_output"] == '{"x": 1}' and "content" not in it["stats"] and it["pass"] is True
    out = tmp_path / "r.json"
    ec.write_results(out, {"label": "t"}, [it], None)
    data = json.loads(out.read_text())
    assert data["partial"] is True and data["summary"] is None and data["items"][0]["raw_output"] == '{"x": 1}'
    ec.write_results(out, {"label": "t"}, [it], {"pass": 1})
    assert json.loads(out.read_text())["partial"] is False


def test_summarize_stability_across_runs():
    def item(i, run, ok, sig):
        m = {k: True for k in ("status", "type_acc_core", "type_acc_full", "forbidden", "branch_exp", "branch_prod",
                               "branch_ok", "branch_exact", "risk")}
        m.update(req_recall=1.0, req_bonus=None, oob_cite=0.0, insufficient=0)
        return {"id": i, "run": run, "metrics": m, "pass": ok, "signature": sig, "decided_by_rule": 1,
                "stats": {"usage": {"prompt_tokens": 1, "completion_tokens": 1}, "table_unmatched": 1},
                "latency_ms": 10, "cost_usd": 0.001}
    s = ec.summarize([item("a", 0, True, [["x"], []]), item("a", 1, False, [["y"], []]),
                      item("b", 0, True, [[], []]), item("b", 1, True, [[], []])])
    assert s["runs"] == 2 and s["items_pass_all_runs"] == 1 and s["branch_consistency"] == 0.5
    assert s["per_item"]["a"] == {"pass_rate": 0.5, "branch_consistent": False}
    assert s["table_unmatched"] == 4 and s["decided_by_rule"] == 4


def test_eval_e2e_rel_accepts_relative_and_outside_paths():
    from pathlib import Path
    assert e2e.rel(Path("data/eval/results/x.json")) == "data/eval/results/x.json"
    assert e2e.rel(e2e.ROOT / "data/eval/results/x.json") == "data/eval/results/x.json"
    assert e2e.rel(Path("/tmp/x.json")) == "/tmp/x.json"


def test_eval_e2e_variant_label():
    p = e2e.build_parser()
    assert e2e.variant_label(p.parse_args([])) == "k3"
    assert e2e.variant_label(p.parse_args(["--k", "5", "--max-per-article", "1", "--slot-enrichment", "--tag-injection"])) \
        == "k5+cap1+D2+E"
    assert e2e.variant_label(p.parse_args(["--k", "5", "--max-per-article", "1", "--core-first", "--guide-injection"])) \
        == "k5+cap1+E2+G"
    assert e2e.variant_label(p.parse_args(["--tag-injection", "--core-first"])) == "k3+E2"  # E2 implies E
    assert ev.settings_for("A+E").tag_injection and ev.select_for("v2.1-cap1") == {"max_per_article": 1}
