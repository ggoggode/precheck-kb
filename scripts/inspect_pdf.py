"""Inspect PDFs before writing parse: regexes for data/sources.yaml.

    python scripts/inspect_pdf.py                       # every manual_download PDF in the manifest
    python scripts/inspect_pdf.py data/raw/QA/v2025-12.pdf --pages 8 --start 20
    python scripts/inspect_pdf.py FILE --grep '^Q\\s*\\d+' # count + sample regex matches (multiline, per page)

Prints: page count, text density (scanned pages have ~0 chars), TOC, repeated lines (on >50% of pages,
digits normalized → header/footer candidates), and the text of the selected pages.
"""
import argparse
import re
import sys
from collections import Counter
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ingest import manifest  # noqa: E402

REPEAT_RATIO = 0.5


def norm(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(line.split()))


def repeated_lines(doc: pymupdf.Document) -> list[tuple[str, int]]:
    counts: Counter[str] = Counter()
    for page in doc:
        counts.update({norm(line) for line in page.get_text().splitlines() if line.strip()})
    limit = REPEAT_RATIO * len(doc)
    return [(line, n) for line, n in counts.most_common() if n > limit]


def inspect(path: Path, pages: int, start: int, grep: str | None, toc_limit: int) -> None:
    doc = pymupdf.open(path)
    chars = [len(p.get_text().strip()) for p in doc]
    print(f"\n######## {path}  pages={len(doc)}  metadata={ {k: v for k, v in doc.metadata.items() if v} }")
    low = [i + 1 for i, c in enumerate(chars) if c < 50]
    print(f"text chars/page: min={min(chars)} median={sorted(chars)[len(chars) // 2]} max={max(chars)}; "
          f"pages with <50 chars: {len(low)} {low[:20]}")
    if grep:
        rx = re.compile(grep, re.M)
        hits = [(i + 1, m.group(0)) for i, p in enumerate(doc) for m in rx.finditer(p.get_text())]
        print(f"--grep {grep!r}: {len(hits)} matches on {len({h[0] for h in hits})} pages")
        for page_no, text in hits[:40]:
            print(f"  p{page_no}: {text[:120]!r}")
        return
    toc = doc.get_toc()
    print(f"--- TOC ({len(toc)} entries; level, title, page)")
    for level, title, page in toc[:toc_limit]:
        print(f"  {'  ' * (level - 1)}L{level} {title!r} p{page}")
    print("--- repeated lines (>50% of pages)")
    for line, n in repeated_lines(doc)[:30]:
        print(f"  {n:4}x {line!r}")
    for i in range(start - 1, min(start - 1 + pages, len(doc))):
        print(f"--- page {i + 1}")
        print(doc[i].get_text())


def manifest_pdfs() -> list[Path]:
    present = []
    for s in manifest.load().select(method="manual_download"):
        save = s.acquisition.get("save_path", "")
        if not save.endswith(".pdf"):
            continue
        if "{" in save:
            candidates = sorted(Path(save).parent.glob("*.pdf"))
            print(f"{s.doc_code}: save_path {save} has a placeholder; found {[str(c) for c in candidates]}")
            present += candidates
        elif Path(save).exists():
            present.append(Path(save))
        else:
            print(f"{s.doc_code}: missing {save} (download from {s.acquisition.get('landing_url')}) — skipped")
    return present


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", type=Path)
    ap.add_argument("--pages", type=int, default=5, help="pages of text to dump (default 5)")
    ap.add_argument("--start", type=int, default=1, help="first page to dump, 1-based")
    ap.add_argument("--grep", help="regex to count across all pages instead of dumping")
    ap.add_argument("--toc-limit", type=int, default=200)
    args = ap.parse_args()
    for path in args.paths or manifest_pdfs():
        inspect(path, args.pages, args.start, args.grep, args.toc_limit)


if __name__ == "__main__":
    main()
