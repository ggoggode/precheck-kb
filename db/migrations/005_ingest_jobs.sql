-- 005: ingest job records for the real /kb/laws/sync + /kb/jobs/{job_id} (design: docs/human/08-laws-sync-design.md).
-- The Job response is a subset of this row; law_codes, request_id, counts and the timestamps are DB-only.
CREATE TABLE kb.ingest_jobs (
    job_id           text PRIMARY KEY,
    kind             text NOT NULL CHECK (kind IN ('law_sync', 'document')),
    status           text NOT NULL CHECK (status IN ('queued', 'running', 'done', 'failed')),
    stage            text CHECK (stage IN ('fetch', 'parse', 'chunk', 'embed')),
    law_codes        text[],
    chunk_count      integer,
    changed_articles jsonb,
    error            text,
    request_id       text,
    counts           jsonb,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    started_at       timestamptz,
    finished_at      timestamptz
);
-- one queued/running job per kind: concurrent sync requests get the active job back
CREATE UNIQUE INDEX ingest_jobs_one_active ON kb.ingest_jobs (kind) WHERE status IN ('queued', 'running');
CREATE INDEX ingest_jobs_created ON kb.ingest_jobs (created_at DESC);
