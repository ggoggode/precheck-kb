# Loads .env (if present) and exports it to every recipe.
-include .env
export

PY := .venv/bin/python

.PHONY: run eval-search db-up migrate test test-db ingest-sample ingest-all reindex docker-run

run:  ## API server on :8000 (KB_MODE etc. from .env; kb.main also loads .env at startup)
	.venv/bin/uvicorn kb.main:app --port 8000

# LABEL: baseline | v2-default | A | B | C joined by + (e.g. LABEL=A+B); empty → all six runs
LABEL ?=

eval-search:  ## search ablations on data/eval/qa_gold.jsonl (real DB; cached query embeddings); `make eval-search LABEL=A+B`
	$(PY) scripts/eval_search.py $(LABEL)

db-up:  ## start Postgres+pgvector and wait until healthy
	docker compose up -d --wait db

migrate:  ## apply pending db/migrations/*.sql
	$(PY) -m db.migrate

test:  ## fast tests (no network, no db); same as the PostToolUse hook
	$(PY) -m pytest -q

test-db:  ## integration tests against the *_test database (needs `make db-up`)
	$(PY) -m pytest -q -m db

ingest-sample:  ## fetch→parse→chunk→load the in_sample docs (needs LAW_OC, embeddings key, db)
	$(PY) -m ingest all --sample

ingest-all:  ## fetch→parse→chunk→load every manifest doc (PDFs must be in data/raw)
	$(PY) -m ingest all

reindex:  ## re-chunk and re-embed everything from existing raw files (no fetch)
	$(PY) -m ingest parse && $(PY) -m ingest chunk && $(PY) -m ingest load --reembed

# The container reaches the host's Postgres via host.docker.internal (published port 5432).
DOCKER_PORT ?= 8000
DOCKER_DATABASE_URL ?= $(subst @localhost:,@host.docker.internal:,$(subst @127.0.0.1:,@host.docker.internal:,$(DATABASE_URL)))

docker-run:  ## build precheck-kb:real and run it against the host DB (KB_MODE=real; needs db-up + ingest)
	docker build -t precheck-kb:real .
	docker run --rm -p $(DOCKER_PORT):8000 --env-file .env -e KB_MODE=real -e DATABASE_URL="$(DOCKER_DATABASE_URL)" precheck-kb:real
