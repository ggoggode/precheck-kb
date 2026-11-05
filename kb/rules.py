"""evidence_strength 규칙 (contract.md Invariants).

strong = 법령 + (안내서 | 사례) · moderate = 법령만 | 안내서 + 사례 · weak = 사례 또는 질의응답만
규칙이 정의하지 않은 조합(예: 안내서만, 법령 + 질의응답)은 None을 돌려준다.
"""
from schemas import EvidenceStrength, SourceType

LAW = {SourceType.law, SourceType.decree, SourceType.notice}
CASE = {SourceType.decision, SourceType.dispute, SourceType.precedent}


def evidence_strength(types: set[SourceType]) -> EvidenceStrength | None:
    has_law, has_guide = bool(types & LAW), SourceType.guide in types
    has_case, has_qa = bool(types & CASE), SourceType.qa in types
    if has_law and (has_guide or has_case):
        return EvidenceStrength.strong
    if (has_law and not has_qa) or (has_guide and has_case and not has_law):
        return EvidenceStrength.moderate
    if not has_law and not has_guide and (has_case or has_qa):
        return EvidenceStrength.weak
    return None
