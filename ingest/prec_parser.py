"""lawService target=prec JSON → one record per case. Written against data/raw/PREC/2016do13263.json.

Response shape used (root "PrecService"): 사건번호, 사건명, 선고일자 "YYYYMMDD", 법원명, 판결유형,
  판시사항 / 판결요지 ("<br/>[1] …<br/><br/>[2] …"), 참조조문, 판례내용 (HTML-ish, "<br/>" lines,
  sections 【피 고 인】【상 고 인】【변 호 인】【원심판결】【주    문】【이    유】, spaces inside 【】 vary).
Kept for chunks: 판시사항 and 판결요지 items (split on [n]) and 이유 paragraphs. Party/lawyer/원심/주문
sections and the closing 대법관 signature line are dropped. Size capping happens in the chunk stage.
"""
import html
import re
from collections.abc import Mapping

from ingest.citations import parse_reference_list
from ingest.law_parser import iso8

_SECTION = re.compile(r"【([^】]*)】")
_ITEM = re.compile(r"\[(\d+)\]")
_SIGNATURE = re.compile(r"^(?:대법관|대법원장|판사|재판장)\s")
KEEP_SECTION = "이유"


def plain(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text or "")
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return "\n".join(" ".join(line.split()) for line in text.splitlines()).strip()


def split_items(text: str) -> list[dict]:
    """'[1] a [2] b' → [{n: 1, text: a}, {n: 2, text: b}]; no markers → one item n=1."""
    text = plain(text)
    if not text:
        return []
    marks = list(_ITEM.finditer(text))
    if not marks:
        return [{"n": 1, "text": " ".join(text.split())}]
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append({"n": int(m.group(1)), "text": " ".join(text[m.end():end].split())})
    return [o for o in out if o["text"]]


def body_sections(body: str) -> dict[str, str]:
    """판례내용 → {normalized section name: text}. Names have inner spaces removed: 【이    유】 → 이유."""
    parts = _SECTION.split(body or "")
    return {"".join(parts[i].split()): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def reasoning_paragraphs(section_text: str) -> list[str]:
    lines = [line for line in plain(section_text).split("\n") if line]
    while lines and _SIGNATURE.match(lines[-1]):
        lines.pop()
    return lines


def parse_prec(body: dict, *, doc_code: str, case_id: str, law_codes: Mapping[str, str]) -> dict:
    p = body["PrecService"]
    cited, cited_old = parse_reference_list(p.get("참조조문", ""), law_codes)
    sections = body_sections(p.get("판례내용", ""))
    return {
        "doc_code": doc_code,
        "kind": "case",
        "case_id": case_id,
        "case_number": p.get("사건번호"),
        "case_name": p.get("사건명"),
        "court": p.get("법원명"),
        "decision_date": iso8(p["선고일자"]) if p.get("선고일자") else None,
        "holdings": split_items(p.get("판시사항", "")),
        "summary": split_items(p.get("판결요지", "")),
        "reasoning": reasoning_paragraphs(sections.get(KEEP_SECTION, "")),
        "dropped_sections": sorted(k for k in sections if k != KEEP_SECTION),
        "cited_articles": cited,
        "cited_articles_old": cited_old,
    }
