import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import jwt
from jwt import InvalidTokenError

from app.config.settings import Settings


class TokenValidationError(Exception):
    """Raised when an access token is invalid, expired, or malformed."""


def _effective_secret(settings: Settings) -> str:
    if settings.secret_key:
        return settings.secret_key
    if settings.app_env in ("staging", "production"):
        raise RuntimeError("SECRET_KEY must be configured in staging and production.")
    # Ephemeral fallback only for local development/test when SECRET_KEY is unset.
    return _DEV_EPHEMERAL_SECRET


_DEV_EPHEMERAL_SECRET = secrets.token_urlsafe(48)


def create_access_token(
    user_id: uuid.UUID,
    settings: Settings,
    *,
    expires_delta: timedelta | None = None,
) -> tuple[str, datetime]:
    """Create a short-lived signed JWT access token."""
    now = datetime.now(UTC)
    exp = now + (expires_delta or timedelta(minutes=settings.access_token_expire_minutes))
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "jti": str(uuid.uuid4()),
        "type": "access",
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, _effective_secret(settings), algorithm=settings.jwt_algorithm)
    return token, exp


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and validate an access JWT."""
    try:
        payload = cast(
            dict[str, Any],
            jwt.decode(
                token,
                _effective_secret(settings),
                algorithms=[settings.jwt_algorithm],
                issuer=settings.jwt_issuer,
                audience=settings.jwt_audience,
                options={"require": ["sub", "jti", "type", "exp", "iat", "iss", "aud"]},
            ),
        )
    except InvalidTokenError as exc:
        raise TokenValidationError("Invalid or expired access token.") from exc

    if payload.get("type") != "access":
        raise TokenValidationError("Invalid token type.")
    return payload


def generate_opaque_token() -> str:
    """Generate a cryptographically random opaque token."""
    return secrets.token_urlsafe(48)


def hash_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of an opaque token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
