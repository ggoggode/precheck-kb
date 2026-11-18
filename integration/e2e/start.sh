#!/bin/sh
# Starts the three services for the end-to-end scenario test (run setup.sh once first; `make db-up` for part 1's DB).
#   part 1 KB      :8000  real mode on the main DB (read-only use) + LLM classifier  → PAID: one gpt-4.1-mini call per /classify
#   part 2 session :8001  the entry point a frontend calls                            → PAID: one gpt-4o-mini call per message
#   part 3 action  :8002  SQLite file under $PRECHECK_E2E_DIR (their compose would collide with ports 5432/8000)
# Logs: $PRECHECK_E2E_DIR/logs/part{1,2,3}.log. Stop with stop.sh. Nothing is written into the teammates' clones.
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
E=${PRECHECK_E2E_DIR:-$HOME/.cache/precheck-e2e}
KEY=$(set -a; . "$ROOT/precheck-kb/.env"; printf %s "$OPENAI_API_KEY")
( cd "$ROOT/precheck-kb" && set -a && . ./.env && set +a && export CLASSIFIER_MODE=llm && \
  exec .venv/bin/uvicorn kb.main:app --port 8000 --workers 1 ) > "$E/logs/part1.log" 2>&1 &
( cd "$ROOT/precheck-action" && export PYTHONDONTWRITEBYTECODE=1 DATABASE_URL="sqlite:///$E/action.sqlite3" && \
  exec "$E/venv-action/bin/uvicorn" app.api.main:app --port 8002 ) > "$E/logs/part3.log" 2>&1 &
( cd "$ROOT/precheck-session" && export PYTHONDONTWRITEBYTECODE=1 OPENAI_API_KEY="$KEY" KB_URL=http://localhost:8000 \
  ACTION_URL=http://localhost:8002 && exec "$E/venv-session/bin/uvicorn" api:app --port 8001 ) > "$E/logs/part2.log" 2>&1 &
echo "started; wait ~15 s, then: curl localhost:8000/health; curl localhost:8002/health; curl -X POST localhost:8001/sessions"
