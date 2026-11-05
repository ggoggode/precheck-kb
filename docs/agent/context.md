# context

Purpose: PreCheck part 1 dummy server (privacy-processing pre-check assistant for a B2C commerce/membership platform). Fixtures + in-memory jobs implement the full planned API contract so parts 2 and 3 can integrate now.

## Part boundaries
- Part 1 (this repo): evaluates the evidence itself → processing types, risk factors, legal requirements, branches. Failure state: `insufficient_evidence`. Never says permitted/not permitted.
- Part 2: slots, follow-up questions, binding labels, amendment warnings.
- Part 3: final verdict (possible / conditional / not possible / undecidable) + company actions. Failure state: undecidable.
- Unknown slot → `branches` (part 1) → "conditional" (part 3). Never `insufficient_evidence`.
- Internal company docs (partner/entrust status, consent status, privacy policy) live in part 3's DB. The KB holds public laws, guides, and cases only.

## Scope (10 endpoints)
- `POST /search`, `POST /classify`, `GET /kb/chunks/{chunk_id}`, `GET /health`
- `GET /kb/documents`, `POST /kb/documents`, `POST /kb/laws/sync`, `GET /kb/jobs/{job_id}`
- [provisional] `GET /kb/articles/{article_key}/history`, `GET /kb/chunks/{chunk_id}/related`

## Directory map
- `schemas/`: shared Pydantic contract (enums, evidence, classify, api, kb). Other parts import these. No FastAPI/kb imports
- `kb/routers/`: thin HTTP layer (parse → `kb/service.py` → response). `kb/service.py`: use cases (ports + domain)
- `kb/domain.py`: contract rules. `kb/ports.py`: Protocols. `kb/deps.py`: implementation choice (`KB_MODE`)
- `kb/dummy/` + `kb/data/*.json`: dummy implementations and fixtures. `kb/errors.py`, `kb/main.py`: errors, app/OpenAPI
- `tests/contract/`: any implementation must pass. `tests/dummy/` (marker `dummy`): fixture values, skipped when `KB_MODE != dummy`

## Seam map (dummy → real)
| implement | wired in | keep passing |
|---|---|---|
| `EvidenceRepository` (search candidates + lookups) | `kb/deps.py:get_repository` | `tests/contract/` |
| `Classifier` (raw result; topics) | `kb/deps.py:get_classifier` | `tests/contract/` |
| `JobService` (ingest + job status) | `kb/deps.py:get_job_service` | `tests/contract/` |
- Add a branch for the new `KB_MODE` value. Do not edit routers, `schemas/`, `kb/domain.py`, or `tests/contract/`; delete/replace `tests/dummy/` for the new mode
- request_id: only `kb/observability.resolve_request_id`. Stage timings: `with stage(name)` → one JSON log line per request (`kb.request` logger; later `kb.request_logs`). Not a response field

## Storage mapping (planned schema)
- chunks: chunk_id, text, section_path, article, article_key, processing_types (text[]), obligated_parties (text[]), outcome (text)
- documents: source_type, source_title, law_area, published_date, url, version, status (guide/qa editions); decision_date for cases
- article_versions: effective_date, amended_date, version; `delegated_from` → related.delegated
- chunk_citations: cited_articles; reverse lookup → related.guide_sections, related.cases
- Ingest-time metadata required: article_key, section_path, effective_date, amended_date, cited_articles, processing_types, obligated_parties, outcome, decision_date. Computed at query time: status (as_of), score

## Commands
- install: `python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt` (runtime only: `requirements.txt`)
- test: `.venv/bin/python -m pytest -q`; single test: `.venv/bin/python -m pytest -q tests/test_contract.py::test_get_chunk`
- run: `.venv/bin/uvicorn kb.main:app --reload` → http://localhost:8000/docs
- docker: `docker build -t precheck-kb:dummy . && docker run --rm -p 8000:8000 precheck-kb:dummy`

## MUST
- When the contract changes, update in this order: `schemas/` → `docs/agent/` → `docs/human/decisions.md`
- Pin dependencies with `==` (runtime `requirements.txt`, dev `requirements-dev.txt`), and pin the Docker base image to a patch version
- Fixture `text` starts with `"[DUMMY]"`; every fixture cross-reference resolves to `evidences.json`
- Mark history and related `[provisional]` in OpenAPI, README, and docs

## MUST NOT
- Add dummy logic beyond contract.md "Dummy-only behavior"; put contract rules in `kb/domain.py`, never in routers or `kb/dummy/`
- Make `tests/contract/` depend on fixture values (those go in `tests/dummy/`)
- Define `Slots` or `LabeledEvidence` models (other parts own them). slots = dict, evidence input = `EvidenceRef` (chunk_id + extra=allow)
- Return permitted/not permitted from `/classify`, or a classification from `/search`
- Add the `internal` source_type or any company documents to the KB
