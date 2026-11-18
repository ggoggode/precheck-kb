"""chunk stage: data/parsed/{doc}.jsonl → data/chunks/{doc}.jsonl (+ {doc}.documents.jsonl). Overwritten each run.

chunk_id (docs/agent/contract.md): unit id + optional ":{part}", version always last after "@".
  law/decree   {CODE}:{조}[:{항}]@v{effective_date}      long 항 → {…}:{항}:p01@v…
  precedent    PREC:{case}:h{n} (판시사항) / :s{n} (판결요지 [n]) / :r{NN} (이유, ~1,000 chars merged)
  notice       {CODE}:{조}[:{항}]@v{effective_date}      행정규칙(고시), same rule as law
  decision     {CODE}:{case}:o{NN} (주문) / :s{NN} (주요내용·배경·결정요지) / :r{NN} (이유, ~1,000 chars merged)
  guide        {CODE}:{unit}:p{NN}@v{ver} body, :q{NN} 질의응답, :c{NN} 사례, :n{NN} 참고, :j{NN} 판례
               SPAM appendix Q&A: {CODE}:QA-{group}-{n}@v{ver}
  qa           QA:{n:03d}@v{ver}                           > MAX_CHARS → {…}:p01@v…
text = display text; embed_text = manifest chunking.prefix (if any) + "\n" + text; content_hash = sha256(embed_text).
Deleted paragraphs ("③ 삭제 <…>") stay in parsed output but are skipped here.
"""
import hashlib
import json
import re
from pathlib import Path

from ingest.manifest import Manifest, Source
from ingest.tag import Citer, Tagger

PARSED_DIR = Path("data/parsed")
CHUNKS_DIR = Path("data/chunks")
TARGET_CHARS = 1000   # merge adjacent paragraphs up to this size
MAX_CHARS = 2000      # a unit above this is split into parts
MIN_CHARS = 50        # body pieces below this are merged forward
SPLIT_ARTICLE_CHARS = 1000  # law articles above this are split by paragraph when chunking.split_long_by=paragraph
BOX_PART = {"qa": "q", "case": "c", "note": "n", "precedent": "j"}
BOX_LABEL = {"qa": "질의 응답", "case": "사례", "note": "참고", "precedent": "판례"}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def merge(paragraphs: list[str], target: int = TARGET_CHARS) -> list[str]:
    """Adjacent paragraphs merged up to ~target chars; a single paragraph above MAX_CHARS is cut at sentences."""
    out: list[str] = []
    for p in paragraphs:
        for piece in _sentences(p) if len(p) > MAX_CHARS else [p]:
            if out and len(out[-1]) + 1 + len(piece) <= target:
                out[-1] += "\n" + piece
            else:
                out.append(piece)
    return out


def _sentences(text: str, target: int = TARGET_CHARS) -> list[str]:
    parts = re.split(r"(?<=[.?!다음함])\s+", text)
    out: list[str] = []
    for s in parts:
        if out and len(out[-1]) + 1 + len(s) <= target:
            out[-1] += " " + s
        else:
            out.append(s)
    return out


def iso_month(v) -> str | None:
    """manifest published_date: 2025-07 / "2025-07" / date → ISO date (day 01 when only the month is known)."""
    if v is None:
        return None
    s = str(v)
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else f"{s[:7]}-01"


def prefix_for(source: Source, values: dict) -> str:
    tmpl = (source.raw.get("chunking") or {}).get("prefix")
    if not tmpl:
        return ""
    out = tmpl
    for k, v in values.items():
        out = out.replace("{" + k + "}", v or "")
    return " > ".join(p.strip() for p in out.split(">") if p.strip())


def finish(row: dict, prefix: str) -> dict:
    row["embed_text"] = f"{prefix}\n{row['text']}" if prefix else row["text"]
    row["content_hash"] = sha(row["embed_text"])
    return row


def _base_row(source: Source, document_id: str, version: str | None) -> dict:
    return {
        "document_id": document_id, "doc_code": source.doc_code, "version": version,
        "source_type": source.source_type, "source_title": source.title, "law_area": source.raw.get("law_area"),
        "article": None, "article_key": None, "section_path": None,
        "effective_date": None, "amended_date": None, "published_date": None, "decision_date": None,
        "cited_articles": [], "cited_articles_old": [], "url": None,
        "is_superseded": source.raw.get("kb_status") == "superseded", "is_repealed": False,
        "pending_provisions": [],
    }


# ---------------------------------------------------------------- laws
def chunk_law(source: Source, records: list[dict], citer: Citer, tagger: Tagger) -> tuple[list[dict], list[dict]]:
    chunks, docs = [], {}
    split = (source.raw.get("chunking") or {}).get("split_long_by") == "paragraph"
    for r in records:
        ver = r["version"]
        doc_id = f"{source.doc_code}@v{ver}"
        docs[doc_id] = {
            "document_id": doc_id, "doc_code": source.doc_code, "version": ver, "title": source.title,
            "source_type": source.source_type, "law_area": source.raw.get("law_area"),
            "published_date": r["promulgated_date"] or ver, "effective_date": ver, "url": None,
            "is_superseded": False, "is_repealed": False, "basis_date": None,
        }
        live = [p for p in r["paragraphs"] if not p["deleted"]]
        header = r["text"].split("\n", 1)[0]
        note_lines = [ln for ln in r["text"].split("\n") if ln.startswith("[") and ln.endswith("]")]
        heading = f"{r['article']}({r['title']})" if r["title"] else r["article"]
        path = " > ".join(x for x in [r["law_title"], r["section_path"], heading] if x)
        prefix = prefix_for(source, {"조 제목": r["title"] or r["article"]})
        article_text = "\n".join([header, *(p["text"] for p in live), *note_lines])
        numbered = [p for p in live if p["no"] is not None]
        units: list[tuple[str, str, str, str, int | None]] = []  # (id_base, article, key, text, paragraph)
        base_key = r["article_key"]
        if split and len(article_text) > SPLIT_ARTICLE_CHARS and len(numbered) >= 2 and len(numbered) == len(live):
            for p in numbered:
                units.append((f"{base_key}:{p['no']}", f"{r['article']} 제{p['no']}항", f"{base_key}:{p['no']}",
                              p["text"], p["no"]))
        else:
            units.append((base_key, r["article"], base_key, article_text, None))
        for id_base, article, key, text, para in units:
            pieces = [text] if len(text) <= MAX_CHARS else merge(text.split("\n"))
            pending = [{"part": x["part"], "effective_date": x["effective_date"]} for x in r["pending_provisions"]
                       if para is None or x["paragraph"] in (None, para)]
            for i, piece in enumerate(pieces, 1):
                cid = f"{id_base}@v{ver}" if len(pieces) == 1 else f"{id_base}:p{i:02d}@v{ver}"
                row = _base_row(source, doc_id, ver)
                row.update({
                    "chunk_id": cid, "text": piece, "article": article, "article_key": key,
                    "section_path": path + (f" > 제{para}항" if para else ""),
                    "effective_date": ver, "amended_date": r["amended_date"], "published_date": r["promulgated_date"],
                    "cited_articles": citer.cite(piece, source.raw.get("law_area")),
                    "is_repealed": r["is_repealed"], "pending_provisions": pending,
                    **tagger.tags(base_key, key, cid),
                })
                chunks.append(finish(row, prefix))
    return chunks, list(docs.values())


# ---------------------------------------------------------------- precedent
def chunk_prec(source: Source, records: list[dict], citer: Citer, tagger: Tagger) -> tuple[list[dict], list[dict]]:
    chunks, docs = [], []
    for r in records:
        base = source.raw.get("chunk_id") or f"{source.doc_code}:{r['case_id']}"
        docs.append({
            "document_id": base, "doc_code": source.doc_code, "version": r["decision_date"], "title": source.title,
            "source_type": source.source_type, "law_area": source.raw.get("law_area"),
            "published_date": r["decision_date"], "effective_date": None, "url": None,
            "is_superseded": False, "is_repealed": False, "basis_date": None,
        })
        parts = [(f"h{h['n']}", f"판시사항 [{h['n']}]", h["text"]) for h in r["holdings"]]
        parts += [(f"s{s['n']}", f"판결요지 [{s['n']}]", s["text"]) for s in r["summary"]]
        parts += [(f"r{i:02d}", "이유", t) for i, t in enumerate(merge(r["reasoning"]), 1)]
        for part, label, text in parts:
            cid = f"{base}:{part}"
            row = _base_row(source, base, None)
            row.update({
                "chunk_id": cid, "text": text, "section_path": f"{source.title} > {label}",
                "decision_date": r["decision_date"],
                "cited_articles": r["cited_articles"], "cited_articles_old": r["cited_articles_old"],
                **tagger.tags(base, cid),
            })
            chunks.append(finish(row, prefix_for(source, {})))
    return chunks, docs


# ---------------------------------------------------------------- decision (개인정보보호위원회 결정문)
def chunk_dec(source: Source, records: list[dict], citer: Citer, tagger: Tagger) -> tuple[list[dict], list[dict]]:
    """One document per decision. The stored doc_code is the case base (PIPC_DEC:{의안번호}), not the manifest
    doc_code: the repository marks a document superseded when a newer document shares its doc_code, which is right
    for versions of one law but would hide every decision except the latest one."""
    chunks, docs = [], []
    area = source.raw.get("law_area")
    for r in records:
        base = source.raw.get("chunk_id") or f"{source.doc_code}:{r['case_id']}"
        docs.append({
            "document_id": base, "doc_code": base, "version": r["decision_date"], "title": source.title,
            "source_type": source.source_type, "law_area": area,
            "published_date": r["decision_date"], "effective_date": None, "url": None,
            "is_superseded": False, "is_repealed": False, "basis_date": None,
        })
        parts = [(f"o{i:02d}", "주문", t) for i, t in enumerate(merge([r["order"]]) if r["order"] else [], 1)]
        n = 0
        for s in r["summary"]:
            for t in merge([s["text"]]):
                n += 1
                parts.append((f"s{n:02d}", s["field"], t))
        n = 0
        for sec in r["reasoning"]:
            label = f"이유 {sec['label']}" if sec["label"] else "이유"
            for t in merge([sec["text"]]):
                n += 1
                parts.append((f"r{n:02d}", label, t))
        for part, label, text in parts:
            cid = f"{base}:{part}"
            row = _base_row(source, base, None)
            row.update({
                "chunk_id": cid, "doc_code": base, "text": text, "section_path": f"{source.title} > {label}",
                "decision_date": r["decision_date"],
                "cited_articles": citer.cite(text, area),
                **tagger.tags(base, cid),
            })
            chunks.append(finish(row, prefix_for(source, {})))
    return chunks, docs


# ---------------------------------------------------------------- guides / qa (PDF)
def _pdf_document(source: Source) -> tuple[str, str, dict]:
    ver_tag = str(source.raw["version"])           # "v2025-07"
    ver = ver_tag[1:] if ver_tag.startswith("v") else ver_tag
    doc_id = f"{source.doc_code}@v{ver}"
    doc = {
        "document_id": doc_id, "doc_code": source.doc_code, "version": ver, "title": source.title,
        "source_type": source.source_type, "law_area": source.raw.get("law_area"),
        "published_date": iso_month(source.raw.get("published_date")) or f"{ver[:7]}-01",
        "effective_date": None, "url": None,
        "is_superseded": source.raw.get("kb_status") == "superseded", "is_repealed": False,
        "basis_date": str(source.raw["basis_date"]) if source.raw.get("basis_date") else None,
    }
    return doc_id, ver, doc


def _qa_text(question: str, answer: list[str]) -> str:
    return f"질문: {question}\n답변: " + "\n".join(answer)


def chunk_guide(source: Source, records: list[dict], citer: Citer, tagger: Tagger) -> tuple[list[dict], list[dict]]:
    doc_id, ver, doc = _pdf_document(source)
    area = source.raw.get("law_area")
    base_law = citer.base_law.get(area or "")
    chunks: list[dict] = []
    counters: dict[tuple[str, str], int] = {}
    pending_body: dict[str, list[tuple[dict, str]]] = {}

    def emit(unit: str, part: str, text: str, rec: dict, extra_label: str | None = None, cited_extra=()):
        cid = f"{source.doc_code}:{unit}" + (f":{part}" if part else "") + f"@v{ver}"
        path = " > ".join(x for x in [rec.get("chapter"), rec.get("section"), rec.get("subsection"), extra_label] if x)
        row = _base_row(source, doc_id, ver)
        cited = citer.cite(text, area)
        cited += [k for k in cited_extra if k not in cited]
        row.update({"chunk_id": cid, "text": text, "section_path": path, "published_date": doc["published_date"],
                    "cited_articles": cited, **tagger.tags(unit, cid)})
        chapter = re.sub(r"^\S+\.\s*", "", rec.get("chapter") or "")
        section = re.sub(r"^\S+\.\s*", "", rec.get("section") or rec.get("subsection") or "")
        chunks.append(finish(row, prefix_for(source, {"장": chapter, "절": section})))

    def next_no(unit: str, kind: str) -> int:
        counters[(unit, kind)] = counters.get((unit, kind), 0) + 1
        return counters[(unit, kind)]

    for rec in records:
        unit = rec["unit_id"]
        if rec["kind"] == "body":
            pending_body.setdefault(unit, []).append((rec, "\n".join(rec["paragraphs"])))
            continue
        if rec["kind"] == "qa" and unit.startswith("QA-"):  # SPAM appendix item: its own unit
            cited_extra = []
            if rec.get("group_article") and base_law:
                cited_extra = citer.cite(f"법 {rec['group_article']}", area)
            text = _qa_text(rec["question"], rec["answer"])
            pieces = [text] if len(text) <= MAX_CHARS else merge(text.split("\n"))
            for i, piece in enumerate(pieces, 1):
                emit(unit, "" if len(pieces) == 1 else f"p{i:02d}", piece, rec, None, cited_extra)
            continue
        text = _qa_text(rec["question"], rec["answer"]) if rec["kind"] == "qa" else "\n".join(rec["paragraphs"])
        n = next_no(unit, rec["kind"])
        pieces = [text] if len(text) <= MAX_CHARS else merge(text.split("\n"))
        for i, piece in enumerate(pieces):
            suffix = "" if len(pieces) == 1 else "abcdefghijklmnopqrstuvwxyz"[i]
            emit(unit, f"{BOX_PART[rec['kind']]}{n:02d}{suffix}", piece, rec, BOX_LABEL[rec["kind"]])
    # body: merge adjacent paragraphs within a unit, keeping each piece's subsection for section_path
    for unit, items in pending_body.items():
        i = 0
        buf, buf_rec = "", None
        for rec, text in items:
            for para in merge(text.split("\n")):
                new_sub = rec.get("subsection") != buf_rec.get("subsection") if buf_rec else False
                # a tiny buffer (heading-only fragment) is carried into the next piece instead of standing alone
                if buf and len(buf) >= MIN_CHARS and (len(buf) + 1 + len(para) > TARGET_CHARS or new_sub):
                    i += 1
                    emit(unit, f"p{i:02d}", buf, buf_rec)
                    buf = ""
                if not buf:
                    buf_rec = rec
                buf = f"{buf}\n{para}" if buf else para
        if buf:
            i += 1
            emit(unit, f"p{i:02d}", buf, buf_rec)
    return chunks, [doc]


def chunk_qa_book(source: Source, records: list[dict], citer: Citer, tagger: Tagger) -> tuple[list[dict], list[dict]]:
    doc_id, ver, doc = _pdf_document(source)
    area = source.raw.get("law_area")
    base_law = citer.base_law.get(area or "")
    chunks = []
    for r in records:
        base = f"{source.doc_code}:{r['unit_id']}"
        text = _qa_text(r["question"], r["answer"])
        gold = [f"{base_law}:{no}" + (f"-{br}" if br else "") for no, br in r.get("gold_articles", [])] if base_law else []
        pieces = [text] if len(text) <= MAX_CHARS else merge(text.split("\n"))
        for i, piece in enumerate(pieces, 1):
            cid = f"{base}@v{ver}" if len(pieces) == 1 else f"{base}:p{i:02d}@v{ver}"
            row = _base_row(source, doc_id, ver)
            cited = citer.cite(piece, area)
            row.update({"chunk_id": cid, "text": piece, "published_date": doc["published_date"],
                        "section_path": " > ".join(x for x in [r.get("chapter"), f"Q{r['n']}"] if x),
                        "cited_articles": cited + [k for k in gold if k not in cited],
                        **tagger.tags(r["unit_id"], cid)})
            chunks.append(finish(row, prefix_for(source, {})))
    return chunks, [doc]


# ---------------------------------------------------------------- gate / run
def gate(source: Source, parsed_dir: Path, chunks: list[dict]) -> list[str]:
    """Contents-page counts from parse.expect vs parse stats. Returns mismatch messages (empty = pass)."""
    expect = (source.raw.get("parse") or {}).get("expect")
    if not expect:
        return []
    stats_path = parsed_dir / f"{source.doc_code}.stats.json"
    stats = json.loads(stats_path.read_text()) if stats_path.exists() else {}
    units = {re.sub(r":p\d{2}$", "", c["chunk_id"].split("@")[0]) for c in chunks}  # one unit per item, parts folded
    got = {
        "chapters": stats.get("chapters_found"), "sections": stats.get("sections_found"),
        "qa_items": len({u for u in units if ":QA-" in u}),
        "items": len(units),
    }
    return [f"{source.doc_code}: {k} expected {v}, got {got.get(k)}" for k, v in expect.items() if got.get(k) != v]


def chunker_for(source: Source):
    if source.target in ("law", "admrul"):  # admrul_parser emits the law record shape
        return chunk_law
    if source.target == "prec":
        return chunk_prec
    if source.target == "ppc":
        return chunk_dec
    cfg = source.raw.get("parse") or {}
    return chunk_qa_book if "item" in cfg else chunk_guide


def run(manifest: Manifest, *, doc: str | None, sample: bool, method: str | None = None,
        parsed_dir: Path = PARSED_DIR, out_dir: Path = CHUNKS_DIR, tags_dir: Path | None = None,
        out=print) -> dict:
    citer = Citer(manifest)
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, dict] = {}
    per_doc: dict[str, tuple[list, list, list]] = {}
    for source in manifest.select(doc=doc, sample=sample, method=method):
        if source.method not in ("law_api", "manual_download"):
            continue
        path = parsed_dir / f"{source.doc_code}.jsonl"
        if not path.exists():
            out(f"{source.doc_code:12} no parsed file ({path}) → run parse first")
            continue
        records = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if source.target in ("prec", "ppc"):
            case = (source.raw.get("chunk_id") or "").split(":", 1)[-1]
            records = [r for r in records if r.get("case_id") == case]
        tagger = Tagger(source.doc_code, source.raw.get("tag_defaults"), tags_dir or Path("data/tags"))
        chunks, docs = chunker_for(source)(source, records, citer, tagger)
        acc = per_doc.setdefault(source.doc_code, ([], [], []))
        acc[0].extend(chunks)
        acc[1].extend(docs)
        acc[2].extend(gate(source, parsed_dir, chunks))
    for doc_code, (chunks, docs, problems) in per_doc.items():
        ids = [c["chunk_id"] for c in chunks]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            problems.append(f"{doc_code}: duplicate chunk_ids {dupes[:5]}")
        with (out_dir / f"{doc_code}.jsonl").open("w", encoding="utf-8") as f:
            for c in chunks:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        with (out_dir / f"{doc_code}.documents.jsonl").open("w", encoding="utf-8") as f:
            for d in docs:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        sizes = [len(c["text"]) for c in chunks]
        result[doc_code] = {"chunks": len(chunks), "documents": len(docs), "problems": problems,
                            "long": [(c["chunk_id"], len(c["text"])) for c in chunks if len(c["text"]) > MAX_CHARS],
                            "short": [(c["chunk_id"], len(c["text"])) for c in chunks if len(c["text"]) < 50],
                            "max": max(sizes, default=0)}
        out(f"{doc_code:12} chunks={len(chunks)} docs={len(docs)} max_chars={result[doc_code]['max']} "
            f">2000={len(result[doc_code]['long'])} <50={len(result[doc_code]['short'])}"
            + (f"  PROBLEMS: {problems}" if problems else ""))
    return result
