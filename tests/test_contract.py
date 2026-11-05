"""입출력 계약 테스트. 응답은 schemas 모델 검증을 통과해야 한다."""
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kb.main import app
from schemas import (
    ClassifyResponse,
    ClassifyResult,
    DocumentAccepted,
    DocumentInfo,
    ErrorResponse,
    Evidence,
    HistoryEntry,
    Job,
    JobAccepted,
    ProcessingType,
    Related,
    RiskFactor,
    SearchResponse,
    SourceType,
)

DATA = Path(__file__).resolve().parent.parent / "kb" / "data"
EVIDENCES = json.loads((DATA / "evidences.json").read_text(encoding="utf-8"))
CLASSIFY = json.loads((DATA / "classify.json").read_text(encoding="utf-8"))
DOCUMENTS = json.loads((DATA / "documents.json").read_text(encoding="utf-8"))
HISTORY = json.loads((DATA / "history.json").read_text(encoding="utf-8"))
RELATED = json.loads((DATA / "related.json").read_text(encoding="utf-8"))
FIXTURE_IDS = {e["chunk_id"] for e in EVIDENCES}
BY_ID = {e["chunk_id"]: e for e in EVIDENCES}
SEARCHABLE = [e for e in EVIDENCES if e["status"] in ("current", "pending")]

client = TestClient(app)

QUERY = "제휴 카드사와 공동 경품 이벤트, 응모자 정보를 카드사에 넘겨도 되나"


def classify_body(**overrides):
    body = {
        "query": QUERY,
        "slots": {},
        "evidences_with_labels": [{"chunk_id": cid, "binding": "law"} for cid in sorted(FIXTURE_IDS)],
    }
    body.update(overrides)
    return body


# ---- /health ----
def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


# ---- /search ----
def test_search_response_matches_schema_and_generates_request_id():
    r = client.post("/search", json={"query": QUERY})
    assert r.status_code == 200
    res = SearchResponse.model_validate(r.json())
    assert res.request_id
    assert res.query_tags
    assert all(e.chunk_id in FIXTURE_IDS for e in res.evidences)


def test_search_echoes_request_id():
    r = client.post("/search", json={"query": QUERY, "request_id": "req-123"})
    assert r.json()["request_id"] == "req-123"


def test_search_source_types_filter():
    r = client.post("/search", json={"query": QUERY, "filters": {"source_types": ["guide", "precedent"]}})
    res = SearchResponse.model_validate(r.json())
    assert res.evidences
    assert {e.source_type for e in res.evidences} == {"guide", "precedent"}


@pytest.mark.parametrize("k", [1, 2, 3, 20])
def test_search_top_k_per_source(k):
    r = client.post("/search", json={"query": QUERY, "top_k_per_source": k})
    res = SearchResponse.model_validate(r.json())
    counts = Counter(e.source_type for e in res.evidences)
    fixture_counts = Counter(e["source_type"] for e in SEARCHABLE)
    for st, n in fixture_counts.items():
        assert counts[st] == min(k, n)
    # source_type별 score 내림차순
    for st in counts:
        scores = [e.score for e in res.evidences if e.source_type == st]
        assert scores == sorted(scores, reverse=True)


def test_search_default_returns_at_most_3_laws():
    r = client.post("/search", json={"query": QUERY})
    res = SearchResponse.model_validate(r.json())
    assert sum(e.source_type == "law" for e in res.evidences) == 3


@pytest.mark.parametrize("k", [3, 20])
def test_search_returns_only_current_or_pending(k):
    r = client.post("/search", json={"query": QUERY, "top_k_per_source": k})
    res = SearchResponse.model_validate(r.json())
    assert {e.status for e in res.evidences} <= {"current", "pending"}
    if k == 20:
        assert any(e.status == "pending" for e in res.evidences)


def test_superseded_reachable_via_chunks_only():
    hidden = [e["chunk_id"] for e in EVIDENCES if e["status"] in ("superseded", "repealed")]
    assert hidden
    found = {e["chunk_id"] for e in client.post("/search", json={"query": QUERY, "top_k_per_source": 20}).json()["evidences"]}
    for cid in hidden:
        assert cid not in found
        assert client.get(f"/kb/chunks/{cid}").status_code == 200


# ---- /classify ----
def test_classify_default_returns_fixture():
    r = client.post("/classify", json=classify_body(request_id="req-c"))
    assert r.status_code == 200
    res = ClassifyResponse.model_validate(r.json())
    assert res.request_id == "req-c"
    assert res.status == "ok"
    undecided = [i for i in res.issues if i.type is None]
    assert len(undecided) == 1 and len(undecided[0].branches) == 2
    assert r.json()["issues"] == CLASSIFY["issues"]


@pytest.mark.parametrize("value,expected", [("delegated_only", "entrust"), ("own_use", "provide")])
def test_classify_counterparty_use_resolves_branch(value, expected):
    r = client.post("/classify", json=classify_body(slots={"counterparty_use": value}))
    res = ClassifyResponse.model_validate(r.json())
    assert all(i.type is not None for i in res.issues)
    resolved = [i for i in res.issues if i.type == expected]
    assert resolved
    assert all(i.branches == [] and i.decided_by == "rule" for i in resolved)


def test_classify_unknown_counterparty_use_keeps_branches():
    r = client.post("/classify", json=classify_body(slots={"counterparty_use": "unknown"}))
    res = ClassifyResponse.model_validate(r.json())
    assert any(i.type is None and i.branches for i in res.issues)


def test_classify_empty_evidences_is_insufficient():
    r = client.post("/classify", json=classify_body(evidences_with_labels=[]))
    assert r.status_code == 200
    res = ClassifyResponse.model_validate(r.json())
    assert res.status == "insufficient_evidence"
    assert res.issues == []
    assert res.request_id


def test_classify_labeled_evidence_requires_only_chunk_id():
    r = client.post("/classify", json=classify_body(evidences_with_labels=[{"note": "chunk_id 없음"}]))
    assert r.status_code == 400


# ---- /kb/chunks/{id} ----
def test_get_chunk():
    cid = "PIPA:17:1@v2023-09-15"
    r = client.get(f"/kb/chunks/{cid}")
    assert r.status_code == 200
    ev = Evidence.model_validate(r.json())
    assert ev.chunk_id == cid
    assert ev.score is None


# ---- 에러 ----
@pytest.mark.parametrize(
    "path,body",
    [
        ("/search", {}),
        ("/search", {"query": QUERY, "top_k_per_source": 0}),
        ("/search", {"query": QUERY, "top_k_per_source": 21}),
        ("/search", {"query": QUERY, "filters": {"source_types": ["blog"]}}),
        ("/classify", {"query": QUERY}),
    ],
)
def test_invalid_input_400(path, body):
    r = client.post(path, json=body)
    assert r.status_code == 400
    err = ErrorResponse.model_validate(r.json())
    assert err.error.code == "INVALID_INPUT"
    assert err.error.request_id


def test_invalid_input_keeps_request_id():
    r = client.post("/search", json={"request_id": "req-bad"})
    assert r.status_code == 400
    assert r.json()["error"]["request_id"] == "req-bad"


def test_malformed_json_400():
    r = client.post("/search", content=b"{not json", headers={"content-type": "application/json"})
    assert r.status_code == 400
    assert ErrorResponse.model_validate(r.json()).error.code == "INVALID_INPUT"


def test_not_found_404():
    r = client.get("/kb/chunks/PIPA:999:1@v2023-09-15")
    assert r.status_code == 404
    err = ErrorResponse.model_validate(r.json())
    assert err.error.code == "NOT_FOUND"
    assert err.error.request_id


# ---- fixture 무결성 ----
def test_fixture_evidences_valid_and_unique():
    for e in EVIDENCES:
        Evidence.model_validate(e)
        assert e["text"].startswith("[DUMMY]")
    assert len(FIXTURE_IDS) == len(EVIDENCES)


def test_fixture_time_cases():
    statuses = Counter(e["status"] for e in EVIDENCES)
    assert statuses["pending"] >= 1
    assert statuses["superseded"] >= 1
    # decision_date < 인용 조문 amended_date인 사례가 있어야 한다 (조 단위 비교)
    amended = {}
    for e in EVIDENCES:
        if e["article_key"] and e["amended_date"] and e["status"] == "current":
            article = ":".join(e["article_key"].split(":")[:2])
            amended[article] = max(amended.get(article, ""), e["amended_date"])
    assert any(
        e["decision_date"]
        and any(date.fromisoformat(e["decision_date"]) < date.fromisoformat(amended[a])
                for a in e["cited_articles"] if a in amended)
        for e in EVIDENCES
    )


def test_fixture_current_chunks_of_same_article_share_amended_date():
    by_article = {}
    for e in EVIDENCES:
        if e["status"] == "current" and e["article_key"]:
            article = ":".join(e["article_key"].split(":")[:2])
            by_article.setdefault(article, set()).add(e["amended_date"])
    assert by_article
    for article, dates in by_article.items():
        assert len(dates) == 1, f"{article}: {dates}"


def test_fixture_has_decision_violation_citing_pipa_17():
    decisions = [e for e in EVIDENCES if e["source_type"] == "decision"]
    assert any(e["outcome"] == "violation" and "PIPA:17" in e["cited_articles"] for e in decisions)


def test_fixture_law_code_is_network_act():
    keys = [e["chunk_id"] for e in EVIDENCES] + [e["article_key"] or "" for e in EVIDENCES]
    assert any(k.startswith("NETWORK_ACT:") for k in keys)
    assert not any(k.startswith("NETWORK:") for k in keys)


def test_fixture_cited_chunk_ids_in_fixture():
    result = ClassifyResult.model_validate(CLASSIFY)
    cited = [c for i in result.issues for c in i.cited_chunk_ids]
    cited += [c for lr in result.legal_requirements for c in lr.cited_chunk_ids]
    assert cited
    assert set(cited) <= FIXTURE_IDS


def test_fixture_branch_serializes_as_if():
    dumped = ClassifyResult.model_validate(CLASSIFY).model_dump(mode="json")
    branches = [b for i in dumped["issues"] for b in i["branches"]]
    assert branches
    assert all("if" in b and "if_" not in b for b in branches)
    assert dumped == CLASSIFY


def all_cited(result: dict) -> list[str]:
    cited = [c for i in result["issues"] for c in i["cited_chunk_ids"]]
    return cited + [c for lr in result["legal_requirements"] for c in lr["cited_chunk_ids"]]


# ---- /classify 인용 검증 ----
def test_classify_drops_citations_not_in_input():
    r = client.post("/classify", json=classify_body(evidences_with_labels=[{"chunk_id": "PIPA:17:1@v2023-09-15"}]))
    res = ClassifyResponse.model_validate(r.json())
    body = r.json()
    assert set(all_cited(body)) <= {"PIPA:17:1@v2023-09-15"}
    assert res.status == "ok"
    assert [i.type for i in res.issues] == [None]
    assert {(x.topic, x.reason) for x in res.insufficient} == {
        ("collect_use", "citation_not_in_evidence"),
        ("ad_message", "citation_not_in_evidence"),
    }
    # 인용이 남은 legal_requirement만 유지
    assert [lr.code for lr in res.legal_requirements] == ["PIPA:17:2"]


def test_classify_no_issue_left_is_insufficient():
    r = client.post("/classify", json=classify_body(evidences_with_labels=[{"chunk_id": "QA:2024-015@v2024-12"}]))
    res = ClassifyResponse.model_validate(r.json())
    assert res.status == "insufficient_evidence"
    assert res.issues == [] and res.legal_requirements == []
    assert {x.reason for x in res.insufficient} == {"citation_not_in_evidence"}
    assert "undetermined" in {x.topic for x in res.insufficient}


def test_classify_resolution_with_citation_filter_updates_reason():
    r = client.post("/classify", json=classify_body(
        slots={"counterparty_use": "own_use"}, evidences_with_labels=[{"chunk_id": "PIPA:17:1@v2023-09-15"}]))
    res = ClassifyResponse.model_validate(r.json())
    assert [i.type for i in res.issues] == ["provide"]
    assert "provide" in res.issues[0].reason
    assert res.issues[0].reason != CLASSIFY["issues"][1]["reason"]


@pytest.mark.parametrize("ids", [["PIPA:15:1@v2023-09-15"], ["NETWORK_ACT:50:1@v2024-01-01", "PREC:2016do13263"], sorted(FIXTURE_IDS)])
def test_classify_cited_subset_of_input(ids):
    body = client.post("/classify", json=classify_body(evidences_with_labels=[{"chunk_id": i} for i in ids])).json()
    assert set(all_cited(body)) <= set(ids)


def test_classify_citation_filter_downgrades_strength():
    # type=null 쟁점: 법령+안내서+판례(strong) → 법령만 남음(moderate)
    original = CLASSIFY["issues"][1]
    assert original["type"] is None and original["evidence_strength"] == "strong"
    res = ClassifyResponse.model_validate(client.post("/classify", json=classify_body(
        evidences_with_labels=[{"chunk_id": "PIPA:17:1@v2023-09-15"}])).json())
    assert res.issues[0].cited_chunk_ids == ["PIPA:17:1@v2023-09-15"]
    assert res.issues[0].evidence_strength == "moderate"


def test_classify_strength_uses_input_source_type_first():
    # 입력 근거의 source_type이 fixture보다 우선한다 (판례만 남으면 weak)
    res = ClassifyResponse.model_validate(client.post("/classify", json=classify_body(
        evidences_with_labels=[{"chunk_id": "PREC:2016do13263", "source_type": "precedent"}])).json())
    assert [(i.type, i.evidence_strength) for i in res.issues] == [(None, "weak")]


def test_classify_strength_follows_rule_after_filtering():
    for ids in (["PIPA:15:1@v2023-09-15"], ["PIPA:26:1@v2023-09-15", "PREC:2016do13263"], sorted(FIXTURE_IDS)):
        body = client.post("/classify", json=classify_body(evidences_with_labels=[{"chunk_id": i} for i in ids])).json()
        for issue in body["issues"]:
            types = {BY_ID[c]["source_type"] for c in issue["cited_chunk_ids"]}
            assert issue["evidence_strength"] == strength_rule(types)


# ---- 신규 엔드포인트 ----
def test_documents_list_and_filter():
    r = client.get("/kb/documents")
    assert r.status_code == 200
    docs = [DocumentInfo.model_validate(d) for d in r.json()]
    assert len(docs) == len(DOCUMENTS)
    qa = client.get("/kb/documents", params={"source_type": "qa"}).json()
    assert qa and all(d["source_type"] == "qa" for d in qa)
    bad = client.get("/kb/documents", params={"source_type": "internal"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "INVALID_INPUT"


@pytest.mark.parametrize("key", ["PIPA:17", "PIPA:17:1", "PIPA:17:2"])
def test_history_truncates_to_article_newest_first(key):
    r = client.get(f"/kb/articles/{key}/history")
    assert r.status_code == 200
    entries = [HistoryEntry.model_validate(h) for h in r.json()]
    assert [e.chunk_id for e in entries] == [h["chunk_id"] for h in HISTORY["PIPA:17"]]
    dates = [e.effective_date for e in entries]
    assert dates == sorted(dates, reverse=True)


def test_history_unknown_404():
    r = client.get("/kb/articles/PIPA:999/history")
    assert r.status_code == 404
    assert ErrorResponse.model_validate(r.json()).error.code == "NOT_FOUND"


def test_related_fixture_and_empty_and_404():
    r = client.get("/kb/chunks/PIPA:17:1@v2023-09-15/related")
    rel = Related.model_validate(r.json())
    assert rel.guide_sections and len(rel.cases) == 2
    empty = Related.model_validate(client.get("/kb/chunks/PIPA:15:1@v2023-09-15/related").json())
    assert empty == Related()
    r404 = client.get("/kb/chunks/NOPE@v1/related")
    assert r404.status_code == 404
    assert ErrorResponse.model_validate(r404.json()).error.code == "NOT_FOUND"


def test_law_sync_job_flow():
    r = client.post("/kb/laws/sync", json={"law_codes": ["PIPA"]})
    assert r.status_code == 202
    acc = JobAccepted.model_validate(r.json())
    job = Job.model_validate(client.get(f"/kb/jobs/{acc.job_id}").json())
    assert job.kind == "law_sync" and job.status == "done"
    assert job.stage is None and job.chunk_count is not None and job.changed_articles


def test_law_sync_without_body():
    assert client.post("/kb/laws/sync").status_code == 202


def upload(source_type: str):
    return client.post(
        "/kb/documents",
        files={"file": ("guide.pdf", b"%PDF-dummy", "application/pdf")},
        data={"title": "테스트 안내서", "source_type": source_type, "law_area": "pipa",
              "published_date": "2025-07-01", "exclude_ids": "a,b"},
    )


def test_document_upload_job_flow():
    r = upload("guide")
    assert r.status_code == 202
    acc = DocumentAccepted.model_validate(r.json())
    job = Job.model_validate(client.get(f"/kb/jobs/{acc.job_id}").json())
    assert job.kind == "document" and job.status == "done"
    assert job.stage is None and job.changed_articles is None


@pytest.mark.parametrize("st", ["law", "decree", "notice"])
def test_document_upload_law_types_400(st):
    r = upload(st)
    assert r.status_code == 400
    assert ErrorResponse.model_validate(r.json()).error.code == "INVALID_INPUT"


def test_sample_failed_job():
    job = Job.model_validate(client.get("/kb/jobs/job_sample_failed").json())
    assert job.kind == "document" and job.status == "failed" and job.stage == "embed" and job.error


def test_unknown_job_404():
    r = client.get("/kb/jobs/job_nope")
    assert r.status_code == 404
    assert ErrorResponse.model_validate(r.json()).error.code == "NOT_FOUND"


def test_http_error_fallback_code():
    r = client.get("/search")  # 405
    assert r.status_code == 405
    assert ErrorResponse.model_validate(r.json()).error.code == "HTTP_ERROR"


# ---- OpenAPI ----
OPENAPI = app.openapi()


def test_openapi_has_10_endpoints_without_422():
    ops = [(m, p) for p, v in OPENAPI["paths"].items() for m in v]
    assert len(ops) == 10
    for p, v in OPENAPI["paths"].items():
        for op in v.values():
            assert "422" not in op["responses"], p


@pytest.mark.parametrize("path", ["/kb/articles/{article_key}/history", "/kb/chunks/{chunk_id}/related"])
def test_openapi_provisional_marks(path):
    op = OPENAPI["paths"][path]["get"]
    assert op["summary"].startswith("[provisional]")
    assert "[provisional]" in op["description"]


def test_no_internal_anywhere():
    assert "internal" not in {s.value for s in SourceType}
    assert '"internal"' not in json.dumps(OPENAPI)
    for f in DATA.glob("*.json"):
        assert '"internal"' not in f.read_text(encoding="utf-8"), f.name


# ---- 불변식 ----
LAW_TYPES = {"law", "decree", "notice"}
CASE_TYPES = {"decision", "dispute", "precedent"}


def strength_rule(types: set[str]) -> str:
    has_law, has_guide = bool(types & LAW_TYPES), "guide" in types
    has_case, has_qa = bool(types & CASE_TYPES), "qa" in types
    if has_law and (has_guide or has_case):
        return "strong"
    if (has_law and not has_qa) or (has_guide and has_case):
        return "moderate"
    if not has_law and not has_guide and (has_case or has_qa):
        return "weak"
    raise AssertionError(f"undefined evidence_strength combination: {types}")


def test_fixture_evidence_strength_follows_rule():
    for issue in CLASSIFY["issues"]:
        types = {BY_ID[c]["source_type"] for c in issue["cited_chunk_ids"]}
        assert issue["evidence_strength"] == strength_rule(types), issue["type"]


def test_risk_factors_never_duplicate_processing_types():
    assert not {r.value for r in RiskFactor} & {p.value for p in ProcessingType}
    assert not set(CLASSIFY["risk_factors"]) & {p.value for p in ProcessingType}


def test_branches_iff_type_null():
    for issue in CLASSIFY["issues"]:
        assert (issue["type"] is None) == bool(issue["branches"])


def test_cited_articles_are_article_level():
    pattern = re.compile(r"^[A-Z_]+:\d+(-\d+)?$")
    for e in EVIDENCES:
        for a in e["cited_articles"]:
            assert pattern.match(a), (e["chunk_id"], a)


def test_versioned_ids_by_source_type():
    for e in EVIDENCES:
        if e["source_type"] in LAW_TYPES | {"guide", "qa"}:
            assert re.search(r"@v[0-9-]+$", e["chunk_id"]), e["chunk_id"]
        else:
            assert "@v" not in e["chunk_id"], e["chunk_id"]


def test_fixture_documents_match_evidence_versions():
    docs = {d["document_id"]: d for d in DOCUMENTS}
    for d in DOCUMENTS:
        DocumentInfo.model_validate(d)
        assert d["document_id"].endswith(f"@v{d['version']}")
    for e in EVIDENCES:
        if e["source_type"] in ("guide", "qa"):
            code, version = e["chunk_id"].split(":")[0], e["chunk_id"].split("@v")[1]
            doc = docs.get(f"{code}@v{version}")
            assert doc, e["chunk_id"]
            assert doc["version"] == version and doc["source_type"] == e["source_type"]
            assert doc["status"] == e["status"]
    # 문서마다 대응하는 청크가 있어야 한다
    for d in DOCUMENTS:
        code = d["document_id"].split("@v")[0]
        assert any(c.startswith(f"{code}:") and c.endswith(f"@v{d['version']}") for c in FIXTURE_IDS), d["document_id"]


def test_fixture_history_matches_evidences():
    assert len(HISTORY["PIPA:17"]) == 2
    for article, entries in HISTORY.items():
        for h in entries:
            HistoryEntry.model_validate(h)
            ev = BY_ID[h["chunk_id"]]
            assert ":".join(ev["article_key"].split(":")[:2]) == article
            assert h["chunk_id"].endswith(f"@v{h['version']}")
            for f in ("effective_date", "amended_date", "status"):
                assert h[f] == ev[f], (h["chunk_id"], f)
    statuses = [h["status"] for h in HISTORY["PIPA:17"]]
    assert statuses == ["current", "superseded"]


def test_fixture_related_matches_evidences():
    for cid, rel in RELATED.items():
        Related.model_validate(rel)
        assert cid in FIXTURE_IDS
        for g in rel["guide_sections"]:
            assert BY_ID[g]["source_type"] == "guide"
        for d in rel["delegated"]:
            assert d in FIXTURE_IDS
        for c in rel["cases"]:
            ev = BY_ID[c["chunk_id"]]
            assert ev["source_type"] in CASE_TYPES
            for f in ("source_type", "outcome", "decision_date"):
                assert c[f] == ev[f]
