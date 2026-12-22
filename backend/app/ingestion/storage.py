import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import jwt
from jwt import InvalidTokenError

from app.config.settings import Settings
from app.security.tokens import _effective_secret


class UploadTokenError(Exception):
    """Raised when a short-lived upload permission token is invalid or expired."""


def build_quarantine_key(workspace_id: uuid.UUID, version_id: uuid.UUID) -> str:
    """Build a UUID-only quarantine object key (never uses user filenames)."""
    return f"quarantine/{workspace_id}/{version_id}/raw"


def build_artifact_key(workspace_id: uuid.UUID, version_id: uuid.UUID) -> str:
    """Build a UUID-only normalized artifact object key."""
    return f"artifacts/{workspace_id}/{version_id}/normalized.json"


def create_upload_token(
    *,
    version_id: uuid.UUID,
    workspace_id: uuid.UUID,
    expected_format: str,
    max_bytes: int,
    settings: Settings,
) -> tuple[str, datetime]:
    """Create a short-lived, single-purpose upload permission JWT."""
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=settings.upload_token_expire_minutes)
    payload: dict[str, Any] = {
        "type": "upload_permission",
        "jti": str(uuid.uuid4()),
        "version_id": str(version_id),
        "workspace_id": str(workspace_id),
        "expected_format": expected_format,
        "max_bytes": max_bytes,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, _effective_secret(settings), algorithm=settings.jwt_algorithm)
    return token, exp


def verify_upload_token(token: str, settings: Settings) -> dict[str, Any]:
    """Validate a short-lived upload permission token."""
    try:
        payload = cast(
            dict[str, Any],
            jwt.decode(
                token,
                _effective_secret(settings),
                algorithms=[settings.jwt_algorithm],
                issuer=settings.jwt_issuer,
                audience=settings.jwt_audience,
                options={
                    "require": [
                        "type",
                        "jti",
                        "version_id",
                        "workspace_id",
                        "expected_format",
                        "max_bytes",
                        "exp",
                        "iat",
                    ]
                },
            ),
        )
    except InvalidTokenError as exc:
        raise UploadTokenError("Invalid or expired upload permission.") from exc

    if payload.get("type") != "upload_permission":
        raise UploadTokenError("Invalid upload token type.")
    return payload


class LocalObjectStorage:
    """Private local object store simulating S3 quarantine & artifact buckets."""

    def __init__(self, root_dir: str) -> None:
        self._root = Path(root_dir).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, object_key: str) -> Path:
        candidate = (self._root / object_key).resolve()
        if not candidate.is_relative_to(self._root):
            raise ValueError("Object key escapes storage root.")
        return candidate

    def put_bytes(self, object_key: str, data: bytes) -> Path:
        path = self._safe_path(object_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def get_bytes(self, object_key: str) -> bytes:
        path = self._safe_path(object_key)
        if not path.is_file():
            raise FileNotFoundError(f"Object not found: {object_key}")
        return path.read_bytes()

    def exists(self, object_key: str) -> bool:
        path = self._safe_path(object_key)
        return path.is_file()

    def delete(self, object_key: str) -> None:
        path = self._safe_path(object_key)
        if path.is_file():
            path.unlink()
