"""dec_parser / chunk_dec on synthetic text in the response shape seen 2026-11-18 (target=ppc) — no real decision text."""
from ingest import chunk, dec_parser, manifest
from ingest.tag import Citer, Tagger

BODY = {"PpcService": {"의결서": {
    "결정문일련번호": "99999", "안건번호": "제2026-001-001호", "안건명": "합성  안건", "결정": "심의ㆍ의결",
    "의결연월일": "2026.6.10.", "의결일자": "2026.6.10.",
    "주문": "1. 피심인에 대하여 합성 과징금을 부과한다.가. 과 징 금 : 1원",
    "이유": ("Ⅰ. 기초 사실피심인은 합성 사업자이다.<img src=\"/x.png\"/>피심인은 보호법 제26조에 따른 수탁자이다."
           "Ⅱ. 위법성 판단 1. 보호법 제29조 및 같은 법 시행령 제30조를 위반하였다.<br/>이상과 같다."),
    "결정요지": "안건번호 : 제2026-001-001호안건명 : 합성 안건신청인 : 합성",
    "주요내용": "", "배경": "합성 배경 설명이다.",
    "신청인": "합성 주식회사 대표자 홍길동", "위원서명": "위 원 장 (서 명)", "이의제기방법및기간": "합성 안내", "별지": "",
}}}
RAW = {"doc_code": "PIPC_DEC", "title": "합성 결정", "source_type": "decision", "law_area": "pipa", "in_sample": False,
       "acquisition": {"method": "law_api", "target": "ppc", "id": 99999}, "chunk_id": "PIPC_DEC:2026-001-001",
       "tag_defaults": {"outcome": "violation"}}
LAWS = [{"doc_code": "PIPA", "title": "개인정보 보호법", "source_type": "law", "law_area": "pipa",
         "acquisition": {"method": "law_api", "target": "law", "query": "개인정보 보호법"}},
        {"doc_code": "PIPA_DECREE", "title": "개인정보 보호법 시행령", "source_type": "decree", "law_area": "pipa",
         "acquisition": {"method": "law_api", "target": "law", "query": "개인정보 보호법 시행령"}}]


def src(raw: dict) -> manifest.Source:
    return manifest.Source(raw["doc_code"], raw["title"], raw["source_type"], False, raw["acquisition"], raw)


def record() -> dict:
    return dec_parser.parse_decision(BODY, doc_code="PIPC_DEC", case_id="2026-001-001")


def test_header_fields_and_date():
    r = record()
    assert (r["case_number"], r["case_name"], r["decision_date"], r["serial"]) == (
        "제2026-001-001호", "합성 안건", "2026-06-10", "99999")
    assert r["dropped_fields"] == ["신청인", "위원서명", "이의제기방법및기간"]


def test_reasoning_is_cut_at_roman_section_marks_and_tags_are_removed():
    r = record()
    assert [s["label"] for s in r["reasoning"]] == ["Ⅰ", "Ⅱ"]
    assert "<img" not in r["reasoning"][0]["text"] and "<br" not in r["reasoning"][1]["text"]
    assert "사업자이다. 피심인은" in r["reasoning"][0]["text"]  # glued sentences get a space back


def test_summary_keeps_prose_and_drops_the_header_block():
    assert record()["summary"] == [{"field": "배경", "text": "합성 배경 설명이다."}]


def test_iso_dotted():
    assert dec_parser.iso_dotted("2025.4.9.") == "2025-04-09" and dec_parser.iso_dotted(None) is None


def test_chunk_ids_parts_and_citations(tmp_path):
    m = manifest.Manifest(defaults={"law_aliases": {"보호법": "PIPA"}}, sources=[*map(src, LAWS), src(RAW)])
    chunks, docs = chunk.chunker_for(src(RAW))(src(RAW), [record()], Citer(m), Tagger("PIPC_DEC", RAW["tag_defaults"], tmp_path))
    ids = [c["chunk_id"] for c in chunks]
    assert ids[:3] == ["PIPC_DEC:2026-001-001:o01", "PIPC_DEC:2026-001-001:s01", "PIPC_DEC:2026-001-001:r01"]
    assert all(i.startswith("PIPC_DEC:2026-001-001:") and "@" not in i for i in ids) and len(set(ids)) == len(ids)
    by_id = {c["chunk_id"]: c for c in chunks}
    assert by_id["PIPC_DEC:2026-001-001:r01"]["cited_articles"] == ["PIPA:26"]
    assert by_id["PIPC_DEC:2026-001-001:r02"]["cited_articles"] == ["PIPA:29", "PIPA_DECREE:30"]
    assert by_id["PIPC_DEC:2026-001-001:r02"]["section_path"] == "합성 결정 > 이유 Ⅱ"
    assert {c["decision_date"] for c in chunks} == {"2026-06-10"} and {c["outcome"] for c in chunks} == {"violation"}
    assert "홍길동" not in "".join(c["text"] for c in chunks)
    assert docs[0]["document_id"] == "PIPC_DEC:2026-001-001" and docs[0]["version"] == "2026-06-10"
    # each decision is its own doc_code, so a later decision never marks an earlier one superseded
    assert docs[0]["doc_code"] == "PIPC_DEC:2026-001-001" and {c["doc_code"] for c in chunks} == {"PIPC_DEC:2026-001-001"}
