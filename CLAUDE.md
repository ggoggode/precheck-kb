# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

PreCheck part 1 (근거 검색·처리 유형 판정) **dummy** FastAPI server: 10 endpoints, fixtures + in-memory jobs, no real search, embeddings, or LLM.
**docs/agent/ is the source of truth for contract and rules** (`context.md`, `contract.md`). Human design notes are in docs/human/.

- Install: `python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`
- Test: `.venv/bin/python -m pytest -q` (contract only: `tests/contract`; dummy only: `-m dummy`; single: `tests/contract/test_api.py::test_health`)
- Run: `.venv/bin/uvicorn kb.main:app --reload` → http://localhost:8000/docs
- A hook runs `pytest -q` after every Edit/Write (`.claude/settings.json`)

Rules
- When the contract changes, update `schemas/` → `docs/agent/` → `docs/human/decisions.md` in that order
- Contract rules live in `kb/domain.py`; dummy-only logic only as listed in contract.md "Dummy-only behavior" (`kb/dummy/`)
- Don't define `Slots` or `LabeledEvidence` models (other parts own them): slots = dict, evidence input = `EvidenceRef`
- Pin dependencies with `==` (and the Docker base image to a patch version). No `internal` source_type
