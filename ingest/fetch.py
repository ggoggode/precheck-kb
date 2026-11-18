"""fetch stage: data/sources.yaml → data/raw/{doc}/...

law_api (target law): lawSearch → exact 법령명한글 == acquisition.query → MST → lawService.
    saved as data/raw/{doc}/{시행일자 ISO}.json
law_api (target prec): lawSearch → exact 사건번호 == acquisition.query → 판례일련번호 → lawService.
    saved as data/raw/{doc}/{case id from manifest chunk_id, e.g. 2016do13263}.json
history (acquisition.history_versions: N, law only, CLI `python -m ingest fetch` — not the sync job):
    lawSearch target=eflaw lists one row per 시행일자 (the same MST can appear with several 시행일자);
    the N versions in force right before the current one → lawService target=eflaw&MST=&efYd= →
    data/raw/{doc}/{시행일자 ISO}.json, same body shape as target=law (verified 2026-11-14).
Each raw file gets a sidecar {name}.meta.json (ids, dates, search hit minus the detail link,
which echoes the OC key). The raw file is the lawService response body, unmodified.
law_api (target admrul, 행정규칙·고시): lawSearch → exact 행정규칙명 == acquisition.query (현행) → 행정규칙일련번호
    → lawService ID=. saved as data/raw/{doc}/{시행일자 ISO}.json (keys seen 2026-11-18)
law_api (target ppc, 개인정보보호위원회 결정문): no search step. 안건명 is generic and one 의안번호 can have
    several 결정문일련번호, so the manifest pins `acquisition.id` (결정문일련번호; find it with
    scripts/find_decisions.py) → lawService ID=. saved as data/raw/{doc}/{case id from chunk_id}.json
manual_download: only checks save_path; missing → print landing_url and skip (not an error).
Idempotent: an existing raw file is not fetched again unless force=True.
"""
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from ingest.manifest import Manifest, Source, expand_env

SEARCH_DISPLAY = 100
# per target: (search list key, service root key, exact-match field, id field, id param)
TARGETS = {
    "law": ("LawSearch", "law", "법령", "법령명한글", "법령일련번호", "MST"),
    "eflaw": ("LawSearch", "law", "법령", "법령명한글", "법령일련번호", "MST"),  # 시행일 기준 연혁 (keys seen 2026-11-14)
    "prec": ("PrecSearch", "prec", "PrecService", "사건번호", "판례일련번호", "ID"),
    "admrul": ("AdmRulSearch", "admrul", "AdmRulService", "행정규칙명", "행정규칙일련번호", "ID"),  # keys seen 2026-11-18
    "ppc": ("Ppc", "ppc", "PpcService", "결정문일련번호", "결정문일련번호", "ID"),             # keys seen 2026-11-18
}
CURRENT_FIELD = {"law": "현행연혁코드", "admrul": "현행연혁구분"}  # value "현행" marks the version in force


class FetchError(Exception):
    pass


@dataclass(frozen=True)
class Fetched:
    doc_code: str
    target: str
    id_param: str
    id: str
    date: str  # law: 시행일자, prec: 선고일자 (ISO)
    path: Path
    skipped: bool  # True = raw file already existed


def iso(yyyymmdd: str) -> str:
    """'20260911', '2017.04.07' or '2026.6.10.' → ISO date."""
    parts = re.findall(r"\d+", yyyymmdd)
    if len(parts) == 3 and len(parts[0]) == 4:  # separated, month/day possibly unpadded
        return f"{parts[0]}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    digits = yyyymmdd.replace(".", "").replace("-", "").strip()
    if len(digits) != 8 or not digits.isdigit():
        raise FetchError(f"unexpected date format: {yyyymmdd!r}")
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"


def _as_list(v: Any) -> list[dict]:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


class LawApi:
    def __init__(self, defaults: dict[str, Any], client: httpx.Client | None = None):
        cfg = defaults["law_api"]
        self.search_url = cfg["search_endpoint"]
        self.service_url = cfg["service_endpoint"]
        self.params = {k: expand_env(str(v)) for k, v in cfg["params"].items()}
        self.client = client or httpx.Client(timeout=30)

    def _get(self, url: str, **params) -> dict:
        resp = self.client.get(url, params={**self.params, **params})
        resp.raise_for_status()
        body = resp.json()
        if "result" in body and "msg" in body:  # auth / IP-registration failure
            raise FetchError(f"law API rejected the request: {body['result']} {body['msg']}")
        return body

    def search(self, target: str, query: str) -> list[dict]:
        root, list_key, *_ = TARGETS[target]
        body = self._get(self.search_url, target=target, query=query, display=SEARCH_DISPLAY)
        if root not in body:
            raise FetchError(f"unexpected search response keys: {list(body)}")
        return _as_list(body[root].get(list_key))

    def service(self, target: str, id_param: str, id_: str, **extra) -> dict:
        service_root = TARGETS[target][2]
        body = self._get(self.service_url, target=target, **{id_param: id_}, **extra)
        if not isinstance(body.get(service_root), dict):  # not found → {"Law": "일치하는 법령이 없습니다..."}
            raise FetchError(f"lawService {target} {id_param}={id_}: {json.dumps(body, ensure_ascii=False)[:200]}")
        return body


def exact_hit(source: Source, hits: list[dict]) -> dict:
    _, _, _, match_field, _, _ = TARGETS[source.target]
    matches = [h for h in hits if h.get(match_field) == source.query]
    if source.target in CURRENT_FIELD:
        current = [h for h in matches if h.get(CURRENT_FIELD[source.target]) == "현행"]
        matches = current or matches
    if len(matches) != 1:
        found = [h.get(match_field) for h in hits]
        raise FetchError(f"{source.doc_code}: expected 1 exact match for {source.query!r}, "
                         f"got {len(matches)} (search returned {found})")
    return matches[0]


def raw_name(source: Source, hit: dict) -> tuple[str, str]:
    """(file stem, ISO date) for the raw file."""
    if source.target in ("law", "admrul"):
        date = iso(hit["시행일자"])
        return date, date
    date = iso(hit["선고일자"])
    chunk_id = source.raw.get("chunk_id")
    stem = chunk_id.split(":", 1)[1] if chunk_id else hit["판례일련번호"]
    return stem, date


def fetch_law_api(source: Source, api: LawApi, raw_dir: Path, force: bool = False) -> Fetched:
    if source.target not in TARGETS:
        raise FetchError(f"{source.doc_code}: target {source.target!r} not supported yet "
                         "(verify its response keys with a real call first)")
    if source.target == "ppc":
        return fetch_decision(source, api, raw_dir, force)
    _, _, _, _, id_field, id_param = TARGETS[source.target]
    hit = exact_hit(source, api.search(source.target, source.query))
    stem, date = raw_name(source, hit)
    path = raw_dir / source.doc_code / f"{stem}.json"
    result = Fetched(source.doc_code, source.target, id_param, hit[id_field], date, path, skipped=path.exists())
    if result.skipped and not force:
        return result
    body = api.service(source.target, id_param, hit[id_field])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    meta = {
        "doc_code": source.doc_code, "target": source.target, "query": source.query,
        id_param: hit[id_field], "date": date,
        "search_hit": {k: v for k, v in hit.items() if not k.endswith("상세링크")},
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    path.with_suffix(".meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return Fetched(**{**result.__dict__, "skipped": False})


def decision_stem(source: Source) -> str:
    chunk_id = source.raw.get("chunk_id")
    return chunk_id.split(":", 1)[1] if chunk_id else str(source.acquisition["id"])


def fetch_decision(source: Source, api: LawApi, raw_dir: Path, force: bool = False) -> Fetched:
    """개인정보보호위원회 결정문 (target=ppc) by its pinned 결정문일련번호 (acquisition.id)."""
    if not source.acquisition.get("id"):
        raise FetchError(f"{source.doc_code}: target ppc needs acquisition.id (결정문일련번호)")
    id_ = str(source.acquisition["id"])
    path = raw_dir / source.doc_code / f"{decision_stem(source)}.json"
    meta_path = path.with_suffix(".meta.json")
    if path.exists() and not force:
        date = json.loads(meta_path.read_text(encoding="utf-8"))["date"] if meta_path.exists() else ""
        return Fetched(source.doc_code, "ppc", "ID", id_, date, path, skipped=True)
    body = api.service("ppc", "ID", id_)
    doc = body["PpcService"].get("의결서")
    if not isinstance(doc, dict) or not (doc.get("의결연월일") or doc.get("의결일자")):
        raise FetchError(f"{source.doc_code}: ppc ID={id_} has no 의결서 body (keys {list(body['PpcService'])})")
    date = iso(doc.get("의결연월일") or doc["의결일자"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    meta = {
        "doc_code": source.doc_code, "target": "ppc", "ID": id_, "date": date,
        "case_number": doc.get("안건번호"), "case_name": doc.get("안건명"),
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return Fetched(source.doc_code, "ppc", "ID", id_, date, path, skipped=False)


def history_hits(source: Source, hits: list[dict], before: str, n: int) -> list[dict]:
    """The n eflaw hits (exact title) with 시행일자 < before (ISO), newest first, one per 시행일자."""
    match_field = TARGETS["eflaw"][3]
    by_date: dict[str, dict] = {}
    for h in hits:
        if h.get(match_field) == source.query and iso(h["시행일자"]) < before:
            by_date.setdefault(iso(h["시행일자"]), h)
    return [by_date[d] for d in sorted(by_date, reverse=True)[:n]]


def fetch_history(source: Source, api: LawApi, raw_dir: Path, before: str, n: int,
                  force: bool = False) -> list[Fetched]:
    """Past versions of a law (target=eflaw): the n versions in force right before `before` (ISO 시행일자)."""
    if source.target != "law" or n <= 0:
        return []
    _, _, _, _, id_field, id_param = TARGETS["eflaw"]
    out = []
    for hit in history_hits(source, api.search("eflaw", source.query), before, n):
        date = iso(hit["시행일자"])
        path = raw_dir / source.doc_code / f"{date}.json"
        result = Fetched(source.doc_code, "eflaw", id_param, hit[id_field], date, path, skipped=path.exists())
        if result.skipped and not force:
            out.append(result)
            continue
        body = api.service("eflaw", id_param, hit[id_field], efYd=hit["시행일자"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
        meta = {
            "doc_code": source.doc_code, "target": "eflaw", "query": source.query,
            id_param: hit[id_field], "efYd": hit["시행일자"], "date": date,
            "search_hit": {k: v for k, v in hit.items() if not k.endswith("상세링크")},
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        path.with_suffix(".meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        out.append(Fetched(**{**result.__dict__, "skipped": False}))
    return out


def redact(message: str, api: "LawApi | None") -> str:
    """httpx error text echoes the request URL (with OC=...): never print the key."""
    oc = (api.params.get("OC") if api else None) or ""
    return message.replace(oc, "<redacted>") if oc else message


def check_manual(source: Source) -> tuple[Path | None, bool]:
    """(save_path, exists). save_path None when it still has an unresolved {placeholder}."""
    save = source.acquisition.get("save_path", "")
    if "{" in save:
        return None, False
    path = Path(save)
    return path, path.exists()


def run(manifest: Manifest, *, doc: str | None, sample: bool, method: str | None,
        force: bool = False, api: LawApi | None = None, out=print) -> int:
    """Returns the number of failed entries."""
    raw_dir = Path(manifest.defaults.get("raw_dir", "data/raw"))
    failures = 0
    for source in manifest.select(doc=doc, sample=sample, method=method):
        if source.method == "law_api":
            api = api or LawApi(manifest.defaults)
            try:
                f = fetch_law_api(source, api, raw_dir, force)
                history = fetch_history(source, api, raw_dir, f.date,
                                        int(source.acquisition.get("history_versions") or 0), force)
            except (FetchError, httpx.HTTPError) as e:
                failures += 1
                out(f"FAIL  {source.doc_code}: {redact(str(e), api)}")
                continue
            for r in (f, *history):
                state = "skip (exists)" if r.skipped else "fetched"
                out(f"{state:14} {r.doc_code:12} {r.target:5} {r.id_param}={r.id:<8} date={r.date}  {r.path}")
        elif source.method == "manual_download":
            path, exists = check_manual(source)
            if exists:
                out(f"{'present':14} {source.doc_code:12} {path}")
            else:
                where = path or f"{source.acquisition.get('save_path')} (unresolved placeholder)"
                out(f"{'missing':14} {source.doc_code:12} {where} → download from "
                    f"{source.acquisition.get('landing_url')}")
    return failures
