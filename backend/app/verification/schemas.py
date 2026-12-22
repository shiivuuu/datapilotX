import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class VerifyInvestigationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_version_id: uuid.UUID | None = None


class VerificationCheckResponse(BaseModel):
    id: uuid.UUID
    claim_id: uuid.UUID
    module_name: str
    check_name: str
    status: str
    expected_value: dict[str, Any] | None
    actual_value: dict[str, Any] | None
    tolerance: float | None
    details: dict[str, Any] | None


class DecisionResponse(BaseModel):
    id: uuid.UUID
    verification_run_id: uuid.UUID
    claim_id: uuid.UUID
    status: str
    reason_code: str
    reason_summary: str
    limitations: dict[str, Any] | None
    evidence_refs: dict[str, Any] | None
    method_version: str
    created_at: datetime


class VerificationRunResponse(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    investigation_id: uuid.UUID
    dataset_version_id: uuid.UUID | None
    status: str
    engine_version: str
    started_at: datetime | None
    completed_at: datetime | None
    checks: list[VerificationCheckResponse]
    decisions: list[DecisionResponse]


class EvidenceNodeResponse(BaseModel):
    id: uuid.UUID
    node_type: str
    label: str
    reference_id: str | None
    metadata_json: dict[str, Any] | None


class EvidenceEdgeResponse(BaseModel):
    id: uuid.UUID
    source_node_id: uuid.UUID
    target_node_id: uuid.UUID
    edge_type: str


class EvidenceGraphResponse(BaseModel):
    investigation_id: uuid.UUID
    nodes: list[EvidenceNodeResponse]
    edges: list[EvidenceEdgeResponse]
