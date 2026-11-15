"""Shared helpers for the offline analyses (no API calls; DB optional).

Every script here reads existing files under data/eval/results/ (and the KB for article presence / chunk statistics),
prints a Markdown report to stdout and writes a JSON twin to data/eval/results/<stamp>_analysis-<name>.json.
"""
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
RESULTS = ROOT / "data/eval/results"
CHUNKS_DIR = ROOT / "data/chunks"
LAW_TYPES = ("law", "decree")  # eval_search.EVAL_TYPES: QA gold is scored on law + decree article keys only

# canonical QA-100 result files (the rows in docs/human/experiments.md / 08-evidence-index.md)
QA_FILES = {
    "baseline": RESULTS / "2026-11-11_baseline.json",
    "v2.1": RESULTS / "2026-11-11T234720_v2.1.json",
    "B": RESULTS / "2026-11-11_B.json",
    "C": RESULTS / "2026-11-11_C.json",
}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def items_by_id(res: dict) -> dict[str, dict]:
    return {it["id"]: it for it in res["items"]}


def article_of(key: str) -> str:
    from kb.domain import article_of as _a
    return _a(key)


def law_of(article: str) -> str:
    return article.split(":", 1)[0]


def database_url() -> str | None:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)
    return os.environ.get("DATABASE_URL")


def db_rows(sql: str, params: tuple = ()) -> list[dict] | None:
    """Rows from the KB, or None when no DATABASE_URL / DB is reachable (callers fall back to data/chunks)."""
    url = database_url()
    if not url:
        return None
    try:
        import psycopg
        from psycopg.rows import dict_row
        from kb.real.db_url import to_psycopg_url
        with psycopg.connect(to_psycopg_url(url), row_factory=dict_row, connect_timeout=5) as conn:
            return conn.execute(sql, params).fetchall()
    except Exception as e:  # noqa: BLE001 — offline fallback is the point
        print(f"(db unavailable: {type(e).__name__}: {e}; falling back to data/chunks)", file=sys.stderr)
        return None


def chunk_rows() -> tuple[str, list[dict]]:
    """(source, rows) with keys chunk_id, doc_code, source_type, article_key, text, status.

    status is the server's query-time status for as_of = today (kb/real/repository.py `_STATUSED`: repealed →
    superseded (document flag or a newer same-doc_code version in force) → pending → current). The chunk-level
    `is_superseded` flag is false for the backfilled PIPA 2025-10-02 version; the version ordering decides.
    """
    sql = """
    SELECT c.chunk_id, c.doc_code, c.source_type, c.article_key, c.text, CASE
        WHEN c.is_repealed OR d.is_repealed THEN 'repealed'
        WHEN c.is_superseded OR d.is_superseded OR EXISTS (
            SELECT 1 FROM kb.documents n
            WHERE n.doc_code = d.doc_code AND n.document_id <> d.document_id
              AND coalesce(n.effective_date, n.published_date) > coalesce(d.effective_date, d.published_date)
              AND coalesce(n.effective_date, n.published_date) <= current_date) THEN 'superseded'
        WHEN coalesce(c.effective_date, d.effective_date, d.published_date) > current_date THEN 'pending'
        ELSE 'current' END AS status
    FROM kb.chunks c JOIN kb.documents d USING (document_id)"""
    db = db_rows(sql)
    if db is not None:
        return "db", db
    # files: data/chunks/<DOC>.documents.jsonl lists the versions; the latest effective/published version is current
    out = []
    for f in sorted(CHUNKS_DIR.glob("*.jsonl")):
        if f.name.endswith(".documents.jsonl"):
            continue
        docs = {d["document_id"]: d for d in rows(f.with_name(f.stem + ".documents.jsonl"))} if f.with_name(f.stem + ".documents.jsonl").exists() else {}
        key = lambda d: str(d.get("effective_date") or d.get("published_date") or "")
        latest = max((d for d in docs.values() if key(d) <= datetime.now().date().isoformat()), key=key, default=None)
        for r in rows(f):
            d = docs.get(r.get("document_id"), {})
            if r.get("is_repealed") or d.get("is_repealed"):
                st = "repealed"
            elif r.get("is_superseded") or d.get("is_superseded") or (latest and d and d["document_id"] != latest["document_id"] and key(d) < key(latest)):
                st = "superseded"
            else:
                st = "current"
            out.append({"chunk_id": r.get("chunk_id"), "doc_code": r.get("doc_code", f.stem), "source_type": r.get("source_type"),
                        "article_key": r.get("article_key"), "text": r.get("text") or "", "status": st})
    return "files", out


def kb_articles(chunks: list[dict]) -> dict[str, set[str]]:
    """Article (조) keys present in the KB by status (as_of = today): current = what /search returns as current."""
    cur, sup, rep = set(), set(), set()
    for r in chunks:
        if r["source_type"] not in LAW_TYPES or not r["article_key"]:
            continue
        a = article_of(r["article_key"])
        if r["status"] == "superseded":
            sup.add(a)
        elif r["status"] == "repealed":
            rep.add(a)
        elif r["status"] == "current":
            cur.add(a)
    return {"current": cur, "superseded_only": sup - cur, "repealed_only": rep - cur}


def write_json(name: str, payload: dict) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%dT%H%M%S")
    path = RESULTS / f"{stamp}_analysis-{name}.json"
    path.write_text(json.dumps({"stamp": stamp, "analysis": name, **payload}, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def rel(p: Path) -> str:
    return str(p.relative_to(ROOT))


def pct(xs: list[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..100) on a sorted copy."""
    if not xs:
        return float("nan")
    s = sorted(xs)
    import math
    k = max(0, min(len(s) - 1, math.ceil(q / 100 * len(s)) - 1))
    return s[k]


def md_table(header: list[str], body: list[list]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in body]
    return "\n".join(out)
