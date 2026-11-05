"""precheck-kb 공통 계약 모델. 다른 파트는 여기서 import한다.

Slots, LabeledEvidence는 다른 파트 소유이므로 여기서 정의하지 않는다.
"""
from schemas.enums import *  # noqa: F401,F403
from schemas.evidence import Evidence  # noqa: F401
from schemas.classify import (  # noqa: F401
    Branch,
    ClassifyResult,
    Insufficient,
    Issue,
    LegalRequirement,
)
from schemas.api import (  # noqa: F401
    ClassifyRequest,
    ClassifyResponse,
    ErrorBody,
    ErrorResponse,
    EvidenceRef,
    SearchFilters,
    SearchRequest,
    SearchResponse,
)
from schemas.kb import (  # noqa: F401
    DocumentAccepted,
    DocumentInfo,
    HistoryEntry,
    Job,
    JobAccepted,
    LawSyncRequest,
    Related,
    RelatedCase,
    UploadSourceType,
)
