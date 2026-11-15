"""A.4 Classify latency and cost per call from the saved result files, by prompt version.

Per LLM call (one item × run): latency_ms median / p95 / max, prompt and completion tokens (mean), cost_usd (mean),
grouped by prompt_version (all files of that version pooled) and listed per file. No API calls.
Usage: .venv/bin/python scripts/analysis/classify_cost.py
"""
import statistics
from collections import defaultdict

from _common import RESULTS, load, md_table, pct, rel, write_json


def calls(res: dict) -> list[dict]:
    out = []
    for it in res["items"]:
        if "latency_ms" not in it:
            continue
        u = it.get("stats", {}).get("usage", {})
        out.append({"latency_ms": it["latency_ms"], "cost_usd": it.get("cost_usd"),
                    "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                    "evidences": it.get("stats", {}).get("evidences_shown")})
    return out


def stats(cs: list[dict]) -> dict:
    lat = [c["latency_ms"] for c in cs]
    mean = lambda k: round(statistics.fmean([c[k] for c in cs if c[k] is not None]), 1) if any(c[k] is not None for c in cs) else None
    return {"calls": len(cs), "latency_ms_median": round(statistics.median(lat), 0), "latency_ms_p95": round(pct(lat, 95), 0),
            "latency_ms_max": round(max(lat), 0), "prompt_tokens_mean": mean("prompt_tokens"),
            "completion_tokens_mean": mean("completion_tokens"), "evidences_mean": mean("evidences"),
            "cost_usd_per_call_mean": round(statistics.fmean([c["cost_usd"] for c in cs]), 5),
            "cost_usd_total": round(sum(c["cost_usd"] for c in cs), 4)}


def main():
    files = sorted(p for p in RESULTS.glob("*classify*.json") if "analysis" not in p.name)
    per_file, by_version = [], defaultdict(list)
    for p in files:
        res = load(p)
        if "items" not in res:  # classify_llm_cache.json etc.
            continue
        cs = calls(res)
        if not cs:
            continue
        v = res.get("prompt_version", "?")
        by_version[v] += cs
        per_file.append({"file": p.name, "prompt_version": v, "model": res.get("model"), "label": res.get("label", p.stem.split("_", 1)[1]),
                         "fixed_or_e2e": "e2e" if "e2e" in p.name else "fixed", **stats(cs)})
    cols = ["calls", "latency_ms_median", "latency_ms_p95", "latency_ms_max", "prompt_tokens_mean", "completion_tokens_mean",
            "evidences_mean", "cost_usd_per_call_mean", "cost_usd_total"]
    print(f"# A.4 classify latency / cost per call (gpt-4.1-mini; {len(per_file)} result files, {sum(len(v) for v in by_version.values())} calls)\n")
    print("## by prompt version (all files pooled; fixed-evidence and e2e mixed — e2e shows more evidences)\n")
    vrows = [[v, *[stats(cs)[c] for c in cols]] for v, cs in sorted(by_version.items(), key=lambda kv: kv[0])]
    print(md_table(["prompt_version", *cols], vrows))
    print("\n## per file\n")
    print(md_table(["file", "version", "kind", *cols], [[f["file"][:60], f["prompt_version"], f["fixed_or_e2e"], *[f[c] for c in cols]] for f in per_file]))
    path = write_json("classify-cost", {"files": per_file, "by_version": {v: stats(cs) for v, cs in by_version.items()}})
    print(f"\n→ {rel(path)}")


if __name__ == "__main__":
    main()
