from app.db.models import AuditEvent, Claim
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session


def _register_and_get_workspace(client: TestClient, email: str) -> tuple[str, str]:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": email.split("@")[0], "password": "StrongPass123!"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    ws_resp = client.get("/api/v1/workspaces", headers={"Authorization": f"Bearer {token}"})
    assert ws_resp.status_code == 200
    ws_id = ws_resp.json()[0]["id"]
    return token, ws_id


def test_cross_workspace_idor_dataset_investigation_report_claim(
    client: TestClient, db_session: Session
) -> None:
    token_a, ws_a = _register_and_get_workspace(client, "tenant_a@example.com")
    token_b, _ws_b = _register_and_get_workspace(client, "tenant_b@example.com")

    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    ds_resp = client.post(
        f"/api/v1/workspaces/{ws_a}/datasets",
        json={"name": "Confidential Ledger"},
        headers=headers_a,
    )
    assert ds_resp.status_code == 201
    dataset_id = ds_resp.json()["id"]

    inv_resp = client.post(
        f"/api/v1/workspaces/{ws_a}/investigations",
        json={"title": "Q4 Audit"},
        headers=headers_a,
    )
    assert inv_resp.status_code == 201
    inv_id = inv_resp.json()["id"]

    claim = Claim(
        workspace_id=ds_resp.json()["workspace_id"],
        investigation_id=inv_id,
        claim_text="Revenue grew 10%",
        claim_type="percentage",
    )
    # Convert string UUIDs via SQLAlchemy model defaults
    import uuid

    claim.workspace_id = uuid.UUID(ws_a)
    claim.investigation_id = uuid.UUID(inv_id)
    db_session.add(claim)
    db_session.commit()

    # Tenant B attempts IDOR across dataset, investigation, report, and claim.
    assert client.get(f"/api/v1/datasets/{dataset_id}", headers=headers_b).status_code == 403
    assert client.get(f"/api/v1/investigations/{inv_id}", headers=headers_b).status_code == 403
    assert (
        client.get(f"/api/v1/investigations/{inv_id}/report", headers=headers_b).status_code
        == 403
    )
    assert client.get(f"/api/v1/claims/{claim.id}", headers=headers_b).status_code == 403

    denied_events = (
        db_session.execute(select(AuditEvent).where(AuditEvent.event_type == "authz.denied"))
        .scalars()
        .all()
    )
    assert len(denied_events) >= 4


def test_role_enforcement_and_privilege_escalation_blocked(client: TestClient) -> None:
    owner_token, ws_id = _register_and_get_workspace(client, "owner@example.com")
    viewer_token, _ = _register_and_get_workspace(client, "viewer@example.com")
    admin_token, _ = _register_and_get_workspace(client, "admin@example.com")
    other_token, _ = _register_and_get_workspace(client, "other@example.com")

    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    viewer_headers = {"Authorization": f"Bearer {viewer_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # Owner adds Viewer and Admin
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            json={"email": "viewer@example.com", "role": "Viewer"},
            headers=owner_headers,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            json={"email": "admin@example.com", "role": "Admin"},
            headers=owner_headers,
        ).status_code
        == 201
    )

    # Viewer cannot create datasets or investigations.
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/datasets",
            json={"name": "Unauthorized"},
            headers=viewer_headers,
        ).status_code
        == 403
    )

    # Admin cannot delete workspace (Owner-only).
    assert (
        client.delete(f"/api/v1/workspaces/{ws_id}", headers=admin_headers).status_code == 403
    )

    # Admin cannot escalate a user to Owner role.
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            json={"email": "other@example.com", "role": "Owner"},
            headers=admin_headers,
        ).status_code
        == 403
    )

    # Client cannot inject workspace_id in payload (strict schema forbids extra fields).
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/datasets",
            json={"name": "Injected", "workspace_id": "00000000-0000-0000-0000-000000000000"},
            headers=owner_headers,
        ).status_code
        == 422
    )
    _ = other_token
