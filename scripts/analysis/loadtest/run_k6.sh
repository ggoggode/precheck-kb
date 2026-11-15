#!/bin/sh
# C. /search load test: 1, 5, 10, 20 constant VUs × 30 s each against the one-worker server on :8765 (load_server.py).
# Queries = the 100 QA questions; every second request carries one of the 7 dev slot sets. PAID: one embedding call per
# request (≈ 50 tokens → ≈ $0.001 per 1,000 requests with text-embedding-3-small). Writes k6_vus<N>.json, runs.jsonl,
# payload.json into OUT (default: ./loadtest-out). Then: .venv/bin/python scripts/analysis/loadtest/load_report.py OUT LOG
set -e
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
OUT=${OUT:-$ROOT/loadtest-out}
mkdir -p "$OUT"
"$ROOT/.venv/bin/python" - "$ROOT" "$OUT" <<'PY'
import json, sys
root, out = sys.argv[1], sys.argv[2]
qs = [json.loads(l)["question"] for l in open(f"{root}/data/eval/qa_gold.jsonl", encoding="utf-8") if l.strip()]
slots = [json.loads(l)["slots"] for l in open(f"{root}/data/eval/classify_gold.jsonl", encoding="utf-8") if l.strip()]
json.dump({"queries": qs, "slots": slots}, open(f"{out}/payload.json", "w", encoding="utf-8"), ensure_ascii=False)
PY
cp "$ROOT/scripts/analysis/loadtest/search_load.js" "$OUT/"
cd "$OUT"
: > runs.jsonl
for v in ${LEVELS:-1 5 10 20}; do
  start=$(date +%s.%N)
  k6 run --quiet -e VUS=$v -e DURATION=${DURATION:-30s} search_load.js > k6_stdout_vus$v.txt 2>&1
  end=$(date +%s.%N)
  printf '{"vus": %s, "start": %s, "end": %s}\n' "$v" "$start" "$end" >> runs.jsonl
  echo "vus=$v done: $(tail -1 k6_stdout_vus$v.txt | cut -c1-160)"
  sleep 3
done
