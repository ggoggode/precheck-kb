"""Local metering proxy for OpenAI calls: records token usage as dollars and REFUSES calls once a cap is reached.

Every paid call of the end-to-end tests goes through it (part 1 classify + embeddings via via_proxy.py, part 2
extraction via OPENAI_API_BASE), so a spending limit holds mechanically instead of by estimate:

  - a call is forwarded only inside an open test window (POST /_budget/start?test=NAME … POST /_budget/end)
  - a window cannot be opened unless total + test_cap <= total_cap          → the total cap can never be exceeded
  - inside a window, calls are refused once the window's spend >= test_cap - reserve, and always once
    total >= total_cap - reserve                                           → `reserve` covers the one call in flight
  - one upstream call at a time (lock), request bodies above MAX_BODY and streaming requests are refused,
    models without a price are refused before anything is sent
  - with --key-env the real API key lives only in the proxy; the services get a placeholder key, so a call that
    bypasses the proxy fails with 401 instead of spending money
  - refusals use HTTP 402: neither part 1 (retries 429/5xx only) nor the openai SDK retries it

Prices: list prices per 1M tokens (input, output) as recorded in scripts/eval_classify.py on 2026-11-12, cached-input
discounts ignored, so the ledger never undercounts with these prices. The OpenAI dashboard stays the ground truth.
State: <dir>/ledger.json (totals, per-test), <dir>/calls.jsonl (model, tokens, usd per call; never prompts).
The ledger is cumulative across restarts; delete it only to start a new budget on purpose.

    python budget_proxy.py --dir ~/.cache/precheck-e2e/budget --total-cap 5.0 --test-cap 0.5 [--port 8900]
    curl -X POST 'localhost:8900/_budget/start?test=round1-setA' ; curl localhost:8900/_budget ; curl -X POST localhost:8900/_budget/end
"""
import argparse
import json
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

PRICES = {  # USD per 1M tokens (input, output); longest matching prefix of the model name wins
    "gpt-4.1-mini": (0.40, 1.60), "gpt-4o-mini": (0.15, 0.60), "gpt-4.1": (2.00, 8.00),
    "text-embedding-3-small": (0.02, 0.0),
}
MAX_BODY = 400_000        # bytes; bounds the cost of a single call (≈ $0.06 at gpt-4.1-mini prices)
PATHS = ("/v1/chat/completions", "/v1/embeddings")


def price_of(model: str):
    hits = [k for k in PRICES if model.startswith(k)]
    return PRICES[max(hits, key=len)] if hits else None


class Ledger:
    def __init__(self, directory: Path, total_cap: float, test_cap: float, reserve: float):
        self.dir, self.total_cap, self.test_cap, self.reserve = directory, total_cap, test_cap, reserve
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "ledger.json"
        self.lock = threading.Lock()
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {"total": 0.0, "tests": {}, "open": None}

    def save(self):
        self.path.write_text(json.dumps(self.state, ensure_ascii=False, indent=1))

    def view(self) -> dict:
        s = self.state
        return {"total_usd": round(s["total"], 6), "total_cap": self.total_cap, "test_cap": self.test_cap,
                "reserve": self.reserve, "open_test": s["open"],
                "open_test_usd": round(s["tests"].get(s["open"], {}).get("usd", 0.0), 6) if s["open"] else None,
                "can_start_new_test": s["total"] + self.test_cap <= self.total_cap,
                "tests": {k: {"usd": round(v["usd"], 6), "calls": v["calls"]} for k, v in s["tests"].items()}}

    def start(self, name: str) -> tuple[int, dict]:
        s = self.state
        if s["open"]:
            return 409, {"error": f"test '{s['open']}' is still open"}
        if name in s["tests"]:
            return 409, {"error": f"test name '{name}' was already used"}
        if s["total"] + self.test_cap > self.total_cap:
            return 402, {"error": f"no budget for a new test: total {s['total']:.4f} + test cap {self.test_cap} > {self.total_cap}"}
        s["tests"][name] = {"usd": 0.0, "calls": 0, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
        s["open"] = name
        self.save()
        return 200, self.view()

    def end(self) -> tuple[int, dict]:
        self.state["open"] = None
        self.save()
        return 200, self.view()

    def refusal(self) -> str | None:
        s = self.state
        if not s["open"]:
            return "no open test window (POST /_budget/start?test=NAME first)"
        if s["total"] >= self.total_cap - self.reserve:
            return f"total cap reached: {s['total']:.4f} of {self.total_cap}"
        if s["tests"][s["open"]]["usd"] >= self.test_cap - self.reserve:
            return f"test cap reached: {s['tests'][s['open']]['usd']:.4f} of {self.test_cap} in '{s['open']}'"
        return None

    def record(self, model: str, usage: dict) -> float:
        pin, pout = price_of(model)
        tin = int(usage.get("prompt_tokens", usage.get("total_tokens", 0)) or 0)
        tout = int(usage.get("completion_tokens", 0) or 0)
        usd = (tin * pin + tout * pout) / 1e6
        s = self.state
        s["total"] += usd
        t = s["tests"][s["open"]]
        t["usd"] += usd
        t["calls"] += 1
        self.save()
        with (self.dir / "calls.jsonl").open("a") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "test": s["open"], "model": model,
                                "in": tin, "out": tout, "usd": round(usd, 6)}) + "\n")
        return usd


def handler_for(ledger: Ledger, upstream: str, api_key: str = ""):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def reply(self, code: int, body: dict | bytes, ctype: str = "application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def refuse(self, why: str, code: int = 402):
            self.reply(code, {"error": {"message": f"budget proxy: {why}", "type": "budget_proxy", "code": "budget"}})

        def do_GET(self):
            if urlparse(self.path).path == "/_budget":
                with ledger.lock:
                    return self.reply(200, ledger.view())
            self.refuse("unknown path", 404)

        def do_POST(self):
            url = urlparse(self.path)
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if url.path == "/_budget/start":
                with ledger.lock:
                    return self.reply(*ledger.start((parse_qs(url.query).get("test") or ["unnamed"])[0]))
            if url.path == "/_budget/end":
                with ledger.lock:
                    return self.reply(*ledger.end())
            if url.path not in PATHS:
                return self.refuse(f"path {url.path} is not metered", 404)
            if len(raw) > MAX_BODY:
                return self.refuse(f"request body {len(raw)} bytes > {MAX_BODY}", 413)
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                return self.refuse("request body is not JSON", 400)
            model = str(body.get("model", ""))
            if price_of(model) is None:
                return self.refuse(f"model '{model}' has no price in PRICES")
            if body.get("stream"):
                return self.refuse("streaming requests cannot be metered", 400)
            with ledger.lock:  # one upstream call at a time: the check and the record cannot interleave
                why = ledger.refusal()
                if why:
                    return self.refuse(why)
                auth = f"Bearer {api_key}" if api_key else self.headers.get("Authorization", "")
                req = urllib.request.Request(upstream + url.path, data=raw, method="POST", headers={
                    "Content-Type": "application/json", "Authorization": auth})
                try:
                    with urllib.request.urlopen(req, timeout=300) as resp:
                        code, data = resp.status, resp.read()
                except urllib.error.HTTPError as e:
                    code, data = e.code, e.read()
                except Exception as e:  # noqa: BLE001 - upstream unreachable
                    return self.refuse(f"upstream error: {type(e).__name__}", 502)
                if code == 200:
                    try:
                        ledger.record(model, json.loads(data).get("usage") or {})
                    except Exception:  # noqa: BLE001 - never lose the response; count the worst case instead
                        ledger.record(model, {"prompt_tokens": len(raw), "completion_tokens": 4000})
                return self.reply(code, data)
    return Handler


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dir", type=Path, required=True, help="ledger directory (cumulative across restarts)")
    ap.add_argument("--total-cap", type=float, required=True)
    ap.add_argument("--test-cap", type=float, required=True)
    ap.add_argument("--reserve", type=float, default=0.06, help="worst-case cost of the one call in flight")
    ap.add_argument("--key-env", default="", help="env var holding the real API key: the proxy then sends it itself, so the "
                                                  "services can run with a placeholder key and cannot reach OpenAI directly")
    ap.add_argument("--port", type=int, default=8900)
    ap.add_argument("--upstream", default="https://api.openai.com")
    args = ap.parse_args()
    ledger = Ledger(args.dir.expanduser(), args.total_cap, args.test_cap, args.reserve)
    api_key = os.environ.get(args.key_env, "") if args.key_env else ""
    if args.key_env and not api_key:
        raise SystemExit(f"{args.key_env} is not set")
    ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(ledger, args.upstream.rstrip("/"), api_key)).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
