"""계약 테스트: 어떤 구현(더미·실제)이든 통과해야 한다. fixture 값에 의존하지 않는다.

입력 ID는 /search 결과에서 동적으로 얻는다.
"""
import itertools
from collections import Counter

import pytest

from kb.domain import MAX_PER_ARTICLE, article_of

from schemas import (
    ClassifyResponse,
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
from tests.helpers import (
    ARTICLE_KEY,
    CASE_TYPES,
    QUERY,
    VERSIONED_TYPES,
    all_cited,
    classify,
    client,
    search,
    searched_evidences,
    strength_rule,
)

from kb.main import app

EXPECTED_ENDPOINTS = {
    ("post", "/search"), ("post", "/classify"), ("get", "/health"),
    ("get", "/kb/chunks/{chunk_id}"), ("get", "/kb/chunks/{chunk_id}/related"),
    ("get", "/kb/articles/{article_key}/history"),
    ("get", "/kb/documents"), ("post", "/kb/documents"),
    ("post", "/kb/laws/sync"), ("get", "/kb/jobs/{job_id}"),
}


def assert_error(r, status: int, code: str) -> ErrorResponse:
    assert r.status_code == status, r.text
    err = ErrorResponse.model_validate(r.json())
    assert err.error.code == code and err.error.request_id
    return err


# ---- health ----
def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


# ---- /search ----
def test_search_schema_and_generated_request_id():
    r = client.post("/search", json={"query": QUERY})
    assert r.status_code == 200
    res = SearchResponse.model_validate(r.json())
    assert res.request_id


def test_search_echoes_request_id():
    assert search(request_id="req-123")["request_id"] == "req-123"


@pytest.mark.parametrize("k", [1, 3, 20])
def test_search_per_source_quota_and_order(k):
    res = SearchResponse.model_validate(search(top_k_per_source=k))
    for st, group in itertools.groupby(sorted(res.evidences, key=lambda e: e.source_type), key=lambda e: e.source_type):
        group = list(group)
        assert len(group) <= k, st
    # order = the implementation's retrieval rank (offline: score; real: fused RRF), not in the response;
    # score stays a similarity in [-1, 1]. Order rule itself: tests/test_search_order.py
    assert all(e.score is not None and -1 <= e.score <= 1 for e in res.evidences)
    assert len({e.chunk_id for e in res.evidences}) == len(res.evidences)
    per_article = Counter(article_of(e.article_key) for e in res.evidences
                          if e.source_type in ("law", "decree") and e.article_key)
    assert all(n <= MAX_PER_ARTICLE for n in per_article.values()), per_article


def test_search_returns_only_current_or_pending():
    assert {e["status"] for e in searched_evidences()} <= {"current", "pending"}


def test_search_source_types_filter_respected():
    types = sorted({e["source_type"] for e in searched_evidences()})
    assert types
    chosen = types[:1]
    res = SearchResponse.model_validate(search(filters={"source_types": chosen}, top_k_per_source=20))
    assert {e.source_type for e in res.evidences} <= set(chosen)


def test_search_evidence_id_and_citation_format():
    for e in searched_evidences():
        Evidence.model_validate(e)
        if e["source_type"] in VERSIONED_TYPES:
            assert "@v" in e["chunk_id"], e["chunk_id"]
        else:
            assert "@v" not in e["chunk_id"], e["chunk_id"]
        for a in e["cited_articles"]:
            assert ARTICLE_KEY.match(a), (e["chunk_id"], a)


# ---- /kb/chunks ----
def test_get_chunk_roundtrip_has_null_score():
    for e in searched_evidences():
        r = client.get(f"/kb/chunks/{e['chunk_id']}")
        assert r.status_code == 200
        ev = Evidence.model_validate(r.json())
        assert ev.chunk_id == e["chunk_id"] and ev.score is None


def test_get_chunk_unknown_404():
    assert_error(client.get("/kb/chunks/NOPE:0@v0000-00-00"), 404, "NOT_FOUND")


# ---- related [provisional] ----
def test_related_shape_and_references_resolve():
    for e in searched_evidences():
        r = client.get(f"/kb/chunks/{e['chunk_id']}/related")
        assert r.status_code == 200
        rel = Related.model_validate(r.json())
        for cid in rel.delegated + rel.guide_sections + [c.chunk_id for c in rel.cases]:
            assert client.get(f"/kb/chunks/{cid}").status_code == 200, cid
        for g in rel.guide_sections:
            assert client.get(f"/kb/chunks/{g}").json()["source_type"] == "guide"
        assert all(c.source_type in CASE_TYPES for c in rel.cases)


def test_related_unknown_404():
    assert_error(client.get("/kb/chunks/NOPE:0@v0000-00-00/related"), 404, "NOT_FOUND")


# ---- history [provisional] ----
def test_history_article_level_newest_first():
    keys = {e["article_key"] for e in searched_evidences() if e["article_key"]}
    assert keys
    for key in keys:
        article = ":".join(key.split(":")[:2])
        r, r_article = client.get(f"/kb/articles/{key}/history"), client.get(f"/kb/articles/{article}/history")
        assert r.status_code == r_article.status_code  # 항 키는 조 키로 잘린다
        if r.status_code == 404:
            assert_error(r, 404, "NOT_FOUND")
            continue
        assert r.json() == r_article.json()
        entries = [HistoryEntry.model_validate(h) for h in r.json()]
        dates = [h.effective_date for h in entries]
        assert dates == sorted(dates, reverse=True)
        for h in entries:
            chunk = client.get(f"/kb/chunks/{h.chunk_id}").json()
            assert ":".join(chunk["article_key"].split(":")[:2]) == article


def test_history_unknown_404():
    assert_error(client.get("/kb/articles/NOPE:999/history"), 404, "NOT_FOUND")


# ---- /kb/documents ----
def test_documents_shape_and_filter():
    docs = [DocumentInfo.model_validate(d) for d in client.get("/kb/documents").json()]
    for st in {d.source_type for d in docs}:
        filtered = [DocumentInfo.model_validate(d) for d in client.get("/kb/documents", params={"source_type": st}).json()]
        assert filtered and all(d.source_type == st for d in filtered)


def test_documents_invalid_source_type_400():
    assert_error(client.get("/kb/documents", params={"source_type": "internal"}), 400, "INVALID_INPUT")


# ---- /classify ----
def check_classify_invariants(body: dict, input_ids: list[str], slots: dict) -> ClassifyResponse:
    res = ClassifyResponse.model_validate(body)
    assert set(all_cited(body)) <= set(input_ids)
    if res.status == "insufficient_evidence":
        assert res.issues == []
    else:
        assert res.issues
    assert not {r.value for r in res.risk_factors} & {p.value for p in ProcessingType}
    assert all(lr.cited_chunk_ids for lr in res.legal_requirements)
    for raw, issue in zip(body["issues"], res.issues):
        assert issue.cited_chunk_ids
        assert (issue.type is None) == bool(issue.branches)
        assert all(set(b) == {"if", "type"} for b in raw["branches"])
        for b in issue.branches:
            assert not set(b.if_) & set(slots), "known slot must not leave a branch"
        types = {client.get(f"/kb/chunks/{c}").json()["source_type"] for c in issue.cited_chunk_ids}
        expected = strength_rule(types)
        if expected is not None:
            assert issue.evidence_strength == expected, (issue.type, types)
    return res


def test_classify_empty_evidence_is_insufficient():
    res = ClassifyResponse.model_validate(classify([]))
    assert res.status == "insufficient_evidence" and res.issues == []
    assert res.insufficient and all(x.reason == "no_evidence" and x.topic for x in res.insufficient)
    assert res.request_id


def test_classify_with_all_searched_evidence():
    ids = [e["chunk_id"] for e in searched_evidences()]
    check_classify_invariants(classify(ids, request_id="req-c"), ids, {})
    assert classify(ids, request_id="req-c")["request_id"] == "req-c"


def test_classify_each_single_evidence():
    for e in searched_evidences():
        check_classify_invariants(classify([e["chunk_id"]]), [e["chunk_id"]], {})


@pytest.mark.parametrize("value", ["delegated_only", "own_use"])
def test_classify_known_slot_leaves_no_branch(value):
    ids = [e["chunk_id"] for e in searched_evidences()]
    slots = {"counterparty_use": value}
    check_classify_invariants(classify(ids, slots), ids, slots)


def test_classify_is_valid_false_is_never_cited():
    """INTEGRATION.md 연동 규칙: 2번 라벨 is_valid=false인 근거는 인용 대상이 아니다. 전부 false면 근거 없음과 같다."""
    evs = searched_evidences()
    ids = [e["chunk_id"] for e in evs]
    body = {"query": QUERY, "slots": {},
            "evidences_with_labels": [{"chunk_id": i, "is_valid": False} for i in ids]}
    res = ClassifyResponse.model_validate(client.post("/classify", json=body).json())
    assert res.status == "insufficient_evidence" and res.issues == [] and res.insufficient
    half = len(ids) // 2 or 1
    body["evidences_with_labels"] = [{"chunk_id": i, "is_valid": k >= half} for k, i in enumerate(ids)]
    out = client.post("/classify", json=body).json()
    check_classify_invariants(out, ids[half:], {})
    assert not set(all_cited(out)) & set(ids[:half])


def test_classify_labeled_evidence_requires_only_chunk_id():
    ids = [e["chunk_id"] for e in searched_evidences()][:1]
    ok = client.post("/classify", json={"query": QUERY, "slots": {}, "evidences_with_labels": [{"chunk_id": ids[0], "binding": "law"}]})
    assert ok.status_code == 200
    bad = client.post("/classify", json={"query": QUERY, "slots": {}, "evidences_with_labels": [{"note": "no id"}]})
    assert_error(bad, 400, "INVALID_INPUT")


# ---- errors ----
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
    assert_error(client.post(path, json=body), 400, "INVALID_INPUT")


def test_invalid_input_keeps_request_id():
    err = assert_error(client.post("/search", json={"request_id": "req-bad"}), 400, "INVALID_INPUT")
    assert err.error.request_id == "req-bad"


def test_malformed_json_400():
    r = client.post("/search", content=b"{not json", headers={"content-type": "application/json"})
    assert_error(r, 400, "INVALID_INPUT")


def test_http_error_fallback_code():
    assert_error(client.get("/search"), 405, "HTTP_ERROR")


# ---- ingest / jobs ----
def check_job(job_id: str, kind: str) -> Job:
    r = client.get(f"/kb/jobs/{job_id}")
    assert r.status_code == 200
    job = Job.model_validate(r.json())
    assert job.job_id == job_id and job.kind == kind
    assert (job.stage is not None) == (job.status in ("running", "failed"))
    if kind != "law_sync":
        assert job.changed_articles is None
    return job


@pytest.mark.parametrize("kwargs", [{"json": {"law_codes": ["PIPA"]}}, {}])
def test_law_sync_creates_job(kwargs):
    r = client.post("/kb/laws/sync", **kwargs)
    assert r.status_code == 202
    acc = JobAccepted.model_validate(r.json())
    assert acc.request_id
    check_job(acc.job_id, "law_sync")


def upload(source_type: str):
    return client.post(
        "/kb/documents",
        files={"file": ("doc.pdf", b"%PDF-test", "application/pdf")},
        data={"title": "테스트 문서", "source_type": source_type, "law_area": "pipa",
              "published_date": "2025-07-01", "exclude_ids": "a,b"},
    )


@pytest.mark.parametrize("st", ["guide", "qa", "decision", "dispute", "precedent"])
def test_document_upload_creates_job(st):
    r = upload(st)
    assert r.status_code == 202
    acc = DocumentAccepted.model_validate(r.json())
    assert acc.document_id and acc.request_id
    check_job(acc.job_id, "document")


@pytest.mark.parametrize("st", ["law", "decree", "notice"])
def test_document_upload_law_types_400(st):
    assert_error(upload(st), 400, "INVALID_INPUT")


def test_unknown_job_404():
    assert_error(client.get("/kb/jobs/job_does_not_exist"), 404, "NOT_FOUND")


# ---- OpenAPI ----
OPENAPI = app.openapi()


def test_openapi_endpoints_without_422():
    ops = {(m, p) for p, v in OPENAPI["paths"].items() for m in v}
    assert ops == EXPECTED_ENDPOINTS
    for p, v in OPENAPI["paths"].items():
        for op in v.values():
            assert "422" not in op["responses"], p


@pytest.mark.parametrize("path", ["/kb/articles/{article_key}/history", "/kb/chunks/{chunk_id}/related"])
def test_openapi_provisional_marks(path):
    op = OPENAPI["paths"][path]["get"]
    assert op["summary"].startswith("[provisional]") and "[provisional]" in op["description"]


def test_no_internal_source_type():
    assert "internal" not in {s.value for s in SourceType}
    assert '"internal"' not in str(OPENAPI).replace("'", '"')


def test_risk_factor_and_processing_type_values_disjoint():
    assert not {r.value for r in RiskFactor} & {p.value for p in ProcessingType}
