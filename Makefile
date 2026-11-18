# No global `include .env`: it exported KB_MODE=real etc. to every target, including the tests.
# Targets that need .env source it in their own recipe (.env values win over the shell, as before).
# Test targets run with the mode/DB/flag variables removed, whatever the calling shell exports.

PY := .venv/bin/python
# prefix for a recipe line: export every .env assignment into that line's shell (no-op without .env)
LOAD_ENV := set -a; [ ! -f .env ] || . ./.env; set +a;
# variables the tests must never inherit (test-db passes its own TEST_DATABASE_URL)
TEST_UNSET := env -u KB_MODE -u DATABASE_URL -u TEST_DATABASE_URL -u CLASSIFIER_MODE -u CLASSIFY_VERSION -u CLASSIFY_MODEL \
	-u KB_SEARCH_CITATION_EXPANSION -u KB_SEARCH_TERM_EXPANSION -u KB_SEARCH_HYBRID -u KB_SEARCH_TERMS_PATH

.PHONY: run eval-search eval-classify eval-e2e openapi fixtures db-up migrate db-dump db-restore test test-db test-cov ingest-sample ingest-all ingest-scenario reindex docker-run

PORT ?= 8000

run:  ## API server on :$(PORT) (KB_MODE etc. from .env); `make run PORT=8001`. One worker: law_sync runs in-process (stated limitation)
	$(LOAD_ENV) .venv/bin/uvicorn kb.main:app --port $(PORT) --workers 1

# LABEL: baseline | v2-default | v2.1 | A | B | C joined by + (e.g. LABEL=A+B); empty → all six runs
LABEL ?=
ONLINE ?=  # non-empty → eval targets may make paid API calls on a cache miss

eval-search:  ## search ablations on data/eval/qa_gold.jsonl (real DB; offline: cache miss fails); `make eval-search LABEL=A+B [ONLINE=1]`
	$(LOAD_ENV) $(PY) scripts/eval_search.py $(LABEL) $(if $(ONLINE),--online,--offline)

eval-classify:  ## classify eval on data/eval/classify_gold.jsonl (real DB, CLASSIFY_MODEL; offline: cache miss fails) [ONLINE=1]
	$(LOAD_ENV) $(PY) scripts/eval_classify.py $(if $(ONLINE),--online,--offline)

E2E_ARGS ?=  # e.g. "--slot-enrichment --runs 3 --no-cache"

eval-e2e:  ## query+slots → /search → simulated labels → /classify on classify_gold (real DB; offline: cache miss fails) [ONLINE=1 E2E_ARGS=…]
	$(LOAD_ENV) $(PY) scripts/eval_e2e.py $(if $(ONLINE),--online,--offline) $(E2E_ARGS)

openapi:  ## write the tracked OpenAPI snapshot openapi.json (tests fail when it is stale)
	$(TEST_UNSET) $(PY) scripts/export_openapi.py

fixtures:  ## regenerate tests/fixtures/shared/ from the real KB + LLM classifier (paid: ~4 embedding + 4 chat calls) [ONLINE=1]
	$(LOAD_ENV) $(PY) scripts/make_fixtures.py $(if $(ONLINE),--online,)

db-up:  ## start Postgres+pgvector and wait until healthy
	$(LOAD_ENV) docker compose up -d --wait db

migrate:  ## apply pending db/migrations/*.sql
	$(LOAD_ENV) $(PY) -m db.migrate

# DB dump/restore for teammates (ops only). The dump holds guide text (무단전재 금지): share privately, never commit.
# pg_dump/pg_restore run inside the db container of THIS compose project, so no host Postgres tools are needed.
DUMP_DIR := data/dump
DUMP ?=
CONFIRM ?=

db-dump:  ## pg_dump custom format, kb schema only → data/dump/precheck_kb_<date>T<HHMM>.dump (gitignored; same-day dumps never overwrite)
	@$(LOAD_ENV) mkdir -p $(DUMP_DIR); out="$(DUMP_DIR)/precheck_kb_$$(date +%Y-%m-%dT%H%M).dump"; \
	docker compose exec -T db pg_dump -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -Fc -n kb --no-owner --no-privileges > "$$out" \
	&& ls -lh "$$out"

db-restore: migrate  ## restore a db-dump into this project's compose db (DROPS and recreates the kb tables); `make db-restore DUMP=<path> CONFIRM=1`
	@[ -n "$(DUMP)" ] || { echo "db-restore: set DUMP=data/dump/precheck_kb_YYYY-MM-DD.dump" >&2; exit 1; }
	@[ -f "$(DUMP)" ] || { echo "db-restore: file not found: $(DUMP)" >&2; exit 1; }
	@$(LOAD_ENV) echo "db-restore: target = database '$$POSTGRES_DB' in container $$(docker compose ps -q db | cut -c1-12) (compose project $$(docker compose config --format json | $(PY) -c 'import json,sys; print(json.load(sys.stdin)["name"])'))"; \
	echo "db-restore: --clean drops the kb tables there first, then loads $(DUMP)"; \
	[ "$(CONFIRM)" = "1" ] || { echo "db-restore: refusing without CONFIRM=1" >&2; exit 1; }; \
	docker compose exec -T db pg_restore -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" \
	  --clean --if-exists --no-owner --no-privileges --exit-on-error -n kb < "$(DUMP)" \
	&& docker compose exec -T db psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c \
	  "select d.document_id, d.source_type, count(c.chunk_id) as chunks from kb.documents d left join kb.chunks c on c.document_id = d.document_id group by 1, 2 order by 1;"

test:  ## fast tests (no network, no db); KB_MODE/DATABASE_URL/CLASSIFIER_MODE/KB_SEARCH_* unset
	$(TEST_UNSET) $(PY) -m pytest -q

# test DB: TEST_DATABASE_URL from .env, else DATABASE_URL from .env with "_test" appended to the db name.
# Only that URL is passed; KB_MODE, DATABASE_URL and the flags stay unset.
test-db:  ## integration tests against the *_test database (needs `make db-up`)
	@$(LOAD_ENV) url="$${TEST_DATABASE_URL:-$$(printf '%s' "$$DATABASE_URL" | sed -E 's#/([^/?]+)(\?.*)?$$#/\1_test\2#')}"; \
	[ -n "$$url" ] || { echo "test-db: set DATABASE_URL or TEST_DATABASE_URL in .env" >&2; exit 1; }; \
	echo "$(PY) -m pytest -q -m db  (TEST_DATABASE_URL=<db>_test)"; \
	$(TEST_UNSET) TEST_DATABASE_URL="$$url" $(PY) -m pytest -q -m db

# Coverage of both suites (pytest-cov, dev dependency). Line coverage for kb/ ingest/ schemas/ db/ scripts/;
# the test-db half needs the *_test database (same URL rule as test-db). Data files: .coverage.* (gitignored).
COV_PKGS := --cov=kb --cov=ingest --cov=schemas --cov=db --cov=scripts

test-cov:  ## `make test` + `make test-db` under coverage → combined line-coverage report (needs `make db-up`)
	@$(LOAD_ENV) url="$${TEST_DATABASE_URL:-$$(printf '%s' "$$DATABASE_URL" | sed -E 's#/([^/?]+)(\?.*)?$$#/\1_test\2#')}"; \
	COVERAGE_FILE=.coverage.test $(TEST_UNSET) $(PY) -m pytest -q $(COV_PKGS) --cov-report= ; \
	COVERAGE_FILE=.coverage.db $(TEST_UNSET) TEST_DATABASE_URL="$$url" $(PY) -m pytest -q -m db $(COV_PKGS) --cov-report= ; \
	COVERAGE_FILE=.coverage.all $(PY) -m coverage erase; \
	COVERAGE_FILE=.coverage.all $(PY) -m coverage combine --keep .coverage.test .coverage.db && COVERAGE_FILE=.coverage.all $(PY) -m coverage report --skip-empty

ingest-sample:  ## fetch→parse→chunk→load the in_sample docs (needs LAW_OC, embeddings key, db)
	$(LOAD_ENV) $(PY) -m ingest all --sample

ingest-all:  ## fetch→parse→chunk→load every manifest doc (PDFs must be in data/raw)
	$(LOAD_ENV) $(PY) -m ingest all

# Scenario set = manifest entries with `scenario: true` (notices via admrul, PIPC decisions via ppc, decree ad articles).
# Kept out of ingest-sample so the frozen default corpus stays as it is; STAGE=fetch|parse|chunk|load|all.
SCENARIO_DOCS = $(shell $(PY) -c "from ingest import manifest; print(*dict.fromkeys(s.doc_code for s in manifest.load().sources if s.raw.get('scenario')))")
STAGE ?= all

ingest-scenario:  ## fetch→parse→chunk→load the scenario-set docs (needs LAW_OC, embeddings key, db); `STAGE=chunk` stops before the DB
	@$(LOAD_ENV) for d in $(SCENARIO_DOCS); do \
		for s in $(if $(filter all,$(STAGE)),all,$(if $(filter chunk,$(STAGE)),fetch parse chunk,$(if $(filter parse,$(STAGE)),fetch parse,$(STAGE)))); do \
			$(PY) -m ingest $$s --doc $$d || exit 1; \
		done; \
	done

reindex:  ## re-chunk and re-embed everything from existing raw files (no fetch)
	$(LOAD_ENV) $(PY) -m ingest parse && $(PY) -m ingest chunk && $(PY) -m ingest load --reembed

# The container reaches the host's Postgres via host.docker.internal (published port 5432).
DOCKER_PORT ?= 8000

docker-run:  ## build precheck-kb:real and run it against the host DB (KB_MODE=real; needs db-up + ingest)
	docker build -t precheck-kb:real .
	@$(LOAD_ENV) url=$$(printf '%s' "$$DATABASE_URL" | sed -e 's#@localhost:#@host.docker.internal:#' -e 's#@127\.0\.0\.1:#@host.docker.internal:#'); \
	echo "docker run --rm -p $(DOCKER_PORT):8000 --env-file .env -e KB_MODE=real -e DATABASE_URL=<host.docker.internal> precheck-kb:real"; \
	docker run --rm -p $(DOCKER_PORT):8000 --env-file .env -e KB_MODE=real -e DATABASE_URL="$$url" precheck-kb:real
