"""요청별 구조화 로그(JSON 한 줄). 계약이 아니며 응답에는 영향을 주지 않는다."""
import json
import logging

from tests.helpers import QUERY, client


def records(caplog) -> list[dict]:
    return [json.loads(r.getMessage()) for r in caplog.records if r.name == "kb.request"]


def test_search_logs_request_id_and_stages(caplog):
    with caplog.at_level(logging.INFO, logger="kb.request"):
        body = client.post("/search", json={"query": QUERY, "request_id": "req-log"}).json()
    (line,) = [r for r in records(caplog) if r["path"] == "/search"]
    assert line["request_id"] == body["request_id"] == "req-log"
    assert line["status"] == 200 and line["duration_ms"] >= 0
    assert {"retrieve", "select"} <= set(line["stages"])


def test_classify_logs_generated_request_id(caplog):
    with caplog.at_level(logging.INFO, logger="kb.request"):
        body = client.post("/classify", json={"query": QUERY, "slots": {}, "evidences_with_labels": [{"chunk_id": "x"}]}).json()
    (line,) = [r for r in records(caplog) if r["path"] == "/classify"]
    assert line["request_id"] == body["request_id"]
    assert {"classify", "verify_citations"} <= set(line["stages"])


def test_error_logs_same_request_id_as_body(caplog):
    with caplog.at_level(logging.INFO, logger="kb.request"):
        body = client.get("/kb/jobs/nope").json()
    (line,) = [r for r in records(caplog) if r["path"] == "/kb/jobs/nope"]
    assert line["status"] == 404 and line["request_id"] == body["error"]["request_id"]
