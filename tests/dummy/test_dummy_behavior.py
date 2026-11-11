"""더미 전용: fixture 값과 더미 고정 동작을 검사한다."""
import json
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from schemas import ClassifyResponse, ClassifyResult, DocumentInfo, Evidence, HistoryEntry, Job, Related, SearchResponse
from tests.helpers import CASE_TYPES, QUERY, all_cited, classify, client, strength_rule

DATA = Path(__file__).resolve().parents[2] / "kb" / "data"
EVIDENCES = json.loads((DATA / "evidences.json").read_text(encoding="utf-8"))
CLASSIFY = json.loads((DATA / "classify.json").read_text(encoding="utf-8"))
DOCUMENTS = json.loads((DATA / "documents.json").read_text(encoding="utf-8"))
HISTORY = json.loads((DATA / "history.json").read_text(encoding="utf-8"))
RELATED = json.loads((DATA / "related.json").read_text(encoding="utf-8"))
FIXTURE_IDS = sorted(e["chunk_id"] for e in EVIDENCES)
BY_ID = {e["chunk_id"]: e for e in EVIDENCES}
SEARCHABLE = [e for e in EVIDENCES if e["status"] in ("current", "pending")]


# ---- /search ----
@pytest.mark.parametrize("k", [1, 2, 3, 20])
def test_search_counts_match_fixture(k):
    res = SearchResponse.model_validate(client.post("/search", json={"query": QUERY, "top_k_per_source": k}).json())
    counts = Counter(e.source_type for e in res.evidences)
    for st, n in Counter(e["source_type"] for e in SEARCHABLE).items():
        assert counts[st] == min(k, n)
    assert {e.chunk_id for e in res.evidences} <= set(FIXTURE_IDS)


def test_search_default_returns_3_laws():
    res = SearchResponse.model_validate(client.post("/search", json={"query": QUERY}).json())
    assert sum(e.source_type == "law" for e in res.evidences) == 3


def test_search_fixed_query_tags():
    body = client.post("/search", json={"query": QUERY}).json()
    assert body["query_tags"] == ["collect_use", "provide", "entrust", "ad_message"]


def test_search_includes_pending_and_hides_superseded():
    found = {e["chunk_id"]: e for e in client.post("/search", json={"query": QUERY, "top_k_per_source": 20}).json()["evidences"]}
    assert any(e["status"] == "pending" for e in found.values())
    hidden = [e["chunk_id"] for e in EVIDENCES if e["status"] in ("superseded", "repealed")]
    assert hidden
    for cid in hidden:
        assert cid not in found
        assert client.get(f"/kb/chunks/{cid}").status_code == 200


def test_search_source_types_filter_fixture():
    res = SearchResponse.model_validate(client.post("/search", json={"query": QUERY, "filters": {"source_types": ["guide", "precedent"]}}).json())
    assert {e.source_type for e in res.evidences} == {"guide", "precedent"}


# ---- /classify ----
def test_classify_all_fixture_ids_returns_fixture():
    body = classify(FIXTURE_IDS)
    assert body["issues"] == CLASSIFY["issues"]
    assert body["legal_requirements"] == CLASSIFY["legal_requirements"]


@pytest.mark.parametrize("value,expected", [("delegated_only", "entrust"), ("own_use", "provide")])
def test_classify_branch_resolution_mechanism(value, expected):
    res = ClassifyResponse.model_validate(classify(FIXTURE_IDS, {"counterparty_use": value}))
    resolved = [i for i in res.issues if i.type == expected and i.decided_by == "rule"]
    assert resolved and all(i.branches == [] for i in resolved)
    assert "provide" in classify(["PIPA:17:1@v2023-09-15"], {"counterparty_use": "own_use"})["issues"][0]["reason"]


def test_classify_unknown_slot_keeps_branches():
    res = ClassifyResponse.model_validate(classify(FIXTURE_IDS, {"counterparty_use": "unknown"}))
    assert any(i.type is None and i.branches for i in res.issues)


def test_classify_empty_topic_is_query():
    assert classify([])["insufficient"] == [{"topic": QUERY, "reason": "no_evidence"}]


def test_classify_citation_filter_fixture_values():
    res = ClassifyResponse.model_validate(classify(["PIPA:17:1@v2023-09-15"]))
    assert res.status == "ok" and [i.type for i in res.issues] == [None]
    assert {(x.topic, x.reason) for x in res.insufficient} == {
        ("collect_use", "citation_not_in_evidence"), ("ad_message", "citation_not_in_evidence")}
    assert [lr.code for lr in res.legal_requirements] == ["PIPA:17:2"]
    # strong(법령+안내서+판례) → moderate(법령만)
    assert CLASSIFY["issues"][1]["evidence_strength"] == "strong"
    assert res.issues[0].evidence_strength == "moderate"


def test_classify_no_issue_left_topics():
    res = ClassifyResponse.model_validate(classify(["QA:015@v2024-12"]))
    assert res.status == "insufficient_evidence" and res.issues == [] and res.legal_requirements == []
    assert {x.topic for x in res.insufficient} == {"collect_use", "undetermined", "ad_message"}


def test_classify_strength_prefers_input_source_type():
    body = client.post("/classify", json={"query": QUERY, "slots": {}, "evidences_with_labels": [
        {"chunk_id": "PREC:2016do13263:s2", "source_type": "precedent"}]}).json()
    assert [(i["type"], i["evidence_strength"]) for i in body["issues"]] == [(None, "weak")]


@pytest.mark.parametrize("ids", [["PIPA:15:1@v2023-09-15"], ["NETWORK_ACT:50:1@v2024-01-01", "PREC:2016do13263:s2"]])
def test_classify_fixture_subsets_cited_within_input(ids):
    assert set(all_cited(classify(ids))) <= set(ids)


# ---- 조회 ----
def test_get_chunk_fixture_value():
    ev = Evidence.model_validate(client.get("/kb/chunks/PIPA:17:1@v2023-09-15").json())
    assert ev.text == BY_ID["PIPA:17:1@v2023-09-15"]["text"] and ev.score is None


def test_documents_match_fixture():
    assert client.get("/kb/documents").json() == DOCUMENTS
    assert all(d["source_type"] == "qa" for d in client.get("/kb/documents", params={"source_type": "qa"}).json())


@pytest.mark.parametrize("key", ["PIPA:17", "PIPA:17:1", "PIPA:17:2"])
def test_history_fixture(key):
    assert client.get(f"/kb/articles/{key}/history").json() == HISTORY["PIPA:17"]


def test_related_fixture_and_empty():
    assert client.get("/kb/chunks/PIPA:17:1@v2023-09-15/related").json() == RELATED["PIPA:17:1@v2023-09-15"]
    assert Related.model_validate(client.get("/kb/chunks/PIPA:15:1@v2023-09-15/related").json()) == Related()


# ---- jobs ----
def test_dummy_jobs_are_done_immediately():
    sync = client.post("/kb/laws/sync", json={"law_codes": ["PIPA"]}).json()
    job = Job.model_validate(client.get(f"/kb/jobs/{sync['job_id']}").json())
    assert job.status == "done" and job.chunk_count == 12 and job.changed_articles == ["PIPA:17", "PIPA:26"]
    up = client.post("/kb/documents", files={"file": ("a.pdf", b"x")}, data={
        "title": "t", "source_type": "guide", "law_area": "pipa", "published_date": "2025-07-01"}).json()
    assert up["document_id"].startswith("DOC_")
    assert Job.model_validate(client.get(f"/kb/jobs/{up['job_id']}").json()).status == "done"


def test_sample_failed_job():
    job = Job.model_validate(client.get("/kb/jobs/job_sample_failed").json())
    assert job.kind == "document" and job.status == "failed" and job.stage == "embed" and job.error


# ---- fixture 무결성 ----
def test_fixture_evidences_valid_unique_dummy_text():
    for e in EVIDENCES:
        Evidence.model_validate(e)
        assert e["text"].startswith("[DUMMY]")
    assert len(set(FIXTURE_IDS)) == len(EVIDENCES)


def test_fixture_no_internal():
    for f in DATA.glob("*.json"):
        assert '"internal"' not in f.read_text(encoding="utf-8"), f.name


def test_fixture_time_cases():
    statuses = Counter(e["status"] for e in EVIDENCES)
    assert statuses["pending"] >= 1 and statuses["superseded"] >= 1
    amended = {}
    for e in EVIDENCES:
        if e["article_key"] and e["amended_date"] and e["status"] == "current":
            article = ":".join(e["article_key"].split(":")[:2])
            amended[article] = max(amended.get(article, ""), e["amended_date"])
    assert any(
        e["decision_date"] and any(date.fromisoformat(e["decision_date"]) < date.fromisoformat(amended[a])
                                   for a in e["cited_articles"] if a in amended)
        for e in EVIDENCES)


def test_fixture_current_chunks_of_same_article_share_amended_date():
    by_article = {}
    for e in EVIDENCES:
        if e["status"] == "current" and e["article_key"]:
            by_article.setdefault(":".join(e["article_key"].split(":")[:2]), set()).add(e["amended_date"])
    assert by_article and all(len(d) == 1 for d in by_article.values()), by_article


def test_fixture_has_decision_violation_citing_pipa_17():
    assert any(e["source_type"] == "decision" and e["outcome"] == "violation" and "PIPA:17" in e["cited_articles"]
               for e in EVIDENCES)


def test_fixture_classify_valid_and_cited_in_fixture():
    result = ClassifyResult.model_validate(CLASSIFY)
    assert result.model_dump(mode="json") == CLASSIFY  # "if" 직렬화 포함
    assert set(all_cited(CLASSIFY)) <= set(FIXTURE_IDS)
    for issue in CLASSIFY["issues"]:
        assert (issue["type"] is None) == bool(issue["branches"])
        types = {BY_ID[c]["source_type"] for c in issue["cited_chunk_ids"]}
        assert issue["evidence_strength"] == strength_rule(types), issue["type"]


def test_fixture_documents_match_evidence_versions():
    docs = {d["document_id"]: d for d in DOCUMENTS}
    for d in DOCUMENTS:
        DocumentInfo.model_validate(d)
        assert d["document_id"].endswith(f"@v{d['version']}")
        code = d["document_id"].split("@v")[0]
        assert any(c.startswith(f"{code}:") and c.endswith(f"@v{d['version']}") for c in FIXTURE_IDS), d["document_id"]
    for e in EVIDENCES:
        if e["source_type"] in ("guide", "qa"):
            code, version = e["chunk_id"].split(":")[0], e["chunk_id"].split("@v")[1]
            doc = docs[f"{code}@v{version}"]
            assert (doc["version"], doc["source_type"], doc["status"]) == (version, e["source_type"], e["status"])


def test_fixture_history_matches_evidences():
    assert [h["status"] for h in HISTORY["PIPA:17"]] == ["current", "superseded"]
    for article, entries in HISTORY.items():
        for h in entries:
            HistoryEntry.model_validate(h)
            ev = BY_ID[h["chunk_id"]]
            assert ":".join(ev["article_key"].split(":")[:2]) == article
            assert h["chunk_id"].endswith(f"@v{h['version']}")
            assert all(h[f] == ev[f] for f in ("effective_date", "amended_date", "status"))


def test_fixture_related_matches_evidences():
    for cid, rel in RELATED.items():
        Related.model_validate(rel)
        assert cid in BY_ID
        assert all(BY_ID[g]["source_type"] == "guide" for g in rel["guide_sections"])
        assert all(d in BY_ID for d in rel["delegated"])
        for c in rel["cases"]:
            ev = BY_ID[c["chunk_id"]]
            assert ev["source_type"] in CASE_TYPES
            assert all(c[f] == ev[f] for f in ("source_type", "outcome", "decision_date"))


@pytest.mark.parametrize("k", [1, 3, 20])
def test_offline_search_orders_by_score_across_sources(k):
    """Fixture repository gives no fused rank, so the order is score desc (ties: source rank, chunk_id)."""
    from tests.helpers import SOURCE_TIE_RANK, search

    res = SearchResponse.model_validate(search(top_k_per_source=k))
    keys = [(-e.score, SOURCE_TIE_RANK[e.source_type], e.chunk_id) for e in res.evidences]
    assert keys == sorted(keys)
