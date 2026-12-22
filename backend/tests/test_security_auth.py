from datetime import timedelta

from app.config.logging import scrub_sensitive_data
from app.config.settings import get_settings
from app.db.models import AuditEvent, User
from app.security.tokens import create_access_token
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session


def _register(client: TestClient, email: str, password: str = "StrongPass123!") -> dict:
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Test User", "password": password},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_register_login_me_and_argon2id_hashing(client: TestClient, db_session: Session) -> None:
    data = _register(client, "alice@example.com")
    assert data["token_type"] == "bearer"
    assert "access_token" in data
    assert "refresh_token" in data

    user = db_session.execute(select(User).where(User.email == "alice@example.com")).scalar_one()
    assert user.password_hash is not None
    assert user.password_hash.startswith("$argon2id$")
    assert "StrongPass123!" not in user.password_hash

    me_resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {data['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "alice@example.com"


def test_invalid_authentication_and_expired_token(
    client: TestClient, db_session: Session
) -> None:
    _register(client, "bob@example.com")

    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "bob@example.com", "password": "WrongPassword123!"},
    )
    assert bad_login.status_code == 401
    assert bad_login.headers["X-Content-Type-Options"] == "nosniff"
    assert bad_login.headers["X-Frame-Options"] == "DENY"
    assert bad_login.headers["Cache-Control"] == "no-store"

    no_auth = client.get("/api/v1/auth/me")
    assert no_auth.status_code == 401

    bad_token = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer not.a.valid.jwt"},
    )
    assert bad_token.status_code == 401

    user = db_session.execute(select(User).where(User.email == "bob@example.com")).scalar_one()
    expired_jwt, _ = create_access_token(
        user.id, get_settings(), expires_delta=timedelta(seconds=-10)
    )
    expired_resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_jwt}"},
    )
    assert expired_resp.status_code == 401


def test_refresh_token_rotation_and_replay_revocation(
    client: TestClient, db_session: Session
) -> None:
    reg = _register(client, "carol@example.com")
    refresh_1 = reg["refresh_token"]

    rot = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert rot.status_code == 200
    refresh_2 = rot.json()["refresh_token"]
    assert refresh_2 != refresh_1

    # Replay of refresh_1 must fail AND revoke refresh_2 in the same family.
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert replay.status_code == 401

    subsequent = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_2})
    assert subsequent.status_code == 401

    replay_events = (
        db_session.execute(
            select(AuditEvent).where(AuditEvent.event_type == "auth.refresh_replay_detected")
        )
        .scalars()
        .all()
    )
    assert len(replay_events) >= 1


def test_logout_revokes_refresh_token(client: TestClient) -> None:
    reg = _register(client, "dave@example.com")
    logout_resp = client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": reg["refresh_token"]},
        headers={"Authorization": f"Bearer {reg['access_token']}"},
    )
    assert logout_resp.status_code == 200

    refresh_after_logout = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": reg["refresh_token"]},
    )
    assert refresh_after_logout.status_code == 401


def test_cookie_auth_enforces_csrf(client: TestClient) -> None:
    _register(client, "eve@example.com")
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "eve@example.com", "password": "StrongPass123!", "use_cookies": True},
    )
    assert login_resp.status_code == 200
    csrf_token = client.cookies.get("dp_csrf_token")
    assert csrf_token

    # Cookie-authenticated POST without X-CSRF-Token must be blocked.
    no_csrf = client.post("/api/v1/workspaces", json={"name": "Blocked WS"})
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "CSRF_VALIDATION_FAILED"

    # With matching X-CSRF-Token, request succeeds.
    with_csrf = client.post(
        "/api/v1/workspaces",
        json={"name": "Allowed WS"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert with_csrf.status_code == 201


def test_auth_rate_limiting(client: TestClient) -> None:
    settings = get_settings()
    for _ in range(settings.rate_limit_auth_requests):
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword123!"},
        )
        assert resp.status_code == 401

    limited = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "WrongPassword123!"},
    )
    assert limited.status_code == 429


def test_sensitive_data_scrubbed_from_logs() -> None:
    cleaned = scrub_sensitive_data(
        None,
        "info",
        {
            "event": "login",
            "password": "my-secret-password",
            "access_token": "jwt-value",
            "refresh_token": "refresh-value",
            "user_id": "123",
        },
    )
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["access_token"] == "[REDACTED]"
    assert cleaned["refresh_token"] == "[REDACTED]"
    assert cleaned["user_id"] == "123"
