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
- `schemas/`: shared Pydantic models (enums, evidence, classify, api, kb). Other parts import these.
- `kb/main.py`: app, OpenAPI (422 removed). `kb/errors.py`: error handlers. `kb/routers/`: endpoints
- `kb/fixtures.py` + `kb/data/*.json`: source for every lookup. `kb/store.py`: in-memory jobs (reset on restart)
- `tests/test_contract.py`: contract and fixture-integrity tests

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
- Add logic beyond contract.md "Dummy behavior"
- Define `Slots` or `LabeledEvidence` models (other parts own them). slots = dict, evidence input = `EvidenceRef` (chunk_id + extra=allow)
- Return permitted/not permitted from `/classify`, or a classification from `/search`
- Add the `internal` source_type or any company documents to the KB
