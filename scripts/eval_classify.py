"""Classify eval on data/eval/classify_gold.jsonl: LLMClassifier + the /classify contract rules (kb.service.classify).

Per item: evidences = the item's evidence_ids in order (text and metadata from the real KB, KB_MODE=real DB),
so the prompt is identical across runs. Metrics per item (vs `expect`):
  type_acc_core core ⊆ resolved ⊆ core ∪ secondary (expect.types_core / types_secondary; resolved = issues with
                a type) — secondary types may be missing · type_acc_full: resolved == core ∪ secondary
  forbidden     no resolved type in expect.types_forbidden
  branch_exp    expect.branch is set · branch_prod: the result has an unresolved issue (type=null + branches)
  branch_ok     expected → exactly one unresolved issue on expect.branch.slot whose branch types equal the expected
                types; not expected → no unresolved issue. branch_exact: also the exact value → type map.
                expect.branch.allowed_slots: conditions on these slots may sit in the same issue and are ignored.
                Holdout extension (2026-11-13, before the run): expect.branch.any_slot + types — the one issue may hang
                on any (one or several) of the listed slots, branch types must equal `types` (branch_exact = branch_ok);
                expect.branch.secondary_slots — extra unresolved issues whose conditions are all on these slots are
                allowed (not required) and ignored when picking the one issue
                (SaaS: counterparty_use conditions next to the storage ones, classify-v2.4 cross-rule merge)
  risk          expect.risk_required ⊆ risk_factors and no expect.risk_forbidden
  req_recall    share of required expect.requirements found (article = code cut to 조, + party when given);
                req_bonus: same for requirements marked "bonus" (not in pass)
  oob_cite      out-of-evidence citations BEFORE filtering / all citations (issues + requirements), raw output
  insufficient  len(result.insufficient) · resolved_by_code: branches the code resolved from a known slot
  tokens, latency_ms (API call time, recorded when the response was cached), cost_usd (PRICES, list price)
  decided_by_rule (issues), table_unmatched, single_candidate_on_unknown_slot, guard_dropped, dropped_requirements,
  dropped_topics, merged_branch_issues (v2-only counters; v1.x → 0); dropped_requirements, dropped_risks,
  party_overrides, ad_guaranteed, ad_guarantee_insufficient, reuse_guaranteed, reuse_guarantee_insufficient (shared
  tail, both families)
Every item carries `raw_output` (the model's JSON text, both families). The results file is rewritten after every
item (`partial: true` until the summary is written), so a crash after paid calls never loses them.
  oob_cite is measured after alias → chunk_id mapping (classify-v1.2/v2.1: the schema only allows shown aliases)
Stability (--runs N, use with --no-cache): per item pass rate over runs and branch consistency (all runs produce the
same resolved types and the same branches).
pass = type_acc_core, forbidden, branch_ok, risk, status, req_recall == 1, oob_cite == 0.
LLM responses are cached in data/eval/results/classify_llm_cache.json, keyed by the full request body (model,
messages, schema, temperature, max tokens). Offline by default: a cache miss exits 2 before any API call;
--online allows the paid calls. --show-prompt prints the first item's messages and size, no call.

usage: .venv/bin/python scripts/eval_classify.py [--version v2|v1.1] [--offline | --online] [--no-cache] [--runs N]
                                                [--show-prompt] [--only ID] [--label L]
       (make eval-classify [ONLINE=1]); needs CLASSIFY_MODEL and DATABASE_URL (.env)
"""
import argparse
import copy
import hashlib
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from kb import domain, service  # noqa: E402
from kb.ports import ChatResult  # noqa: E402
from kb.real.classifier import LLMClassifier  # noqa: E402
from kb.real.classifier_v2 import LLMClassifierV2  # noqa: E402
from kb.real.llm import OpenAIChat, classify_model  # noqa: E402
from schemas import ClassifyRequest  # noqa: E402

# USD per 1M tokens (input, output). List prices as known on 2026-11-12 — verify before relying on cost_usd.
PRICES = {"gpt-4.1-mini": (0.40, 1.60), "gpt-4o-mini": (0.15, 0.60), "gpt-4.1": (2.00, 8.00)}

GOLD = ROOT / "data" / "eval" / "classify_gold.jsonl"
RESULTS = ROOT / "data" / "eval" / "results"
CACHE = RESULTS / "classify_llm_cache.json"


class CacheMiss(SystemExit):
    """Offline run needed an LLM response that is not cached (exit status 2, no API call made)."""


def body_key(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class CachedChat:
    """ChatModel over a response cache. offline=True: a miss raises CacheMiss (the API client is never used)."""

    def __init__(self, path: Path, model: str, *, offline: bool = True, api_key: str | None = None,
                 use_cache: bool = True, prompt_version: str = ""):
        self.path, self.model, self.offline, self.use_cache = path, model, offline, use_cache
        self.prompt_version = prompt_version
        self._api = OpenAIChat(model, api_key or "offline")  # builds the request body; calls only when online
        self._cache: dict = json.loads(path.read_text()) if path.exists() else {}
        self.misses = 0
        self.last_latency_ms: int | None = None

    def complete(self, messages, schema_name, schema) -> ChatResult:
        body = self._api.request_body(messages, schema_name, schema)
        key = body_key(body)
        if not self.use_cache:  # --no-cache: always call, never read or write the cache (stability runs)
            if self.offline or self._api._headers["Authorization"] == "Bearer offline":
                raise SystemExit("--no-cache needs --online and OPENAI_API_KEY")
            t0 = time.perf_counter()
            res = self._api.complete(messages, schema_name, schema)
            self.last_latency_ms = round((time.perf_counter() - t0) * 1000)
            self.misses += 1
            return res
        if key not in self._cache:
            if self.offline:
                chars = sum(len(m["content"]) for m in messages)
                print(f"offline: LLM response not cached (model {self.model}, prompt {chars} chars). "
                      "Re-run with --online (make eval-classify ONLINE=1) to allow the paid call.", file=sys.stderr)
                raise CacheMiss(2)
            if self._api._headers["Authorization"] == "Bearer offline":
                raise SystemExit("--online needs OPENAI_API_KEY")
            t0 = time.perf_counter()
            res = self._api.complete(messages, schema_name, schema)
            latency = round((time.perf_counter() - t0) * 1000)
            self.misses += 1
            self._cache[key] = {"content": res.content, "model": res.model, "usage": res.usage, "latency_ms": latency,
                                "prompt_version": self.prompt_version, "created": datetime.now().isoformat(timespec="seconds")}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._cache, ensure_ascii=False, indent=1))
        hit = self._cache[key]
        self.last_latency_ms = hit.get("latency_ms")
        return ChatResult(content=hit["content"], model=hit["model"], usage=hit["usage"])


class Recording:
    """Wraps the classifier so the eval sees the raw (pre-verification) result too."""

    def __init__(self, inner: LLMClassifier):
        self.inner, self.raw = inner, None

    def classify(self, req):
        self.raw = self.inner.classify(req)
        return copy.deepcopy(self.raw)

    def no_evidence_topic(self, req):
        return self.inner.no_evidence_topic(req)

    def issue_topic(self, issue):
        return self.inner.issue_topic(issue)


def cost_usd(model: str, usage: dict) -> float | None:
    if model not in PRICES:
        return None
    pin, pout = PRICES[model]
    return round((usage.get("prompt_tokens", 0) * pin + usage.get("completion_tokens", 0) * pout) / 1e6, 6)


def score(expect: dict, result, raw, input_ids: set[str]) -> dict:
    resolved = {i.type.value for i in result.issues if i.type is not None}
    core, secondary = set(expect["types_core"]), set(expect.get("types_secondary", []))
    unresolved = [i for i in result.issues if i.type is None]
    b = expect.get("branch")
    if b:
        sec_slots = set(b.get("secondary_slots") or ())  # extra unresolved issues on these slots are allowed
        primary = [i for i in unresolved if not (sec_slots and {k for br in i.branches for k in br.if_} <= sec_slots)]
        one = primary[0] if len(primary) == 1 else None
        allowed = set(b.get("allowed_slots") or ())  # conditions on these slots may share the issue (ignored)
        got = {(k, str(v), br.type.value) for br in one.branches for k, v in br.if_.items()
               if k not in allowed} if one else set()
        slots_got, types_got = {k for k, _, _ in got}, {t for _, _, t in got}
        if "any_slot" in b:
            branch_ok = bool(one) and bool(slots_got) and slots_got <= set(b["any_slot"]) and types_got == set(b["types"])
            branch_exact = branch_ok
        else:
            branch_ok = bool(one) and slots_got == {b["slot"]} and types_got == set(b["values"].values())
            branch_exact = got == {(b["slot"], v, t) for v, t in b["values"].items()}
    else:
        branch_ok = branch_exact = not unresolved
    risks = {r.value for r in result.risk_factors}
    reqs = {(domain.article_of(lr.code) if lr.code else None, lr.party.value) for lr in result.legal_requirements}

    def found(r):
        return any(a == r["article"] and ("party" not in r or p == r["party"]) for a, p in reqs)
    required = [found(r) for r in expect["requirements"] if not r.get("bonus")]
    bonus = [found(r) for r in expect["requirements"] if r.get("bonus")]
    cited = [c for i in raw.issues for c in i.cited_chunk_ids] + \
            [c for lr in raw.legal_requirements for c in lr.cited_chunk_ids]
    return {
        "status": result.status.value == expect["status"],
        "type_acc_core": core <= resolved <= core | secondary,
        "type_acc_full": resolved == core | secondary,
        "forbidden": not (resolved & set(expect["types_forbidden"])),
        "branch_exp": bool(b),
        "branch_prod": bool(unresolved),
        "branch_ok": branch_ok,
        "branch_exact": branch_exact,
        "risk": set(expect["risk_required"]) <= risks and not (risks & set(expect["risk_forbidden"])),
        "req_recall": sum(required) / len(required) if required else 1.0,
        "req_bonus": (sum(bonus) / len(bonus)) if bonus else None,
        "oob_cite": sum(c not in input_ids for c in cited) / len(cited) if cited else 0.0,
        "insufficient": len(result.insufficient),
    }


COUNTERS = ("table_unmatched", "single_candidate_on_unknown_slot", "guard_dropped", "dropped_requirements",
            "dropped_risks", "added_risks", "dropped_topics", "merged_branch_issues", "party_overrides", "ad_guaranteed",
            "ad_guarantee_insufficient", "reuse_guaranteed", "reuse_guarantee_insufficient",
            "cross_border_guaranteed", "cross_border_guarantee_insufficient", "dropped_original_collection")


def gold_rel(path: Path) -> str:
    p = Path(path).resolve()
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(path)


def item_record(g: dict, run_i: int, result, rec, stats: dict, m: dict, latency_ms, model: str) -> dict:
    """One results row (shared with eval_e2e.py). `raw_output` = the model's JSON text (moved out of stats)."""
    stats = dict(stats)
    raw_output = stats.pop("content", None)
    return {"id": g["id"], "run": run_i, "metrics": m, "pass": passed(m), "stats": stats,
            "signature": signature(result),
            "decided_by_rule": sum(i.decided_by.value == "rule" for i in result.issues),
            "latency_ms": latency_ms, "cost_usd": cost_usd(model, stats["usage"]), "raw_output": raw_output,
            "raw": rec.raw.model_dump(mode="json", by_alias=True),
            "result": result.model_dump(mode="json", by_alias=True)}


def write_results(path: Path, header: dict, items: list[dict], summary: dict | None) -> None:
    """Write the results file; summary None = partial (rewritten after every item so a crash keeps paid calls)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**header, "partial": summary is None, "summary": summary, "items": items},
                               ensure_ascii=False, indent=1), encoding="utf-8")


def signature(result) -> list:
    """What must stay the same across runs: resolved types and branches (slot, value, type)."""
    return [sorted(i.type.value for i in result.issues if i.type is not None),
            sorted([k, str(v), b.type.value] for i in result.issues for b in i.branches for k, v in b.if_.items())]


PASS_KEYS = ("status", "type_acc_core", "forbidden", "branch_ok", "risk")


def passed(m: dict) -> bool:
    return all(m[k] for k in PASS_KEYS) and m["req_recall"] == 1.0 and m["oob_cite"] == 0.0


def summarize(items: list[dict]) -> dict:
    n = len(items)

    def mean(k):
        vals = [float(it["metrics"][k]) for it in items if it["metrics"][k] is not None]
        return round(sum(vals) / len(vals), 3) if vals else None
    out = {"n": n, "pass": sum(it["pass"] for it in items)}
    for k in ("type_acc_core", "type_acc_full", "forbidden", "branch_ok", "branch_exact", "risk", "status", "req_recall", "req_bonus"):
        out[k] = mean(k)
    out["branch_expected"] = sum(it["metrics"]["branch_exp"] for it in items)
    out["branch_produced"] = sum(it["metrics"]["branch_prod"] for it in items)
    out["oob_cite_rate"] = mean("oob_cite")
    out["insufficient"] = sum(it["metrics"]["insufficient"] for it in items)
    out["branch_resolved_by_code"] = sum(it["stats"].get("branch_resolved_by_code", 0) for it in items)
    for k in COUNTERS:
        out[k] = sum(it["stats"].get(k, 0) for it in items)
    out["decided_by_rule"] = sum(it["decided_by_rule"] for it in items)
    by_id: dict[str, list[dict]] = {}
    for it in items:
        by_id.setdefault(it["id"], []).append(it)
    out["runs"] = max((len(v) for v in by_id.values()), default=0)
    out["per_item"] = {i: {"pass_rate": round(sum(x["pass"] for x in v) / len(v), 3),
                           "branch_consistent": len({json.dumps(x["signature"]) for x in v}) == 1} for i, v in by_id.items()}
    out["items_pass_all_runs"] = sum(all(x["pass"] for x in v) for v in by_id.values())
    out["branch_consistency"] = round(sum(p["branch_consistent"] for p in out["per_item"].values()) / len(by_id), 3) \
        if by_id else None
    out["dropped"] = sum(sum(it["stats"].get("dropped", {}).values()) for it in items)
    out["prompt_tokens"] = sum(it["stats"]["usage"].get("prompt_tokens", 0) for it in items)
    out["completion_tokens"] = sum(it["stats"]["usage"].get("completion_tokens", 0) for it in items)
    lat = [it["latency_ms"] for it in items if it["latency_ms"] is not None]
    out["latency_ms_mean"] = round(sum(lat) / len(lat)) if lat else None
    costs = [it["cost_usd"] for it in items]
    out["cost_usd"] = round(sum(costs), 6) if all(c is not None for c in costs) else None
    return out


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    net = ap.add_mutually_exclusive_group()
    net.add_argument("--offline", dest="online", action="store_false", help="fail on a cache miss (default)")
    net.add_argument("--online", dest="online", action="store_true", help="allow paid LLM calls on a miss")
    ap.set_defaults(online=False)  # explicit: with a shared dest, store_false would make the default True
    ap.add_argument("--show-prompt", action="store_true", help="print the first item's messages; no call")
    ap.add_argument("--only", help="run one gold id")
    ap.add_argument("--version", choices=("v2", "v1.1"), default="v2", help="classifier version")
    ap.add_argument("--label", help="run label in the results file name (default: the classifier's PROMPT_VERSION)")
    ap.add_argument("--no-cache", action="store_true", help="call the API every time; never read/write the cache")
    ap.add_argument("--runs", type=int, default=1, help="repeat every item N times (stability; use with --no-cache)")
    ap.add_argument("--gold", type=Path, default=GOLD, help="gold jsonl (default data/eval/classify_gold.jsonl; "
                    "holdout: data/eval/classify_holdout.jsonl)")
    return ap


def make_repo():
    from kb.real.embedder import FakeEmbedder  # get_chunk only; the embedder is never used
    from kb.real.repository import PgRepository
    return PgRepository(os.environ["DATABASE_URL"], FakeEmbedder(int(os.environ.get("EMBED_DIM", "1536"))))


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.no_cache and not args.online:
        ap.error("--no-cache makes paid calls: add --online")
    cls = LLMClassifierV2 if args.version == "v2" else LLMClassifier
    label = args.label or cls.prompt_version  # e.g. classify-v2.1 (the env selector v2|v1.1 names the family)
    load_dotenv(ROOT / ".env", override=False)
    model = classify_model() if not args.show_prompt else os.environ.get("CLASSIFY_MODEL") or "(unset)"
    gold = [json.loads(ln) for ln in args.gold.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if args.only:
        gold = [g for g in gold if g["id"] == args.only]
    repo = make_repo()
    chat = CachedChat(CACHE, model, offline=not args.online, api_key=os.environ.get("OPENAI_API_KEY"),
                      use_cache=not args.no_cache, prompt_version=cls.prompt_version)
    clf = cls(chat, repo)
    reqs = [ClassifyRequest(query=g["query"], slots=g["slots"],
                            evidences_with_labels=[{"chunk_id": c} for c in g["evidence_ids"]]) for g in gold]
    if args.show_prompt:
        msgs = clf.messages(reqs[0])
        for m in msgs:
            print(f"----- {m['role']} ({len(m['content'])} chars)\n{m['content']}")
        schema = clf.output_schema(clf.evidence_views(reqs[0]))  # per call: citation enum = aliases shown
        print(f"----- schema {clf.schema_name} ({len(json.dumps(schema))} chars)\n"
              + json.dumps(schema, ensure_ascii=False, indent=1))
        return 0
    for g in gold:
        missing = [c for c in g["evidence_ids"] if repo.get_chunk(c) is None]
        if missing:
            raise SystemExit(f"{g['id']}: evidence ids not in the KB: {missing}")
    items = []
    stamp = datetime.now().strftime("%Y-%m-%dT%H%M%S")
    out = RESULTS / f"{stamp}_{label}_{model}.json"
    header = {"date": stamp[:10], "stamp": stamp, "label": label, "model": model, "prompt_version": cls.prompt_version,
              "runs": args.runs, "no_cache": args.no_cache, "gold": gold_rel(args.gold)}
    for run_i, (g, req) in ((r, x) for r in range(args.runs) for x in zip(gold, reqs)):
        rec = Recording(clf)
        result = service.classify(req, rec, repo)
        m = score(g["expect"], result, rec.raw, set(g["evidence_ids"]))
        stats = dict(clf.last_stats)
        items.append(item_record(g, run_i, result, rec, stats, m, chat.last_latency_ms, model))
        write_results(out, header, items, None)  # partial: a crash below keeps the paid calls
        print(f"[{run_i}] {g['id']:34} pass={passed(m)} " + " ".join(
            f"{k}={v if isinstance(v, bool | int) or v is None else round(v, 2)}" for k, v in m.items())
            + "".join(f" {k}={stats[k]}" for k in COUNTERS if stats.get(k))
            + f" resolved_by_code={stats.get('branch_resolved_by_code', 0)} tokens={stats['usage']}"
            f" latency_ms={chat.last_latency_ms}")
    summary = summarize(items)
    write_results(out, header, items, summary)
    print(f"summary {summary}  (LLM API calls: {chat.misses})  → {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
