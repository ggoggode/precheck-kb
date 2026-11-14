"""pdf_parser on synthetic page texts (no real guide text: the guides are 무단전재 금지). Only the spread-split test
builds a tiny PDF with pymupdf. Regexes mirror the shapes in data/sources.yaml `parse:` blocks."""
import json
from pathlib import Path

import pytest

from ingest import chunk, manifest, pdf_parser
from ingest.pdf_parser import Page

DEFAULTS = {"strip_chars": ["‌"], "join_wrapped_lines": "trailing_space", "drop_repeated_ratio": 0.5}


# ---------------------------------------------------------------- cleaning: header/footer, drop/keep, short pages
def test_clean_pages_drops_repeated_headers_and_configured_lines_but_keeps_protected():
    def body(n):  # distinct per page (identical body lines would count as repeated headers too)
        return f"{'가나다라마바사아자차'[n]} 본문 문장 하나가 여기에 길게 이어진다. " * 3
    pages = [Page(str(n), f"SYNTH 안내서  {n}\nQ {n}\n{body(n)}\n- 머리말 -\n") for n in range(1, 5)]
    pages.append(Page("5", f"그림 설명\n{body(5)}\n"))  # no header on this page
    cfg = {"drop_lines": [r"^- 머리말 -$"], "keep_lines": [r"^Q \d+$"]}
    out, stats = pdf_parser.clean_pages(pages, cfg, DEFAULTS)
    assert [p.label for p in out] == ["1", "2", "3", "4", "5"]
    assert stats["repeated_lines_dropped"] == ["Q #", "SYNTH 안내서 #"]  # digits normalised; "Q n" is repeated too but kept
    assert all("SYNTH" not in p.text and "머리말" not in p.text for p in out)
    assert all(f"Q {n}" in p.text for n, p in enumerate(out[:4], 1)), "keep_lines protects lines repeated on >50% of pages"


def test_clean_pages_skips_short_and_divider_pages_and_strips_chars():
    long = "충분히 긴 본문 문장이다. " * 5
    pages = [Page("1", "표지\n"), Page("2", f"제목\n(부제)\nⅠ\n"), Page("3", "zero‌width " + long)]
    cfg = {"divider_page": r"^(?:[^\n]+\n(?:\([^\n]+\)\n)?[ⅠⅡⅢ]\n)+$"}
    out, stats = pdf_parser.clean_pages(pages, cfg, DEFAULTS)
    assert stats["pages_skipped"] == ["1", "2"]
    assert [p.label for p in out] == ["3"] and out[0].text.startswith("zerowidth ")


def test_paragraphs_join_wrapped_lines_and_break_on_bullets_sentences_short_lines():
    wrap1 = "첫 문장이 줄 끝의 공백과 함께 다음 줄로 넘어가서 "   # ≥ 25 chars, trailing space → joined with " "
    wrap2 = "이어진다. "                                        # ends the sentence → next line starts a paragraph
    wrap3 = "다음 단락은 단어 중간에서 줄이 바뀌어 그대로 붙"       # ≥ 25 chars, no trailing space → joined with ""
    lines = [wrap1, wrap2, "① 번호 항목", "짧은 제목", wrap3, "는다."]
    assert pdf_parser.paragraphs(lines) == ["첫 문장이 줄 끝의 공백과 함께 다음 줄로 넘어가서 이어진다.", "① 번호 항목", "짧은 제목",
                                            "다음 단락은 단어 중간에서 줄이 바뀌어 그대로 붙는다."]
    assert pdf_parser.paragraphs(["짧은 줄", "다음 줄"]) == ["짧은 줄", "다음 줄"], "a short line (< 25 chars) never continues"
    # join="space": wrapped lines always get a space
    long_no_space = "가나다라마바사아자차카타파하가나다라마바사아자차카타파하"  # ≥ 25 chars, no trailing space
    assert pdf_parser.paragraphs([long_no_space, "이어짐"], join="space") == [long_no_space + " 이어짐"]
    assert pdf_parser.paragraphs([long_no_space, "이어짐"]) == [long_no_space + "이어짐"], "trailing_space mode: no space inside a wrapped word"


def test_page_numbers_spec():
    assert pdf_parser.page_numbers("3-5,9", 10) == [3, 4, 5, 9]
    assert pdf_parser.page_numbers(None, 3) == [1, 2, 3]
    assert pdf_parser.page_numbers("8-12", 10) == [8, 9, 10]


# ---------------------------------------------------------------- spread split (needs a PDF: built here, synthetic)
def test_load_pdf_splits_landscape_spread_into_left_and_right(tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    page = doc.new_page(width=800, height=400)  # landscape = spread
    page.insert_text((40, 60), "LEFT HALF TEXT", fontsize=12)
    page.insert_text((440, 60), "RIGHT HALF TEXT", fontsize=12)
    portrait = doc.new_page(width=400, height=800)
    portrait.insert_text((40, 60), "PORTRAIT TEXT", fontsize=12)
    path = tmp_path / "spread.pdf"
    doc.save(path)
    raw, body = pdf_parser.load_pdf(path, {"spread": True})
    assert [p.label for p in raw] == ["1", "2"] and "LEFT HALF" in raw[0].text and "RIGHT HALF" in raw[0].text
    assert [p.label for p in body] == ["1L", "1R", "2"]
    assert "LEFT HALF" in body[0].text and "RIGHT" not in body[0].text
    assert "RIGHT HALF" in body[1].text and "LEFT" not in body[1].text
    assert "PORTRAIT" in body[2].text
    _, unsplit = pdf_parser.load_pdf(path, {"spread": False})
    assert [p.label for p in unsplit] == ["1", "2"]


# ---------------------------------------------------------------- layout: sections (+ boxes, qa block, qa appendix)
SECTIONS_CFG = {
    "contents": {
        "pages": "1",
        "chapter": r"^(?P<num>[ⅠⅡⅢ])\n(?P<title>[^\n]+)\n(?P<page>\d+)$",
        "section": r"^(?P<num>\d+)\. (?P<title>.+?)\s*·{2,}\s*(?P<page>\d+)$",
    },
    "chapter": r"^(?P<num>[ⅠⅡⅢ])\n(?P<title>[^\n]+)$",
    "section": r"^(?P<num>\d)\n(?P<title>[^\n]+)$",
    "subsection": r"^(?P<num>\d)\n(?P<title>[^\n]{2,30})$",
    "boxes": {
        "qa": {"start": r"^질의 응답$", "question_end": r"\?\s*$", "answer": r"^➡"},
        "case": {"start": r"^사례\d*$"},
        "note": {"start": r"^참고 ┃"},
    },
}
CONTENTS = "Ⅰ\n첫째 장\n3\n1. 첫째 절 ········ 3\n2. 둘째 절 ········ 5\nⅡ\n둘째 장\n7\n3. 셋째 절 ········ 7\n"
BODY_PAGES = [
    Page("3", "Ⅰ\n첫째 장\n1\n첫째 절\n합성 본문 첫 문장이다. 두 번째 문장도 이어진다.\n사례1\n합성 사례 설명 한 줄.\n"),
    Page("5", "2\n둘째 절\n둘째 절 본문.\n참고 ┃ 합성 참고 상자\n참고 상자 본문 한 줄.\n3\n질의 응답\n합성 질문 하나인가?\n➡ 합성 답변 한 줄.\n"),
    Page("7", "Ⅱ\n둘째 장\n3\n셋째 절\n셋째 절 본문 한 문장.\n"),
]


def test_parse_sections_assigns_units_boxes_and_qa_blocks():
    res = pdf_parser.parse_sections(BODY_PAGES, CONTENTS, SECTIONS_CFG, DEFAULTS)
    by = [(r["unit_id"], r["kind"], r["page"]) for r in res.records]
    assert by == [("1-1", "body", "3"), ("1-1", "case", "3"), ("1-2", "body", "5"), ("1-2", "note", "5"),
                  ("1-2", "qa", "5"), ("2-3", "body", "7")]
    assert res.records[0]["chapter"] == "Ⅰ. 첫째 장" and res.records[0]["section"] == "1. 첫째 절"
    assert res.records[0]["paragraphs"] == ["합성 본문 첫 문장이다. 두 번째 문장도 이어진다."]
    assert res.records[1]["paragraphs"] == ["사례1", "합성 사례 설명 한 줄."], "box start line is its own paragraph"
    assert res.records[3]["paragraphs"][0] == "참고 ┃ 합성 참고 상자"
    assert res.records[4]["question"] == "합성 질문 하나인가?" and res.records[4]["answer"] == ["➡ 합성 답변 한 줄."]
    assert res.records[4]["subsection"] == "3 질의 응답"
    assert res.stats["contents_chapters"] == 2 and res.stats["contents_sections"] == 3
    assert res.stats["chapters_found"] == 2 and res.stats["sections_found"] == 3 and res.stats["sections_missing"] == []
    assert res.stats["boxes"] == {"body": 3, "case": 1, "note": 1, "qa": 1}


def test_parse_sections_reports_missing_section_when_body_heading_differs():
    pages = [Page("3", "Ⅰ\n첫째 장\n1\n다른 제목\n본문.\n")]
    res = pdf_parser.parse_sections(pages, CONTENTS, SECTIONS_CFG, DEFAULTS)
    assert res.stats["sections_found"] == 0 and len(res.stats["sections_missing"]) == 3
    assert [r["unit_id"] for r in res.records] == ["1"], "a chapter without a matched section still yields a chapter unit"


def test_heading_ok_allows_one_trailing_parenthetical():
    assert pdf_parser._heading_ok("특례규정 삭제(법 제39조의6 삭제)", "특례규정 삭제")
    assert not pdf_parser._heading_ok("특례규정 삭제 및 보완", "특례규정 삭제")


def test_qa_block_items_split_questions_and_answers():
    qa = SECTIONS_CFG["boxes"]["qa"]
    lines = ["질문 하나?", "➡ 답 하나.", "➡ 답 계속.", "질문 둘은 두 줄로 ", "이어지는가?", "➡ 답 둘.", "꼬리 설명 줄"]
    items = pdf_parser.qa_block_items(lines, qa)
    assert [it["question"] for it in items] == ["질문 하나?", "질문 둘은 두 줄로 이어지는가?"]
    assert items[0]["answer"] == ["➡ 답 하나.", "➡ 답 계속."]
    assert items[1]["answer"] == ["➡ 답 둘.", "꼬리 설명 줄"], "a non-➡ line without a following '?' continues the answer"


QA_PART = {"group": r"^(?P<group>\d{2})\.\s+(?P<title>.+?)(?:\s*\((?P<article>제\d+조[^)]*)\))?\s*$",
           "item": r"^(?P<group>\d{2})-(?P<n>\d{2})\s+", "answer": r"^-\s", "id": "QA-{group}-{n}"}


def test_parse_qa_part_groups_items_and_article():
    text = ("01. 일반 사항\n01-01 합성 질문 하나?\n- 합성 답 하나.\n- 답 둘째 줄.\n"
            "02. 수신 동의 (제50조 제1항)\n02-01 두 줄로 된 질문이 \n여기까지?\n- 답.\n02-02 답이 없는 질문?\n")
    recs = pdf_parser.parse_qa_part(text, QA_PART, "trailing_space", "20R", {"chapter": "Ⅲ. 부록", "section": None})
    assert [r["unit_id"] for r in recs] == ["QA-01-01", "QA-02-01"], "an item without an answer is dropped"
    assert recs[0]["group_article"] is None and recs[0]["answer"] == ["- 합성 답 하나.", "- 답 둘째 줄."]
    assert recs[1]["group_article"] == "제50조 제1항" and recs[1]["question"] == "두 줄로 된 질문이 여기까지?"
    assert recs[1]["subsection"] == "02. 수신 동의" and recs[1]["chapter"] == "Ⅲ. 부록" and recs[1]["page"] == "20R"


def test_parse_sections_hands_the_appendix_to_qa_part():
    cfg = {**SECTIONS_CFG, "qa_part": QA_PART}
    pages = BODY_PAGES + [Page("9", "01. 일반 사항\n01-01 합성 질문?\n- 합성 답.\n")]
    res = pdf_parser.parse_sections(pages, CONTENTS, cfg, DEFAULTS)
    assert res.stats["qa_items"] == 1 and res.records[-1]["unit_id"] == "QA-01-01"
    assert res.records[-1]["chapter"] == "Ⅱ. 둘째 장" and res.records[-1]["section"] == "3. 셋째 절"


# ---------------------------------------------------------------- layout: qa_items (one item per page)
QA_ITEMS_CFG = {
    "contents": {
        "pages": "1",
        "chapter": r"^(?P<num>[ⅠⅡ])\. (?P<title>.+)$",
        "item": r"^(?P<n>\d+)\n(?P<question>(?:(?!§)[^\n]+\n)+?)(?P<articles>§[^\n]+(?:\n§[^\n]+)*)\n(?P<page>\d+)$",
        "article_ref": r"§(?P<no>\d+)(?:의(?P<branch>\d+))?",
        "new_marker": r"\s*신규$",
    },
    "item": r"\A\s*(?P<question>(?:(?!^Q \d+$).*\n){1,4}?)^Q (?P<n>\d+)$",
}
QA_CONTENTS = "Ⅰ. 정의\n1\n합성 질문 하나\n§2\n13\n2\n합성 질문 둘 신규\n§17\n§28의8\n14\n"
QA_PAGES = [Page("13", "합성 질문 하나\nQ 1\n합성 답 하나가 줄 끝의 공백과 함께 길게 이어져서 \n다음 줄까지 간다.\n"), Page("14", "합성 질문 둘\nQ 2\n합성 답 둘.\n"),
            Page("15", "앞 답변이 다음 쪽으로 넘어온 부분.\n")]


def test_contents_qa_reads_items_articles_and_new_marker():
    toc = pdf_parser.contents_qa(QA_CONTENTS, QA_ITEMS_CFG["contents"])
    assert [(t["n"], t["question"], t["is_new"], t["articles"], t["page"], t["chapter"]) for t in toc] == [
        (1, "합성 질문 하나", False, [("2", None)], 13, "Ⅰ. 정의"),
        (2, "합성 질문 둘", True, [("17", None), ("28", "8")], 14, "Ⅰ. 정의")]


def test_parse_qa_items_one_per_page_with_answer_overflow():
    res = pdf_parser.parse_qa_items(QA_PAGES, QA_CONTENTS, QA_ITEMS_CFG, DEFAULTS)
    assert [r["unit_id"] for r in res.records] == ["001", "002"]
    assert res.records[0]["answer"] == ["합성 답 하나가 줄 끝의 공백과 함께 길게 이어져서 다음 줄까지 간다."]
    assert res.records[1]["answer"] == ["합성 답 둘.", "앞 답변이 다음 쪽으로 넘어온 부분."], "a page without Q n extends the answer"
    assert res.records[1]["gold_articles"] == [("17", None), ("28", "8")] and res.records[1]["is_new"]
    assert res.stats == {"contents_items": 2, "items": 2, "sequential": True, "question_mismatch": []}


# ---------------------------------------------------------------- expect gate (chunk stage)
def _pdf_source(code, expect, **cfg) -> manifest.Source:
    raw = {"doc_code": code, "title": code, "source_type": "guide", "in_sample": True, "version": "v2025-07",
           "acquisition": {"method": "manual_download", "save_path": "x.pdf"}, "parse": {"expect": expect, **cfg}}
    return manifest.Source(code, code, "guide", True, raw["acquisition"], raw)


def _chunks(*ids):
    return [{"chunk_id": i} for i in ids]


def test_gate_compares_expect_with_parse_stats_and_unit_counts(tmp_path):
    (tmp_path / "G.stats.json").write_text(json.dumps({"chapters_found": 2, "sections_found": 3}))
    assert chunk.gate(_pdf_source("G", {"chapters": 2, "sections": 3}), tmp_path, []) == []
    assert chunk.gate(_pdf_source("G", {"chapters": 8, "sections": 3}), tmp_path, []) == ["G: chapters expected 8, got 2"]
    qa = _chunks("S:QA-01-01@v1", "S:QA-01-02@v1", "S:QA-01-02:p02@v1", "S:1-1:p01@v1")
    assert chunk.gate(_pdf_source("S", {"qa_items": 2}), tmp_path, qa) == [], "parts (:pNN) fold into one unit"
    assert chunk.gate(_pdf_source("S", {"qa_items": 3}), tmp_path, qa) == ["S: qa_items expected 3, got 2"]
    items = _chunks("QA:001@v1", "QA:002@v1", "QA:002:p02@v1")
    assert chunk.gate(_pdf_source("QA", {"items": 2}), tmp_path, items) == []
    assert chunk.gate(_pdf_source("QA", {}), tmp_path, items) == [] and chunk.gate(_pdf_source("QA", None), tmp_path, []) == []


def test_gate_without_stats_file_reports_none(tmp_path):
    assert chunk.gate(_pdf_source("G", {"sections": 1}), tmp_path, []) == ["G: sections expected 1, got None"]
