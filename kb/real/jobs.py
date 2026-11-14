"""Real JobService (KB_MODE=real): one row in kb.ingest_jobs per job and one daemon thread that runs the
existing ingest pipeline (fetch → parse → chunk → load) for the requested law codes.
Design and decisions: docs/human/08-laws-sync-design.md.

- law_sync only. Document upload stays the fixed sample (delegated to InMemoryJobService); get() reads the DB
  first, then the in-memory jobs (so `job_sample_failed` still resolves).
- Stages: fetch (law API) → parse → chunk → embed (= load: upsert + embeddings, one transaction per law).
- changed_articles: 조 keys whose content_hash set differs between the latest version in the DB before the
  load and the synced version. Same version again → [] and no embedding calls (load embeds only new/changed).
- Failure: the law's transaction rolls back; laws committed earlier in the same job stay. The job row is
  written through a separate autocommit connection, so it survives the rollback. Error text is truncated and
  never contains a URL or the OC key.
- Concurrency: one queued/running law_sync at a time (partial unique index); a second request gets that job.
- Restart: reap_on_startup() marks queued/running jobs failed (the thread died with the process).
- ingest/ is imported lazily (first sync / job run), so app startup and KB_MODE=dummy never import it or PyMuPDF.
"""
from __future__ import annotations

import os
import re
import threading
import uuid
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from kb.domain import article_of
from kb.real.db_url import to_psycopg_url
from kb.dummy.jobs import InMemoryJobService
from kb.errors import InvalidInputError
from kb.observability import current_request_id
from kb.ports import DocumentUpload, Embedder
from schemas import Job, JobKind, JobStage, JobStatus, LawSyncRequest

if TYPE_CHECKING:  # ingest/ is imported lazily (sync_laws / the job run): app startup and KB_MODE=dummy never load it
    from ingest import fetch
    from ingest.manifest import Manifest, Source

ERROR_MAX = 500
_URL = re.compile(r"https?://\S+")
_OC = re.compile(r"\bOC=[^\s&]+")
_ACTIVE = ("queued", "running")
_COLS = "job_id, kind, status, stage, chunk_count, changed_articles, error"
NOW = object()  # _update sentinel: set the column to now()


class JobFailed(Exception):
    """A pipeline stage reported a problem without raising (e.g. chunk gate problems)."""


def sanitize_error(message: str) -> str:
    """No URLs, no OC= query parameter, no LAW_OC value; at most ERROR_MAX characters."""
    msg = _URL.sub("<url>", message)
    msg = _OC.sub("OC=<redacted>", msg)
    oc = os.environ.get("LAW_OC")
    if oc:
        msg = msg.replace(oc, "<redacted>")
    return msg[:ERROR_MAX]


def law_sources(m: Manifest) -> dict[str, Source]:
    """doc_code → source for every law the sync handles: method law_api, target law (not prec/admrul)."""
    return {s.doc_code: s for s in m.sources if s.method == "law_api" and s.target == "law"}


def resolve_codes(m: Manifest, law_codes: list[str] | None) -> list[str]:
    """None → every in_sample law. Unknown / non-law codes and an empty list → InvalidInputError (400)."""
    laws = law_sources(m)
    if law_codes is None:
        return [c for c, s in laws.items() if s.in_sample]
    if not law_codes:
        raise InvalidInputError("law_codes: empty list (omit the field to sync every registered law)")
    unknown = [c for c in law_codes if c not in laws]
    if unknown:
        raise InvalidInputError(f"law_codes: not a registered law: {unknown} (registered: {sorted(laws)})")
    return list(dict.fromkeys(law_codes))


def article_hashes(chunks: Iterable[dict]) -> dict[str, set[str]]:
    """조 key → set of content_hash (paragraph keys are cut to the article key, as history does)."""
    out: dict[str, set[str]] = {}
    for c in chunks:
        if c.get("article_key"):
            out.setdefault(article_of(c["article_key"]), set()).add(c["content_hash"])
    return out


def _key_order(key: str) -> tuple:
    code, _, rest = key.partition(":")
    return (code, *(int(n) for n in re.findall(r"\d+", rest)))


def changed_articles(old: dict[str, set[str]], new: dict[str, set[str]]) -> list[str]:
    """Articles added, removed, or whose hash set differs. First load (old empty) → every article."""
    return sorted((k for k in set(old) | set(new) if old.get(k) != new.get(k)), key=_key_order)


def row_to_job(row: dict) -> Job:
    status = JobStatus(row["status"])
    kind = JobKind(row["kind"])
    return Job(
        job_id=row["job_id"], kind=kind, status=status,
        stage=JobStage(row["stage"]) if row["stage"] and status in (JobStatus.running, JobStatus.failed) else None,
        chunk_count=row["chunk_count"],
        changed_articles=row["changed_articles"] if kind == JobKind.law_sync else None,
        error=row["error"],
    )


class RealJobService:
    def __init__(self, database_url: str, *, manifest: Manifest | None = None, data_dir: Path | None = None,
                 tags_dir: Path | None = None, api_factory: Callable[[Manifest], fetch.LawApi] | None = None,
                 embedder_factory: Callable[[], Embedder] | None = None,
                 excludes: set[str] | None = None, run_inline: bool = False):
        """data_dir: where parse/chunk outputs go (default env KB_INGEST_DIR or `data`); tags_dir: data/tags
        (default env KB_TAGS_DIR or `data/tags`); manifest: default env KB_MANIFEST or data/sources.yaml."""
        self.url = to_psycopg_url(database_url)
        self._manifest = manifest
        self.data_dir = Path(data_dir or os.environ.get("KB_INGEST_DIR", "data"))
        self.tags_dir = Path(tags_dir or os.environ.get("KB_TAGS_DIR", "data/tags"))
        self._api_factory = api_factory or _default_law_api
        self._embedder_factory = embedder_factory
        self._excludes = excludes
        self.run_inline = run_inline  # tests: run the pipeline in the calling thread
        self._fallback = InMemoryJobService()
        self._lock = threading.Lock()
        self.threads: list[threading.Thread] = []

    # ---- JobService ----
    @property
    def manifest(self) -> Manifest:
        if self._manifest is None:
            from ingest import manifest as manifest_mod
            self._manifest = manifest_mod.load(Path(os.environ.get("KB_MANIFEST", manifest_mod.MANIFEST_PATH)))
        return self._manifest

    def sync_laws(self, req: LawSyncRequest | None) -> Job:
        codes = resolve_codes(self.manifest, req.law_codes if req else None)
        job_id = f"job_{uuid.uuid4().hex}"
        with self._lock, self._connect() as conn:
            try:
                conn.execute(
                    "INSERT INTO kb.ingest_jobs (job_id, kind, status, law_codes, request_id) "
                    "VALUES (%s, 'law_sync', 'queued', %s, %s)", (job_id, codes, current_request_id()))
            except psycopg.errors.UniqueViolation:
                active = conn.execute(
                    f"SELECT {_COLS} FROM kb.ingest_jobs WHERE kind = 'law_sync' AND status = ANY(%s) "
                    "ORDER BY created_at DESC LIMIT 1", (list(_ACTIVE),)).fetchone()
                if active is None:
                    raise
                return row_to_job(active)
        if self.run_inline:
            self._run(job_id, codes)
        else:
            t = threading.Thread(target=self._run, args=(job_id, codes), daemon=True, name=job_id)
            self.threads.append(t)
            t.start()
        job = self.get(job_id)
        assert job is not None
        return job

    def upload_document(self, upload: DocumentUpload) -> tuple[str, Job]:
        return self._fallback.upload_document(upload)  # fixed sample: PDF parsing needs a hand-written parse: block

    def get(self, job_id: str) -> Job | None:
        with self._connect() as conn:
            row = conn.execute(f"SELECT {_COLS} FROM kb.ingest_jobs WHERE job_id = %s", (job_id,)).fetchone()
        return row_to_job(row) if row else self._fallback.get(job_id)

    def reap_on_startup(self) -> list[str]:
        """Jobs left queued/running by a previous process cannot continue: mark them failed."""
        with self._connect() as conn:
            rows = conn.execute(
                "UPDATE kb.ingest_jobs SET status = 'failed', stage = coalesce(stage, 'fetch'), "
                "error = 'server restarted during stage ' || coalesce(stage, 'fetch'), "
                "updated_at = now(), finished_at = now() WHERE status = ANY(%s) RETURNING job_id",
                (list(_ACTIVE),)).fetchall()
        return [r["job_id"] for r in rows]

    # ---- worker ----
    def _connect(self):
        return psycopg.connect(self.url, autocommit=True, row_factory=dict_row)

    def _update(self, job_id: str, **fields) -> None:
        """Column = value updates; `*_at=NOW` sets the timestamp column to now()."""
        for k in ("changed_articles", "counts"):
            if k in fields and fields[k] is not None:
                fields[k] = Jsonb(fields[k])
        parts = [f"{k} = now()" if v is NOW else f"{k} = %({k})s" for k, v in fields.items()] + ["updated_at = now()"]
        fields = {k: v for k, v in fields.items() if v is not NOW}
        sets = ", ".join(parts)
        with self._connect() as conn:
            conn.execute(f"UPDATE kb.ingest_jobs SET {sets} WHERE job_id = %(job_id)s", {**fields, "job_id": job_id})

    def _previous_state(self, conn, doc_code: str) -> dict[str, set[str]]:
        """조 key → content hashes of the latest version of doc_code in the DB (empty on first load)."""
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT c.article_key, c.content_hash FROM kb.chunks c
               WHERE c.document_id = (SELECT document_id FROM kb.documents WHERE doc_code = %s
                                      ORDER BY coalesce(effective_date, published_date) DESC LIMIT 1)""",
            (doc_code,)).fetchall()
        return article_hashes(rows)

    def _run(self, job_id: str, codes: list[str]) -> None:
        import httpx

        from ingest import chunk, fetch, load, parse

        m = self.manifest
        raw_dir = Path(m.defaults.get("raw_dir", "data/raw"))
        parsed_dir, chunks_dir, tags_dir = self.data_dir / "parsed", self.data_dir / "chunks", self.tags_dir
        quiet = lambda *_: None  # noqa: E731
        stage, where = JobStage.fetch, ""
        try:
            self._update(job_id, status="running", stage=stage.value, started_at=NOW)
            api = self._api_factory(m)
            fetched: dict[str, fetch.Fetched] = {}
            for code in codes:
                where = f"{code} fetch"
                fetched[code] = fetch.fetch_law_api(law_sources(m)[code], api, raw_dir)
            stage = JobStage.parse
            self._update(job_id, stage=stage.value)
            for code in codes:
                where = f"{code} parse"
                parse.run(m, doc=code, sample=False, out_dir=parsed_dir, out=quiet)
            stage = JobStage.chunk
            self._update(job_id, stage=stage.value)
            for code in codes:
                where = f"{code} chunk"
                res = chunk.run(m, doc=code, sample=False, parsed_dir=parsed_dir, out_dir=chunks_dir,
                                tags_dir=tags_dir, out=quiet)
                problems = res.get(code, {}).get("problems") or []
                if problems:
                    raise JobFailed("; ".join(str(p) for p in problems))
            stage = JobStage.embed
            self._update(job_id, stage=stage.value)
            embedder = (self._embedder_factory or _default_embedder)()
            excludes = load.read_excludes() if self._excludes is None else self._excludes
            counts: dict[str, dict] = {}
            changed: list[str] = []
            chunk_count = 0
            with psycopg.connect(self.url) as conn:
                for code in codes:
                    where = f"{code} load"
                    docs, chunks = load.read_doc(code, chunks_dir)
                    before = self._previous_state(conn, code)
                    after = article_hashes(c for c in chunks if c["version"] == fetched[code].date)
                    with conn.transaction():
                        c = load.load_rows(conn, docs, chunks, embedder, excludes=excludes)
                    counts[code] = c
                    chunk_count += c["chunks"]
                    changed += changed_articles(before, after)
                    self._update(job_id, counts=counts, chunk_count=chunk_count, changed_articles=changed)
            self._update(job_id, status="done", stage=None, finished_at=NOW)
        except BaseException as e:  # noqa: BLE001  (the job row must record every failure, then re-raise non-errors)
            msg = str(e) if isinstance(e, (fetch.FetchError, httpx.HTTPError, JobFailed)) else f"{type(e).__name__}: {e}"
            self._update(job_id, status="failed", stage=stage.value, error=sanitize_error(f"{where}: {msg}"),
                         finished_at=NOW)
            if not isinstance(e, Exception):
                raise


def _default_law_api(m: Manifest) -> fetch.LawApi:
    from ingest import fetch
    return fetch.LawApi(m.defaults)


def _default_embedder() -> Embedder:
    from kb.real.embedder import make_embedder
    return make_embedder()
