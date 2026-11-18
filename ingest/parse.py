"""parse stage: data/raw/{doc}/… → data/parsed/{doc}.jsonl (overwritten each run → idempotent).

law_api target law  → law_parser (every raw version file in data/raw/{doc}/)
law_api target prec → prec_parser (the file named by the entry's chunk_id)
law_api target admrul → admrul_parser (every raw version file; 고시 articles in the law record shape)
law_api target ppc → dec_parser (the file named by the entry's chunk_id; 개인정보보호위원회 결정문)
manual_download     → pdf_parser, driven by the entry's `parse:` block (skipped if the PDF is missing)
Also writes data/parsed/{doc}.stats.json (counts used by the contents-page gate).
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

from ingest import admrul_parser, dec_parser, law_parser, pdf_parser, prec_parser
from ingest.manifest import Manifest, Source

PARSED_DIR = Path("data/parsed")


@dataclass
class DocStats:
    doc_code: str
    files: int = 0
    articles: int = 0
    paragraphs: int = 0
    repealed: int = 0
    with_pending: int = 0
    cases: int = 0
    holdings: int = 0
    summary: int = 0
    reasoning: int = 0
    notes: list[str] = field(default_factory=list)
    pdf: dict = field(default_factory=dict)


def law_codes(manifest: Manifest) -> dict[str, str]:
    """Exact law name → doc_code, from law/decree entries (query and title)."""
    codes: dict[str, str] = {}
    for s in manifest.sources:
        if s.source_type in ("law", "decree") and s.method != "reference_only":
            for name in (s.query, s.title):
                if name:
                    codes.setdefault(name, s.doc_code)
    return codes


def raw_files(raw_dir: Path, doc_code: str) -> list[Path]:
    return sorted(p for p in (raw_dir / doc_code).glob("*.json") if not p.name.endswith(".meta.json"))


def dec_parser_case(source: Source) -> str:
    chunk_id = source.raw.get("chunk_id")
    return chunk_id.split(":", 1)[1] if chunk_id else str(source.acquisition["id"])


def parse_source(source: Source, raw_dir: Path, codes: dict[str, str], stats: DocStats) -> list[dict]:
    if source.target == "law":
        records = []
        for path in raw_files(raw_dir, source.doc_code):
            body = json.loads(path.read_text(encoding="utf-8"))
            recs = law_parser.parse_law(body, doc_code=source.doc_code, select=source.acquisition.get("select"))
            stats.files += 1
            stats.articles += len(recs)
            stats.paragraphs += sum(len(r["paragraphs"]) for r in recs)
            stats.repealed += sum(r["is_repealed"] for r in recs)
            stats.with_pending += sum(bool(r["pending_provisions"]) for r in recs)
            if not source.acquisition.get("select"):
                stats.notes += [f"pending part matched no article: {p}"
                                for p in law_parser.unmatched_pending(body, recs)]
            records += recs
        return records
    if source.target == "prec":
        case_id = source.raw["chunk_id"].split(":", 1)[1]
        path = raw_dir / source.doc_code / f"{case_id}.json"
        if not path.exists():
            stats.notes.append(f"missing {path} (run fetch first)")
            return []
        rec = prec_parser.parse_prec(json.loads(path.read_text(encoding="utf-8")),
                                     doc_code=source.doc_code, case_id=case_id, law_codes=codes)
        stats.files += 1
        stats.cases += 1
        stats.holdings += len(rec["holdings"])
        stats.summary += len(rec["summary"])
        stats.reasoning += len(rec["reasoning"])
        return [rec]
    if source.target == "admrul":
        records = []
        for path in raw_files(raw_dir, source.doc_code):
            body = json.loads(path.read_text(encoding="utf-8"))
            recs = admrul_parser.parse_admrul(body, doc_code=source.doc_code, select=source.acquisition.get("select"))
            stats.files += 1
            stats.articles += len(recs)
            stats.paragraphs += sum(len(r["paragraphs"]) for r in recs)
            stats.repealed += sum(r["is_repealed"] for r in recs)
            if n := admrul_parser.appendix_count(body):
                stats.notes.append(f"{n} 별표 not chunked ({path.name})")
            records += recs
        return records
    if source.target == "ppc":
        case_id = dec_parser_case(source)
        path = raw_dir / source.doc_code / f"{case_id}.json"
        if not path.exists():
            stats.notes.append(f"missing {path} (run fetch first)")
            return []
        rec = dec_parser.parse_decision(json.loads(path.read_text(encoding="utf-8")),
                                        doc_code=source.doc_code, case_id=case_id)
        stats.files += 1
        stats.cases += 1
        stats.summary += len(rec["summary"])
        stats.reasoning += len(rec["reasoning"])
        return [rec]
    stats.notes.append(f"target {source.target!r} has no parser yet")
    return []


def parse_pdf_source(source: Source, manifest: Manifest, stats: DocStats) -> list[dict]:
    cfg = source.raw.get("parse")
    path = Path(source.acquisition.get("save_path", ""))
    if not cfg:
        stats.notes.append("no parse: block in sources.yaml")
        return []
    if "{" in str(path) or not path.exists():
        stats.notes.append(f"missing {path} → skipped (download from {source.acquisition.get('landing_url')})")
        return []
    result = pdf_parser.parse_pdf(path, cfg, manifest.defaults.get("pdf", {}))
    stats.files = len(result.records)
    stats.pdf = result.stats
    return [{"doc_code": source.doc_code, **r} for r in result.records]


def run(manifest: Manifest, *, doc: str | None, sample: bool, method: str | None = None,
        out_dir: Path = PARSED_DIR, out=print) -> dict[str, DocStats]:
    raw_dir = Path(manifest.defaults.get("raw_dir", "data/raw"))
    codes = law_codes(manifest)
    by_doc: dict[str, list[dict]] = {}
    stats: dict[str, DocStats] = {}
    for source in manifest.select(doc=doc, sample=sample, method=method):
        st = stats.setdefault(source.doc_code, DocStats(source.doc_code))
        if source.method == "law_api":
            by_doc.setdefault(source.doc_code, []).extend(parse_source(source, raw_dir, codes, st))
        elif source.method == "manual_download":
            records = parse_pdf_source(source, manifest, st)
            if records:  # a missing PDF never overwrites existing parsed output
                by_doc.setdefault(source.doc_code, []).extend(records)
    out_dir.mkdir(parents=True, exist_ok=True)
    for doc_code, records in by_doc.items():
        path = out_dir / f"{doc_code}.jsonl"
        with path.open("w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for doc_code, st in stats.items():
        if st.pdf:
            (out_dir / f"{doc_code}.stats.json").write_text(json.dumps(st.pdf, ensure_ascii=False, indent=1))
    for st in stats.values():
        if st.pdf:
            shown = {k: v for k, v in st.pdf.items() if k not in ("pages_skipped",)}
            out(f"{st.doc_code:12} records={st.files} {json.dumps(shown, ensure_ascii=False)}")
        elif st.cases:
            out(f"{st.doc_code:12} cases={st.cases} holdings={st.holdings} summary={st.summary} "
                f"reasoning_paragraphs={st.reasoning}")
        elif st.files:
            out(f"{st.doc_code:12} articles={st.articles} paragraphs={st.paragraphs} "
                f"repealed={st.repealed} with_pending={st.with_pending}")
        for n in st.notes:
            out(f"{st.doc_code:12} note: {n}")
    return stats
