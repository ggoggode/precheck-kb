"""law_parser against a trimmed real response (tests/ingest/fixtures/law_pipa.json). No network."""
import json
from pathlib import Path

import pytest

from ingest import law_parser

FIXTURE = Path(__file__).parent / "fixtures" / "law_pipa.json"


@pytest.fixture(scope="module")
def body() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def by_key(body) -> dict[str, dict]:
    return {r["article_key"]: r for r in law_parser.parse_law(body, doc_code="PIPA")}


def test_headings_are_not_articles_and_feed_section_path(by_key):
    assert list(by_key) == ["PIPA:1", "PIPA:2", "PIPA:7", "PIPA:8", "PIPA:17", "PIPA:28-8", "PIPA:32-2", "PIPA:75"]
    assert by_key["PIPA:1"]["section_path"] == "제1장 총칙"
    # a new 장 resets the 절; the heading's own <신설 …> marker is stripped
    assert by_key["PIPA:17"]["section_path"] == "제3장 개인정보의 처리 > 제1절 개인정보의 수집, 이용, 제공 등"
    assert by_key["PIPA:28-8"]["section_path"] == "제3장 개인정보의 처리 > 제4절 개인정보의 국외 이전"
    assert by_key["PIPA:32-2"]["section_path"] == "제4장 개인정보의 안전한 관리"


def test_paragraphs_as_list(by_key):
    paras = by_key["PIPA:17"]["paragraphs"]
    assert [(p["no"], p["label"]) for p in paras] == [(1, "①"), (2, "②"), (3, "③"), (4, "④")]
    assert "1. 정보주체의 동의를 받은 경우" in paras[0]["text"]  # 호 lines folded into the paragraph


def test_paragraph_as_single_object_without_number(by_key):
    [p] = by_key["PIPA:2"]["paragraphs"]
    assert p["no"] is None and p["label"] is None
    assert p["text"].startswith("1. \"개인정보\"란") and "가. 성명" in p["text"]  # 호 + 목
    assert by_key["PIPA:2"]["text"].startswith("제2조(정의) 이 법에서 사용하는 용어의 뜻은")


def test_paragraph_missing(by_key):
    art = by_key["PIPA:1"]
    assert art["paragraphs"] == []
    assert art["text"].startswith("제1조(목적) 이 법은")


def test_branch_article(by_key):
    art = by_key["PIPA:28-8"]
    assert (art["article_no"], art["branch_no"], art["article"]) == ("28", "8", "제28조의8")
    assert art["text"].endswith("[본조신설 2023.3.14]")


def test_deleted_article_and_paragraph(by_key):
    assert by_key["PIPA:8"]["is_repealed"] is True
    assert by_key["PIPA:8"]["amended_date"] is None  # bare "삭제 <D>" is not an amendment marker
    assert not by_key["PIPA:17"]["is_repealed"]
    assert [p["deleted"] for p in by_key["PIPA:7"]["paragraphs"]] == [False, False, True, True]


def test_amended_date_is_latest_marker_date(by_key):
    # "<개정 2020.2.4, 2023.3.14>" in a paragraph → the later date
    assert by_key["PIPA:17"]["amended_date"] == "2023-03-14"
    assert by_key["PIPA:28-8"]["amended_date"] == "2023-03-14"  # [본조신설 …]
    assert by_key["PIPA:1"]["amended_date"] == "2014-03-24"


@pytest.mark.parametrize("texts, want", [
    (["<개정 2014.3.24>"], "2014-03-24"),
    (["① … <개정 2020.2.4, 2023.3.14, 2015.7.24>"], "2023-03-14"),
    (["<신설 2016.3.29>", "[전문개정 2011.3.29]", "[제목개정 2018.6.12]"], "2018-06-12"),
    (["[본조신설 2023.3.14]"], "2023-03-14"),
    (["제8조 삭제 <2020.2.4>"], None),
    (["no markers"], None),
])
def test_amended_date_markers(texts, want):
    assert law_parser.amended_date(texts) == want


def test_pending_provisions_attach_to_matching_article(body, by_key):
    assert by_key["PIPA:75"]["pending_provisions"] == [
        {"part": "제75조제2항제15호", "effective_date": "2027-07-01", "paragraph": 2}]
    assert by_key["PIPA:32-2"]["pending_provisions"] == [
        {"part": "제32조의2제1항 단서", "effective_date": "2027-07-01", "paragraph": 1}]
    assert by_key["PIPA:17"]["pending_provisions"] == []
    assert law_parser.unmatched_pending(body, list(by_key.values())) == []
    assert all(r["effective_date"] == r["version"] == "2026-09-11" for r in by_key.values())


def test_parse_pending_multiple_groups():
    got = law_parser.parse_pending("20270701:제32조의2제1항 단서,제75조제2항제15호 20280101:제3조")
    assert [(p["part"], p["effective_date"], p["article"], p["branch"], p["paragraph"]) for p in got] == [
        ("제32조의2제1항 단서", "2027-07-01", "32", "2", 1),
        ("제75조제2항제15호", "2027-07-01", "75", None, 2),
        ("제3조", "2028-01-01", "3", None, None),
    ]
    assert law_parser.parse_pending(None) == [] and law_parser.parse_pending("") == []


def test_select_rule_by_number_and_branch_skips_deleted(body):
    keys = [r["article_key"] for r in law_parser.parse_law(
        body, doc_code="PIPA", select={"article": 28, "branches": "all", "skip_deleted": True})]
    assert keys == ["PIPA:28-8"]
    keys = [r["article_key"] for r in law_parser.parse_law(
        body, doc_code="PIPA", select={"article": 8, "skip_deleted": True})]
    assert keys == []
    keys = [r["article_key"] for r in law_parser.parse_law(body, doc_code="PIPA", select={"article": 8})]
    assert keys == ["PIPA:8"]


def test_select_explicit_article_list(body):
    keys = [r["article_key"] for r in law_parser.parse_law(
        body, doc_code="PIPA", select={"articles": ["8", "28-8"]})]
    assert keys == ["PIPA:8", "PIPA:28-8"]


def test_unit_key_is_trace_only(by_key):
    assert by_key["PIPA:28-8"]["unit_key"] == "0028081"  # 7 digits AAAABBF; never used for selection
