"""Shared integration fixtures (tests/fixtures/shared/*.json, made by `make fixtures ONLINE=1`) must parse as the
contract models and satisfy the contract invariants, so other parts can rely on them as mocks."""
import json
from pathlib import Path

import pytest

from kb.domain import MAX_PER_ARTICLE, article_of
from schemas import ClassifyRequest, ClassifyResponse, SearchRequest, SearchResponse

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "tests" / "fixtures" / "shared"
FILES = sorted(SHARED.glob("*.json")) if SHARED.is_dir() else []
pytestmark = pytest.mark.skipif(not FILES, reason="no shared fixtures: run `make fixtures ONLINE=1`")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", FILES, ids=[p.name for p in FILES])
def test_fixture_shape(path):
    f = _load(path)
    assert set(f) >= {"scenario", "gold_id", "endpoint", "request", "response", "generated"}
    assert f["endpoint"] == f"POST /{path.suffixes[0][1:]}" and f["response"]["request_id"] == f"fixture-{f['scenario']}"
    assert f["generated"]["kb_mode"] == "real"
    if f["endpoint"] == "POST /search":
        assert f["request"].get("slots"), "search fixtures carry the scenario slots (v3 injects core articles from them)"


@pytest.mark.parametrize("path", [p for p in FILES if p.name.endswith(".search.json")], ids=lambda p: p.name)
def test_search_fixture_invariants(path):
    f = _load(path)
    SearchRequest.model_validate(f["request"])
    res = SearchResponse.model_validate(f["response"])
    assert res.evidences and all(e.status in ("current", "pending") for e in res.evidences)
    per_source: dict[str, int] = {}
    per_article: dict[tuple[str, str], int] = {}
    for e in res.evidences:
        per_source[e.source_type] = per_source.get(e.source_type, 0) + 1
        if e.source_type in ("law", "decree") and e.article_key:
            k = (e.source_type, article_of(e.article_key))
            per_article[k] = per_article.get(k, 0) + 1
    top_k = f["request"]["top_k_per_source"]
    if f["generated"].get("search_version", "v2.1") in ("v2", "v2.1"):
        assert max(per_source.values()) <= top_k
        assert all(n <= MAX_PER_ARTICLE for n in per_article.values())
    else:  # v3 (2026-11-13): one chunk per 조; with slots, core articles may be appended after the law/decree quota;
        # v3.1: core.yaml paragraph keys all enter, so a 조 may hold as many chunks as it has core paragraph keys
        from kb.real.search_flags import load_core
        from kb.real.search_flags import SearchSettings
        core_paragraphs: dict[str, int] = {}
        for key in load_core(SearchSettings().core_path).all_keys:
            if key != article_of(key):
                core_paragraphs[article_of(key)] = core_paragraphs.get(article_of(key), 0) + 1
        assert all(n <= top_k for st, n in per_source.items() if st not in ("law", "decree"))
        assert all(n <= max(1, core_paragraphs.get(a, 0)) for (_, a), n in per_article.items()), per_article
        assert len(res.evidences) >= sum(min(n, top_k) for n in per_source.values())
    assert all(e.score is not None and -1.0 <= e.score <= 1.0 for e in res.evidences)
    assert all(e.text and not e.text.startswith("[DUMMY]") for e in res.evidences)


@pytest.mark.parametrize("path", [p for p in FILES if p.name.endswith(".classify.json")], ids=lambda p: p.name)
def test_classify_fixture_invariants(path):
    f = _load(path)
    req = ClassifyRequest.model_validate(f["request"])
    res = ClassifyResponse.model_validate(f["response"])
    input_ids = {e.chunk_id for e in req.evidences_with_labels}
    cited = {c for i in res.issues for c in i.cited_chunk_ids} | {c for lr in res.legal_requirements for c in lr.cited_chunk_ids}
    assert cited <= input_ids
    assert (res.status == "insufficient_evidence") == (res.issues == [])
    for issue in res.issues:
        assert issue.cited_chunk_ids and (issue.type is None) == bool(issue.branches)
        for b in issue.branches:
            key = next(iter(b.if_))
            assert req.slots.get(key) in (None, "", "unknown") or key == "purpose_relation"
    assert all(lr.cited_chunk_ids for lr in res.legal_requirements)
