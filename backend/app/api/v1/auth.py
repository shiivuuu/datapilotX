from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.schemas import (
    EmailVerifyConfirmRequest,
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    MFAMethodResponse,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPairResponse,
    UserResponse,
)
from app.auth.service import (
    confirm_email_verification,
    confirm_password_reset,
    create_verification_token,
    login_user,
    logout_user,
    register_user,
    rotate_refresh_token,
)
from app.config.settings import Settings, get_settings
from app.db.models import MFACredential, User
from app.db.session import get_db
from app.security.middleware import (
    ACCESS_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
)
from app.security.rate_limit import rate_limit_auth
from app.security.tokens import generate_opaque_token

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_meta(request: Request) -> tuple[str | None, str | None, str | None]:
    correlation_id = getattr(request.state, "correlation_id", None)
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("User-Agent")
    return correlation_id, ip_address, user_agent


def _to_user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        is_verified=user.is_verified,
        mfa_enabled=user.mfa_enabled,
        created_at=user.created_at,
    )


def _set_auth_cookies(
    response: Response, access_token: str, refresh_token: str, settings: Settings
) -> None:
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        max_age=settings.access_token_expire_minutes * 60,
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 86400,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=generate_opaque_token(),
        httponly=False,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 86400,
    )


@router.post(
    "/register",
    response_model=TokenPairResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_auth)],
)
def register(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenPairResponse:
    correlation_id, ip_address, user_agent = _client_meta(request)
    user, access_token, refresh_token, expires_at = register_user(
        db,
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        workspace_name=payload.workspace_name,
        settings=settings,
        correlation_id=correlation_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        user=_to_user_response(user),
    )


@router.post(
    "/login",
    response_model=TokenPairResponse,
    dependencies=[Depends(rate_limit_auth)],
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenPairResponse:
    correlation_id, ip_address, user_agent = _client_meta(request)
    user, access_token, refresh_token, expires_at = login_user(
        db,
        email=payload.email,
        password=payload.password,
        settings=settings,
        correlation_id=correlation_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    if payload.use_cookies:
        _set_auth_cookies(response, access_token, refresh_token, settings)
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        user=_to_user_response(user),
    )


@router.post(
    "/refresh",
    response_model=TokenPairResponse,
    dependencies=[Depends(rate_limit_auth)],
)
def refresh(
    payload: RefreshRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenPairResponse:
    raw_refresh = payload.refresh_token or request.cookies.get(REFRESH_COOKIE_NAME)
    if not raw_refresh:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token is required.",
        )

    correlation_id, ip_address, user_agent = _client_meta(request)
    user, access_token, new_refresh, expires_at = rotate_refresh_token(
        db,
        raw_refresh_token=raw_refresh,
        settings=settings,
        correlation_id=correlation_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    if REFRESH_COOKIE_NAME in request.cookies:
        _set_auth_cookies(response, access_token, new_refresh, settings)
    return TokenPairResponse(
        access_token=access_token,
        refresh_token=new_refresh,
        expires_at=expires_at,
        user=_to_user_response(user),
    )


@router.post("/logout", response_model=MessageResponse)
def logout(
    payload: LogoutRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    raw_refresh = payload.refresh_token or request.cookies.get(REFRESH_COOKIE_NAME)
    correlation_id, ip_address, _ = _client_meta(request)
    logout_user(
        db,
        raw_refresh_token=raw_refresh,
        user=current_user,
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    response.delete_cookie(ACCESS_COOKIE_NAME)
    response.delete_cookie(REFRESH_COOKIE_NAME)
    response.delete_cookie(CSRF_COOKIE_NAME)
    return MessageResponse(message="Logged out successfully.")


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return _to_user_response(current_user)


@router.post(
    "/password-reset/request",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit_auth)],
)
def request_password_reset(
    payload: PasswordResetRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    correlation_id, ip_address, _ = _client_meta(request)
    create_verification_token(
        db,
        email=payload.email,
        purpose="password_reset",
        ttl=timedelta(minutes=settings.password_reset_expire_minutes),
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    return MessageResponse(
        message="If an account with that email exists, password reset instructions were issued."
    )


@router.post(
    "/password-reset/confirm",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit_auth)],
)
def confirm_password_reset_endpoint(
    payload: PasswordResetConfirmRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MessageResponse:
    correlation_id, ip_address, _ = _client_meta(request)
    confirm_password_reset(
        db,
        raw_token=payload.token,
        new_password=payload.new_password,
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    return MessageResponse(message="Password has been reset successfully.")


@router.post(
    "/verify-email/request",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit_auth)],
)
def request_email_verification(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    correlation_id, ip_address, _ = _client_meta(request)
    create_verification_token(
        db,
        email=current_user.email,
        purpose="email_verify",
        ttl=timedelta(hours=settings.email_verification_expire_hours),
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    return MessageResponse(message="Verification instructions issued.")


@router.post(
    "/verify-email/confirm",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit_auth)],
)
def confirm_email_verification_endpoint(
    payload: EmailVerifyConfirmRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MessageResponse:
    correlation_id, ip_address, _ = _client_meta(request)
    confirm_email_verification(
        db,
        raw_token=payload.token,
        correlation_id=correlation_id,
        ip_address=ip_address,
    )
    return MessageResponse(message="Email verified successfully.")


@router.get("/mfa/methods", response_model=list[MFAMethodResponse])
def list_mfa_methods(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MFAMethodResponse]:
    rows = (
        db.execute(select(MFACredential).where(MFACredential.user_id == current_user.id))
        .scalars()
        .all()
    )
    return [
        MFAMethodResponse(
            id=row.id,
            method_type=row.method_type,
            label=row.label,
            is_enabled=row.is_enabled,
            created_at=row.created_at,
        )
        for row in rows
    ]
