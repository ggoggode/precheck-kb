import pytest

from ingest.citations import article_key, parse_reference_list

CODES = {
    "개인정보 보호법": "PIPA",
    "개인정보 보호법 시행령": "PIPA_DECREE",
    "정보통신망 이용촉진 및 정보보호 등에 관한 법률": "NETWORK_ACT",
}


@pytest.mark.parametrize("args, want", [
    (("PIPA", "17"), "PIPA:17"), (("PIPA", "28", "8"), "PIPA:28-8"), (("PIPA", 17, None), "PIPA:17"),
])
def test_article_key(args, want):
    assert article_key(*args) == want


def test_continuation_parts_belong_to_previous_law():
    cur, old = parse_reference_list("개인정보 보호법 제17조 제1항 제1호, 제26조, 제71조 제1호", CODES)
    assert (cur, old) == (["PIPA:17", "PIPA:26", "PIPA:71"], [])


def test_old_prefixed_reference_goes_to_old_list():
    text = ("구 개인정보 보호법(2013. 8. 6. 법률 제11990호로 개정되기 전의 것) 제16조 제1항, "
            "제2항(현행 제16조 제3항 참조), 개인정보 보호법 제17조")
    cur, old = parse_reference_list(text, CODES)
    assert cur == ["PIPA:17"]
    assert old == ["PIPA:16"]  # "(현행 제16조 …)" hint and the "제11990호" inside parens are ignored


def test_laws_outside_kb_are_boundaries_not_attributed():
    cur, _ = parse_reference_list("헌법 제10조, 제17조, 개인정보 보호법 제1조, 형법 제30조, 제31조", CODES)
    assert cur == ["PIPA:1"]


def test_decree_is_not_confused_with_base_law():
    cur, _ = parse_reference_list("개인정보 보호법 시행령 제14조의2, 개인정보 보호법 제15조", CODES)
    assert cur == ["PIPA_DECREE:14-2", "PIPA:15"]


def test_item_markers_and_slashes():
    cur, _ = parse_reference_list(
        "[1] 개인정보 보호법 제3조 / [2] 정보통신망 이용촉진 및 정보보호 등에 관한 법률 제24조의2 제1항<br/>", CODES)
    assert cur == ["PIPA:3", "NETWORK_ACT:24-2"]
