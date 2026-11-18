"""fetch stage, no network: httpx.MockTransport with the response keys seen in real calls."""
import json
from pathlib import Path

import httpx
import pytest

from ingest import fetch, manifest

DEFAULTS = {"law_api": {
    "search_endpoint": "https://law.test/DRF/lawSearch.do",
    "service_endpoint": "https://law.test/DRF/lawService.do",
    "params": {"OC": "${LAW_OC}", "type": "JSON"},
}}

LAW_SEARCH = {"LawSearch": {"resultCode": "00", "law": [
    {"법령명한글": "개인정보 보호법", "법령일련번호": "283839", "시행일자": "20260911", "현행연혁코드": "현행",
     "법령상세링크": "/DRF/lawService.do?OC=secret-oc&target=law&MST=283839"},
    {"법령명한글": "개인정보 보호법 시행령", "법령일련번호": "291731", "시행일자": "20261110", "현행연혁코드": "현행"},
]}}
PREC_SEARCH = {"PrecSearch": {"prec": [
    {"사건번호": "2024도8121", "판례일련번호": "614041", "선고일자": "2025.12.11"},
    {"사건번호": "2016도13263", "판례일련번호": "184700", "선고일자": "2017.04.07"},
]}}
LAW_BODY = {"법령": {"기본정보": {"시행일자": "20260911"}, "조문": {"조문단위": []}}}
EFLAW_SEARCH = json.loads((Path(__file__).parent / "fixtures" / "eflaw_search_pipa.json").read_text(encoding="utf-8"))
EFLAW_BODY = {"법령": {"기본정보": {"시행일자": "20251002"}, "조문": {"조문단위": []}}}
PREC_BODY = {"PrecService": {"사건번호": "2016도13263", "판례내용": "【이 유】 ..."}}


def source(**over) -> manifest.Source:
    raw = {"doc_code": "PIPA", "title": "개인정보 보호법", "source_type": "law", "in_sample": True,
           "acquisition": {"method": "law_api", "target": "law", "query": "개인정보 보호법"}, **over}
    return manifest.Source(raw["doc_code"], raw["title"], raw["source_type"], raw["in_sample"],
                           raw["acquisition"], raw)


def api_with(handler, calls: list | None = None) -> fetch.LawApi:
    def wrapped(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        return httpx.Response(200, json=handler(request))
    return fetch.LawApi(DEFAULTS, httpx.Client(transport=httpx.MockTransport(wrapped)))


def router(request: httpx.Request) -> dict:
    target = request.url.params["target"]
    if request.url.path.endswith("lawSearch.do"):
        return {"law": LAW_SEARCH, "eflaw": EFLAW_SEARCH}.get(target, PREC_SEARCH)
    if target == "eflaw":
        assert request.url.params["efYd"] == "20251002"
        return EFLAW_BODY
    return LAW_BODY if target == "law" else PREC_BODY


@pytest.fixture(autouse=True)
def oc(monkeypatch):
    monkeypatch.setenv("LAW_OC", "secret-oc")


def test_law_exact_title_match_saves_by_effective_date(tmp_path):
    calls: list[httpx.Request] = []
    f = fetch.fetch_law_api(source(), api_with(router, calls), tmp_path)
    assert (f.id_param, f.id, f.date) == ("MST", "283839", "2026-09-11")
    assert f.path == tmp_path / "PIPA" / "2026-09-11.json"
    assert json.loads(f.path.read_text()) == LAW_BODY
    assert calls[1].url.params["MST"] == "283839" and calls[1].url.params["OC"] == "secret-oc"


def test_meta_sidecar_drops_link_with_oc(tmp_path):
    f = fetch.fetch_law_api(source(), api_with(router), tmp_path)
    meta_text = f.path.with_suffix(".meta.json").read_text()
    assert "secret-oc" not in meta_text and "secret-oc" not in f.path.read_text()
    assert json.loads(meta_text)["MST"] == "283839"


def test_prec_exact_case_number_named_by_chunk_id(tmp_path):
    s = source(doc_code="PREC", source_type="precedent", chunk_id="PREC:2016do13263",
               acquisition={"method": "law_api", "target": "prec", "query": "2016도13263"})
    f = fetch.fetch_law_api(s, api_with(router), tmp_path)
    assert (f.id_param, f.id, f.date) == ("ID", "184700", "2017-04-07")
    assert f.path == tmp_path / "PREC" / "2016do13263.json"


def test_idempotent_skip_without_service_call(tmp_path):
    fetch.fetch_law_api(source(), api_with(router), tmp_path)
    calls: list[httpx.Request] = []
    f = fetch.fetch_law_api(source(), api_with(router, calls), tmp_path)
    assert f.skipped and [c.url.path for c in calls] == ["/DRF/lawSearch.do"]


def test_no_exact_match_is_error(tmp_path):
    s = source(acquisition={"method": "law_api", "target": "law", "query": "개인정보"})
    with pytest.raises(fetch.FetchError, match="expected 1 exact match"):
        fetch.fetch_law_api(s, api_with(router), tmp_path)


def test_auth_failure_message(tmp_path):
    api = api_with(lambda r: {"result": "사용자 정보 검증에 실패하였습니다.", "msg": "IP 등록"})
    with pytest.raises(fetch.FetchError, match="rejected"):
        fetch.fetch_law_api(source(), api, tmp_path)


def test_service_not_found(tmp_path):
    def h(r):
        return LAW_SEARCH if r.url.path.endswith("lawSearch.do") else {"Law": "일치하는 법령이 없습니다."}
    with pytest.raises(fetch.FetchError, match="lawService"):
        fetch.fetch_law_api(source(), api_with(h), tmp_path)


def test_history_hits_newest_before_current_one_per_date():
    hits = EFLAW_SEARCH["LawSearch"]["law"]
    got = fetch.history_hits(source(), hits, "2026-09-11", 2)
    assert [(h["시행일자"], h["법령일련번호"]) for h in got] == [("20251002", "270351"), ("20250313", "248613")]
    assert fetch.history_hits(source(), hits, "2026-09-11", 0) == []
    # 시행예정 rows (later than the current 시행일자) and other titles never qualify
    assert all(fetch.iso(h["시행일자"]) < "2026-09-11" for h in fetch.history_hits(source(), hits, "2026-09-11", 9))
    assert len(fetch.history_hits(source(), hits, "2026-09-11", 9)) == 3


def test_history_fetches_previous_version_via_eflaw(tmp_path):
    calls: list[httpx.Request] = []
    api = api_with(router, calls)
    cur = fetch.fetch_law_api(source(), api, tmp_path)
    got = fetch.fetch_history(source(), api, tmp_path, cur.date, 1)
    assert [(f.target, f.id, f.date, f.skipped) for f in got] == [("eflaw", "270351", "2025-10-02", False)]
    assert got[0].path == tmp_path / "PIPA" / "2025-10-02.json"
    assert json.loads(got[0].path.read_text()) == EFLAW_BODY
    svc = [c for c in calls if c.url.path.endswith("lawService.do")]
    assert [(c.url.params["target"], c.url.params["MST"]) for c in svc] == [("law", "283839"), ("eflaw", "270351")]
    assert svc[1].url.params["efYd"] == "20251002"
    meta = json.loads(got[0].path.with_suffix(".meta.json").read_text())
    assert meta["target"] == "eflaw" and meta["efYd"] == "20251002" and "secret-oc" not in json.dumps(meta)
    # second run: lawSearch only, no lawService
    calls.clear()
    again = fetch.fetch_history(source(), api, tmp_path, cur.date, 1)
    assert again[0].skipped and [c.url.path for c in calls] == ["/DRF/lawSearch.do"]


def test_history_only_for_law_target_and_positive_n(tmp_path):
    calls: list[httpx.Request] = []
    api = api_with(router, calls)
    assert fetch.fetch_history(source(), api, tmp_path, "2026-09-11", 0) == []
    prec = source(doc_code="PREC", source_type="precedent", chunk_id="PREC:2016do13263",
                  acquisition={"method": "law_api", "target": "prec", "query": "2016도13263"})
    assert fetch.fetch_history(prec, api, tmp_path, "2017-04-07", 1) == []
    assert calls == []


def test_run_prints_history_line_when_manifest_asks(tmp_path):
    s = source(acquisition={"method": "law_api", "target": "law", "query": "개인정보 보호법", "history_versions": 1})
    m = manifest.Manifest(defaults={"raw_dir": str(tmp_path), **DEFAULTS}, sources=[s])
    lines: list[str] = []
    assert fetch.run(m, doc=None, sample=False, method=None, api=api_with(router), out=lines.append) == 0
    assert [ln.split()[0:3] for ln in lines] == [["fetched", "PIPA", "law"], ["fetched", "PIPA", "eflaw"]]
    assert "date=2025-10-02" in lines[1]


def test_unsupported_target(tmp_path):
    s = source(acquisition={"method": "law_api", "target": "expc", "query": "x"})
    with pytest.raises(fetch.FetchError, match="not supported"):
        fetch.fetch_law_api(s, api_with(router), tmp_path)


def test_missing_oc_is_error(monkeypatch):
    monkeypatch.delenv("LAW_OC")
    with pytest.raises(SystemExit, match="LAW_OC"):
        fetch.LawApi(DEFAULTS)


def test_manual_download_missing_is_not_error(tmp_path):
    s = source(doc_code="G", acquisition={"method": "manual_download", "landing_url": "https://x",
                                          "save_path": str(tmp_path / "nope.pdf")})
    m = manifest.Manifest(defaults={"raw_dir": str(tmp_path)}, sources=[s])
    lines: list[str] = []
    assert fetch.run(m, doc=None, sample=False, method=None, out=lines.append) == 0
    assert "missing" in lines[0] and "https://x" in lines[0]


@pytest.mark.parametrize("raw, want", [("20260911", "2026-09-11"), ("2017.04.07", "2017-04-07")])
def test_iso(raw, want):
    assert fetch.iso(raw) == want


def test_repo_manifest_sample_law_api_entries():
    m = manifest.load(Path("data/sources.yaml"))
    picked = m.select(sample=True, method="law_api")
    assert [s.doc_code for s in picked] == ["PIPA", "PIPA_DECREE", "NETWORK_ACT", "PREC"]
    assert {s.target for s in picked} <= set(fetch.TARGETS)


# ---------------------------------------------------------------- admrul (행정규칙) / ppc (개인정보보호위원회 결정문)
ADMRUL_SEARCH = {"AdmRulSearch": {"admrul": [
    {"행정규칙명": "표준 개인정보 보호지침", "행정규칙일련번호": "2100000200000", "시행일자": "20240101", "현행연혁구분": "연혁"},
    {"행정규칙명": "표준 개인정보 보호지침", "행정규칙일련번호": "2100000257592", "시행일자": "20250411", "현행연혁구분": "현행",
     "행정규칙상세링크": "/DRF/lawService.do?OC=secret-oc&target=admrul&ID=2100000257592"},
    {"행정규칙명": "표준 개인정보 보호지침 해설", "행정규칙일련번호": "1", "시행일자": "20250101", "현행연혁구분": "현행"},
]}}
ADMRUL_BODY = {"AdmRulService": {"행정규칙기본정보": {"시행일자": "20250411"}, "조문내용": []}}
PPC_BODY = {"PpcService": {"의결서": {"안건번호": "제2026-011-075호", "안건명": "합성 안건", "의결연월일": "2026.6.10."}}}


def admrul_router(request: httpx.Request) -> dict:
    target = request.url.params["target"]
    if request.url.path.endswith("lawSearch.do"):
        assert target == "admrul"
        return ADMRUL_SEARCH
    return ADMRUL_BODY if target == "admrul" else PPC_BODY


def test_admrul_exact_current_title_saves_by_effective_date(tmp_path):
    s = source(doc_code="STD_GUIDELINE", source_type="notice",
               acquisition={"method": "law_api", "target": "admrul", "query": "표준 개인정보 보호지침"})
    calls: list[httpx.Request] = []
    f = fetch.fetch_law_api(s, api_with(admrul_router, calls), tmp_path)
    assert (f.id_param, f.id, f.date) == ("ID", "2100000257592", "2025-04-11")
    assert f.path == tmp_path / "STD_GUIDELINE" / "2025-04-11.json"
    assert calls[1].url.params["ID"] == "2100000257592"
    assert "secret-oc" not in f.path.with_suffix(".meta.json").read_text()


def test_decision_is_fetched_by_pinned_serial_without_search(tmp_path):
    s = source(doc_code="PIPC_DEC", source_type="decision", chunk_id="PIPC_DEC:2026-011-075",
               acquisition={"method": "law_api", "target": "ppc", "id": 10991})
    calls: list[httpx.Request] = []
    f = fetch.fetch_law_api(s, api_with(admrul_router, calls), tmp_path)
    assert len(calls) == 1 and calls[0].url.params["ID"] == "10991" and calls[0].url.path.endswith("lawService.do")
    assert (f.date, f.path, f.skipped) == ("2026-06-10", tmp_path / "PIPC_DEC" / "2026-011-075.json", False)
    again = fetch.fetch_law_api(s, api_with(admrul_router, calls), tmp_path)
    assert again.skipped and again.date == "2026-06-10" and len(calls) == 1


def test_decision_without_id_or_date_is_an_error(tmp_path):
    s = source(doc_code="PIPC_DEC", acquisition={"method": "law_api", "target": "ppc"})
    with pytest.raises(fetch.FetchError, match="acquisition.id"):
        fetch.fetch_law_api(s, api_with(admrul_router), tmp_path)
    s = source(doc_code="PIPC_DEC", acquisition={"method": "law_api", "target": "ppc", "id": 1})
    undated = lambda request: {"PpcService": {"의결서": {"안건번호": "x", "의결연월일": None}}}  # noqa: E731
    with pytest.raises(fetch.FetchError, match="no 의결서 body"):
        fetch.fetch_law_api(s, api_with(undated), tmp_path)


@pytest.mark.parametrize(("raw", "want"), [("20260911", "2026-09-11"), ("2017.04.07", "2017-04-07"),
                                           ("2026.6.10.", "2026-06-10")])
def test_iso_accepts_unpadded_dotted_dates(raw, want):
    assert fetch.iso(raw) == want
