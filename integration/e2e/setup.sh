#!/bin/sh
# One-time setup for the three-part end-to-end scenario test (part 2 session → part 1 KB → part 3 action).
# Creates two virtualenvs and a seeded SQLite file OUTSIDE the teammates' clones, so those stay untouched.
# Needs: uv, Python 3.13, sibling clones ../precheck-session (main) and ../precheck-action (develop).
# To reproduce the package set of the 2026-11-18 run: UV_EXCLUDE_NEWER=2026-11-04T00:00:00Z sh setup.sh
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
E=${PRECHECK_E2E_DIR:-$HOME/.cache/precheck-e2e}
mkdir -p "$E/logs" "$E/results"
uv venv -q --python 3.13 "$E/venv-session"
uv pip install -q --python "$E/venv-session/bin/python" -r "$ROOT/precheck-session/requirements.txt"
uv venv -q --python 3.13 "$E/venv-action"
uv pip install -q --python "$E/venv-action/bin/python" "fastapi>=0.115" "uvicorn[standard]>=0.30" "sqlalchemy>=2.0" \
  "pydantic>=2.7" "pydantic-settings>=2.3" "alembic>=1.13" "psycopg[binary]>=3.1" "httpx>=0.27"
rm -f "$E/action.sqlite3"
( cd "$ROOT/precheck-action" && PYTHONDONTWRITEBYTECODE=1 DATABASE_URL="sqlite:///$E/action.sqlite3" \
  "$E/venv-action/bin/python" -m app.db.seed )
echo "ready: $E"
