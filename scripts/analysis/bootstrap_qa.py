"""A.1 Paired bootstrap + exact McNemar on the QA-100 per-item results.

baseline vs v2.1 (and B, C vs baseline) for Recall@5, Hit@5, MRR: mean difference with a 95% percentile CI from
10,000 paired resamples (fixed seed), plus an exact two-sided McNemar test on Hit@5 (binomial on the discordant pairs).
Reads the canonical result files only (no DB, no API). Usage: .venv/bin/python scripts/analysis/bootstrap_qa.py [--resamples N] [--seed S]
"""
import argparse
import math
import random

from _common import QA_FILES, items_by_id, load, md_table, rel, write_json

METRICS = {"recall5": "Recall@5", "hit5": "Hit@5", "mrr": "MRR"}


def per_item(res: dict, metric: str) -> dict[str, float]:
    key = "rr" if metric == "mrr" else metric
    return {i: float(it[key]) for i, it in items_by_id(res).items()}


def paired_bootstrap(a: list[float], b: list[float], n: int, seed: int) -> dict:
    rng = random.Random(seed)
    diffs = [y - x for x, y in zip(a, b)]
    m = len(diffs)
    means = []
    for _ in range(n):
        s = 0.0
        for _ in range(m):
            s += diffs[rng.randrange(m)]
        means.append(s / m)
    means.sort()
    lo, hi = means[int(0.025 * n)], means[min(n - 1, int(0.975 * n))]
    return {"mean_diff": round(sum(diffs) / m, 4), "ci95": [round(lo, 4), round(hi, 4)],
            "p_diff_le_0": round(sum(1 for x in means if x <= 0) / n, 4), "n_items": m}


def mcnemar_exact(a: list[bool], b: list[bool]) -> dict:
    b_only = sum(1 for x, y in zip(a, b) if x and not y)   # baseline hit, variant miss
    c_only = sum(1 for x, y in zip(a, b) if not x and y)   # baseline miss, variant hit
    nd = b_only + c_only
    if nd == 0:
        return {"b": 0, "c": 0, "discordant": 0, "p_two_sided": 1.0}
    k = min(b_only, c_only)
    tail = sum(math.comb(nd, i) for i in range(0, k + 1)) / 2 ** nd
    return {"b_base_hit_variant_miss": b_only, "c_base_miss_variant_hit": c_only, "discordant": nd,
            "p_two_sided": round(min(1.0, 2 * tail), 6)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--resamples", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=20261115)
    args = ap.parse_args()
    files = {k: load(p) for k, p in QA_FILES.items()}
    base = files["baseline"]
    ids = sorted(items_by_id(base))
    assert all(sorted(items_by_id(f)) == ids for f in files.values()), "result files cover different items"
    out, body = {}, []
    for label in ("v2.1", "B", "C"):
        out[label] = {"file": rel(QA_FILES[label]), "metrics": {}}
        for m, name in METRICS.items():
            a = per_item(base, m); b = per_item(files[label], m)
            bs = paired_bootstrap([a[i] for i in ids], [b[i] for i in ids], args.resamples, args.seed)
            out[label]["metrics"][m] = {"baseline": round(sum(a.values()) / len(ids), 4),
                                        label: round(sum(b.values()) / len(ids), 4), **bs}
            body.append([label, name, out[label]["metrics"][m]["baseline"], out[label]["metrics"][m][label],
                         f"{bs['mean_diff']:+.4f}", f"[{bs['ci95'][0]:+.4f}, {bs['ci95'][1]:+.4f}]", bs["p_diff_le_0"]])
        hb = per_item(base, "hit5"); hv = per_item(files[label], "hit5")
        out[label]["mcnemar_hit5"] = mcnemar_exact([bool(hb[i]) for i in ids], [bool(hv[i]) for i in ids])
    print(f"# A.1 paired bootstrap ({args.resamples} resamples, seed {args.seed}, n = {len(ids)}) — baseline {rel(QA_FILES['baseline'])}\n")
    print(md_table(["variant", "metric", "baseline", "variant", "mean diff", "95% CI", "P(diff ≤ 0)"], body))
    print("\n## exact McNemar on Hit@5 (two-sided binomial on discordant pairs)\n")
    print(md_table(["variant", "base hit → variant miss", "base miss → variant hit", "discordant", "p"],
                   [[l, o["mcnemar_hit5"].get("b_base_hit_variant_miss", 0), o["mcnemar_hit5"].get("c_base_miss_variant_hit", 0),
                     o["mcnemar_hit5"]["discordant"], o["mcnemar_hit5"]["p_two_sided"]] for l, o in out.items()]))
    path = write_json("bootstrap-qa", {"resamples": args.resamples, "seed": args.seed, "baseline": rel(QA_FILES["baseline"]),
                                       "comparisons": out})
    print(f"\n→ {rel(path)}")


if __name__ == "__main__":
    main()
