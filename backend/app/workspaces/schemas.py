import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.workspaces.policies import WorkspaceRole


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkspaceCreateRequest(StrictModel):
    name: str = Field(min_length=2, max_length=200)


class WorkspaceResponse(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    owner_id: uuid.UUID
    role: str
    created_at: datetime


class WorkspaceMemberAddRequest(StrictModel):
    email: EmailStr
    role: WorkspaceRole


class WorkspaceMemberResponse(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    created_at: datetime


class DatasetCreateRequest(StrictModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)


class DatasetResponse(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str | None
    created_by: uuid.UUID
    created_at: datetime


class InvestigationCreateRequest(StrictModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)


class InvestigationResponse(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    title: str
    description: str | None
    status: str
    created_by: uuid.UUID
    created_at: datetime


class ClaimResponse(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    investigation_id: uuid.UUID
    claim_text: str
    claim_type: str
    review_status: str
    created_at: datetime
