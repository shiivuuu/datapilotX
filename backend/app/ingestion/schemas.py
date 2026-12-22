import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictIngestionModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UploadInitiateRequest(StrictIngestionModel):
    format: Literal["csv", "xlsx"]
    expected_bytes: int = Field(gt=0)
    original_filename: str | None = Field(default=None, max_length=255)


class UploadInitiateResponse(BaseModel):
    dataset_id: uuid.UUID
    version_id: uuid.UUID
    version_number: int
    status: str
    upload_url: str
    upload_token: str
    expires_at: datetime
    max_bytes: int


class UploadCompleteResponse(BaseModel):
    version_id: uuid.UUID
    status: str
    content_sha256: str | None
    row_count: int | None
    column_count: int | None


class DatasetVersionResponse(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    dataset_id: uuid.UUID
    version_number: int
    status: str
    format: str
    content_sha256: str | None
    byte_size: int | None
    row_count: int | None
    column_count: int | None
    created_at: datetime


class DatasetProfileResponse(BaseModel):
    version_id: uuid.UUID
    dataset_id: uuid.UUID
    workspace_id: uuid.UUID
    status: str
    content_sha256: str | None
    profile_summary: dict[str, Any] | None
