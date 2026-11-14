"""End-to-end eval on data/eval/classify_gold.jsonl: query + slots → /search → simulated part-2 labels → /classify.

Unlike eval_classify.py (which feeds each item's hand-picked `evidence_ids`), the classifier here sees exactly what
the search contract returns for the item's query and slots (`service.search`, top_k_per_source=K). The retrieval
variant is spelled out by flags: no flags = v2.1 (label `k3`); the v3 default (2026-11-13) = `--max-per-article 1
--core-first` (label `k{N}+cap1+E2`); `--slot-enrichment` turns flag D on. Part-2 labels are simulated: is_valid = status == "current",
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
Retrieval variants (2026-11-12 retrieval-fix experiment; all default off = v2.1 contract): --k N (top_k_per_source),
--max-per-article 1 ("cap1": one chunk per 조), --slot-enrichment (D2 mapping), --tag-injection (E: guaranteed tagged
articles appended after the quota; `extra` = evidences beyond the quota). --search-only measures coverage without any
LLM call (free once the query embeddings are cached). Variant label = k{N}[+cap1][+D2][+E|+E2][+G].
Second experiment (same night): --core-first (E2: core.yaml articles first, paragraph choice inside a 조),
--guide-injection (G: one tagged guide chunk per candidate type; `guide_tag_counts` reports how many guide chunks carry
each tag, types with none are listed under `guide_skipped`), `core_missing` = core.yaml keys absent from the KB.
Coverage counts `gold_article_keys` (required); `gold_article_keys_optional` is reported separately (`optional_found`);
`gold_chunk_keys` (paragraph level, draft) → `chunk_coverage` next to the article-level `coverage`.
Offline by default: a query-embedding or LLM cache miss exits 2 before any paid call; --online allows them
(--no-cache --runs N for stability runs, as in eval_classify.py). Results → data/eval/results/{stamp}_{label}_{model}.json
with label e2e-<prompt_version>-<variant>; the file is rewritten after every classify call (`partial: true` until the
summary is written) and each item carries `raw_output`, so a crash after the paid calls never loses them.

usage: .venv/bin/python scripts/eval_e2e.py [--k 3] [--max-per-article 1] [--slot-enrichment] [--tag-injection]
                                           [--search-only] [--runs N] [--no-cache] [--online] [--only ID]
                                           [--fixed PATH] [--label L] [--version v2|v1.1]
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
from schemas import ClassifyRequest, ProcessingType, SearchRequest  # noqa: E402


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


def coverage(evidences, gold_keys: list[str], optional: list[str] = (), chunk_keys: list[str] = ()) -> dict:
    """Article-level coverage of gold_keys (required) by the law/decree evidences, in result order;
    optional keys are reported, not counted. chunk_keys (paragraph level, e.g. PIPA:26:1) → chunk_coverage:
    the exact article_key must be among the law/decree evidences."""
    articles = es.ranked_articles(evidences)
    ranks = {g: (articles.index(g) + 1 if g in articles else None) for g in [*gold_keys, *optional]}
    found = [g for g in gold_keys if ranks[g] is not None]
    present = {e.article_key for e in evidences if e.article_key and e.source_type.value in LAW_TYPES}
    chunk_found = [k for k in chunk_keys if k in present]
    return {"coverage": round(len(found) / len(gold_keys), 3) if gold_keys else None,
            "found": found, "missing": [g for g in gold_keys if ranks[g] is None], "gold_ranks": ranks,
            "optional_found": [g for g in optional if ranks[g] is not None], "articles": articles,
            "chunk_coverage": round(len(chunk_found) / len(chunk_keys), 3) if chunk_keys else None,
            "chunk_found": chunk_found, "chunk_missing": [k for k in chunk_keys if k not in present]}


def _mean(xs: list[float | None]) -> float | None:
    vals = [x for x in xs if x is not None]
    return round(sum(vals) / len(vals), 3) if vals else None


def coverage_summary(searches: dict[str, dict]) -> dict:
    covs = [s["coverage"] for s in searches.values()]
    return {"coverage_mean": _mean(covs), "items_full_coverage": sum(c == 1.0 for c in covs if c is not None),
            "chunk_coverage_mean": _mean([s["chunk_coverage"] for s in searches.values()]),
            "evidences_per_request": round(sum(s["n"] for s in searches.values()) / len(searches), 2),
            "extra_per_request": round(sum(s["extra"] for s in searches.values()) / len(searches), 2)}


def kb_report(repo, settings: SearchSettings) -> dict:
    """E2/G preconditions: core.yaml keys missing from the KB; guide chunks per tag (G skips types with none)."""
    counts = repo.tagged_guide_counts()
    return {"core_status": search_flags.load_core(settings.core_path).status, "core_missing": repo.missing_core_keys(),
            "guide_tag_counts": counts, "guide_skipped": [t.value for t in ProcessingType if not counts.get(t.value)]}


def rel(path: Path) -> str:
    """Path for the results JSON: relative to the repo when inside it (a `--fixed` given relative to the cwd or
    absolute both work), else as given."""
    p = Path(path).resolve()
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(path)


def latest_fixed(prompt_version: str, model: str) -> Path | None:
    files = sorted(RESULTS.glob(f"*_{prompt_version}_{model}.json"))
    return files[-1] if files else None


def fixed_pass_rates(path: Path | None) -> dict[str, float]:
    if not path or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {i: p["pass_rate"] for i, p in data["summary"].get("per_item", {}).items()}


def smoke(repo, slots: dict, k: int) -> dict | None:
    """SMOKE:001 (qa_gold) → PIPA:17 rank in the law+decree article list: without slots and with the
    counterparty_unknown slots at k=20 (pool view), and with slots at the variant's k (what part 2 would get)."""
    if not QA_GOLD.exists():
        return None
    items = [json.loads(ln) for ln in QA_GOLD.read_text(encoding="utf-8").splitlines() if ln.strip()]
    sm = next((it for it in items if it["id"] == es.SMOKE_ID), None)
    if not sm:
        return None
    out = {"question": sm["question"], "gold": sm["gold_article_keys"]}
    for name, sl, kk in (("no_slots", {}, 20), ("with_slots", slots, 20), ("with_slots_k", slots, k)):
        res = service.search(SearchRequest(query=sm["question"], slots=sl, top_k_per_source=kk), repo)
        arts = es.ranked_articles(res.evidences)
        out[name] = {"k": kk, "pipa17_rank": arts.index("PIPA:17") + 1 if "PIPA:17" in arts else None,
                     "n": len(res.evidences), "articles": arts[:10], "slot_types": search_flags.slot_candidate_types(sl)}
    return out


def variant_label(args) -> str:
    return f"k{args.k}" + ("+cap1" if args.max_per_article == 1 else f"+cap{args.max_per_article}" if args.max_per_article else "") \
        + ("+D2" if args.slot_enrichment else "") + ("+E2" if args.core_first else "+E" if args.tag_injection else "") \
        + ("+G" if args.guide_injection else "")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    net = ap.add_mutually_exclusive_group()
    net.add_argument("--offline", dest="online", action="store_false", help="fail on a cache miss (default)")
    net.add_argument("--online", dest="online", action="store_true", help="allow paid embedding/LLM calls on a miss")
    ap.set_defaults(online=False)
    ap.add_argument("--slot-enrichment", action="store_true", help="search with flag D (KB_SEARCH_SLOT_ENRICHMENT, D2 mapping)")
    ap.add_argument("--tag-injection", action="store_true", help="search with flag E (KB_SEARCH_TAG_INJECTION)")
    ap.add_argument("--core-first", action="store_true", help="flag E2 (KB_SEARCH_CORE_FIRST: core.yaml articles first, implies E)")
    ap.add_argument("--guide-injection", action="store_true", help="flag G (KB_SEARCH_GUIDE_INJECTION: one tagged guide chunk per type)")
    ap.add_argument("--max-per-article", type=int, help="chunks per 조 for law/decree (contract default 2; cap1 = 1)")
    ap.add_argument("--search-only", action="store_true", help="coverage only: no classify, no LLM call")
    ap.add_argument("--k", type=int, default=3, help="top_k_per_source for /search (default 3, as part 2 will use)")
    ap.add_argument("--only", help="run one gold id")
    ap.add_argument("--version", choices=("v2", "v1.1"), default="v2", help="classifier family")
    ap.add_argument("--label", help="results label (default e2e-<prompt_version>[+D])")
    ap.add_argument("--fixed", type=Path, help="fixed-evidence results file to compare with (default: newest)")
    ap.add_argument("--no-cache", action="store_true", help="call the LLM every time; never read/write its cache")
    ap.add_argument("--runs", type=int, default=1, help="classify each item N times (use with --no-cache)")
    ap.add_argument("--gold", type=Path, default=GOLD, help="gold jsonl (default data/eval/classify_gold.jsonl; "
                    "holdout: data/eval/classify_holdout.jsonl — no evidence_ids needed, coverage null without article gold)")
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.no_cache and not args.online:
        ap.error("--no-cache makes paid calls: add --online")
    cls = LLMClassifierV2 if args.version == "v2" else LLMClassifier
    variant = variant_label(args)
    label = args.label or (f"e2e-search-{variant}" if args.search_only else f"e2e-{cls.prompt_version}-{variant}")
    load_dotenv(ROOT / ".env", override=False)
    model = classify_model() if not args.search_only else os.environ.get("CLASSIFY_MODEL") or "none"
    gold = [json.loads(ln) for ln in args.gold.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if args.only:
        gold = [g for g in gold if g["id"] == args.only]
    from kb.real.repository import PgRepository
    emb = es.CachedEmbedder(es.CACHE, os.environ.get("EMBED_MODEL", "text-embedding-3-small"),
                            int(os.environ.get("EMBED_DIM", "1536")), offline=not args.online)
    settings = SearchSettings(slot_enrichment=args.slot_enrichment, tag_injection=args.tag_injection,
                              core_first=args.core_first, guide_injection=args.guide_injection,
                              max_per_article=args.max_per_article)  # A on + exactly the variant flags (no flags = v2.1)
    repo = PgRepository(os.environ["DATABASE_URL"], emb, settings)
    chat = None if args.search_only else ec.CachedChat(
        ec.CACHE, model, offline=not args.online, api_key=os.environ.get("OPENAI_API_KEY"),
        use_cache=not args.no_cache, prompt_version=cls.prompt_version)
    clf = None if args.search_only else cls(chat, repo)
    terms = search_flags.load_terms(settings.terms_path)
    kb = kb_report(repo, settings)
    print(f"kb: core.yaml status={kb['core_status']} core_missing={kb['core_missing']} "
          f"guide chunks per tag={kb['guide_tag_counts']} guide_skipped={kb['guide_skipped']}")

    searches: dict[str, dict] = {}
    for g in gold:
        req_s = SearchRequest(query=g["query"], slots=g["slots"], top_k_per_source=args.k)
        res = service.search(req_s, repo)
        hits = repo.search(req_s)  # quota-only size, to count what E appended (embeddings are cached)
        cap = {"max_per_article": hits.max_per_article} if hits.max_per_article is not None else {}
        quota_n = len(domain.select_search_results(hits.candidates, None, args.k, hits.rank, **cap))
        labels = simulate_labels(res.evidences)
        slot_types = search_flags.slot_candidate_types(g["slots"])
        searches[g["id"]] = {"evidences": res.evidences, "labels": labels, "query_tags": [str(t) for t in res.query_tags],
                             "slot_types": slot_types, "slot_query": search_flags.slot_query(slot_types, terms),
                             "n": len(res.evidences), "extra": len(res.evidences) - quota_n,
                             **coverage(res.evidences, g.get("gold_article_keys", []), g.get("gold_article_keys_optional", []),
                                        g.get("gold_chunk_keys", []))}
        s = searches[g["id"]]
        print(f"search {g['id']:34} n={s['n']} extra={s['extra']} coverage={s['coverage']} missing={s['missing']} "
              f"chunk_coverage={s['chunk_coverage']} chunk_missing={s['chunk_missing']} "
              f"optional_found={s['optional_found']} law/decree={s['articles'][:8]}")

    items = []
    if args.search_only:
        summary = {"n": len(gold), **coverage_summary(searches),
                   "per_item": {i: {"coverage": s["coverage"], "missing": s["missing"], "chunk_coverage": s["chunk_coverage"],
                                    "chunk_missing": s["chunk_missing"], "n": s["n"], "extra": s["extra"],
                                    "optional_found": s["optional_found"]} for i, s in searches.items()}}
        sm = smoke(repo, next((g["slots"] for g in gold if g["id"] == SMOKE_SLOTS_ID), {}), args.k)
        stamp = datetime.now().strftime("%Y-%m-%dT%H%M%S")
        RESULTS.mkdir(parents=True, exist_ok=True)
        out = RESULTS / f"{stamp}_{label}.json"
        out.write_text(json.dumps({
            "date": stamp[:10], "stamp": stamp, "label": label, "variant": variant, "k": args.k, "embed_model": emb.model,
            "settings": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(settings).items()},
            "gold": ec.gold_rel(args.gold), "kb": kb, "summary": summary, "smoke": sm,
            "searches": {i: {k: v for k, v in s.items() if k not in ("evidences", "labels")}
                         | {"evidence_ids": [e.chunk_id for e in s["evidences"]]} for i, s in searches.items()}},
            ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"summary {variant}: coverage_mean={summary['coverage_mean']} chunk_coverage_mean={summary['chunk_coverage_mean']} "
              f"full={summary['items_full_coverage']}/{summary['n']} "
              f"evidences/request={summary['evidences_per_request']} extra/request={summary['extra_per_request']} "
              f"(embed calls: {emb.misses})")
        if sm:
            print(f"smoke PIPA:17 rank: no_slots@20={sm['no_slots']['pipa17_rank']} with_slots@20={sm['with_slots']['pipa17_rank']} "
                  f"with_slots@k{args.k}={sm['with_slots_k']['pipa17_rank']} (n={sm['with_slots_k']['n']})")
        print(f"→ {out.relative_to(ROOT)}")
        return 0
    stamp = datetime.now().strftime("%Y-%m-%dT%H%M%S")
    out = RESULTS / f"{stamp}_{label}_{model}.json"
    header = {
        "date": stamp[:10], "stamp": stamp, "label": label, "model": model, "prompt_version": cls.prompt_version,
        "runs": args.runs, "no_cache": args.no_cache, "k": args.k, "variant": variant, "embed_model": emb.model,
        "settings": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(settings).items()},
        "gold": ec.gold_rel(args.gold), "kb": kb,
        "searches": {i: {k: v for k, v in s.items() if k not in ("evidences", "labels")}
                     | {"evidence_ids": [e.chunk_id for e in s["evidences"]], "labels": s["labels"]}
                     for i, s in searches.items()}}
    for run_i, g in ((r, x) for r in range(args.runs) for x in gold):
        s = searches[g["id"]]
        req = ClassifyRequest(query=g["query"], slots=g["slots"], evidences_with_labels=s["labels"])
        rec = ec.Recording(clf)
        result = service.classify(req, rec, repo)
        input_ids = set(domain.citable_ids(req.evidences_with_labels))
        m = ec.score(g["expect"], result, rec.raw, input_ids)
        stats = dict(clf.last_stats)
        items.append(ec.item_record(g, run_i, result, rec, stats, m, chat.last_latency_ms, model))
        ec.write_results(out, header, items, None)  # partial: a crash below keeps the paid calls
        print(f"[{run_i}] {g['id']:34} pass={ec.passed(m)} " + " ".join(
            f"{k}={v if isinstance(v, bool | int) or v is None else round(v, 2)}" for k, v in m.items())
            + "".join(f" {k}={stats[k]}" for k in ec.COUNTERS if stats.get(k)) + f" latency_ms={chat.last_latency_ms}")

    summary = ec.summarize(items) | coverage_summary(searches)
    fixed_path = args.fixed.resolve() if args.fixed else latest_fixed(cls.prompt_version, model)
    fixed = fixed_pass_rates(fixed_path)
    summary["fixed_results"] = rel(fixed_path) if fixed_path else None
    summary["gap"] = {i: {"fixed": fixed.get(i), "e2e": p["pass_rate"], "coverage": searches[i]["coverage"],
                          "missing": searches[i]["missing"], "chunk_coverage": searches[i]["chunk_coverage"],
                          "chunk_missing": searches[i]["chunk_missing"]} for i, p in summary["per_item"].items()}
    sm = smoke(repo, next((g["slots"] for g in gold if g["id"] == SMOKE_SLOTS_ID), {}), 20)
    ec.write_results(out, {**header, "smoke": sm}, items, summary)
    print(f"summary pass={summary['pass']}/{summary['n']} items_pass_all_runs={summary['items_pass_all_runs']} "
          f"coverage_mean={summary['coverage_mean']} chunk_coverage_mean={summary['chunk_coverage_mean']} "
          f"branch_consistency={summary['branch_consistency']} "
          f"oob={summary['oob_cite_rate']} cost={summary['cost_usd']}  (embed calls: {emb.misses}, LLM calls: {chat.misses})")
    for i, gp in summary["gap"].items():
        print(f"  {i:34} fixed={gp['fixed']} e2e={gp['e2e']} coverage={gp['coverage']} missing={gp['missing']} "
              f"chunk_coverage={gp['chunk_coverage']} chunk_missing={gp['chunk_missing']}")
    if sm:
        print(f"smoke PIPA:17 rank: no_slots@20={sm['no_slots']['pipa17_rank']} with_slots@20={sm['with_slots']['pipa17_rank']} "
              f"with_slots@k{args.k}={sm['with_slots_k']['pipa17_rank']} (slot types {sm['with_slots']['slot_types']})")
    print(f"→ {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
