"""prec_parser against a redacted fixture (tests/ingest/fixtures/prec_2016do13263.json). No network."""
import json
from pathlib import Path

import pytest

from ingest import prec_parser

FIXTURE = Path(__file__).parent / "fixtures" / "prec_2016do13263.json"
CODES = {"개인정보 보호법": "PIPA", "정보통신망 이용촉진 및 정보보호 등에 관한 법률": "NETWORK_ACT"}


@pytest.fixture(scope="module")
def rec() -> dict:
    body = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return prec_parser.parse_prec(body, doc_code="PREC", case_id="2016do13263", law_codes=CODES)


def test_case_metadata(rec):
    assert (rec["case_number"], rec["decision_date"], rec["court"]) == ("2016도13263", "2017-04-07", "대법원")


def test_holdings_and_summary_split_on_item_markers(rec):
    assert [h["n"] for h in rec["holdings"]] == [1, 2]
    assert rec["holdings"][1]["text"].startswith("개인정보 보호법 제17조")
    assert [s["n"] for s in rec["summary"]] == [1, 2]
    assert all("<br/>" not in s["text"] and "[" not in s["text"][:3] for s in rec["summary"])


def test_only_reasoning_kept_party_sections_dropped(rec):
    assert rec["dropped_sections"] == ["변호인", "상고인", "원심판결", "주문", "피고인"]  # 【변 호 인】 → 변호인
    text = "\n".join(rec["reasoning"])
    assert rec["reasoning"][0] == "1. 이 사건 공소사실의 요지"
    assert "변호사" not in text and "상고인" not in text


def test_signature_line_dropped(rec):
    assert rec["reasoning"][-1].startswith("그러므로 원심판결을 파기")
    assert not any(p.startswith("대법관") for p in rec["reasoning"])


def test_cited_articles_split_current_and_old(rec):
    assert rec["cited_articles"] == ["PIPA:1", "PIPA:3", "PIPA:15", "PIPA:17", "PIPA:22", "PIPA:59", "PIPA:72",
                                     "PIPA:26", "PIPA:71", "NETWORK_ACT:24-2", "NETWORK_ACT:25"]
    # 구 개인정보 보호법(… 개정되기 전의 것) 제16조, 구 정보통신망법(…) 제71조
    assert rec["cited_articles_old"] == ["PIPA:16", "NETWORK_ACT:71"]


@pytest.mark.parametrize("raw, want", [
    ("【이    유】", "이유"), ("【피 고 인】", "피고인"), ("【주    문】", "주문"), ("【원심판결】", "원심판결"),
])
def test_section_names_normalized(raw, want):
    assert want in prec_parser.body_sections(raw + " x")


def test_split_items_without_markers():
    assert prec_parser.split_items("<br/>한 문단<br/>") == [{"n": 1, "text": "한 문단"}]
    assert prec_parser.split_items("") == []
