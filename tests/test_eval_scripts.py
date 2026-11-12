"""scripts/build_qa_gold.py ref resolution and scripts/eval_search.py metrics (pure functions only)."""
import importlib.util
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
    assert ev.settings_for("v2-default") == ev.SearchSettings() and ev.canonical("v2-default") == "v2-default"
    assert ev.select_for("v2-default") == ev.LEGACY_SELECT == ev.select_for("A")
    assert ev.select_for("v2.1") == {}  # current contract defaults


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
