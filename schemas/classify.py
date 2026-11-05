from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from schemas.enums import (
    ClassifyStatus,
    DecidedBy,
    EvidenceStrength,
    InsufficientReason,
    Party,
    ProcessingType,
    RiskFactor,
)


class Branch(BaseModel):
    """슬롯 값에 따른 분기. JSON 키는 "if" (파이썬 예약어라 if_ + alias)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)

    if_: dict[str, Any] = Field(alias="if")
    type: ProcessingType


class Issue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: ProcessingType | None
    reason: str
    decided_by: DecidedBy
    cited_chunk_ids: list[str] = []
    evidence_strength: EvidenceStrength
    branches: list[Branch] = []


class LegalRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    party: Party
    code: str | None = None
    text: str
    cited_chunk_ids: list[str] = []


class Insufficient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str
    reason: InsufficientReason


class ClassifyResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ClassifyStatus
    issues: list[Issue] = []
    risk_factors: list[RiskFactor] = []
    legal_requirements: list[LegalRequirement] = []
    insufficient: list[Insufficient] = []
