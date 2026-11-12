"""더미 fixture 로더 (kb/data/*.json). 더미 구현에서만 쓴다."""
import json
from functools import cache
from pathlib import Path

from schemas import ClassifyResult, DocumentInfo, Evidence, HistoryEntry, Related

DATA = Path(__file__).resolve().parent.parent / "data"


def _load(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


@cache
def evidences() -> tuple[Evidence, ...]:
    return tuple(Evidence.model_validate(e) for e in _load("evidences.json"))


@cache
def classify_result() -> ClassifyResult:
    return ClassifyResult.model_validate(_load("classify.json"))


@cache
def documents() -> tuple[DocumentInfo, ...]:
    return tuple(DocumentInfo.model_validate(d) for d in _load("documents.json"))


@cache
def history() -> dict[str, list[HistoryEntry]]:
    return {k: [HistoryEntry.model_validate(h) for h in v] for k, v in _load("history.json").items()}


@cache
def related() -> dict[str, Related]:
    return {k: Related.model_validate(v) for k, v in _load("related.json").items()}
