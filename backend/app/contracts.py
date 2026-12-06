"""Stable request and response contracts for subsequent development phases."""
from typing import Any, Literal
from pydantic import BaseModel, Field

DecisionState = Literal["APPROVE", "REJECT", "MANUAL_REVIEW"]


class EvidenceClaim(BaseModel):
    evidence_id: str
    field_name: str
    value: Any
    value_type: str
    currency: str | None = None
    document_id: str | None = None
    page: int | None = None
    text_span: str | None = None
    extraction_confidence: float = Field(ge=0, le=1)
    entity_key: str


class PolicyCheck(BaseModel):
    policy: str
    status: Literal["PASS", "FAIL", "PENDING", "NOT_APPLICABLE"]
    evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)


class DecisionReport(BaseModel):
    decision_id: str
    case_id: str
    decision: DecisionState
    proposed_decision: DecisionState
    proposal: dict[str, Any]
    workflow_stages: list[str]
    workflow_errors: list[str] = Field(default_factory=list)
    trust_score: float = Field(ge=0, le=100)
    score_breakdown: dict[str, Any]
    reasons: list[str]
    evidence_used: list[str]
    contradictions: list[dict[str, Any]]
    missing_evidence: list[str]
    policy_checks: list[PolicyCheck]
    audit: dict[str, Any]
    versions: dict[str, str]
    ledger_event_hash: str | None = None


class FeedbackRequest(BaseModel):
    verified_decision: DecisionState
    note: str = Field(default="", max_length=4000)
    evidence: list[str] = Field(default_factory=list)


class ClaimVerificationRequest(BaseModel):
    status: Literal["verified", "rejected", "unverified"]
    note: str = Field(default="", max_length=1000)


class ClaimCorrectionRequest(BaseModel):
    value: str = Field(min_length=1, max_length=512)
    note: str = Field(min_length=1, max_length=1000)

class MissingClaimRequest(ClaimCorrectionRequest):
    field_name: Literal["vendor", "invoice_id", "date", "amount", "manager_approval", "payment_status", "payment_amount", "category"]
    document_id: str
    page: int = Field(ge=1, le=50)


class AttributionRequest(BaseModel):
    category: Literal["EXTRACTION", "RETRIEVAL", "SOURCE", "CONTRADICTION", "POLICY", "DECISION", "CALIBRATION"]
    contributors: list[str] = Field(min_length=1, max_length=20)
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(min_length=1, max_length=4000)
    evidence: list[str] = Field(min_length=1, max_length=30)


class ClaimOverride(BaseModel):
    claim_id: str
    normalized_value_json: dict[str, Any]


class ReplayRequest(BaseModel):
    overrides: list[ClaimOverride] = Field(min_length=1)
    reason: str = Field(min_length=1)
