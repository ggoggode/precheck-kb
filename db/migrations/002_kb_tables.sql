-- v1 tables: documents, chunks, chunk_embeddings.
-- Columns follow docs/agent/contract.md Evidence fields. status and score are NOT stored:
-- status is computed at query time from as_of + effective_date + is_superseded/is_repealed.
-- DB-only columns: embed_text, content_hash, is_superseded, is_repealed, doc_code, version.
-- {{EMBED_DIM}} is substituted by db/migrate.py from the EMBED_DIM env var.

CREATE TABLE kb.documents (
    document_id    text PRIMARY KEY,                -- {CODE}@v{version}
    doc_code       text NOT NULL,                   -- PIPA, NETWORK_ACT, GUIDE_UNIFIED, QA, PREC ...
    version        text NOT NULL,                   -- effective date for laws, edition for guides
    title          text NOT NULL,
    source_type    text NOT NULL CHECK (source_type IN
                       ('law','decree','notice','guide','qa','decision','dispute','precedent')),
    law_area       text NOT NULL CHECK (law_area IN ('pipa','network')),
    published_date date NOT NULL,
    effective_date date,
    url            text,
    is_superseded  boolean NOT NULL DEFAULT false,
    is_repealed    boolean NOT NULL DEFAULT false,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (doc_code, version)
);

CREATE TABLE kb.chunks (
    chunk_id          text PRIMARY KEY,
    document_id       text NOT NULL REFERENCES kb.documents(document_id) ON DELETE CASCADE,
    doc_code          text NOT NULL,
    version           text,                          -- NULL for unversioned cases
    text              text NOT NULL,                 -- raw, for display
    embed_text        text NOT NULL,                 -- manifest prefix + text
    content_hash      text NOT NULL,                 -- hash of embed_text
    source_type       text NOT NULL CHECK (source_type IN
                          ('law','decree','notice','guide','qa','decision','dispute','precedent')),
    source_title      text NOT NULL,
    law_area          text NOT NULL CHECK (law_area IN ('pipa','network')),
    article           text,
    article_key       text,
    section_path      text,
    effective_date    date,
    amended_date      date,
    published_date    date,
    decision_date     date,
    cited_articles    text[] NOT NULL DEFAULT '{}',
    processing_types  text[] NOT NULL DEFAULT '{}' CHECK (processing_types <@ ARRAY
                          ['collect_use','extra_purpose','provide','entrust','re_entrust',
                           'cross_border','ad_message']::text[]),
    obligated_parties text[] NOT NULL DEFAULT '{}' CHECK (obligated_parties <@ ARRAY
                          ['provider','recipient','entruster','entrustee','all']::text[]),
    outcome           text CHECK (outcome IN ('permitted','not_permitted','violation','case_by_case')),
    url               text,
    is_superseded     boolean NOT NULL DEFAULT false,
    is_repealed       boolean NOT NULL DEFAULT false,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX chunks_document_id_idx ON kb.chunks (document_id);
CREATE INDEX chunks_article_key_idx ON kb.chunks (article_key);
CREATE INDEX chunks_source_type_idx ON kb.chunks (source_type);
CREATE INDEX chunks_cited_articles_idx ON kb.chunks USING gin (cited_articles);

CREATE TABLE kb.chunk_embeddings (
    chunk_id     text NOT NULL REFERENCES kb.chunks(chunk_id) ON DELETE CASCADE,
    model        text NOT NULL,
    content_hash text NOT NULL,                      -- chunks.content_hash at embed time; mismatch = re-embed
    embedding    vector({{EMBED_DIM}}) NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (chunk_id, model)
);

CREATE INDEX chunk_embeddings_hnsw_idx ON kb.chunk_embeddings
    USING hnsw (embedding vector_cosine_ops);
