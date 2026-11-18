"""lawService target=ppc JSON (개인정보보호위원회 결정문) → one record per decision.

Written against real responses (2026-11-18: 결정문일련번호 10991, 제2026-011-075호).
Response shape used (root "PpcService" → "의결서"): 안건번호, 안건명, 의결연월일 "2026.6.10.", 결정 "심의ㆍ의결",
  주문, 이유 (long, no line breaks; sections start with "Ⅰ. " "Ⅱ. " …), 결정요지 / 주요내용 / 배경 (often empty,
  or a header block repeating 안건번호·안건명·신청인), 신청인, 위원서명, 이의제기방법및기간, 별지.
Kept for chunks: 주문, 이유 (cut at the roman-numeral section marks), and 주요내용 / 배경 / 결정요지 when they hold
prose. Dropped: 신청인 (representative's name), 위원서명, 이의제기방법및기간, 별지, 기관명.
The text is the commission's published wording; only whitespace changes (tags removed, runs collapsed, a space
put back between sentences the API glued together). Size capping happens in the chunk stage.
"""
import html
import re

_ROMAN = "ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ"
_SECTION = re.compile(rf"(?=(?:^|(?<=[\s.다]))[{_ROMAN}]\.\s)")
_HEADER_BLOCK = re.compile(r"^\s*안건번호\s*:")
_GLUED = re.compile(r"(?<=[가-힣]\.)(?=[가-힣])")  # "…이다.인증 서명키는" → a space, so the chunker can cut at sentences
SUMMARY_FIELDS = ("주요내용", "배경", "결정요지")


def plain(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text or "")
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return _GLUED.sub(" ", " ".join(text.split()))


def iso_dotted(value: str | None) -> str | None:
    """'2026.6.10.' → '2026-06-10'."""
    parts = re.findall(r"\d+", value or "")
    return f"{parts[0]}-{int(parts[1]):02d}-{int(parts[2]):02d}" if len(parts) == 3 else None


def sections(reason: str) -> list[dict]:
    """이유 → [{label: 'Ⅰ' | None, text}] cut before each 'Ⅰ. ' mark (text before the first mark has label None)."""
    out = []
    for part in _SECTION.split(plain(reason)):
        part = part.strip()
        if part:
            out.append({"label": part[0] if part[0] in _ROMAN else None, "text": part})
    return out


def parse_decision(body: dict, *, doc_code: str, case_id: str) -> dict:
    d = body["PpcService"]["의결서"]
    summary = [{"field": f, "text": plain(d.get(f))} for f in SUMMARY_FIELDS
               if plain(d.get(f)) and not _HEADER_BLOCK.match(plain(d.get(f)))]
    return {
        "doc_code": doc_code,
        "kind": "decision",
        "case_id": case_id,
        "serial": d.get("결정문일련번호"),
        "case_number": plain(d.get("안건번호")),
        "case_name": plain(d.get("안건명")),
        "decision_type": plain(d.get("결정")),
        "decision_date": iso_dotted(d.get("의결연월일") or d.get("의결일자")),
        "order": plain(d.get("주문")),
        "summary": summary,
        "reasoning": sections(d.get("이유") or ""),
        "dropped_fields": sorted(k for k in ("신청인", "위원서명", "이의제기방법및기간", "별지") if plain(d.get(k))),
    }
