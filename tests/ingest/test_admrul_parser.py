"""admrul_parser on synthetic text in the response shape seen 2026-11-18 (target=admrul) — no real rule text."""
from ingest import admrul_parser, chunk, manifest
from ingest.tag import Citer, Tagger

BODY = {"AdmRulService": {
    "행정규칙기본정보": {"행정규칙명": "합성 고시", "시행일자": "20250411", "발령일자": "20250410", "조문형식여부": "Y"},
    "조문내용": [
        "제1장 총칙",
        "제1조(목적) 이 고시는 법 제26조제1항에 따른 사항을 정한다.",
        "제2조(정의) 이 고시에서 쓰는 용어의 뜻은 다음과 같다.1. \"가\"란 합성 정의 하나를 말한다.2. \"나\"란 2025. 4. 11. 기준 합성 정의 둘을 말한다.",
        "제2장 처리 기준",
        "제1절 위탁",
        "제3조(위탁) ① 위탁자는 제1항 각 호의 사항을 정한다.1. 합성 호 하나2. 합성 호 둘② 수탁자는 합성 의무를 진다. <개정 2024. 1. 2.>③ 삭제 <2024. 1. 2.>",
        "제3조의2(재위탁) 수탁자는 합성 동의를 받는다.",
        "제4조 삭제 <2023. 9. 15.>",
    ],
    "별표": {"별표단위": [{"별표제목": "합성 별표"}, {"별표제목": "합성 서식"}]},
}}
RAW = {"doc_code": "STD", "title": "합성 고시", "source_type": "notice", "law_area": "pipa", "in_sample": False,
       "acquisition": {"method": "law_api", "target": "admrul", "query": "합성 고시"},
       "chunking": {"unit": "article", "prefix": "합성 고시 > {조 제목}"}}
PIPA_RAW = {"doc_code": "PIPA", "title": "개인정보 보호법", "source_type": "law", "law_area": "pipa", "in_sample": True,
            "acquisition": {"method": "law_api", "target": "law", "query": "개인정보 보호법"}}


def src(raw: dict) -> manifest.Source:
    return manifest.Source(raw["doc_code"], raw["title"], raw["source_type"], False, raw["acquisition"], raw)


def records(select=None) -> dict[str, dict]:
    return {r["article_key"]: r for r in admrul_parser.parse_admrul(BODY, doc_code="STD", select=select)}


def test_headings_feed_section_path_and_are_not_articles():
    recs = records()
    assert list(recs) == ["STD:1", "STD:2", "STD:3", "STD:3-2", "STD:4"]
    assert recs["STD:1"]["section_path"] == "제1장 총칙"
    assert recs["STD:3"]["section_path"] == "제2장 처리 기준 > 제1절 위탁"


def test_dates_title_and_law_record_shape():
    r = records()["STD:1"]
    assert (r["version"], r["effective_date"], r["promulgated_date"]) == ("2025-04-11", "2025-04-11", "2025-04-10")
    assert (r["article"], r["title"], r["law_title"], r["kind"]) == ("제1조", "목적", "합성 고시", "article")
    assert r["paragraphs"] == [] and r["pending_provisions"] == []


def test_items_without_paragraphs_become_one_unnumbered_paragraph():
    r = records()["STD:2"]
    assert r["text"].split("\n")[0] == "제2조(정의) 이 고시에서 쓰는 용어의 뜻은 다음과 같다."
    assert [p["no"] for p in r["paragraphs"]] == [None]
    lines = r["paragraphs"][0]["text"].split("\n")
    assert len(lines) == 2 and lines[1].startswith("2. ") and "2025. 4. 11." in lines[1]  # a date is not item 4


def test_paragraphs_split_in_sequence_with_items_and_deleted_flag():
    r = records()["STD:3"]
    assert [(p["no"], p["label"], p["deleted"]) for p in r["paragraphs"]] == [(1, "①", False), (2, "②", False), (3, "③", True)]
    assert r["paragraphs"][0]["text"].split("\n") == ["① 위탁자는 제1항 각 호의 사항을 정한다.", "1. 합성 호 하나", "2. 합성 호 둘"]
    assert r["amended_date"] == "2024-01-02"


def test_branch_and_deleted_article():
    recs = records()
    assert (recs["STD:3-2"]["article"], recs["STD:3-2"]["branch_no"]) == ("제3조의2", "2")
    assert recs["STD:4"]["is_repealed"] is True


def test_select_articles_and_appendix_count():
    assert list(records({"articles": ["3", "3-2"]})) == ["STD:3", "STD:3-2"]
    assert admrul_parser.appendix_count(BODY) == 2


def test_string_body_is_one_line():
    body = {"AdmRulService": {"행정규칙기본정보": {"시행일자": "20250411"}, "조문내용": "제1조(목적) 합성 한 줄."}}
    assert [r["article_key"] for r in admrul_parser.parse_admrul(body, doc_code="X")] == ["X:1"]


def test_chunks_use_the_law_id_rule_and_cite_the_base_law(tmp_path):
    m = manifest.Manifest(defaults={}, sources=[src(PIPA_RAW), src(RAW)])
    recs = admrul_parser.parse_admrul(BODY, doc_code="STD")
    chunks, docs = chunk.chunker_for(src(RAW))(src(RAW), recs, Citer(m), Tagger("STD", None, tmp_path))
    by_id = {c["chunk_id"]: c for c in chunks}
    assert list(by_id) == ["STD:1@v2025-04-11", "STD:2@v2025-04-11", "STD:3@v2025-04-11", "STD:3-2@v2025-04-11",
                           "STD:4@v2025-04-11"]
    assert by_id["STD:1@v2025-04-11"]["cited_articles"] == ["PIPA:26"]
    assert by_id["STD:2@v2025-04-11"]["text"].count("\n") == 2 and "③" not in by_id["STD:3@v2025-04-11"]["text"]
    assert by_id["STD:3@v2025-04-11"]["embed_text"].startswith("합성 고시 > 위탁\n")
    assert by_id["STD:4@v2025-04-11"]["is_repealed"] is True
    assert docs == [{**docs[0], "document_id": "STD@v2025-04-11", "source_type": "notice", "published_date": "2025-04-10"}]
