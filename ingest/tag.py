"""tag: cited_articles (regex) and processing_types / obligated_parties / outcome (human tags).

cited_articles: "<law> 제N조(의M)…" or "<law> §N" → article-level keys. <law> is an exact law name from the
manifest (query/title), an alias (defaults.law_aliases), bare "법"/"시행령" (= the doc's law_area law/decree),
or "<X> 시행령" (= X's decree). Unknown laws (형법, 보험업법 …) are consumed and ignored. A bare "제N조" with no
law in front is never attributed (untagged = empty, never inferred).

Human tags: manifest `tag_defaults` → data/tags/{doc}.yaml `defaults` → `by_key` entries matching the chunk's
article key (조), paragraph key (항), unit id (guide section, e.g. "2-3") or chunk_id, applied in that order.
"""
import re
from pathlib import Path

import yaml

from ingest.citations import article_key
from ingest.manifest import Manifest
from schemas import Outcome, Party, ProcessingType

TAGS_DIR = Path("data/tags")
_ART = r"(?:제\s*(?P<no>\d+)\s*조(?:\s*의\s*(?P<br>\d+))?|§\s*(?P<no2>\d+)(?:\s*의\s*(?P<br2>\d+))?)"
_ART_ONE = re.compile(_ART)
_ART_NC = r"(?:제\s*\d+\s*조(?:\s*의\s*\d+)?|§\s*\d+(?:\s*의\s*\d+)?)"  # same, unnamed (for the chain)
_TAIL = r"(?:\s*제\s*\d+\s*항)?(?:\s*제\s*\d+\s*호)?(?:\s*(?:본문|단서|전단|후단))?(?:\s*[①-⑳])?"
_SEP = r"(?:\s*(?:,|∼|~|·|ㆍ|및|또는|와|과)\s*)"


class Citer:
    def __init__(self, manifest: Manifest):
        self.names: dict[str, str] = {}
        self.base_law: dict[str, str] = {}
        self.base_decree: dict[str, str] = {}
        self.decree_of: dict[str, str] = {}
        for s in manifest.sources:
            if s.source_type not in ("law", "decree") or s.method == "reference_only":
                continue
            for name in (s.query, s.title):
                if name:
                    self.names.setdefault(" ".join(name.split()), s.doc_code)
            area = s.raw.get("law_area")
            if area:
                (self.base_law if s.source_type == "law" else self.base_decree).setdefault(area, s.doc_code)
        for area, law in self.base_law.items():
            if area in self.base_decree:
                self.decree_of[law] = self.base_decree[area]
        for alias, code in (manifest.defaults.get("law_aliases") or {}).items():
            self.names.setdefault(alias, code)
        known = "|".join(re.escape(n).replace(r"\ ", r"\s*") for n in sorted(self.names, key=len, reverse=True))
        law = (rf"(?P<law>「?(?:{known})」?(?:\s*시행령)?|(?<![가-힣])법(?:\s*시행령)?|(?<![가-힣])시행령"
               rf"|[가-힣]+법(?:\s*시행령)?)")
        self.rx = re.compile(rf"{law}\s*(?P<arts>{_ART_NC}{_TAIL}(?:{_SEP}{_ART_NC}{_TAIL})*)")

    def resolve(self, token: str, law_area: str | None) -> str | None:
        t = " ".join(token.replace("「", "").replace("」", "").split())
        decree = t.endswith("시행령")
        base = t[:-3].strip() if decree else t
        if base in ("", "법"):
            code = self.base_law.get(law_area or "")
        else:
            code = self.names.get(base) or self.names.get(base.replace(" ", ""))
            if code is None:
                for name, c in self.names.items():  # names matched with flexible spacing
                    if name.replace(" ", "") == base.replace(" ", ""):
                        code = c
                        break
        if code is None:
            return None
        if decree and code in self.decree_of:
            return self.decree_of[code]
        if t == "시행령":
            return self.base_decree.get(law_area or "")
        return code

    def cite(self, text: str, law_area: str | None) -> list[str]:
        out: list[str] = []
        for m in self.rx.finditer(text or ""):
            code = self.resolve(m.group("law"), law_area)
            if code is None:
                continue
            for a in _ART_ONE.finditer(m.group("arts")):
                key = article_key(code, a.group("no") or a.group("no2"), a.group("br") or a.group("br2"))
                if key not in out:
                    out.append(key)
        return out


_PT = {p.value for p in ProcessingType}
_PARTY = {p.value for p in Party}
_OUTCOME = {o.value for o in Outcome}


def _check(tags: dict, where: str) -> dict:
    bad = [v for v in tags.get("processing_types", []) if v not in _PT]
    bad += [v for v in tags.get("obligated_parties", []) if v not in _PARTY]
    if tags.get("outcome") not in (None, *_OUTCOME):
        bad.append(tags["outcome"])
    if bad:
        raise SystemExit(f"{where}: unknown tag values {bad}")
    return tags


class Tagger:
    def __init__(self, doc_code: str, manifest_defaults: dict | None, tags_dir: Path = TAGS_DIR):
        path = tags_dir / f"{doc_code}.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
        data = data or {}
        self.defaults = {**_check(dict(manifest_defaults or {}), "sources.yaml tag_defaults"),
                         **_check(dict(data.get("defaults") or {}), str(path))}
        self.by_key = {str(k): _check(dict(v or {}), f"{path}:{k}") for k, v in (data.get("by_key") or {}).items()}

    def tags(self, *keys: str | None) -> dict:
        t = {"processing_types": [], "obligated_parties": [], "outcome": None, **self.defaults}
        for k in keys:
            if k and k in self.by_key:
                t.update(self.by_key[k])
        return {"processing_types": list(t.get("processing_types") or []),
                "obligated_parties": list(t.get("obligated_parties") or []),
                "outcome": t.get("outcome")}
