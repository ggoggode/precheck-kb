"""더미 Classifier: kb/data/classify.json 판정 결과를 돌려준다. 실제 구현(룰·LLM)으로 교체할 때 제거한다.

branch 확정은 더미 전용 메커니즘이다. 계약은 "결정 슬롯을 알면 type 확정, branches 없음"뿐이다.
topic 값(query, 유형 이름, "undetermined")도 더미 전용이다.
"""
from kb.dummy import fixtures
from schemas import ClassifyRequest, ClassifyResult, DecidedBy, Issue

RESOLVABLE = {"delegated_only", "own_use"}


class FixtureClassifier:
    def classify(self, req: ClassifyRequest) -> ClassifyResult:
        result = fixtures.classify_result().model_copy(deep=True)
        value = req.slots.get("counterparty_use")
        if value in RESOLVABLE:
            for issue in result.issues:
                if issue.type is not None:
                    continue
                match = next((b for b in issue.branches if b.if_.get("counterparty_use") == value), None)
                if match:
                    issue.type = match.type
                    issue.branches = []
                    issue.decided_by = DecidedBy.rule
                    issue.reason = f"[DUMMY] counterparty_use={value}이므로 {match.type.value}로 확정한다."
        return result

    def no_evidence_topic(self, req: ClassifyRequest) -> str:
        return req.query

    def issue_topic(self, issue: Issue) -> str:
        return issue.type.value if issue.type else "undetermined"
