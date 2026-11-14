"""Real JobService pieces that need no database: change detection, error sanitizing, code resolution, row → Job."""
import pytest

from ingest import manifest
from kb.errors import InvalidInputError
from kb.real import jobs
from schemas import JobStage


def _src(code, target="law", in_sample=True, method="law_api"):
    acq = {"method": method, "target": target, "query": code}
    return manifest.Source(code, code, "law", in_sample, acq, {"doc_code": code})


M = manifest.Manifest(defaults={}, sources=[_src("PIPA"), _src("PIPA_DECREE"), _src("NETWORK_DECREE", in_sample=False),
                                             _src("PREC", target="prec"), _src("GUIDE", method="manual_download")])


def test_job_stage_has_fetch():
    assert [s.value for s in JobStage] == ["fetch", "parse", "chunk", "embed"]


def test_resolve_codes_default_is_in_sample_laws():
    assert jobs.resolve_codes(M, None) == ["PIPA", "PIPA_DECREE"]


def test_resolve_codes_explicit_dedup_and_not_in_sample_allowed():
    assert jobs.resolve_codes(M, ["NETWORK_DECREE", "PIPA", "PIPA"]) == ["NETWORK_DECREE", "PIPA"]


@pytest.mark.parametrize("codes", [["PREC"], ["GUIDE"], ["NOPE"], []])
def test_resolve_codes_rejects_non_laws(codes):
    with pytest.raises(InvalidInputError, match="law_codes"):
        jobs.resolve_codes(M, codes)


def test_article_hashes_cuts_paragraph_keys():
    rows = [{"article_key": "PIPA:17:1", "content_hash": "a"}, {"article_key": "PIPA:17:2", "content_hash": "b"},
            {"article_key": "PIPA:2", "content_hash": "c"}, {"article_key": None, "content_hash": "x"}]
    assert jobs.article_hashes(rows) == {"PIPA:17": {"a", "b"}, "PIPA:2": {"c"}}


def test_changed_articles_same_hashes_is_empty():
    state = {"PIPA:17": {"a", "b"}, "PIPA:2": {"c"}}
    assert jobs.changed_articles(state, {k: set(v) for k, v in state.items()}) == []


def test_changed_articles_added_removed_amended_sorted_numerically():
    old = {"PIPA:2": {"c"}, "PIPA:17": {"a", "b"}, "PIPA:28-8": {"d"}, "PIPA:75": {"e"}}
    new = {"PIPA:2": {"c"}, "PIPA:17": {"a", "B"}, "PIPA:28-8": {"d"}, "PIPA:76": {"f"}}
    assert jobs.changed_articles(old, new) == ["PIPA:17", "PIPA:75", "PIPA:76"]


def test_changed_articles_first_load_is_everything():
    assert jobs.changed_articles({}, {"PIPA:17": {"a"}, "PIPA:1": {"b"}}) == ["PIPA:1", "PIPA:17"]


def test_sanitize_error_drops_urls_oc_and_key(monkeypatch):
    monkeypatch.setenv("LAW_OC", "secret-oc")
    msg = ("law API rejected the request: see https://www.law.go.kr/DRF/lawSearch.do?OC=secret-oc&target=law "
           "(OC=secret-oc) key secret-oc")
    out = jobs.sanitize_error(msg)
    assert "secret-oc" not in out and "http" not in out and "law.go.kr" not in out
    assert out.startswith("law API rejected the request: see <url>")


def test_sanitize_error_truncates():
    assert len(jobs.sanitize_error("x" * 10_000)) == jobs.ERROR_MAX


def test_row_to_job_stage_only_when_running_or_failed():
    base = {"job_id": "job_1", "kind": "law_sync", "chunk_count": 3, "changed_articles": ["PIPA:17"], "error": None}
    assert jobs.row_to_job({**base, "status": "running", "stage": "embed"}).stage == JobStage.embed
    assert jobs.row_to_job({**base, "status": "done", "stage": "embed"}).stage is None
    assert jobs.row_to_job({**base, "status": "queued", "stage": None}).stage is None
    doc = jobs.row_to_job({**base, "kind": "document", "status": "failed", "stage": "parse"})
    assert doc.changed_articles is None and doc.stage == JobStage.parse
