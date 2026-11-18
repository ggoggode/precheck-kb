"""lawService target=admrul JSON (행정규칙: 고시·훈령·예규) → one record per article, same shape as law_parser.

Written against real responses (2026-11-18: 표준 개인정보 보호지침, 행정규칙일련번호 2100000257592).
Response shape used (root "AdmRulService"):
  행정규칙기본정보: 행정규칙명, 시행일자 "YYYYMMDD", 발령일자, 발령번호, 행정규칙종류 "고시", 조문형식여부 "Y"
  조문내용: list[str] (or one str) — a heading ("제1장 총칙", "제1절 …") or one whole article on a single line with
    no line breaks: "제4조(제목) ① …② …" / "제2조(정의) … 같다.1. …2. …"
  별표 / 부칙 / 첨부파일 / 제개정이유: not chunked (별표 are tables/forms; counted in the parse stats note)
Differences from target=law: no 항/호 structure and no 조문번호 fields, so the article number, title, paragraphs
(①②…) and items (1. 2. …) are cut out of the line. Paragraphs and items are split only at the NEXT expected
label in sequence (① then ② …; "1. " then "2. " …), so "제1항" or a date inside the text never starts a split.
"""
import re

from ingest.citations import article_key
from ingest.law_parser import _HEADING, _LEVELS, _as_list, amended_date, clean_heading, iso8

_ARTICLE = re.compile(r"^제\s*(\d+)\s*조(?:\s*의\s*(\d+))?\s*(?:\(([^)]*)\))?\s*")
_DELETED = re.compile(r"^제\s*\d+\s*조(?:\s*의\s*\d+)?\s*삭제")
_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"


def split_sequential(text: str, labels) -> list[str]:
    """Cut `text` before each label found in order. No first label → [text]."""
    cuts, pos = [], 0
    for label in labels:
        i = text.find(label, pos)
        while i > 0 and text[i - 1].isdigit():  # "11. " is not item "1. "
            i = text.find(label, i + 1)
        if i < 0:
            break
        cuts.append(i)
        pos = i + len(label)
    if not cuts:
        return [text]
    parts = [text[:cuts[0]]] + [text[a:b] for a, b in zip(cuts, [*cuts[1:], len(text)])]
    return [p.strip() for p in parts if p.strip()]


def with_items(text: str) -> str:
    """'… 같다.1. a2. b' → '… 같다.\\n1. a\\n2. b' (호 on their own lines, like law_parser output)."""
    return "\n".join(split_sequential(text, (f"{n}. " for n in range(1, 100))))


def parse_article(line: str) -> dict | None:
    """One 조문내용 line → {no, branch, title, header, paragraphs} or None when it is not an article."""
    line = " ".join(line.split())
    m = _ARTICLE.match(line)
    if not m:
        return None
    no, branch, title = m.group(1), m.group(2), m.group(3)
    head = f"제{no}조" + (f"의{branch}" if branch else "") + (f"({title})" if title else "")
    body = line[m.end():].strip()
    pieces = split_sequential(body, _CIRCLED) if body.startswith("①") else []
    if len(pieces) < 2:  # no 항: the sentence stays on the header line, 호 become one unnumbered paragraph
        first, *items = with_items(f"{head} {body}".strip()).split("\n")
        rest = [{"no": None, "label": None, "text": "\n".join(items), "deleted": False}] if items else []
        return {"no": no, "branch": branch, "title": title, "header": first, "paragraphs": rest}
    paragraphs = [{"no": i, "label": p[0], "text": with_items(p), "deleted": bool(re.match(r"^\S\s*삭제", p))}
                  for i, p in enumerate(pieces, 1)]
    return {"no": no, "branch": branch, "title": title, "header": head, "paragraphs": paragraphs}


def parse_admrul(body: dict, *, doc_code: str, select: dict | None = None) -> list[dict]:
    rule = body["AdmRulService"]
    info = rule["행정규칙기본정보"]
    effective = iso8(info["시행일자"])
    lines = rule.get("조문내용")
    lines = [lines] if isinstance(lines, str) else _as_list(lines)
    wanted = {str(a) for a in (select or {}).get("articles", [])}
    headings: dict[str, str] = {}
    records = []
    for raw in lines:
        line = " ".join(str(raw).split())
        m = _HEADING.match(line)
        if m and not _ARTICLE.match(line):
            level = _LEVELS.index(m.group(1))
            headings = {k: v for k, v in headings.items() if _LEVELS.index(k) < level}
            headings[m.group(1)] = clean_heading(line)
            continue
        art = parse_article(line)
        if not art:
            continue
        key = f"{art['no']}-{art['branch']}" if art["branch"] else art["no"]
        if wanted and key not in wanted:
            continue
        text = "\n".join([art["header"], *(p["text"] for p in art["paragraphs"])])
        records.append({
            "doc_code": doc_code,
            "kind": "article",
            "law_title": info.get("행정규칙명"),
            "version": effective,
            "effective_date": effective,
            "promulgated_date": iso8(info["발령일자"]) if info.get("발령일자") else None,
            "article_no": art["no"],
            "branch_no": art["branch"],
            "article_key": article_key(doc_code, art["no"], art["branch"]),
            "article": f"제{art['no']}조" + (f"의{art['branch']}" if art["branch"] else ""),
            "title": art["title"],
            "section_path": " > ".join(headings[k] for k in _LEVELS if k in headings) or None,
            "is_repealed": bool(_DELETED.match(line)),
            "amended_date": amended_date([text]),
            "text": text,
            "paragraphs": art["paragraphs"],
            "pending_provisions": [],
            "unit_key": None,
        })
    return records


def appendix_count(body: dict) -> int:
    return len(_as_list((body["AdmRulService"].get("별표") or {}).get("별표단위")))
