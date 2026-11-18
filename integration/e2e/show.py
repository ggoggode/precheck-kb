"""Print a compact view of one run's saved responses."""
import json
import os
import sys
from pathlib import Path

# default: where drive.py writes; PRECHECK_E2E_RESULTS=data/eval/results/<stamp>_e2e-scenario-parts123 shows a saved run
OUT = Path(os.environ.get("PRECHECK_E2E_RESULTS")
           or Path(os.environ.get("PRECHECK_E2E_DIR") or Path.home() / ".cache" / "precheck-e2e") / "results")


def short(s, n=110):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n] + "…"


def show(name, full=False):
    d = OUT / name
    trace = json.loads((d / "trace.json").read_text())
    print(f"\n{'=' * 100}\n{name}  expect={trace['expect']}\nQ: {trace['message']}")
    for f in sorted(p for p in d.glob("[0-9]*.json")):
        rec = json.loads(f.read_text())
        r = rec["response"]
        print(f"\n--- {f.stem}  http={rec['http']}  {rec['seconds']}s  type={r.get('type')}")
        if "answers" in rec["sent"]:
            print("   sent answers:", json.dumps(rec["sent"]["answers"], ensure_ascii=False))
        if rec["http"] != 200:
            print("   ERROR BODY:", short(json.dumps(r, ensure_ascii=False), 600))
            continue
        slots = r.get("slots") or {}
        print("   slots:", json.dumps({k: v for k, v in slots.items() if v not in (None, [])}, ensure_ascii=False))
        if r.get("type") == "question":
            for q in r["questions"]:
                print(f"   ASK [{q['slot']}] {q['text']}")
            continue
        lab = r.get("labeled") or []
        by = {}
        for e in lab:
            by.setdefault(e["source_type"], []).append(e["chunk_id"].split("@")[0])
        print(f"   evidences: {len(lab)}  " + "  ".join(f"{k}={len(v)}" for k, v in by.items()))
        for k in ("law", "decree", "notice"):
            if k in by:
                print(f"     {k}: {by[k]}")
        warn = [(e["chunk_id"].split('@')[0], e["warnings"]) for e in lab if e.get("warnings")]
        if warn:
            print(f"   label warnings: {len(warn)} e.g. {short(warn[0], 160)}")
        c = r.get("classify_result") or {}
        print(f"   classify: status={c.get('status')} risk_factors={c.get('risk_factors')} "
              f"requirements={len(c.get('legal_requirements') or [])} insufficient={len(c.get('insufficient') or [])}")
        for i in c.get("issues") or []:
            br = [f"{b.get('if')}→{b.get('type')}" for b in i.get("branches") or []]
            print(f"     issue type={i.get('type')} decided_by={i.get('decided_by')} cited={[x.split('@')[0] for x in i.get('cited_chunk_ids') or []]}"
                  + (f" branches={br}" if br else ""))
            print(f"        reason: {short(i.get('reason'), 200)}")
        for i in c.get("insufficient") or []:
            print(f"     insufficient: {short(json.dumps(i, ensure_ascii=False), 220)}")
        if full:
            for q in c.get("legal_requirements") or []:
                print(f"     req party={q.get('party')} code={q.get('code')} strength={q.get('strength')} cited={[x.split('@')[0] for x in q.get('cited_chunk_ids') or []]} {short(q.get('text'), 120)}")
        v = r.get("verdict") or {}
        if not v:
            print("   verdict: (none)  review_status=", r.get("review_status"))
            continue
        print(f"   part3: type={v.get('type')} verdict={v.get('verdict')} internal_enabled={v.get('internal_enabled')}")
        if v.get("type") == "need_info":
            print(f"     need_info missing={v.get('missing')} question={v.get('question')}")
        for p in v.get("per_issue") or []:
            print(f"     per_issue [{p['issue']}] {p['verdict']} evidence_ids={[x.split('@')[0] for x in p['evidence_ids']]}")
            print(f"        internal={json.dumps(p['internal'], ensure_ascii=False)}")
            print(f"        reason: {short(p['reason'], 200)}")
        for a in v.get("actions") or []:
            print(f"     action {a['step']}. {short(a['text'], 110)}  evidence={[x.split('@')[0] for x in a['evidence_ids']]}")
        docs = v.get("documents") or {}
        print("     documents:", {k: (len(x) if x else None) for k, x in docs.items()})
        if v.get("branches"):
            for b in v["branches"]:
                print(f"     branch: {short(json.dumps(b, ensure_ascii=False), 240)}")
        if v.get("missing"):
            print("     missing:", v["missing"])
        for l in v.get("lookups") or []:
            print(f"     lookup {l['function']}({json.dumps(l['args'], ensure_ascii=False)}) found={l['found']}")
        for w in v.get("warnings") or []:
            print(f"     warning: {short(w, 230)}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--full"]
    for n in args:
        show(n, "--full" in sys.argv)
