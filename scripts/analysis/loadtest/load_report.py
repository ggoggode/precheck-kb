"""C. Join the k6 summaries (k6_vus<N>.json, runs.jsonl) with the server stage log (embed / db per request) per VU window → Markdown + load_report.json. Usage: load_report.py OUT_DIR SERVER_LOG"""
import json, statistics, sys
from pathlib import Path
S = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent  # k6 output dir
LOG = Path(sys.argv[2]) if len(sys.argv) > 2 else S / "server_requests.log"  # load_server.py log
runs = [json.loads(l) for l in (S / "runs.jsonl").read_text().splitlines() if l.strip()]
logs = []
for l in LOG.read_text().splitlines():
    ts, _, js = l.partition(" ")
    try: d = json.loads(js)
    except Exception: continue
    d["ts"] = float(ts); logs.append(d)
def pct(xs, q):
    s = sorted(xs); import math; return s[max(0, min(len(s)-1, math.ceil(q/100*len(s))-1))] if s else None
out = []
for r in runs:
    k6 = json.load(open(S / f"k6_vus{r['vus']}.json"))
    w = [d for d in logs if r["start"] <= d["ts"] <= r["end"] + 0.5 and d["path"] == "/search"]
    ok = [d for d in w if d["status"] == 200]
    emb = [d["stages"].get("embed", 0) for d in ok]; db = [d["stages"].get("db", 0) for d in ok]; tot = [d["duration_ms"] for d in ok]
    lat = k6["latency_ms"]
    out.append({"vus": r["vus"], "k6_requests": k6["requests"], "rps": round(k6["rps"], 2), "error_rate": k6["failed_rate"],
                "checks_pass_rate": k6["checks_pass_rate"],
                "p50_ms": round(lat["med"], 1), "p95_ms": round(lat["p(95)"], 1), "p99_ms": round(lat["p(99)"], 1), "max_ms": round(lat["max"], 1),
                "server_logged": len(w), "server_5xx": sum(1 for d in w if d["status"] >= 500),
                "server_duration_p50_ms": round(statistics.median(tot), 1) if tot else None,
                "embed_p50_ms": round(statistics.median(emb), 1) if emb else None, "db_p50_ms": round(statistics.median(db), 1) if db else None,
                "embed_share_of_server_time": round(sum(emb) / sum(tot), 3) if tot else None,
                "db_share_of_server_time": round(sum(db) / sum(tot), 3) if tot else None,
                "other_share": round(1 - (sum(emb) + sum(db)) / sum(tot), 3) if tot else None,
                "embed_share_p50_per_request": round(statistics.median([e / t for e, t in zip(emb, tot)]), 3) if tot else None,
                "db_share_p50_per_request": round(statistics.median([d / t for d, t in zip(db, tot)]), 3) if tot else None})
cols = ["vus", "k6_requests", "rps", "error_rate", "p50_ms", "p95_ms", "p99_ms", "max_ms", "server_5xx", "embed_p50_ms", "db_p50_ms", "embed_share_of_server_time", "db_share_of_server_time", "other_share"]
print("| " + " | ".join(cols) + " |"); print("|" + "---|" * len(cols))
for o in out: print("| " + " | ".join(str(o[c]) for c in cols) + " |")
json.dump({"levels": out, "total_requests": sum(o["k6_requests"] for o in out)}, open(S / "load_report.json", "w"), indent=1)
print("total requests:", sum(o["k6_requests"] for o in out))
