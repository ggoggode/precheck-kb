"""Build the search eval set from the QA contents pages (번호 / 질의 / § 조항 / 쪽).

Two files:
  data/eval/qa_gold_keys.jsonl  {"id", "gold_article_keys", "source"} — no question text, source = item number,
                                page, § refs (no title); committed. The gold.
  data/eval/qa_gold.jsonl       keys + "question" from the PDF — quotes the PDF (무단전재 금지); gitignored.
qa_gold.jsonl = keys file (gold, order) + questions read from the PDF contents. If the keys file is missing,
or with --write-keys, keys are derived from the contents § refs and the keys file is (re)written.
A keys/contents mismatch is reported (exit 1) unless --write-keys.

Each contents item → {"id": "QA:{n:03d}", "question", "gold_article_keys", "source"}.
gold_article_keys are article-level (조): "§17" → PIPA:17, "§39의3" → PIPA:39-3 (kb article_key form).
A § ref may carry a law name ("정보통신망법 §50", "시행령 §9"); names/aliases resolve through LAW_ALIASES and a
bare § means the 모음집's own law, 개인정보 보호법 (보호법). Items with no refs are skipped and counted.
A smoke item (the target query) is appended last.

usage: .venv/bin/python scripts/build_qa_gold.py [--pdf data/raw/QA/v2025-12.pdf] [--write-keys]
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ingest import manifest, pdf_parser  # noqa: E402

DEFAULT_LAW = "PIPA"
LAW_ALIASES = {
    "개인정보 보호법": "PIPA", "개인정보보호법": "PIPA", "보호법": "PIPA", "법": "PIPA",
    "개인정보 보호법 시행령": "PIPA_DECREE", "보호법 시행령": "PIPA_DECREE", "시행령": "PIPA_DECREE", "영": "PIPA_DECREE",
    "정보통신망법": "NETWORK_ACT", "망법": "NETWORK_ACT",
    "정보통신망 이용촉진 및 정보보호 등에 관한 법률": "NETWORK_ACT",
}
# optional law name, then §N or §N의M (the name, if any, sticks to the § that follows it)
REF = re.compile(r"(?:(?P<law>[가-힣][가-힣 ]*?)\s*)?§\s*(?P<no>\d+)(?:\s*의\s*(?P<branch>\d+))?")

KEYS_PATH = ROOT / "data/eval/qa_gold_keys.jsonl"
GOLD_PATH = ROOT / "data/eval/qa_gold.jsonl"
KEY_FIELDS = ("id", "gold_article_keys", "source")
# our own target query (not from the PDF), so its question lives here
SMOKE = {"id": "SMOKE:001", "question": "경품 이벤트 응모자 정보를 제휴 카드사에 넘겨도 되나",
         "gold_article_keys": ["PIPA:17", "PIPA:22", "PIPA:26", "NETWORK_ACT:50"], "source": "smoke"}


def resolve_law(name: str | None) -> str:
    if not name or not name.strip():
        return DEFAULT_LAW
    key = " ".join(name.split())
    if key not in LAW_ALIASES:
        raise ValueError(f"unknown law name in § ref: {name!r} (add it to LAW_ALIASES)")
    return LAW_ALIASES[key]


def article_keys(refs: str) -> list[str]:
    """'§17, §22의2' → ['PIPA:17', 'PIPA:22-2'] (dedup, first-seen order)."""
    out: list[str] = []
    for m in REF.finditer(refs):
        key = f"{resolve_law(m.group('law'))}:{m.group('no')}" + (f"-{m.group('branch')}" if m.group("branch") else "")
        if key not in out:
            out.append(key)
    return out


def contents_items(pdf: Path, src: manifest.Source, defaults: dict) -> list[dict]:
    cfg = src.raw["parse"]
    cc = cfg["contents"]
    raw, _ = pdf_parser.load_pdf(pdf, cfg)
    pages = pdf_parser.page_numbers(cc["pages"], len(raw))
    text = pdf_parser.strip_chars("\n".join(raw[n - 1].text for n in pages), defaults.get("strip_chars", []))
    text = "\n".join(ln.rstrip() for ln in text.split("\n"))
    new = re.compile(cc["new_marker"]) if cc.get("new_marker") else None
    items = []
    for m in re.finditer(cc["item"], text, re.M):
        q = " ".join(pdf_parser.paragraphs(m.group("question").split("\n")))
        items.append({"n": int(m.group("n")), "question": new.sub("", q) if new else q,
                      "refs": " ".join(m.group("articles").split()), "page": int(m.group("page"))})
    return items


def build(pdf: Path, src: manifest.Source, defaults: dict) -> tuple[list[dict], dict]:
    rows, skipped, n_refs = [], [], 0
    for it in contents_items(pdf, src, defaults):
        keys = article_keys(it["refs"])
        n_refs += len(REF.findall(it["refs"]))
        if not keys:
            skipped.append(it["n"])
            continue
        rows.append({"id": f"QA:{it['n']:03d}", "question": it["question"], "gold_article_keys": keys,
                     "source": f"목차 {it['n']}번 (본문 {it['page']}쪽, {it['refs']})"})
    stats = {"items": len(rows) + len(skipped), "kept": len(rows), "skipped_no_refs": skipped, "refs": n_refs}
    return rows + [SMOKE], stats


def _rel(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def keys_only(rows: list[dict]) -> list[dict]:
    return [{k: r[k] for k in KEY_FIELDS} for r in rows]


def merge(keys: list[dict], from_pdf: list[dict], title: str) -> tuple[list[dict], list[str]]:
    """Gold rows in keys-file order: keys file fields + question from the PDF (smoke: SMOKE["question"]).
    The keys file's source has no title (item number, page, § refs); qa_gold.jsonl prefixes the PDF title.
    Returns (rows, problems): ids missing from the PDF and gold keys that differ from the contents refs."""
    pdf = {r["id"]: r for r in from_pdf}
    rows, problems = [], []
    for k in keys:
        if k["id"] == SMOKE["id"]:
            rows.append({"id": k["id"], "question": SMOKE["question"],
                         "gold_article_keys": k["gold_article_keys"], "source": k["source"]})
            continue
        if k["id"] not in pdf:
            problems.append(f"{k['id']}: not in the PDF contents")
            continue
        if k["gold_article_keys"] != pdf[k["id"]]["gold_article_keys"]:
            problems.append(f"{k['id']}: keys {k['gold_article_keys']} != contents {pdf[k['id']]['gold_article_keys']}")
        rows.append({"id": k["id"], "question": pdf[k["id"]]["question"],
                     "gold_article_keys": k["gold_article_keys"], "source": f"{title} {k['source']}"})
    problems += [f"{i}: in the PDF contents but not in the keys file" for i in sorted(set(pdf) - {k["id"] for k in keys})]
    return rows, problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", type=Path)
    ap.add_argument("--keys", type=Path, default=KEYS_PATH)
    ap.add_argument("--out", type=Path, default=GOLD_PATH)
    ap.add_argument("--write-keys", action="store_true", help="(re)derive the keys file from the contents")
    args = ap.parse_args(argv)
    m = manifest.load(ROOT / "data/sources.yaml")
    [src] = m.select(doc="QA")
    pdf = args.pdf or ROOT / src.acquisition["save_path"]
    from_pdf, stats = build(pdf, src, m.defaults.get("pdf", {}))
    print(f"contents: {stats['kept']} QA items, refs {stats['refs']}, "
          f"skipped (no refs) {len(stats['skipped_no_refs'])} {stats['skipped_no_refs']}")
    if args.write_keys or not args.keys.exists():
        write_jsonl(args.keys, keys_only(from_pdf))
        print(f"wrote {_rel(args.keys)} ({len(from_pdf)} rows, no question text)")
    rows, problems = merge(read_jsonl(args.keys), from_pdf, src.title)
    for msg in problems:
        print(f"MISMATCH {msg}")
    write_jsonl(args.out, rows)
    print(f"wrote {_rel(args.out)} ({len(rows)} rows, gitignored: quotes the PDF)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
