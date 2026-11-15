"""A.3 Failure analysis of v2.1 misses on QA-100 (Hit@5 = false).

Groups misses by gold article, by law (PIPA / PIPA_DECREE / NETWORK_ACT / not in KB) and by where the first gold
article ranked (6–10, 11–20, beyond the top-20 list). Top-10 most-missed gold articles (gold article not in the top 5,
counted per question). Usage: .venv/bin/python scripts/analysis/failure_analysis.py [--label v2.1]
"""
import argparse
from collections import Counter

from _common import QA_FILES, chunk_rows, kb_articles, law_of, load, md_table, rel, write_json


def bucket(rank):
    if rank is None:
        return "beyond top-20"
    if rank <= 5:
        return "top-5"
    return "6–10" if rank <= 10 else "11–20"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="v2.1", choices=sorted(QA_FILES))
    args = ap.parse_args()
    res = load(QA_FILES[args.label])
    source, chunks = chunk_rows()
    current = kb_articles(chunks)["current"]
    misses = [it for it in res["items"] if not it["hit5"]]
    by_bucket, by_law, by_article, missed_articles, detail = Counter(), Counter(), Counter(), Counter(), []
    for it in res["items"]:
        top5 = set(it["articles"][:5])
        for g in it["gold"]:
            if g not in top5:
                missed_articles[g] += 1   # per (question, gold article) not in top-5 → Recall@5 loss
    for it in misses:
        gold_ranks = {g: (it["articles"].index(g) + 1 if g in it["articles"] else None) for g in it["gold"]}
        best = min((r for r in gold_ranks.values() if r is not None), default=None)
        by_bucket[bucket(best)] += 1
        in_kb = [g for g in it["gold"] if g in current]
        law = "not in KB" if not in_kb else law_of(in_kb[0]) if len({law_of(g) for g in in_kb}) == 1 else "mixed"
        by_law[law] += 1
        for g in it["gold"]:
            by_article[g] += 1
        detail.append({"id": it["id"], "gold": it["gold"], "gold_ranks": gold_ranks, "first_gold_rank": best,
                       "bucket": bucket(best), "law": law, "top5": it["articles"][:5]})
    n = len(res["items"])
    print(f"# A.3 {args.label} misses: {len(misses)}/{n} questions with Hit@5 = false ({rel(QA_FILES[args.label])}; KB from {source})\n")
    print("## by where the first gold article ranked\n")
    print(md_table(["bucket", "questions"], [[b, by_bucket[b]] for b in ("6–10", "11–20", "beyond top-20")]))
    print("\n## by law of the gold article(s)\n")
    print(md_table(["law", "questions"], sorted(by_law.items(), key=lambda kv: -kv[1])))
    print("\n## top-10 most-missed gold articles (gold article not in the top 5; counted per question)\n")
    print(md_table(["gold article", "misses", "questions with it as gold", "in KB"],
                   [[a, c, sum(1 for it in res["items"] if a in it["gold"]), a in current] for a, c in missed_articles.most_common(10)]))
    print("\n## misses, per question\n")
    print(md_table(["id", "gold", "first gold rank", "law", "top-5"],
                   [[d["id"], " ".join(d["gold"]), d["first_gold_rank"] or "—", d["law"], " ".join(d["top5"])] for d in detail]))
    path = write_json("failure-" + args.label, {"file": rel(QA_FILES[args.label]), "kb_source": source, "n": n, "misses": len(misses),
                                                 "by_rank_bucket": dict(by_bucket), "by_law": dict(by_law),
                                                 "misses_by_gold_article": dict(by_article),
                                                 "most_missed_articles": missed_articles.most_common(10), "detail": detail})
    print(f"\n→ {rel(path)}")


if __name__ == "__main__":
    main()
