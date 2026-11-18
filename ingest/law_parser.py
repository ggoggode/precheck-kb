"""lawService target=law JSON → one record per article. Written against real responses (data/raw/PIPA).

Response shape used (root "법령"):
  기본정보: 시행일자 "YYYYMMDD", 공포일자, 법령명_한글, 조문시행일자문자열 "YYYYMMDD:제32조의2제1항 단서,제75조제2항제15호"
  조문.조문단위[]: 조문여부 "전문" (편·장·절·관 heading) | "조문" (article)
    조문번호, 조문가지번호 (absent for non-branch), 조문제목, 조문내용 (header line, + body when no 항),
    조문참고자료 ("[본조신설 2023.3.14]"), 조문키 (7 digits, trace only — never used for selection)
    항: list[{항번호 "①", 항내용, 호[]}] | single object without 항번호/항내용 (only 호) | absent
      호[]: {호번호 "1.", 호가지번호?, 호내용, 목[]?: {목번호, 목내용}}
Rules (docs/human/decisions.md):
- article_key from (조문번호, 조문가지번호): (28, 8) → PIPA:28-8
- amended_date = latest date inside <개정 …>, <신설 …>, [본조신설 …], [전문개정 …], [제목개정 …] anywhere
  in the article; dates are YYYY.M.D, one or more, comma-separated
- deleted article ("제8조 삭제 <2020.2.4>") → is_repealed; deleted paragraph ("③ 삭제 <…>") → deleted
- 전문 headings → section_path ("제4장 개인정보의 처리 제한 > 제4절 개인정보의 국외 이전")
- 조문시행일자문자열 parts → pending_provisions on the matching article (the article stays current)
"""
import re
import unicodedata
from datetime import date
from typing import Any

from ingest.citations import article_key

_DATE = re.compile(r"(\d{4})\.\s?(\d{1,2})\.\s?(\d{1,2})")
_AMEND_MARKER = re.compile(r"<(?:개정|신설)\s+([^<>]*)>|\[(?:본조신설|전문개정|제목개정)\s+([^\[\]]*)\]")
_ANY_MARKER = re.compile(r"\s*(?:<[^<>]*\d{4}\.\d{1,2}\.\d{1,2}[^<>]*>|\[[^\[\]]*\d{4}\.\d{1,2}\.\d{1,2}[^\[\]]*\])")
_DELETED_ARTICLE = re.compile(r"^제\d+조(?:의\d+)?\s*삭제")
_DELETED_PARAGRAPH = re.compile(r"^\S+\s+삭제\s*<")
_HEADING = re.compile(r"^제\d+(?:의\d+)?(편|장|절|관)")
_LEVELS = ("편", "장", "절", "관")
_PENDING_GROUP = re.compile(r"(\d{8}):(.*?)(?=[\s;|/]*\d{8}:|$)")
_PENDING_PART = re.compile(r"^제(\d+)조(?:의(\d+))?(?:제(\d+)항)?")


def iso8(yyyymmdd: str) -> str:
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:8]}"


def _as_list(v: Any) -> list:
    return [] if v is None else v if isinstance(v, list) else [v]


def _text(v: Any) -> str:
    """Some leaf fields may come back as a list of strings."""
    if isinstance(v, list):
        return "\n".join(_text(x) for x in v)
    return "" if v is None else str(v)


def amended_date(texts: list[str]) -> str | None:
    found: list[date] = []
    for t in texts:
        for m in _AMEND_MARKER.finditer(t):
            for y, mo, d in _DATE.findall(m.group(1) or m.group(2)):
                found.append(date(int(y), int(mo), int(d)))
    return max(found).isoformat() if found else None


def paragraph_no(label: str | None) -> int | None:
    """'①' → 1. None for a single unnumbered paragraph."""
    if not label:
        return None
    try:
        return int(unicodedata.numeric(label.strip()[0]))
    except (TypeError, ValueError):
        return None


def parse_pending(spec: str | None) -> list[dict]:
    """'20270701:제32조의2제1항 단서,제75조제2항제15호' → [{part, effective_date, article, branch, paragraph}]."""
    out = []
    for when, parts in _PENDING_GROUP.findall(spec or ""):
        for part in (p.strip() for p in parts.split(",")):
            if not part:
                continue
            m = _PENDING_PART.match(part)
            out.append({
                "part": part,
                "effective_date": iso8(when),
                "article": m.group(1) if m else None,
                "branch": m.group(2) if m else None,
                "paragraph": int(m.group(3)) if m and m.group(3) else None,
            })
    return out


def normalize_paragraphs(unit: dict) -> list[dict]:
    """항 as list / single object / absent → [{no, label, text, deleted}] (text includes 호·목 lines)."""
    paras = []
    for p in _as_list(unit.get("항")):
        lines = [_text(p.get("항내용")).strip()] if p.get("항내용") else []
        for item in _as_list(p.get("호")):
            lines.append(_text(item.get("호내용")).strip())
            lines.extend(_text(m.get("목내용")).strip() for m in _as_list(item.get("목")))
        label = p.get("항번호") or None
        text = "\n".join(line for line in lines if line)
        paras.append({
            "no": paragraph_no(label),
            "label": label,
            "text": text,
            "deleted": bool(_DELETED_PARAGRAPH.match(_text(p.get("항내용")).strip())),
        })
    return paras


def clean_heading(text: str) -> str:
    return " ".join(_ANY_MARKER.sub("", text).split())


def _selected(no: str, branch: str | None, repealed: bool, select: dict | None) -> bool:
    if not select:
        return True
    if select.get("skip_deleted") and repealed:
        return False
    if "articles" in select:  # explicit list of "조[-가지]" keys, e.g. ["61", "62-2"]
        return (f"{no}-{branch}" if branch else str(no)) in {str(a) for a in select["articles"]}
    if "article" in select and no != str(select["article"]):
        return False
    if branch and select.get("branches", "all") != "all":
        return False
    return True


def parse_law(body: dict, *, doc_code: str, select: dict | None = None) -> list[dict]:
    law = body["법령"]
    info = law["기본정보"]
    effective = iso8(info["시행일자"])
    pending = parse_pending(info.get("조문시행일자문자열"))
    headings: dict[str, str] = {}
    records = []
    for unit in _as_list(law["조문"]["조문단위"]):
        header = _text(unit.get("조문내용")).strip()
        if unit.get("조문여부") == "전문":
            m = _HEADING.match(header)
            if m:
                level = _LEVELS.index(m.group(1))
                headings = {k: v for k, v in headings.items() if _LEVELS.index(k) < level}
                headings[m.group(1)] = clean_heading(header)
            continue
        no, branch = unit["조문번호"], unit.get("조문가지번호") or None
        repealed = bool(_DELETED_ARTICLE.match(header))
        if not _selected(no, branch, repealed, select):
            continue
        paragraphs = normalize_paragraphs(unit)
        note = _text(unit.get("조문참고자료")).strip()
        text = "\n".join(t for t in [header, *(p["text"] for p in paragraphs), note] if t)
        records.append({
            "doc_code": doc_code,
            "kind": "article",
            "law_title": info.get("법령명_한글"),
            "version": effective,
            "effective_date": effective,
            "promulgated_date": iso8(info["공포일자"]) if info.get("공포일자") else None,
            "article_no": no,
            "branch_no": branch,
            "article_key": article_key(doc_code, no, branch),
            "article": f"제{no}조" + (f"의{branch}" if branch else ""),
            "title": unit.get("조문제목"),
            "section_path": " > ".join(headings[k] for k in _LEVELS if k in headings) or None,
            "is_repealed": repealed,
            "amended_date": amended_date([text]),
            "text": text,
            "paragraphs": paragraphs,
            "pending_provisions": [
                {"part": p["part"], "effective_date": p["effective_date"], "paragraph": p["paragraph"]}
                for p in pending if p["article"] == no and p["branch"] == branch
            ],
            "unit_key": unit.get("조문키"),
        })
    return records


def unmatched_pending(body: dict, records: list[dict]) -> list[str]:
    """Pending parts that matched no parsed article (reported, never silently dropped)."""
    matched = {p["part"] for r in records for p in r["pending_provisions"]}
    return [p["part"] for p in parse_pending(body["법령"]["기본정보"].get("조문시행일자문자열"))
            if p["part"] not in matched]
