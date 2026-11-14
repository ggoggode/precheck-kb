"""Search eval on data/eval/qa_gold.jsonl against the real KB (KB_MODE=real DB), one run per flag set.

Per item: query = question, /search over all sources (top_k_per_source=--k) with the item's own QA chunk
excluded from every source, then only law+decree evidences are scored, at article level (article_key → 조,
deduplicated in rank order).
  Recall@5  mean over items of |gold ∩ first 5 articles| / |gold|
  Hit@5     share of items with at least one gold article in the first 5
  MRR       mean of 1 / rank of the first gold article (0 if not in the list)
  PIPA:17   rank of PIPA:17 for the smoke item (None = not in the list)
  latency   mean ms of repo.search + contract selection, query embeddings from the cache
Query embeddings are cached in data/eval/results/query_embeddings.json (keyed by model + text). Offline by
default: a cache miss exits with status 2 before any API call (new query text, e.g. B after a tag change);
--online allows the paid embedding calls and adds them to the cache. Each run writes data/eval/results/{date}T{HHMMSS}_{label}.json (never overwritten) and appends a row to
docs/human/experiments.md, unless a row for the same label already exists (any date) or --no-log.
The gold file is data/eval/qa_gold.jsonl (gitignored); build it with scripts/build_qa_gold.py.

usage: .venv/bin/python scripts/eval_search.py [label ...] [--k 20] [--no-log] [--offline | --online]
       label = baseline | v2-default | v2.1 | v2.1-cap1 | v3 | A | B | C joined by "+" (A+B, A+B+C …)  (named versions: VERSIONS)
       none → baseline,A,B,C,A+B,A+B+C
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from kb import domain  # noqa: E402
from kb.real.embedder import make_embedder  # noqa: E402
from kb.real.repository import PgRepository  # noqa: E402
from kb.real.search_flags import SearchSettings  # noqa: E402
from schemas import SearchRequest, SourceType  # noqa: E402

GOLD = ROOT / "data/eval/qa_gold.jsonl"
RESULTS = ROOT / "data/eval/results"
CACHE = RESULTS / "query_embeddings.json"
EXPERIMENTS = ROOT / "docs/human/experiments.md"
SMOKE_ID = "SMOKE:001"
EVAL_TYPES = (SourceType.law, SourceType.decree)
FLAGS = {"A": "citation_expansion", "B": "term_expansion", "C": "hybrid", "D": "slot_enrichment", "E": "tag_injection"}
DEFAULT_RUNS = ("baseline", "A", "B", "C", "A+B", "A+B+C")


class CacheMiss(SystemExit):
    """Offline run needed an embedding that is not cached (exit status 2, no API call made)."""


class CachedEmbedder:
    """Wraps make_embedder() lazily: the API embedder is created only on a cache miss.
    offline=True: a miss raises CacheMiss instead (the API embedder is never created)."""

    def __init__(self, path: Path, model: str, dim: int, *, offline: bool = True):
        self.path, self.model, self.dim, self.offline = path, model, dim, offline
        self._cache: dict[str, list[float]] = json.loads(path.read_text()) if path.exists() else {}
        self._inner = None
        self.misses = 0

    def embed(self, texts):
        keys = [f"{self.model}\t{t}" for t in texts]
        missing = [t for k, t in zip(keys, texts) if k not in self._cache]
        if missing and self.offline:
            print(f"offline: {len(missing)} query embedding(s) not cached (model {self.model}), e.g. "
                  f"{missing[0][:80]!r}. Re-run with --online (make eval-search ONLINE=1) to allow paid calls.",
                  file=sys.stderr)
            raise CacheMiss(2)
        if missing:
            self._inner = self._inner or make_embedder()
            for t, v in zip(missing, self._inner.embed(missing)):
                self._cache[f"{self.model}\t{t}"] = v
            self.misses += len(missing)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._cache))
        return [self._cache[k] for k in keys]


# Named versions: frozen search flags + contract selection options (domain.select_search_results kwargs).
# {} = the contract constant (MAX_PER_ARTICLE = 2). Flag labels (baseline, A, B, C, A+B …) use LEGACY_SELECT and the
# v2.1 knobs (SearchSettings.v21: no cap, no injection) so their rows stay comparable with the 2026-11-11 ablation
# table. The QA gold has no slots, so E2 / paragraph choice are no-ops here and v3 == v2.1-cap1 on this eval.
LEGACY_SELECT = {"max_per_article": None}  # v2 and earlier: no per-조 cap
_A = {**SearchSettings.V21_KNOBS, "citation_expansion": True, "term_expansion": False, "hybrid": False}
_V3 = {**_A, "core_first": True, "max_per_article": 1}
VERSIONS: dict[str, tuple[dict, dict]] = {
    "v2-default": (_A, LEGACY_SELECT),  # v2 as adopted 2026-11-11
    "v2.1": (_A, {}),                   # v2 + per-조 cap 2 (contract constant)
    "v2.1-cap1": (_A, {"max_per_article": 1}),  # experiment cap1 (2026-11-12 retrieval fix): one chunk per 조
    "v3": (_V3, {"max_per_article": 1}),  # adopted 2026-11-13: v2.1 + cap1 + E2 (SearchSettings() defaults)
}
# v2-diverse / v2-cap-only / v2-interleave-only rows in experiments.md came from a reverted interleave option.


def settings_for(label: str) -> SearchSettings:
    """Explicit flag set per label (A/B/C name exactly the flags on); named versions are frozen."""
    if label in VERSIONS:
        return SearchSettings(**VERSIONS[label][0])
    if label == "baseline":
        return SearchSettings.baseline()
    parts = label.split("+")
    if not parts or any(f not in FLAGS for f in parts) or len(set(parts)) != len(parts):
        raise ValueError(f"bad label {label!r}: use baseline, {', '.join(VERSIONS)}, or A/B/C joined by '+'")
    return SearchSettings.v21(**{FLAGS[f]: f in parts for f in FLAGS})


def select_for(label: str) -> dict:
    return VERSIONS[label][1] if label in VERSIONS else LEGACY_SELECT


def canonical(label: str) -> str:
    """'B+A' → 'A+B' so the same flag set always has one label (results file, experiments row)."""
    return label if label in VERSIONS else settings_for(label).label


def has_row(experiments_text: str, label: str) -> bool:
    """A row for this label exists: rows name their results file `data/eval/results/{date}[T{HHMMSS}]_{label}.json`."""
    rx = r"data/eval/results/\d{4}-\d{2}-\d{2}(?:T\d{6})?_" + re.escape(label) + r"\.json`"
    return re.search(rx, experiments_text) is not None


def ranked_articles(evidences) -> list[str]:
    out: list[str] = []
    for e in evidences:
        if e.source_type in EVAL_TYPES and e.article_key:
            a = domain.article_of(e.article_key)
            if a not in out:
                out.append(a)
    return out


def item_metrics(articles: list[str], gold: list[str]) -> dict:
    gold_set = set(gold)
    first = next((i for i, a in enumerate(articles, 1) if a in gold_set), None)
    top5 = set(articles[:5])
    return {"recall5": len(gold_set & top5) / len(gold_set), "hit5": bool(gold_set & top5),
            "rr": 1 / first if first else 0.0, "first_rank": first}


def summarize(per_item: list[dict]) -> dict:
    n = len(per_item)
    smoke = next((r for r in per_item if r["id"] == SMOKE_ID), None)
    return {"n": n,
            "recall5": round(sum(r["recall5"] for r in per_item) / n, 4),
            "hit5": round(sum(r["hit5"] for r in per_item) / n, 4),
            "mrr": round(sum(r["rr"] for r in per_item) / n, 4),
            "pipa17_rank": (smoke["articles"].index("PIPA:17") + 1
                            if smoke and "PIPA:17" in smoke["articles"] else None),
            "latency_ms": round(sum(r["ms"] for r in per_item) / n, 1)}


def qa_chunk_ids(repo: PgRepository) -> dict[str, list[str]]:
    rows = repo._rows("SELECT chunk_id FROM kb.chunks WHERE source_type = 'qa'", ())
    out: dict[str, list[str]] = {}
    for r in rows:
        out.setdefault(r["chunk_id"].split("@")[0], []).append(r["chunk_id"])
    return out


def run(label: str, items: list[dict], url: str, emb: CachedEmbedder, k: int) -> dict:
    select = select_for(label)
    repo = PgRepository(url, emb, settings_for(label))
    own = qa_chunk_ids(repo)
    repo.search(SearchRequest(query=items[0]["question"], top_k_per_source=k))  # warm-up (BM25 index build)
    per_item = []
    for it in items:
        req = SearchRequest(query=it["question"], top_k_per_source=k)
        t0 = time.perf_counter()
        hits = repo.search(req, exclude=own.get(it["id"], []))
        picked = domain.select_search_results(hits.candidates, None, k, hits.rank, **select)
        ms = (time.perf_counter() - t0) * 1000
        articles = ranked_articles(picked)
        per_item.append({"id": it["id"], "gold": it["gold_article_keys"], "articles": articles[:20],
                         "query_tags": [str(t) for t in hits.query_tags], "ms": round(ms, 1),
                         **item_metrics(articles, it["gold_article_keys"])})
    now = datetime.now()
    return {"label": label, "date": now.date().isoformat(), "stamp": now.strftime("%Y-%m-%dT%H%M%S"),
            "select": {"max_per_article": domain.MAX_PER_ARTICLE, **select},
            "k": k, "embed_model": emb.model,
            "settings": {k_: (str(v) if isinstance(v, Path) else v) for k_, v in vars(repo.settings).items()},
            "gold": str(GOLD.relative_to(ROOT)), "metrics": summarize(per_item), "items": per_item}


def repo_label(res: dict) -> str:
    st = res["settings"]
    return "+".join(f for f, name in FLAGS.items() if st[name]) or "baseline"


def experiments_row(res: dict, chunks: int) -> str:
    m = res["metrics"]
    rank = m["pipa17_rank"] if m["pipa17_rank"] is not None else "목록 밖"
    if res["label"] == "baseline":
        flags = "v1 baseline: 벡터만"
    elif res["label"] in VERSIONS:
        cap = res["select"]["max_per_article"]
        flags = f"{res['label']} ({repo_label(res)}; " + (f"조당 ≤{cap})" if cap else "조 제한 없음)")
    else:
        flags = f"{res['label']} ({', '.join(FLAGS[f] for f in res['label'].split('+'))})"
    return (f"| {res['date']} | {flags}; {res['embed_model']}, 청크 {chunks} | {m['n']} | {m['recall5']:.3f} | "
            f"{m['hit5']:.3f} | {m['mrr']:.3f} | {rank} | {m['latency_ms']} | "
            f"qa_gold, law+decree, k={res['k']}, 자기 QA 청크 제외. `data/eval/results/{res['stamp']}_{res['label']}.json` |")


def insert_row(text: str, row: str) -> str:
    """Insert after the last data row of the FIRST results table (rows start with "| 20"), not at EOF: sections
    such as 결론 and the classify table follow it. No table row yet → append."""
    lines = text.rstrip("\n").split("\n")
    idx = [i for i, ln in enumerate(lines) if ln.startswith("| 20")]
    at = len(lines)
    if idx:
        at = idx[0]
        while at < len(lines) and lines[at].startswith("| 20"):
            at += 1
    return "\n".join(lines[:at] + [row] + lines[at:]) + "\n"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    ap.add_argument("labels", nargs="*", help="runs to do (default: all six)")
    ap.add_argument("--k", type=int, default=20)
    ap.add_argument("--no-log", action="store_true")
    net = ap.add_mutually_exclusive_group()
    net.add_argument("--offline", dest="online", action="store_false", help="fail on a cache miss (default)")
    net.add_argument("--online", dest="online", action="store_true", help="allow paid embedding calls on a miss")
    ap.set_defaults(online=False)  # explicit: with a shared dest, store_false would make the default True
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    load_dotenv(ROOT / ".env", override=False)
    url = os.environ["DATABASE_URL"]
    items = [json.loads(ln) for ln in GOLD.read_text(encoding="utf-8").splitlines() if ln.strip()]
    emb = CachedEmbedder(CACHE, os.environ.get("EMBED_MODEL", "text-embedding-3-small"),
                         int(os.environ.get("EMBED_DIM", "1536")), offline=not args.online)
    RESULTS.mkdir(parents=True, exist_ok=True)
    chunks = None
    try:
        labels = list(dict.fromkeys(canonical(x) for x in (args.labels or DEFAULT_RUNS)))
    except ValueError as e:
        ap.error(str(e))
    for label in labels:
        res = run(label, items, url, emb, args.k)
        if chunks is None:
            chunks = PgRepository(url, emb)._rows("SELECT count(*) AS n FROM kb.chunks", ())[0]["n"]
        out = RESULTS / f"{res['stamp']}_{label}.json"
        out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        m = res["metrics"]
        print(f"{label:8} n={m['n']} R@5={m['recall5']:.3f} Hit@5={m['hit5']:.3f} MRR={m['mrr']:.3f} "
              f"PIPA:17={m['pipa17_rank']} {m['latency_ms']}ms  (embed API calls so far: {emb.misses})")
        if args.no_log or not EXPERIMENTS.exists():
            continue
        if has_row(EXPERIMENTS.read_text(encoding="utf-8"), label):
            print(f"  experiments.md already has a {label} row → not appended")
            continue
        EXPERIMENTS.write_text(insert_row(EXPERIMENTS.read_text(encoding="utf-8"), experiments_row(res, chunks)),
                               encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
