"""data/sources.yaml loader. The manifest is the single source of truth for what to ingest."""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

MANIFEST_PATH = Path("data/sources.yaml")
_ENV_REF = re.compile(r"\$\{(\w+)\}")


@dataclass(frozen=True)
class Source:
    doc_code: str
    title: str
    source_type: str
    in_sample: bool
    acquisition: dict[str, Any]
    raw: dict[str, Any] = field(repr=False)

    @property
    def method(self) -> str:
        return self.acquisition.get("method", "")

    @property
    def target(self) -> str | None:
        return self.acquisition.get("target")

    @property
    def query(self) -> str | None:
        return self.acquisition.get("query")


@dataclass(frozen=True)
class Manifest:
    defaults: dict[str, Any]
    sources: list[Source]

    def select(self, *, doc: str | None = None, sample: bool = False,
               method: str | None = None) -> list[Source]:
        out = self.sources
        if doc:
            out = [s for s in out if s.doc_code == doc]
        if sample:
            out = [s for s in out if s.in_sample]
        if method:
            out = [s for s in out if s.method == method]
        return out


def load(path: Path = MANIFEST_PATH) -> Manifest:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    sources = [
        Source(
            doc_code=s["doc_code"],
            title=s["title"],
            source_type=s["source_type"],
            in_sample=bool(s.get("in_sample", False)),
            acquisition=s.get("acquisition") or {},
            raw=s,
        )
        for s in data["sources"]
    ]
    return Manifest(defaults=data.get("defaults") or {}, sources=sources)


def expand_env(value: str) -> str:
    """Replace ${VAR} with the env value. Unset → error (never send a literal placeholder)."""
    def sub(m: re.Match) -> str:
        name = m.group(1)
        if not os.environ.get(name):
            raise SystemExit(f"{name} is not set (needed by data/sources.yaml)")
        return os.environ[name]
    return _ENV_REF.sub(sub, value)
