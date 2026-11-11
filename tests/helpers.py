"""테스트 공용 헬퍼. 구현(KB_MODE)과 무관하다."""
import re

from fastapi.testclient import TestClient

from kb.main import app

client = TestClient(app)

QUERY = "제휴 카드사와 공동 경품 이벤트, 응모자 정보를 카드사에 넘겨도 되나"
LAW_TYPES = {"law", "decree", "notice"}
CASE_TYPES = {"decision", "dispute", "precedent"}
VERSIONED_TYPES = LAW_TYPES | {"guide", "qa"}
# contract.md: /search 응답 순서의 score 동점 규칙
SOURCE_TIE_RANK = {"law": 0, "decree": 1, "notice": 2, "guide": 3, "qa": 4, "decision": 5, "dispute": 5, "precedent": 5}
ARTICLE_KEY = re.compile(r"^[A-Z_]+:\d+(-\d+)?$")


def search(**body) -> dict:
    return client.post("/search", json={"query": QUERY, **body}).json()


def searched_evidences() -> list[dict]:
    return search(top_k_per_source=20)["evidences"]


def classify(ids: list[str], slots: dict | None = None, **extra) -> dict:
    body = {"query": QUERY, "slots": slots or {}, "evidences_with_labels": [{"chunk_id": i} for i in ids], **extra}
    return client.post("/classify", json=body).json()


def all_cited(result: dict) -> list[str]:
    cited = [c for i in result["issues"] for c in i["cited_chunk_ids"]]
    return cited + [c for lr in result["legal_requirements"] for c in lr["cited_chunk_ids"]]


def strength_rule(types: set[str]) -> str | None:
    """contract.md evidence_strength 규칙. 규칙이 정의하지 않은 조합은 None."""
    has_law, has_guide = bool(types & LAW_TYPES), "guide" in types
    has_case, has_qa = bool(types & CASE_TYPES), "qa" in types
    if has_law and (has_guide or has_case):
        return "strong"
    if (has_law and not has_qa) or (has_guide and has_case and not has_law):
        return "moderate"
    if not has_law and not has_guide and (has_case or has_qa):
        return "weak"
    return None
