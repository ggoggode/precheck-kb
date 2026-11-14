"""chunk stage id rules (docs/agent/contract.md chunk_id formats) on small synthetic records — no real guide text."""
import hashlib

from ingest import chunk, manifest
from ingest.tag import Citer, Tagger

PIPA_RAW = {"doc_code": "PIPA", "title": "개인정보 보호법", "source_type": "law", "law_area": "pipa", "in_sample": True,
            "acquisition": {"method": "law_api", "target": "law", "query": "개인정보 보호법"},
            "chunking": {"unit": "article", "split_long_by": "paragraph", "prefix": "개인정보 보호법 > {조 제목}"}}
DECREE_RAW = {"doc_code": "PIPA_DECREE", "title": "개인정보 보호법 시행령", "source_type": "decree", "law_area": "pipa",
              "in_sample": True, "acquisition": {"method": "law_api", "target": "law", "query": "개인정보 보호법 시행령"}}


def src(raw: dict) -> manifest.Source:
    return manifest.Source(raw["doc_code"], raw["title"], raw["source_type"], True, raw["acquisition"], raw)


MANIFEST = manifest.Manifest(defaults={"law_aliases": {"보호법": "PIPA"}}, sources=[src(PIPA_RAW), src(DECREE_RAW)])
CITER = Citer(MANIFEST)


def tagger(tmp_path, code="PIPA", defaults=None) -> Tagger:
    return Tagger(code, defaults, tmp_path)


def law_record(no, title, paragraphs, *, branch=None, version="2026-09-11", amended="2023-03-14", repealed=False, pending=()):
    key = f"PIPA:{no}" + (f"-{branch}" if branch else "")
    article = f"제{no}조" + (f"의{branch}" if branch else "")
    head = f"{article}({title})" if title else article
    return {"version": version, "promulgated_date": "2026-03-10", "article": article, "article_key": key, "title": title,
            "law_title": "개인정보 보호법", "section_path": "제3장 개인정보의 처리",
            "text": "\n".join([head, *(p["text"] for p in paragraphs), "[전문개정 2023. 3. 14.]"]),
            "paragraphs": paragraphs, "amended_date": amended, "is_repealed": repealed,
            "pending_provisions": list(pending)}


def para(no, text, deleted=False):
    return {"no": no, "text": text, "deleted": deleted}


# ---------------------------------------------------------------- law / decree
def test_short_article_is_one_chunk_with_version_prefix_and_hash(tmp_path):
    rec = law_record(17, "개인정보의 제공", [para(1, "① 합성 1항 본문."), para(2, "② 합성 2항 본문.")])
    chunks, docs = chunk.chunk_law(src(PIPA_RAW), [rec], CITER, tagger(tmp_path))
    assert [c["chunk_id"] for c in chunks] == ["PIPA:17@v2026-09-11"]
    c = chunks[0]
    assert c["document_id"] == "PIPA@v2026-09-11" and c["article_key"] == "PIPA:17" and c["article"] == "제17조"
    assert c["text"] == "제17조(개인정보의 제공)\n① 합성 1항 본문.\n② 합성 2항 본문.\n[전문개정 2023. 3. 14.]"
    assert c["embed_text"] == "개인정보 보호법 > 개인정보의 제공\n" + c["text"]
    assert c["content_hash"] == hashlib.sha256(c["embed_text"].encode()).hexdigest()
    assert (c["effective_date"], c["amended_date"], c["published_date"]) == ("2026-09-11", "2023-03-14", "2026-03-10")
    assert c["section_path"] == "개인정보 보호법 > 제3장 개인정보의 처리 > 제17조(개인정보의 제공)"
    assert docs == [{"document_id": "PIPA@v2026-09-11", "doc_code": "PIPA", "version": "2026-09-11", "title": "개인정보 보호법",
                     "source_type": "law", "law_area": "pipa", "published_date": "2026-03-10", "effective_date": "2026-09-11",
                     "url": None, "is_superseded": False, "is_repealed": False, "basis_date": None}]


def test_branch_article_key_and_deleted_paragraphs_skipped(tmp_path):
    rec = law_record(28, "국외 이전", [para(1, "① 본문."), para(2, "② 삭제 <2023. 3. 14.>", deleted=True)], branch=8)
    chunks, _ = chunk.chunk_law(src(PIPA_RAW), [rec], CITER, tagger(tmp_path))
    assert [c["chunk_id"] for c in chunks] == ["PIPA:28-8@v2026-09-11"]
    assert "삭제" not in chunks[0]["text"] and chunks[0]["is_repealed"] is False


def test_long_article_splits_by_paragraph_into_paragraph_keys(tmp_path):
    long = "합성 문장. " * 120  # ≈ 720 chars per paragraph → article > SPLIT_ARTICLE_CHARS
    rec = law_record(18, "목적 외 이용", [para(1, "① " + long), para(2, "② " + long)],
                     pending=[{"part": "제18조 제2항", "effective_date": "2027-01-01", "paragraph": 2}])
    chunks, _ = chunk.chunk_law(src(PIPA_RAW), [rec], CITER, tagger(tmp_path))
    assert [c["chunk_id"] for c in chunks] == ["PIPA:18:1@v2026-09-11", "PIPA:18:2@v2026-09-11"]
    assert [c["article_key"] for c in chunks] == ["PIPA:18:1", "PIPA:18:2"]
    assert chunks[0]["article"] == "제18조 제1항" and chunks[0]["section_path"].endswith("제18조(목적 외 이용) > 제1항")
    assert chunks[0]["pending_provisions"] == [] and chunks[1]["pending_provisions"] == [{"part": "제18조 제2항", "effective_date": "2027-01-01"}]


def test_long_article_without_numbered_paragraphs_is_split_into_parts(tmp_path):
    long_para = "가나다 합성 문장이다. " * 200  # > MAX_CHARS in one paragraph (no 항 numbers → unit = whole article)
    rec = law_record(2, "정의", [para(None, long_para)])
    chunks, _ = chunk.chunk_law(src(PIPA_RAW), [rec], CITER, tagger(tmp_path))
    ids = [c["chunk_id"] for c in chunks]
    assert ids[:2] == ["PIPA:2:p01@v2026-09-11", "PIPA:2:p02@v2026-09-11"] and len(ids) >= 2
    assert all(c["article_key"] == "PIPA:2" and len(c["text"]) <= chunk.MAX_CHARS for c in chunks)


def test_repealed_article_and_tags_and_decree_without_prefix(tmp_path):
    tags = tmp_path / "tags"
    tags.mkdir()
    (tags / "PIPA.yaml").write_text('by_key:\n  "PIPA:21":\n    processing_types: [collect_use]\n', encoding="utf-8")
    rec = law_record(21, None, [], repealed=True, amended=None)
    rec["text"] = "제21조 삭제 <2023. 3. 14.>"
    chunks, _ = chunk.chunk_law(src(PIPA_RAW), [rec], CITER, Tagger("PIPA", None, tags))
    assert chunks[0]["is_repealed"] and chunks[0]["processing_types"] == ["collect_use"] and chunks[0]["amended_date"] is None
    assert chunks[0]["embed_text"] == "개인정보 보호법 > 제21조\n제21조 삭제 <2023. 3. 14.>"
    d = law_record(14, "기준", [para(1, "① 법 제17조 제1항에 따른 합성 기준.")])
    d.update({"article_key": "PIPA_DECREE:14-2", "article": "제14조의2", "law_title": "개인정보 보호법 시행령", "version": "2026-11-10"})
    dc, _ = chunk.chunk_law(src(DECREE_RAW), [d], CITER, tagger(tmp_path, "PIPA_DECREE"))
    assert dc[0]["chunk_id"] == "PIPA_DECREE:14-2@v2026-11-10" and dc[0]["embed_text"] == dc[0]["text"]
    assert dc[0]["cited_articles"] == ["PIPA:17"], "bare 법 in a decree chunk = the law of its law_area"


# ---------------------------------------------------------------- precedent
def test_precedent_ids_have_no_version_and_merge_reasoning(tmp_path):
    raw = {"doc_code": "PREC", "title": "대법원 2016도13263", "source_type": "precedent", "law_area": "pipa", "in_sample": True,
           "acquisition": {"method": "law_api", "target": "prec", "query": "2016도13263"}, "chunk_id": "PREC:2016do13263",
           "tag_defaults": {"processing_types": ["provide", "entrust"], "outcome": "violation"}}
    s = src(raw)
    rec = {"case_id": "2016do13263", "decision_date": "2017-04-07",
           "holdings": [{"n": 1, "text": "합성 판시사항 1"}, {"n": 2, "text": "합성 판시사항 2"}],
           "summary": [{"n": 1, "text": "합성 판결요지 1"}],
           "reasoning": ["합성 이유 단락 " + "가" * 600, "합성 이유 단락 " + "나" * 600, "짧은 단락"],
           "cited_articles": ["PIPA:17"], "cited_articles_old": ["PIPA:72"]}
    chunks, docs = chunk.chunk_prec(s, [rec], CITER, Tagger("PREC", raw["tag_defaults"], tmp_path))
    assert [c["chunk_id"] for c in chunks] == ["PREC:2016do13263:h1", "PREC:2016do13263:h2", "PREC:2016do13263:s1",
                                               "PREC:2016do13263:r01", "PREC:2016do13263:r02"]
    assert chunks[3]["text"].count("합성 이유 단락") == 1 and chunks[4]["text"].endswith("짧은 단락"), "~1,000-char merge"
    assert chunks[0]["version"] is None and chunks[0]["decision_date"] == "2017-04-07" and chunks[0]["effective_date"] is None
    assert chunks[0]["section_path"] == "대법원 2016도13263 > 판시사항 [1]" and chunks[2]["section_path"].endswith("판결요지 [1]")
    assert chunks[0]["outcome"] == "violation" and chunks[0]["processing_types"] == ["provide", "entrust"]
    assert chunks[0]["cited_articles_old"] == ["PIPA:72"]
    assert docs[0]["document_id"] == "PREC:2016do13263" and docs[0]["version"] == "2017-04-07" and docs[0]["published_date"] == "2017-04-07"


# ---------------------------------------------------------------- guide (PDF sections) and QA book
GUIDE_RAW = {"doc_code": "G", "title": "합성 안내서", "source_type": "guide", "law_area": "pipa", "in_sample": True, "version": "v2025-07",
             "published_date": "2025-07", "acquisition": {"method": "manual_download", "save_path": "x.pdf"},
             "chunking": {"prefix": "합성 안내서 > {장} > {절}"}, "parse": {"contents": {}}}


def guide_rec(unit, kind, **f):
    return {"unit_id": unit, "kind": kind, "chapter": "Ⅰ. 첫째 장", "section": "1. 첫째 절", "subsection": None, "page": "3", **f}


def test_guide_ids_body_parts_boxes_and_published_month(tmp_path):
    recs = [
        guide_rec("1-1", "body", paragraphs=["합성 본문 단락 하나가 쉰 글자를 넘도록 조금 더 길게 이어진다. 법 제17조 제1항 참조."]),
        guide_rec("1-1", "case", paragraphs=["사례1", "합성 사례."]),
        guide_rec("1-1", "qa", question="합성 질문?", answer=["➡ 합성 답."]),
        guide_rec("1-1", "note", paragraphs=["참고 ┃ 합성", "참고 본문."]),
        guide_rec("1-1", "case", paragraphs=["사례2", "둘째 사례."]),
        guide_rec("1-1", "body", paragraphs=["둘째 본문 단락."], subsection="2 소제목"),
        guide_rec("1-1", "precedent", paragraphs=["판례", "합성 판례 요지."]),
    ]
    chunks, docs = chunk.chunk_guide(src(GUIDE_RAW), recs, CITER, tagger(tmp_path, "G"))
    ids = [c["chunk_id"] for c in chunks]
    assert ids == ["G:1-1:c01@v2025-07", "G:1-1:q01@v2025-07", "G:1-1:n01@v2025-07", "G:1-1:c02@v2025-07",
                   "G:1-1:j01@v2025-07", "G:1-1:p01@v2025-07", "G:1-1:p02@v2025-07"]
    body1, body2 = chunks[5], chunks[6]
    assert body1["text"].endswith("법 제17조 제1항 참조.") and body1["cited_articles"] == ["PIPA:17"]
    assert body2["section_path"] == "Ⅰ. 첫째 장 > 1. 첫째 절 > 2 소제목", "a new subsection starts a new body piece"
    assert body1["embed_text"].startswith("합성 안내서 > 첫째 장 > 첫째 절\n")
    assert chunks[1]["text"] == "질문: 합성 질문?\n답변: ➡ 합성 답." and chunks[1]["section_path"].endswith("> 질의 응답")
    assert chunks[0]["section_path"].endswith("> 사례") and chunks[4]["section_path"].endswith("> 판례")
    assert docs[0] == {"document_id": "G@v2025-07", "doc_code": "G", "version": "2025-07", "title": "합성 안내서", "source_type": "guide",
                       "law_area": "pipa", "published_date": "2025-07-01", "effective_date": None, "url": None,
                       "is_superseded": False, "is_repealed": False, "basis_date": None}
    assert all(c["published_date"] == "2025-07-01" and c["version"] == "2025-07" for c in chunks)


def test_guide_body_merges_small_paragraphs_up_to_target_and_splits_long_units(tmp_path):
    recs = [guide_rec("2", "body", paragraphs=["짧은 단락 " + str(i) + " " + "가" * 300 for i in range(8)])]
    chunks, _ = chunk.chunk_guide(src(GUIDE_RAW), recs, CITER, tagger(tmp_path, "G"))
    assert [c["chunk_id"] for c in chunks] == [f"G:2:p0{i}@v2025-07" for i in range(1, 4)]
    assert all(len(c["text"]) <= chunk.TARGET_CHARS for c in chunks)
    assert chunks[0]["text"].count("짧은 단락") == 3, "3 × ~310 chars fit the 1,000-char target"


def test_spam_appendix_qa_items_are_their_own_units_with_group_article(tmp_path):
    raw = {**GUIDE_RAW, "doc_code": "S", "law_area": "network", "version": "v2025-12", "published_date": "2025-12", "basis_date": "2025-10-01",
           "tag_defaults": {"processing_types": ["ad_message"]}, "chunking": {}}
    net = manifest.Manifest(defaults={}, sources=[src({"doc_code": "NETWORK_ACT", "title": "정보통신망법", "source_type": "law",
                                                        "law_area": "network", "in_sample": True,
                                                        "acquisition": {"method": "law_api", "target": "law", "query": "정보통신망법"}})])
    recs = [{"unit_id": "QA-02-01", "kind": "qa", "chapter": "Ⅲ. 부록", "section": None, "subsection": "02. 수신 동의", "page": "20R",
             "group": "02", "group_title": "수신 동의", "group_article": "제50조 제1항", "question": "합성 질문?", "answer": ["- 합성 답."]}]
    chunks, docs = chunk.chunk_guide(src(raw), recs, Citer(net), Tagger("S", raw["tag_defaults"], tmp_path))
    assert [c["chunk_id"] for c in chunks] == ["S:QA-02-01@v2025-12"]
    assert chunks[0]["cited_articles"] == ["NETWORK_ACT:50"], "the group's article is cited even when the text does not"
    assert chunks[0]["processing_types"] == ["ad_message"] and chunks[0]["embed_text"] == chunks[0]["text"]
    assert docs[0]["basis_date"] == "2025-10-01" and docs[0]["published_date"] == "2025-12-01"


def test_qa_book_ids_and_gold_articles(tmp_path):
    raw = {"doc_code": "QA", "title": "합성 질의응답집", "source_type": "qa", "law_area": "pipa", "in_sample": True, "version": "v2025-12",
           "published_date": "2025-12", "acquisition": {"method": "manual_download", "save_path": "x.pdf"}, "parse": {"item": "x"}}
    recs = [{"unit_id": "001", "n": 1, "chapter": "Ⅰ. 정의", "question": "합성 질문 하나?", "answer": ["합성 답. 보호법 제15조 참조."],
             "gold_articles": [("17", None), ("28", "8")], "page": "13"},
            {"unit_id": "002", "n": 2, "chapter": None, "question": "긴 답?", "answer": ["합성 문장이다. " * 300], "gold_articles": [], "page": "14"}]
    chunks, docs = chunk.chunk_qa_book(src(raw), recs, CITER, tagger(tmp_path, "QA"))
    ids = [c["chunk_id"] for c in chunks]
    assert ids[0] == "QA:001@v2025-12" and ids[1:3] == ["QA:002:p01@v2025-12", "QA:002:p02@v2025-12"]
    assert chunks[0]["cited_articles"] == ["PIPA:15", "PIPA:17", "PIPA:28-8"], "text citations first, then contents gold keys"
    assert chunks[0]["section_path"] == "Ⅰ. 정의 > Q1" and chunks[1]["section_path"] == "Q2"
    assert chunks[0]["text"] == "질문: 합성 질문 하나?\n답변: 합성 답. 보호법 제15조 참조."
    assert docs[0]["document_id"] == "QA@v2025-12"


# ---------------------------------------------------------------- helpers
def test_merge_and_sentence_split_rules():
    assert chunk.merge(["a" * 400, "b" * 400, "c" * 400]) == ["a" * 400 + "\n" + "b" * 400, "c" * 400]
    long = "문장이다. " * 500  # > MAX_CHARS → cut at sentence ends into ≤ TARGET pieces
    parts = chunk.merge([long])
    assert len(parts) > 1 and all(len(p) <= chunk.TARGET_CHARS for p in parts) and "".join(parts).replace(" ", "") == long.replace(" ", "")


def test_iso_month_and_prefix_for():
    assert chunk.iso_month("2025-07") == "2025-07-01" and chunk.iso_month("2025-12-15") == "2025-12-15" and chunk.iso_month(None) is None
    s = src({**PIPA_RAW, "chunking": {"prefix": "개인정보 보호법 > {조 제목} > {없음}"}})
    assert chunk.prefix_for(s, {"조 제목": "제공", "없음": None}) == "개인정보 보호법 > 제공", "empty values drop their segment"
    assert chunk.prefix_for(s, {"조 제목": "제공"}) == "개인정보 보호법 > 제공 > {없음}", "unknown placeholders stay literal"
    assert chunk.prefix_for(src(DECREE_RAW), {}) == ""
