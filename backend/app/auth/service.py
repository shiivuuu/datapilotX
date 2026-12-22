import re
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config.settings import Settings
from app.db.models import RefreshToken, User, VerificationToken, Workspace, WorkspaceMember
from app.security.audit import record_audit_event
from app.security.passwords import hash_password, verify_password
from app.security.tokens import create_access_token, generate_opaque_token, hash_token


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "workspace"
    return f"{base[:80]}-{uuid.uuid4().hex[:8]}"


def _issue_token_pair(
    db: Session,
    user: User,
    settings: Settings,
    *,
    family_id: uuid.UUID | None = None,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> tuple[str, str, datetime, RefreshToken]:
    access_token, access_exp = create_access_token(user.id, settings)
    raw_refresh = generate_opaque_token()
    refresh_row = RefreshToken(
        user_id=user.id,
        family_id=family_id or uuid.uuid4(),
        token_hash=hash_token(raw_refresh),
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        user_agent=user_agent[:512] if user_agent else None,
        ip_address=ip_address[:64] if ip_address else None,
    )
    db.add(refresh_row)
    db.flush()
    return access_token, raw_refresh, access_exp, refresh_row


def register_user(
    db: Session,
    *,
    email: str,
    full_name: str,
    password: str,
    workspace_name: str | None,
    settings: Settings,
    correlation_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[User, str, str, datetime]:
    normalized_email = email.strip().lower()
    existing = db.execute(select(User).where(User.email == normalized_email)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=normalized_email,
        full_name=full_name.strip(),
        password_hash=hash_password(password),
        is_active=True,
        is_verified=not settings.email_verification_required,
    )
    db.add(user)
    db.flush()

    ws_name = (workspace_name or f"{user.full_name}'s Workspace").strip()
    workspace = Workspace(name=ws_name, slug=_slugify(ws_name), owner_id=user.id)
    db.add(workspace)
    db.flush()

    membership = WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="Owner")
    db.add(membership)

    access_token, raw_refresh, access_exp, _ = _issue_token_pair(
        db, user, settings, user_agent=user_agent, ip_address=ip_address
    )
    record_audit_event(
        db,
        "auth.register",
        actor_user_id=user.id,
        workspace_id=workspace.id,
        resource_type="user",
        resource_id=str(user.id),
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(user)
    return user, access_token, raw_refresh, access_exp


def login_user(
    db: Session,
    *,
    email: str,
    password: str,
    settings: Settings,
    correlation_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[User, str, str, datetime]:
    normalized_email = email.strip().lower()
    user = db.execute(select(User).where(User.email == normalized_email)).scalar_one_or_none()

    if user is None or not user.password_hash or not verify_password(password, user.password_hash):
        record_audit_event(
            db,
            "auth.login_failed",
            actor_user_id=user.id if user else None,
            resource_type="user",
            correlation_id=correlation_id,
            ip_address=ip_address,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled.",
        )

    access_token, raw_refresh, access_exp, _ = _issue_token_pair(
        db, user, settings, user_agent=user_agent, ip_address=ip_address
    )
    record_audit_event(
        db,
        "auth.login",
        actor_user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    db.commit()
    return user, access_token, raw_refresh, access_exp


def rotate_refresh_token(
    db: Session,
    *,
    raw_refresh_token: str,
    settings: Settings,
    correlation_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[User, str, str, datetime]:
    token_digest = hash_token(raw_refresh_token)
    existing = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_digest)
    ).scalar_one_or_none()

    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token.",
        )

    now = datetime.now(UTC)
    if existing.revoked_at is not None:
        # Refresh token replay detected: revoke the entire token family immediately.
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == existing.family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        record_audit_event(
            db,
            "auth.refresh_replay_detected",
            actor_user_id=existing.user_id,
            resource_type="refresh_token_family",
            resource_id=str(existing.family_id),
            correlation_id=correlation_id,
            ip_address=ip_address,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked.",
        )

    if _as_utc(existing.expires_at) <= now:
        existing.revoked_at = now
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired.",
        )

    user = db.execute(select(User).where(User.id == existing.user_id)).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive.",
        )

    access_token, new_raw_refresh, access_exp, new_row = _issue_token_pair(
        db,
        user,
        settings,
        family_id=existing.family_id,
        user_agent=user_agent,
        ip_address=ip_address,
    )
    existing.revoked_at = now
    existing.replaced_by_id = new_row.id

    record_audit_event(
        db,
        "auth.token_refreshed",
        actor_user_id=user.id,
        resource_type="refresh_token",
        resource_id=str(new_row.id),
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    db.commit()
    return user, access_token, new_raw_refresh, access_exp


def logout_user(
    db: Session,
    *,
    raw_refresh_token: str | None,
    user: User,
    correlation_id: str | None = None,
    ip_address: str | None = None,
) -> None:
    now = datetime.now(UTC)
    if raw_refresh_token:
        token_digest = hash_token(raw_refresh_token)
        token_row = db.execute(
            select(RefreshToken).where(
                RefreshToken.token_hash == token_digest,
                RefreshToken.user_id == user.id,
            )
        ).scalar_one_or_none()
        if token_row is not None and token_row.revoked_at is None:
            token_row.revoked_at = now

    record_audit_event(
        db,
        "auth.logout",
        actor_user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    db.commit()


def create_verification_token(
    db: Session,
    *,
    email: str,
    purpose: str,
    ttl: timedelta,
    correlation_id: str | None = None,
    ip_address: str | None = None,
) -> str | None:
    normalized_email = email.strip().lower()
    user = db.execute(select(User).where(User.email == normalized_email)).scalar_one_or_none()
    if user is None:
        return None

    raw_token = generate_opaque_token()
    row = VerificationToken(
        user_id=user.id,
        purpose=purpose,
        token_hash=hash_token(raw_token),
        expires_at=datetime.now(UTC) + ttl,
    )
    db.add(row)
    record_audit_event(
        db,
        f"auth.{purpose}_requested",
        actor_user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    db.commit()
    return raw_token


def confirm_password_reset(
    db: Session,
    *,
    raw_token: str,
    new_password: str,
    correlation_id: str | None = None,
    ip_address: str | None = None,
) -> None:
    now = datetime.now(UTC)
    row = db.execute(
        select(VerificationToken).where(
            VerificationToken.token_hash == hash_token(raw_token),
            VerificationToken.purpose == "password_reset",
        )
    ).scalar_one_or_none()

    if row is None or row.used_at is not None or _as_utc(row.expires_at) <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    user = db.execute(select(User).where(User.id == row.user_id)).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token.")

    user.password_hash = hash_password(new_password)
    row.used_at = now
    # Revoke all active refresh tokens on password change.
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    record_audit_event(
        db,
        "auth.password_reset_confirmed",
        actor_user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    db.commit()


def confirm_email_verification(
    db: Session,
    *,
    raw_token: str,
    correlation_id: str | None = None,
    ip_address: str | None = None,
) -> None:
    now = datetime.now(UTC)
    row = db.execute(
        select(VerificationToken).where(
            VerificationToken.token_hash == hash_token(raw_token),
            VerificationToken.purpose == "email_verify",
        )
    ).scalar_one_or_none()

    if row is None or row.used_at is not None or _as_utc(row.expires_at) <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token.",
        )

    user = db.execute(select(User).where(User.id == row.user_id)).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token.")

    user.is_verified = True
    row.used_at = now
    record_audit_event(
        db,
        "auth.email_verified",
        actor_user_id=user.id,
        resource_type="user",
        resource_id=str(user.id),
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    db.commit()
