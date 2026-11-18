#!/bin/sh
# Budget proxy control for the goal run. Ledger: $PRECHECK_BUDGET_DIR (cumulative, never reset).
#   budget.sh up            start the proxy (real key stays inside it)       budget.sh down    stop it
#   budget.sh start NAME    open a test window                              budget.sh end     close it
#   budget.sh show          print /_budget
HERE=$(cd "$(dirname "$0")" && pwd); KB=$(cd "$HERE/../.." && pwd)
B=${PRECHECK_BUDGET_DIR:-$HOME/.cache/precheck-e2e/budget-goal-2026-11-19}
P=http://127.0.0.1:8900
case "$1" in
  up) mkdir -p "$B"; ( cd "$KB" && set -a && . ./.env && set +a && exec .venv/bin/python integration/e2e/budget_proxy.py \
        --dir "$B" --total-cap 5.0 --test-cap 0.5 --port 8900 --key-env OPENAI_API_KEY ) > "$B/proxy.log" 2>&1 & sleep 1.5; curl -s $P/_budget; echo ;;
  down) pkill -f "budget_proxy.py --dir $B" ;;
  start) curl -s -X POST "$P/_budget/start?test=$2"; echo ;;
  end) curl -s -X POST $P/_budget/end; echo ;;
  show) curl -s $P/_budget; echo ;;
esac
