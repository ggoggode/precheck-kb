"""A.5 Chunk statistics: count and text-length distribution per source type (and per doc_code), by status (current / superseded).

Reads kb.chunks (DATABASE_URL in .env; no API calls) or falls back to data/chunks/*.jsonl.
Usage: .venv/bin/python scripts/analysis/chunk_stats.py
"""
import statistics
from collections import defaultdict

from _common import chunk_rows, md_table, pct, rel, write_json


def dist(lens: list[int]) -> dict:
    return {"n": len(lens), "chars_min": min(lens), "chars_p50": int(statistics.median(lens)), "chars_mean": round(statistics.fmean(lens)),
            "chars_p95": pct(lens, 95), "chars_max": max(lens), "chars_total": sum(lens)}


def main():
    source, chunks = chunk_rows()
    groups = defaultdict(list)
    for r in chunks:
        state = r["status"]
        groups[("source_type", r["source_type"], state)].append(len(r["text"]))
        groups[("doc_code", r["doc_code"], state)].append(len(r["text"]))
    cols = ["n", "chars_min", "chars_p50", "chars_mean", "chars_p95", "chars_max", "chars_total"]
    cur = [len(r["text"]) for r in chunks if r["status"] == "current"]
    print(f"# A.5 chunk statistics (from {source}; {len(chunks)} chunks = {len(cur)} current + {len(chunks) - len(cur)} superseded; text length in characters)\n")
    for kind in ("source_type", "doc_code"):
        print(f"## by {kind}\n")
        body = [[k, st, *[dist(v)[c] for c in cols]] for (kd, k, st), v in sorted(groups.items()) if kd == kind]
        print(md_table([kind, "state", *cols], body) + "\n")
    print("## all current chunks\n")
    print(md_table(cols, [[dist(cur)[c] for c in cols]]))
    path = write_json("chunk-stats", {"source": source, "total": len(chunks), "current": dist(cur),
                                      "by_source_type": {f"{k}/{st}": dist(v) for (kd, k, st), v in groups.items() if kd == "source_type"},
                                      "by_doc_code": {f"{k}/{st}": dist(v) for (kd, k, st), v in groups.items() if kd == "doc_code"}})
    print(f"\n→ {rel(path)}")


if __name__ == "__main__":
    main()
