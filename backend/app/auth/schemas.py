import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.security.passwords import validate_password_strength


class StrictBaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(StrictBaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=12, max_length=128)
    workspace_name: str | None = Field(default=None, min_length=2, max_length=200)

    @field_validator("password")
    @classmethod
    def check_password_strength(cls, value: str) -> str:
        validate_password_strength(value)
        return value


class LoginRequest(StrictBaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    use_cookies: bool = False


class RefreshRequest(StrictBaseModel):
    refresh_token: str | None = Field(default=None, min_length=16, max_length=512)


class LogoutRequest(StrictBaseModel):
    refresh_token: str | None = Field(default=None, min_length=16, max_length=512)


class PasswordResetRequest(StrictBaseModel):
    email: EmailStr


class PasswordResetConfirmRequest(StrictBaseModel):
    token: str = Field(min_length=16, max_length=512)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def check_password_strength(cls, value: str) -> str:
        validate_password_strength(value)
        return value


class EmailVerifyConfirmRequest(StrictBaseModel):
    token: str = Field(min_length=16, max_length=512)


class UserResponse(BaseModel):
    id: uuid.UUID
    email: EmailStr
    full_name: str
    is_active: bool
    is_verified: bool
    mfa_enabled: bool
    created_at: datetime


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_at: datetime
    user: UserResponse


class MessageResponse(BaseModel):
    message: str


class MFAMethodResponse(BaseModel):
    id: uuid.UUID
    method_type: str
    label: str
    is_enabled: bool
    created_at: datetime
