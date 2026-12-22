import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictClaimModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimType(StrEnum):
    NUMERIC = "numeric"
    COMPARATIVE = "comparative"
    TREND = "trend"
    STATISTICAL = "statistical"
    AGGREGATION = "aggregation"
    DATE_RANGE = "date_range"
    RATIO = "ratio"
    PERCENTAGE = "percentage"


class SourceSpan(BaseModel):
    start_char: int = Field(ge=0)
    end_char: int = Field(ge=0)
    line_number: int = Field(ge=1)
    excerpt: str


class ExtractedClaimFields(BaseModel):
    metric: str | None = None
    operation: str | None = None
    value: float | None = None
    secondary_value: float | None = None
    unit: str | None = None
    periods: list[str] = Field(default_factory=list)
    filters: list[str] = Field(default_factory=list)
    grouping: list[str] = Field(default_factory=list)
    comparison_direction: Literal["increase", "decrease", "unchanged", "unknown"] | None = None


class ExtractionWarning(BaseModel):
    code: str
    message: str
    span: SourceSpan | None = None


class ExtractedClaimCandidate(BaseModel):
    claim_text: str
    claim_type: ClaimType
    source_span: SourceSpan
    extracted_fields: ExtractedClaimFields
    required_evidence: list[str]
    is_ambiguous: bool = False
    ambiguity_notes: str | None = None
    children: list["ExtractedClaimCandidate"] = Field(default_factory=list)


class ReportExtractRequest(StrictClaimModel):
    report_text: str = Field(min_length=1, max_length=200_000)
    source_format: Literal["text", "markdown"] = "text"


class ManualClaimCreateRequest(StrictClaimModel):
    claim_text: str = Field(min_length=3, max_length=5000)
    claim_type: ClaimType | None = None
    is_ambiguous: bool = False
    ambiguity_notes: str | None = Field(default=None, max_length=1000)


class ClaimReviewRequest(StrictClaimModel):
    review_status: Literal["accepted", "rejected", "pending"]
    claim_text: str | None = Field(default=None, min_length=3, max_length=5000)
    claim_type: ClaimType | None = None
    is_ambiguous: bool | None = None
    ambiguity_notes: str | None = Field(default=None, max_length=1000)
    confirm_ambiguity_resolved: bool = False
    extracted_fields: dict[str, Any] | None = None


class ClaimDetailResponse(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    investigation_id: uuid.UUID
    parent_claim_id: uuid.UUID | None
    claim_text: str
    claim_type: str
    source_span: dict[str, Any] | None
    extracted_fields: dict[str, Any] | None
    required_evidence: dict[str, Any] | None
    review_status: str
    is_ambiguous: bool
    ambiguity_notes: str | None
    created_at: datetime


class ExtractionResultResponse(BaseModel):
    artifact_id: uuid.UUID
    investigation_id: uuid.UUID
    claims: list[ClaimDetailResponse]
    warnings: list[ExtractionWarning]
