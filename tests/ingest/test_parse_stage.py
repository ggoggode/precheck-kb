"""parse stage runner: raw dir → data/parsed/{doc}.jsonl, idempotent. Uses the fixtures as raw files."""
import shutil
from pathlib import Path

from ingest import manifest, parse

FIXTURES = Path(__file__).parent / "fixtures"


def src(doc_code, source_type, acquisition, **extra) -> manifest.Source:
    raw = {"doc_code": doc_code, "title": acquisition.get("query", doc_code), "source_type": source_type,
           "in_sample": True, "acquisition": acquisition, **extra}
    return manifest.Source(doc_code, raw["title"], source_type, True, acquisition, raw)


def setup(tmp_path: Path) -> manifest.Manifest:
    raw = tmp_path / "raw"
    (raw / "PIPA").mkdir(parents=True)
    (raw / "PREC").mkdir()
    shutil.copy(FIXTURES / "law_pipa.json", raw / "PIPA" / "2026-09-11.json")
    (raw / "PIPA" / "2026-09-11.meta.json").write_text("{}")  # sidecar must be ignored
    shutil.copy(FIXTURES / "prec_2016do13263.json", raw / "PREC" / "2016do13263.json")
    return manifest.Manifest(defaults={"raw_dir": str(raw)}, sources=[
        src("PIPA", "law", {"method": "law_api", "target": "law", "query": "개인정보 보호법"}),
        src("PREC", "precedent", {"method": "law_api", "target": "prec", "query": "2016도13263"},
            chunk_id="PREC:2016do13263"),
        src("QA", "qa", {"method": "manual_download", "save_path": "x.pdf"}),
    ])


def test_writes_jsonl_and_is_idempotent(tmp_path):
    m, out = setup(tmp_path), tmp_path / "parsed"
    stats = parse.run(m, doc=None, sample=True, out_dir=out, out=lambda *_: None)
    first = {p.name: p.read_text() for p in out.iterdir()}
    assert set(first) == {"PIPA.jsonl", "PREC.jsonl"}
    assert (stats["PIPA"].files, stats["PIPA"].articles, stats["PIPA"].repealed, stats["PIPA"].with_pending) == (1, 8, 1, 2)
    assert stats["PREC"].cases == 1 and stats["PREC"].holdings == 2
    assert "parse:" in stats["QA"].notes[0]  # manual_download without a parse: block → note, no file
    parse.run(m, doc=None, sample=True, out_dir=out, out=lambda *_: None)
    assert {p.name: p.read_text() for p in out.iterdir()} == first


def test_prec_citations_use_manifest_law_names(tmp_path):
    m = setup(tmp_path)
    assert parse.law_codes(m) == {"개인정보 보호법": "PIPA"}
