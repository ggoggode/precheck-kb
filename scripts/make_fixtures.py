"""Regenerate the shared integration fixtures in tests/fixtures/shared/ from the REAL KB and the LLM classifier.

One file per scenario and endpoint: `{scenario}.search.json` (POST /search with the scenario's slots, top_k_per_source=3;
search v3 = cap1 + core-first, so law/decree may carry guaranteed core articles after the quota) and
`{scenario}.classify.json` (POST /classify with the scenario's reviewed gold evidence ids, CLASSIFY_VERSION=v2).
Each file = {"scenario", "gold_id", "endpoint", "request", "response", "generated": {...}}. The responses are what the
HTTP API returned (request_id fixed to "fixture-<scenario>"), so other parts can use them as mocks and
tests/test_shared_fixtures.py checks them against the schemas and the contract invariants.

Paid calls: one query embedding per /search and one chat completion per /classify (4 + 4 with the default scenarios,
about $0.02 with gpt-4.1-mini). Refuses to run without --online (`make fixtures ONLINE=1`).
Needs .env: DATABASE_URL (loaded KB), OPENAI_API_KEY, CLASSIFY_MODEL. KB_MODE/CLASSIFIER_MODE are forced here.

usage: .venv/bin/python scripts/make_fixtures.py --online [--only SCENARIO] [--search-only | --classify-only]
"""
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

GOLD = ROOT / "data" / "eval" / "classify_gold.jsonl"
OUT = ROOT / "tests" / "fixtures" / "shared"
TOP_K = 3
SEARCH_VERSION = "v3.1"  # docs/human/versions.md: the search default these fixtures were made with

# fixture name → gold id (data/eval/classify_gold.jsonl; evidence ids there are reviewed and fixed)
SCENARIOS = {
    "card_co_unknown": "SCN:counterparty_unknown",
    "card_co_own_use": "SCN:counterparty_own_use",
    "saas_chatbot_overseas": "SCN:saas_chatbot_overseas",
    "purchase_history_ads": "SCN:purchase_history_ads",
}


def load_gold() -> dict[str, dict]:
    return {g["id"]: g for g in (json.loads(ln) for ln in GOLD.read_text(encoding="utf-8").splitlines() if ln.strip())}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--online", action="store_true", help="allow the paid calls (embeddings + chat)")
    ap.add_argument("--only", choices=sorted(SCENARIOS), help="one scenario")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--search-only", action="store_true")
    g.add_argument("--classify-only", action="store_true")
    args = ap.parse_args(argv)
    names = [args.only] if args.only else list(SCENARIOS)
    n_search = 0 if args.classify_only else len(names)
    n_classify = 0 if args.search_only else len(names)
    if not args.online:
        print(f"offline: would make {n_search} embedding + {n_classify} chat calls. Re-run with --online "
              "(make fixtures ONLINE=1) to allow the paid calls.", file=sys.stderr)
        return 2

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)
    os.environ["KB_MODE"] = "real"
    os.environ["CLASSIFIER_MODE"] = "llm"
    os.environ["CLASSIFY_VERSION"] = "v2"
    for k in ("DATABASE_URL", "OPENAI_API_KEY", "CLASSIFY_MODEL"):
        if not os.environ.get(k):
            raise SystemExit(f"{k} is not set (.env)")
    from fastapi.testclient import TestClient

    from kb.main import app
    from kb.real.classify_prompt_v2 import PROMPT_VERSION

    gold = load_gold()
    OUT.mkdir(parents=True, exist_ok=True)
    generated = {"date": date.today().isoformat(), "kb_mode": "real", "search_version": SEARCH_VERSION,
                 "classify_version": PROMPT_VERSION, "classify_model": os.environ["CLASSIFY_MODEL"],
                 "embed_model": os.environ.get("EMBED_MODEL", "text-embedding-3-small")}
    with TestClient(app) as client:
        for name in names:
            item = gold[SCENARIOS[name]]
            if not args.classify_only:
                req = {"query": item["query"], "slots": item["slots"], "top_k_per_source": TOP_K,
                       "request_id": f"fixture-{name}"}
                r = client.post("/search", json=req)
                r.raise_for_status()
                _write(name, "search", SCENARIOS[name], req, r.json(), generated)
            if not args.search_only:
                req = {"query": item["query"], "slots": item["slots"],
                       "evidences_with_labels": [{"chunk_id": c} for c in item["evidence_ids"]],
                       "request_id": f"fixture-{name}"}
                r = client.post("/classify", json=req)
                r.raise_for_status()
                _write(name, "classify", SCENARIOS[name], req, r.json(), generated)
    return 0


def _write(name: str, endpoint: str, gold_id: str, request: dict, response: dict, generated: dict) -> None:
    path = OUT / f"{name}.{endpoint}.json"
    path.write_text(json.dumps({"scenario": name, "gold_id": gold_id, "endpoint": f"POST /{endpoint}",
                                "request": request, "response": response, "generated": generated},
                               ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    raise SystemExit(main())
