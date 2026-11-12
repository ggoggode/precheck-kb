"""End-to-end eval on data/eval/classify_gold.jsonl: query + slots → /search → simulated part-2 labels → /classify.

Unlike eval_classify.py (which feeds each item's hand-picked `evidence_ids`), the classifier here sees exactly what
the search contract returns for the item's query and slots (`service.search`, top_k_per_source=K, default v2.1
settings; `--slot-enrichment` turns flag D on). Part-2 labels are simulated: is_valid = status == "current",
binding = source_type in law/decree/notice (extra keys only; the contract reads is_valid).

Per item (search once, classify --runs times):
  coverage      share of `gold_article_keys` (draft, article level) present among the law/decree articles of the
                search result; `missing` lists the absent ones; `gold_ranks` = position of each gold article in the
                law+decree article list of the result (None = absent)
  classify      the eval_classify metrics (type_acc_core, forbidden, branch_ok, risk, req_recall, oob_cite …) and
                pass, scored against the same `expect`; input ids = the citable search result ids
  gap           per item pass rate here vs the fixed-evidence run (--fixed; default: the newest results file of the
                same prompt version made by eval_classify.py)
Smoke: the SMOKE:001 question of data/eval/qa_gold.jsonl (if present) with the counterparty_unknown slots, k=20,
law+decree article list → PIPA:17 rank, with and without slots (the flag only changes the with-slots case).
Offline by default: a query-embedding or LLM cache miss exits 2 before any paid call; --online allows them
(--no-cache --runs N for stability runs, as in eval_classify.py). Results → data/eval/results/{stamp}_{label}_{model}.json
with label e2e-<prompt_version>[+D].

usage: .venv/bin/python scripts/eval_e2e.py [--slot-enrichment] [--k 3] [--runs N] [--no-cache] [--online]
                                           [--only ID] [--fixed PATH] [--label L] [--version v2|v1.1]
       (make eval-e2e [ONLINE=1] [E2E_ARGS="--slot-enrichment --runs 3 --no-cache"])
"""
import argparse
import importlib.util
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from kb import domain, service  # noqa: E402
from kb.real import search_flags  # noqa: E402
from kb.real.classifier import LLMClassifier  # noqa: E402
from kb.real.classifier_v2 import LLMClassifierV2  # noqa: E402
from kb.real.llm import classify_model  # noqa: E402
from kb.real.search_flags import SearchSettings  # noqa: E402
from schemas import ClassifyRequest, SearchRequest  # noqa: E402


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ec = _load("eval_classify")   # CachedChat, Recording, score, passed, summarize, signature, COUNTERS, cost_usd
es = _load("eval_search")     # CachedEmbedder, ranked_articles, EMBED cache path

GOLD = ec.GOLD
QA_GOLD = es.GOLD
RESULTS = ec.RESULTS
SMOKE_SLOTS_ID = "SCN:counterparty_unknown"
LAW_TYPES = {t.value for t in domain.LAW}


def simulate_labels(evidences) -> list[dict]:
    """Part-2 labels as the e2e eval assumes them: is_valid = current, binding = law/decree/notice."""
    return [{"chunk_id": e.chunk_id, "is_valid": e.status.value == "current", "binding": e.source_type.value in LAW_TYPES}
            for e in evidences]


def coverage(evidences, gold_keys: list[str]) -> dict:
    """Article-level coverage of gold_keys by the law/decree evidences, in result order."""
    articles = es.ranked_articles(evidences)
    ranks = {g: (articles.index(g) + 1 if g in articles else None) for g in gold_keys}
    found = [g for g in gold_keys if ranks[g] is not None]
    return {"coverage": round(len(found) / len(gold_keys), 3) if gold_keys else None,
            "found": found, "missing": [g for g in gold_keys if ranks[g] is None], "gold_ranks": ranks,
            "articles": articles}


def latest_fixed(prompt_version: str, model: str) -> Path | None:
    files = sorted(RESULTS.glob(f"*_{prompt_version}_{model}.json"))
    return files[-1] if files else None


def fixed_pass_rates(path: Path | None) -> dict[str, float]:
    if not path or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {i: p["pass_rate"] for i, p in data["summary"].get("per_item", {}).items()}


def smoke(repo, slots: dict, k: int) -> dict | None:
    if not QA_GOLD.exists():
        return None
    items = [json.loads(ln) for ln in QA_GOLD.read_text(encoding="utf-8").splitlines() if ln.strip()]
    sm = next((it for it in items if it["id"] == es.SMOKE_ID), None)
    if not sm:
        return None
    out = {"question": sm["question"], "gold": sm["gold_article_keys"]}
    for name, sl in (("no_slots", {}), ("with_slots", slots)):
        res = service.search(SearchRequest(query=sm["question"], slots=sl, top_k_per_source=k), repo)
        arts = es.ranked_articles(res.evidences)
        out[name] = {"pipa17_rank": arts.index("PIPA:17") + 1 if "PIPA:17" in arts else None,
                     "articles": arts[:10], "slot_types": search_flags.slot_candidate_types(sl)}
    return out


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    net = ap.add_mutually_exclusive_group()
    net.add_argument("--offline", dest="online", action="store_false", help="fail on a cache miss (default)")
    net.add_argument("--online", dest="online", action="store_true", help="allow paid embedding/LLM calls on a miss")
    ap.set_defaults(online=False)
    ap.add_argument("--slot-enrichment", action="store_true", help="search with flag D (KB_SEARCH_SLOT_ENRICHMENT)")
    ap.add_argument("--k", type=int, default=3, help="top_k_per_source for /search (default 3, as part 2 will use)")
    ap.add_argument("--only", help="run one gold id")
    ap.add_argument("--version", choices=("v2", "v1.1"), default="v2", help="classifier family")
    ap.add_argument("--label", help="results label (default e2e-<prompt_version>[+D])")
    ap.add_argument("--fixed", type=Path, help="fixed-evidence results file to compare with (default: newest)")
    ap.add_argument("--no-cache", action="store_true", help="call the LLM every time; never read/write its cache")
    ap.add_argument("--runs", type=int, default=1, help="classify each item N times (use with --no-cache)")
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.no_cache and not args.online:
        ap.error("--no-cache makes paid calls: add --online")
    cls = LLMClassifierV2 if args.version == "v2" else LLMClassifier
    label = args.label or f"e2e-{cls.prompt_version}" + ("+D" if args.slot_enrichment else "")
    load_dotenv(ROOT / ".env", override=False)
    model = classify_model()
    gold = [json.loads(ln) for ln in GOLD.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if args.only:
        gold = [g for g in gold if g["id"] == args.only]
    from kb.real.repository import PgRepository
    emb = es.CachedEmbedder(es.CACHE, os.environ.get("EMBED_MODEL", "text-embedding-3-small"),
                            int(os.environ.get("EMBED_DIM", "1536")), offline=not args.online)
    settings = SearchSettings(slot_enrichment=args.slot_enrichment)  # A on (v2.1 default) ± D
    repo = PgRepository(os.environ["DATABASE_URL"], emb, settings)
    chat = ec.CachedChat(ec.CACHE, model, offline=not args.online, api_key=os.environ.get("OPENAI_API_KEY"),
                         use_cache=not args.no_cache, prompt_version=cls.prompt_version)
    clf = cls(chat, repo)
    terms = search_flags.load_terms(settings.terms_path)

    searches: dict[str, dict] = {}
    for g in gold:
        res = service.search(SearchRequest(query=g["query"], slots=g["slots"], top_k_per_source=args.k), repo)
        labels = simulate_labels(res.evidences)
        slot_types = search_flags.slot_candidate_types(g["slots"])
        searches[g["id"]] = {"evidences": res.evidences, "labels": labels, "query_tags": [str(t) for t in res.query_tags],
                             "slot_types": slot_types, "slot_query": search_flags.slot_query(slot_types, terms),
                             **coverage(res.evidences, g.get("gold_article_keys", []))}
        s = searches[g["id"]]
        print(f"search {g['id']:34} n={len(labels)} coverage={s['coverage']} missing={s['missing']} "
              f"law/decree={s['articles'][:8]}")

    items = []
    for run_i, g in ((r, x) for r in range(args.runs) for x in gold):
        s = searches[g["id"]]
        req = ClassifyRequest(query=g["query"], slots=g["slots"], evidences_with_labels=s["labels"])
        rec = ec.Recording(clf)
        result = service.classify(req, rec, repo)
        input_ids = set(domain.citable_ids(req.evidences_with_labels))
        m = ec.score(g["expect"], result, rec.raw, input_ids)
        stats = dict(clf.last_stats)
        items.append({"id": g["id"], "run": run_i, "metrics": m, "pass": ec.passed(m), "stats": stats,
                      "signature": ec.signature(result),
                      "decided_by_rule": sum(i.decided_by.value == "rule" for i in result.issues),
                      "latency_ms": chat.last_latency_ms, "cost_usd": ec.cost_usd(model, stats["usage"]),
                      "raw": rec.raw.model_dump(mode="json", by_alias=True),
                      "result": result.model_dump(mode="json", by_alias=True)})
        print(f"[{run_i}] {g['id']:34} pass={ec.passed(m)} " + " ".join(
            f"{k}={v if isinstance(v, bool | int) or v is None else round(v, 2)}" for k, v in m.items())
            + "".join(f" {k}={stats[k]}" for k in ec.COUNTERS if stats.get(k)) + f" latency_ms={chat.last_latency_ms}")

    summary = ec.summarize(items)
    covs = [s["coverage"] for s in searches.values() if s["coverage"] is not None]
    summary["coverage_mean"] = round(sum(covs) / len(covs), 3) if covs else None
    summary["items_full_coverage"] = sum(c == 1.0 for c in covs)
    fixed_path = args.fixed or latest_fixed(cls.prompt_version, model)
    fixed = fixed_pass_rates(fixed_path)
    summary["fixed_results"] = str(fixed_path.relative_to(ROOT)) if fixed_path else None
    summary["gap"] = {i: {"fixed": fixed.get(i), "e2e": p["pass_rate"], "coverage": searches[i]["coverage"],
                          "missing": searches[i]["missing"]} for i, p in summary["per_item"].items()}
    sm = smoke(repo, next((g["slots"] for g in gold if g["id"] == SMOKE_SLOTS_ID), {}), 20)

    stamp = datetime.now().strftime("%Y-%m-%dT%H%M%S")
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{stamp}_{label}_{model}.json"
    out.write_text(json.dumps({
        "date": stamp[:10], "stamp": stamp, "label": label, "model": model, "prompt_version": cls.prompt_version,
        "runs": args.runs, "no_cache": args.no_cache, "k": args.k, "embed_model": emb.model,
        "settings": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(settings).items()},
        "gold": str(GOLD.relative_to(ROOT)), "summary": summary, "smoke": sm,
        "searches": {i: {k: v for k, v in s.items() if k not in ("evidences", "labels")}
                     | {"evidence_ids": [e.chunk_id for e in s["evidences"]], "labels": s["labels"]}
                     for i, s in searches.items()},
        "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"summary pass={summary['pass']}/{summary['n']} items_pass_all_runs={summary['items_pass_all_runs']} "
          f"coverage_mean={summary['coverage_mean']} branch_consistency={summary['branch_consistency']} "
          f"oob={summary['oob_cite_rate']} cost={summary['cost_usd']}  (embed calls: {emb.misses}, LLM calls: {chat.misses})")
    for i, gp in summary["gap"].items():
        print(f"  {i:34} fixed={gp['fixed']} e2e={gp['e2e']} coverage={gp['coverage']} missing={gp['missing']}")
    if sm:
        print(f"smoke PIPA:17 rank: no_slots={sm['no_slots']['pipa17_rank']} with_slots={sm['with_slots']['pipa17_rank']}"
              f" (slot types {sm['with_slots']['slot_types']})")
    print(f"→ {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
