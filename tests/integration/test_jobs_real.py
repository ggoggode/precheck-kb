"""Real JobService against the *_test database with recorded law API responses (httpx.MockTransport, no network)
and FakeEmbedder. The pipeline runs inline (no thread) so every assertion is deterministic."""
import copy
import io
import json
from contextlib import redirect_stdout
from pathlib import Path

import httpx
import psycopg
import pytest

from db import migrate
from ingest import fetch, manifest
from kb.real.embedder import FakeEmbedder
from kb.real.jobs import RealJobService
from kb.real.repository import PgRepository
from schemas import JobStage, JobStatus, LawSyncRequest

pytestmark = pytest.mark.db

FIXTURES = Path(__file__).parents[1] / "ingest" / "fixtures"
DEFAULTS = {"law_api": {"search_endpoint": "https://law.test/DRF/lawSearch.do",
                        "service_endpoint": "https://law.test/DRF/lawService.do",
                        "params": {"OC": "${LAW_OC}", "type": "JSON"}}}
V1, V2 = "20260911", "20261101"  # V2: a later version already in force (as_of = today) → V1 becomes superseded


def law_body(version: str = V1, amend_article: str | None = None) -> dict:
    body = copy.deepcopy(json.loads((FIXTURES / "law_pipa.json").read_text(encoding="utf-8")))
    body["법령"]["기본정보"]["시행일자"] = version
    if amend_article:
        for a in body["법령"]["조문"]["조문단위"]:
            if a.get("조문여부") == "조문" and a.get("조문번호") == amend_article and not a.get("조문가지번호"):
                a["조문내용"] = a["조문내용"].rstrip() + " <개정 2026. 10. 1.>"
    return body


class RecordedApi:
    """Routes lawSearch/lawService to recorded bodies; counts calls per endpoint."""

    def __init__(self, version: str = V1, body: dict | None = None, reject: dict | None = None):
        self.version, self.body, self.reject = version, body or law_body(version), reject
        self.calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.path.rsplit("/", 1)[-1])
        if self.reject:
            return httpx.Response(200, json=self.reject)
        if request.url.path.endswith("lawSearch.do"):
            return httpx.Response(200, json={"LawSearch": {"law": [
                {"법령명한글": "개인정보 보호법", "법령일련번호": "283839", "시행일자": self.version, "현행연혁코드": "현행",
                 "공포일자": "20260310", "법령상세링크": "/DRF/lawService.do?OC=secret-oc&target=law&MST=283839"}]}})
        return httpx.Response(200, json=self.body)

    def law_api(self, _m: manifest.Manifest) -> fetch.LawApi:
        return fetch.LawApi(DEFAULTS, httpx.Client(transport=httpx.MockTransport(self.handler)))


class CountingEmbedder(FakeEmbedder):
    def __init__(self, dim: int, fail: bool = False):
        super().__init__(dim)
        self.calls, self.fail = 0, fail

    def embed(self, texts):
        self.calls += 1
        if self.fail:
            raise RuntimeError("embedding service timeout https://api.openai.test/v1/embeddings")
        return super().embed(texts)


def build_manifest(raw: Path) -> manifest.Manifest:
    raw_src = {"doc_code": "PIPA", "title": "개인정보 보호법", "source_type": "law", "law_area": "pipa", "in_sample": True,
               "acquisition": {"method": "law_api", "target": "law", "query": "개인정보 보호법"},
               "chunking": {"unit": "article", "prefix": "개인정보 보호법 > {조 제목}"}}
    src = manifest.Source("PIPA", raw_src["title"], "law", True, raw_src["acquisition"], raw_src)
    return manifest.Manifest(defaults={"raw_dir": str(raw), **DEFAULTS}, sources=[src])


@pytest.fixture
def env(fresh_db, tmp_path, monkeypatch):
    monkeypatch.setenv("LAW_OC", "secret-oc")
    with redirect_stdout(io.StringIO()):
        migrate.migrate(fresh_db, out=io.StringIO())
    emb = CountingEmbedder(migrate.embed_dim())

    def service(api: RecordedApi, embedder=None) -> RealJobService:
        return RealJobService(fresh_db, manifest=build_manifest(tmp_path / "raw"), data_dir=tmp_path, tags_dir=tmp_path / "tags",
                             api_factory=api.law_api, embedder_factory=lambda: embedder or emb,
                             excludes=set(), run_inline=True)
    return {"db": fresh_db, "tmp": tmp_path, "emb": emb, "service": service}


def rows(db, sql, *args):
    with psycopg.connect(db) as conn:
        return conn.execute(sql, args).fetchall()


ALL_ARTICLES = ["PIPA:1", "PIPA:2", "PIPA:7", "PIPA:8", "PIPA:17", "PIPA:28-8", "PIPA:32-2", "PIPA:75"]


def test_first_sync_loads_everything_and_reports_all_articles(env):
    api = RecordedApi()
    job = env["service"](api).sync_laws(LawSyncRequest(law_codes=["PIPA"]))
    assert job.status == JobStatus.done and job.stage is None and job.error is None
    assert job.changed_articles == ALL_ARTICLES
    n = rows(env["db"], "SELECT count(*) FROM kb.chunks")[0][0]
    assert job.chunk_count == n > 0
    assert api.calls == ["lawSearch.do", "lawService.do"] and env["emb"].calls >= 1
    assert (env["tmp"] / "raw" / "PIPA" / "2026-09-11.json").exists()
    db_row = rows(env["db"], "SELECT law_codes, counts, started_at, finished_at FROM kb.ingest_jobs WHERE job_id = %s", job.job_id)[0]
    assert db_row[0] == ["PIPA"] and db_row[1]["PIPA"]["embedded"] == n and db_row[2] and db_row[3]


def test_same_version_again_is_a_noop_without_embedding_or_service_call(env):
    env["service"](RecordedApi()).sync_laws(None)
    api, emb = RecordedApi(), env["emb"]
    before = emb.calls
    job = env["service"](api).sync_laws(None)
    assert job.status == JobStatus.done and job.changed_articles == []
    assert emb.calls == before, "unchanged content must not be embedded"
    assert api.calls == ["lawSearch.do"], "raw file exists → no lawService call"
    assert rows(env["db"], "SELECT count(*) FROM kb.documents")[0][0] == 1


def test_new_version_reports_only_the_amended_article_and_supersedes_the_old(env):
    env["service"](RecordedApi()).sync_laws(None)
    job = env["service"](RecordedApi(V2, law_body(V2, amend_article="17"))).sync_laws(None)
    assert job.status == JobStatus.done and job.changed_articles == ["PIPA:17"]
    repo = PgRepository(env["db"], env["emb"])
    assert repo.get_chunk("PIPA:17@v2026-09-11").status == "superseded"
    assert repo.get_chunk("PIPA:17@v2026-11-01").status == "current"
    assert repo.get_chunk("PIPA:2@v2026-11-01").status == "current"
    versions = [h.version for h in repo.history("PIPA:17")]
    assert versions == ["2026-11-01", "2026-09-11"]


def test_embedding_failure_rolls_back_and_records_stage(env):
    failing = CountingEmbedder(migrate.embed_dim(), fail=True)
    job = env["service"](RecordedApi(), embedder=failing).sync_laws(None)
    assert job.status == JobStatus.failed and job.stage == JobStage.embed
    assert job.error.startswith("PIPA load: RuntimeError: embedding service timeout")
    assert "http" not in job.error
    assert rows(env["db"], "SELECT count(*) FROM kb.chunks")[0][0] == 0
    assert rows(env["db"], "SELECT count(*) FROM kb.documents")[0][0] == 0


def test_law_api_rejection_fails_at_fetch_without_url_or_key(env):
    api = RecordedApi(reject={"result": "사용자 정보 검증에 실패하였습니다.",
                              "msg": "IP 미등록 https://www.law.go.kr/DRF/lawSearch.do?OC=secret-oc&type=JSON"})
    job = env["service"](api).sync_laws(None)
    assert job.status == JobStatus.failed and job.stage == JobStage.fetch
    assert job.error.startswith("PIPA fetch: law API rejected the request")
    assert "secret-oc" not in job.error and "http" not in job.error and "law.go.kr" not in job.error
    assert not (env["tmp"] / "raw" / "PIPA").exists()


def test_unknown_law_code_is_rejected_before_any_job(env):
    from kb.errors import InvalidInputError
    with pytest.raises(InvalidInputError, match="NETWORK_ACT"):
        env["service"](RecordedApi()).sync_laws(LawSyncRequest(law_codes=["NETWORK_ACT"]))
    assert rows(env["db"], "SELECT count(*) FROM kb.ingest_jobs")[0][0] == 0


def test_active_job_is_returned_to_a_concurrent_request(env):
    with psycopg.connect(env["db"], autocommit=True) as conn:
        conn.execute("INSERT INTO kb.ingest_jobs (job_id, kind, status, stage) VALUES ('job_active', 'law_sync', 'running', 'embed')")
    api = RecordedApi()
    job = env["service"](api).sync_laws(None)
    assert job.job_id == "job_active" and job.status == JobStatus.running and job.stage == JobStage.embed
    assert api.calls == [], "no pipeline run for the second request"


def test_reap_on_startup_fails_leftover_jobs(env):
    with psycopg.connect(env["db"], autocommit=True) as conn:
        conn.execute("INSERT INTO kb.ingest_jobs (job_id, kind, status, stage) VALUES ('job_left', 'law_sync', 'running', 'parse')")
        conn.execute("INSERT INTO kb.ingest_jobs (job_id, kind, status) VALUES ('job_old', 'law_sync', 'done')")
    svc = env["service"](RecordedApi())
    assert svc.reap_on_startup() == ["job_left"]
    left = svc.get("job_left")
    assert left.status == JobStatus.failed and left.stage == JobStage.parse
    assert left.error == "server restarted during stage parse"
    assert svc.get("job_old").status == JobStatus.done


def test_get_falls_back_to_fixed_sample_and_unknown_is_none(env):
    svc = env["service"](RecordedApi())
    assert svc.get("job_sample_failed").status == JobStatus.failed
    assert svc.get("job_nope") is None
