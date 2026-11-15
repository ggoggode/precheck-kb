"""A.2 Recall ceiling: is every gold article of qa_gold_keys.jsonl present in the KB (current version)?

Reports questions with ≥ 1 gold article outside the KB, the maximum achievable Recall@5 / Hit@5 given the KB, and
v2.1 relative to that ceiling. KB article presence comes from kb.chunks (DATABASE_URL in .env; no API calls); without a
DB it falls back to data/chunks/*.jsonl. Usage: .venv/bin/python scripts/analysis/recall_ceiling.py
"""
from collections import Counter

from _common import QA_FILES, ROOT, chunk_rows, items_by_id, kb_articles, law_of, load, md_table, rel, rows, write_json


def main():
    gold = {r["id"]: r["gold_article_keys"] for r in rows(ROOT / "data/eval/qa_gold_keys.jsonl")}
    source, chunks = chunk_rows()
    kb = kb_articles(chunks)
    v21 = items_by_id(load(QA_FILES["v2.1"]))
    per_q, missing_keys = [], Counter()
    for qid, keys in gold.items():
        present = [k for k in keys if k in kb["current"]]
        absent = [k for k in keys if k not in kb["current"]]
        for k in absent:
            missing_keys[k] += 1
        max_r5 = min(len(present), 5) / len(keys)
        max_hit = 1.0 if present else 0.0
        it = v21[qid]
        per_q.append({"id": qid, "gold": keys, "absent": absent, "max_recall5": round(max_r5, 4), "max_hit5": max_hit,
                      "v21_recall5": it["recall5"], "v21_hit5": bool(it["hit5"])})
    n = len(per_q)
    q_with_gap = [q for q in per_q if q["absent"]]
    ceil_r5 = sum(q["max_recall5"] for q in per_q) / n
    ceil_hit = sum(q["max_hit5"] for q in per_q) / n
    v21_r5 = sum(q["v21_recall5"] for q in per_q) / n
    v21_hit = sum(q["v21_hit5"] for q in per_q) / n
    where = {k: ("superseded only" if k in kb["superseded_only"] else "repealed only" if k in kb["repealed_only"] else "not loaded")
             for k in missing_keys}
    summary = {"kb_source": source, "n_questions": n, "gold_keys_total": sum(len(v) for v in gold.values()),
               "distinct_gold_articles": len({k for v in gold.values() for k in v}),
               "distinct_gold_absent": len(missing_keys), "questions_with_absent_gold": len(q_with_gap),
               "ceiling_recall5": round(ceil_r5, 4), "ceiling_hit5": round(ceil_hit, 4),
               "v21_recall5": round(v21_r5, 4), "v21_hit5": round(v21_hit, 4),
               "v21_over_ceiling_recall5": round(v21_r5 / ceil_r5, 4), "v21_over_ceiling_hit5": round(v21_hit / ceil_hit, 4),
               "kb_current_articles": len(kb["current"]), "kb_current_by_law": dict(Counter(law_of(a) for a in kb["current"]))}
    print(f"# A.2 recall ceiling (KB from {source}; current = not superseded, not repealed; law + decree)\n")
    print(md_table(["item", "value"], [[k, v] for k, v in summary.items()]))
    print("\n## gold articles absent from the KB\n")
    print(md_table(["gold article", "questions", "why"], [[k, c, where[k]] for k, c in missing_keys.most_common()]) or "(none)")
    print("\n## questions with an absent gold article\n")
    print(md_table(["id", "gold", "absent", "max R@5", "v2.1 R@5", "v2.1 Hit@5"],
                   [[q["id"], " ".join(q["gold"]), " ".join(q["absent"]), q["max_recall5"], q["v21_recall5"], q["v21_hit5"]] for q in q_with_gap]))
    path = write_json("recall-ceiling", {"v21_file": rel(QA_FILES["v2.1"]), "summary": summary,
                                         "absent_gold_articles": {k: {"questions": c, "why": where[k]} for k, c in missing_keys.items()},
                                         "per_question": per_q})
    print(f"\n→ {rel(path)}")


if __name__ == "__main__":
    main()
