from enum import StrEnum

__all__ = [
    "ProcessingType", "RiskFactor", "SourceType", "LawArea", "Status", "Outcome",
    "Party", "EvidenceStrength", "DecidedBy", "ClassifyStatus", "InsufficientReason",
    "JobKind", "JobStatus", "JobStage",
]


class ProcessingType(StrEnum):
    collect_use = "collect_use"
    extra_purpose = "extra_purpose"
    provide = "provide"
    entrust = "entrust"
    re_entrust = "re_entrust"
    cross_border = "cross_border"
    ad_message = "ad_message"


class RiskFactor(StrEnum):
    sensitive_data = "sensitive_data"
    recipient_own_purpose = "recipient_own_purpose"
    no_ad_consent = "no_ad_consent"
    bundled_consent = "bundled_consent"
    minor = "minor"
    regulated_sector = "regulated_sector"


class SourceType(StrEnum):
    """KB는 공개 법령·안내서·사례만 담는다. 사내 문서는 3번 파트 DB 소관이라 없다."""

    law = "law"
    decree = "decree"
    notice = "notice"
    guide = "guide"
    qa = "qa"
    decision = "decision"
    dispute = "dispute"
    precedent = "precedent"


class LawArea(StrEnum):
    pipa = "pipa"
    network = "network"


class Status(StrEnum):
    """근거 버전의 상태. 1번이 as_of 기준으로 계산한다.

    - current: as_of 시점에 유효한 최신 버전
    - pending: 공포됐지만 아직 시행 전인 버전
    - superseded: 더 새로운 버전으로 대체됨 (개정 전 조문 버전, 이전 판 안내서 모두 포함)
    - repealed: 조문이 삭제됐거나 법령이 폐지됨 (대체 버전 없음)

    /search는 current·pending만 반환한다. superseded·repealed는 /kb/chunks/{id}와 history로만 접근한다.
    """

    current = "current"
    repealed = "repealed"
    pending = "pending"
    superseded = "superseded"


class Outcome(StrEnum):
    permitted = "permitted"
    not_permitted = "not_permitted"
    violation = "violation"
    case_by_case = "case_by_case"


class Party(StrEnum):
    """의무 주체.

    - provider: 개인정보를 보유·처리하는 쪽(우리 회사 쪽). 법 문구 "개인정보처리자"
    - recipient: 개인정보를 제공받은 자 · entruster/entrustee: 위탁자/수탁자
    - all: "누구든지"처럼 주체를 한정하지 않는 의무
    """

    provider = "provider"
    recipient = "recipient"
    entruster = "entruster"
    entrustee = "entrustee"
    all = "all"


class EvidenceStrength(StrEnum):
    strong = "strong"
    moderate = "moderate"
    weak = "weak"


class DecidedBy(StrEnum):
    rule = "rule"
    llm = "llm"


class ClassifyStatus(StrEnum):
    ok = "ok"
    insufficient_evidence = "insufficient_evidence"


class InsufficientReason(StrEnum):
    no_evidence = "no_evidence"
    citation_not_in_evidence = "citation_not_in_evidence"


class JobKind(StrEnum):
    law_sync = "law_sync"
    document = "document"


class JobStatus(StrEnum):
    queued = "queued"
    running = "running"
    done = "done"
    failed = "failed"


class JobStage(StrEnum):
    fetch = "fetch"  # law API call (law_sync only); added 2026-11-14, decisions #80
    parse = "parse"
    chunk = "chunk"
    embed = "embed"
