from pathlib import Path

import pandas as pd
import pytest
from app.config.settings import get_settings
from app.verification.statistical_verifier import verify_statistics
from fastapi.testclient import TestClient


def _upload_csv_and_create_investigation(
    client: TestClient, email: str, csv_bytes: bytes
) -> tuple[str, str, str, str]:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Verifier Tester", "password": "StrongPass123!"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]

    ds_id = client.post(
        f"/api/v1/workspaces/{ws_id}/datasets",
        json={"name": "Ledger"},
        headers=headers,
    ).json()["id"]
    init = client.post(
        f"/api/v1/workspaces/{ws_id}/datasets/{ds_id}/uploads/initiate",
        json={"format": "csv", "expected_bytes": len(csv_bytes)},
        headers=headers,
    ).json()
    client.put(init["upload_url"], content=csv_bytes)
    comp = client.post(
        f"/api/v1/dataset-versions/{init['version_id']}/complete", headers=headers
    ).json()
    assert comp["status"] == "profiled"

    inv_id = client.post(
        f"/api/v1/workspaces/{ws_id}/investigations",
        json={"title": "Verify Ledger"},
        headers=headers,
    ).json()["id"]
    return token, ws_id, init["version_id"], inv_id


def test_supported_and_contradicted_claims_end_to_end(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "storage_local_root", str(tmp_path / "storage"))
    csv_bytes = b"year,revenue,orders\n2026,100,10\n2026,200,20\n2026,300,30\n"
    token, _ws_id, dv_id, inv_id = _upload_csv_and_create_investigation(
        client, "verify_ok@example.com", csv_bytes
    )
    headers = {"Authorization": f"Bearer {token}"}

    # Claim 1: Supported (sum = 600)
    c1 = client.post(
        f"/api/v1/investigations/{inv_id}/claims",
        json={"claim_text": "Total revenue was $600 in 2026."},
        headers=headers,
    ).json()
    # Claim 2: Known incorrect analytical claim (average orders is 20, not 99)
    c2 = client.post(
        f"/api/v1/investigations/{inv_id}/claims",
        json={"claim_text": "Average orders was 99 in 2026."},
        headers=headers,
    ).json()
    # Claim 3: Unverifiable (column does not exist)
    c3 = client.post(
        f"/api/v1/investigations/{inv_id}/claims",
        json={"claim_text": "Total profit was $500 in 2026."},
        headers=headers,
    ).json()

    run_resp = client.post(
        f"/api/v1/investigations/{inv_id}/verify",
        json={"dataset_version_id": dv_id},
        headers=headers,
    )
    assert run_resp.status_code == 201
    run_data = run_resp.json()
    assert run_data["status"] == "completed"

    decisions_by_claim = {d["claim_id"]: d for d in run_data["decisions"]}
    assert decisions_by_claim[c1["id"]]["status"] == "Supported"
    assert decisions_by_claim[c1["id"]]["evidence_refs"]["verification_run_id"] == run_data["id"]
    assert len(decisions_by_claim[c1["id"]]["evidence_refs"]["check_ids"]) >= 5
    assert decisions_by_claim[c1["id"]]["method_version"].startswith("datapilotx-engine-")

    assert decisions_by_claim[c2["id"]]["status"] == "Contradicted"
    assert decisions_by_claim[c2["id"]]["reason_code"] == "CHECK_CONTRADICTION"

    assert decisions_by_claim[c3["id"]]["status"] == "Unverifiable"

    # Evidence graph persisted with nodes and edges
    graph = client.get(
        f"/api/v1/investigations/{inv_id}/evidence-graph", headers=headers
    ).json()
    node_types = {n["node_type"] for n in graph["nodes"]}
    edge_types = {e["edge_type"] for e in graph["edges"]}
    assert {"Claim", "Dataset", "Dataset version", "Result"}.issubset(node_types)
    assert {"supports", "contradicts", "derived_from"}.issubset(edge_types)


def test_missing_dataset_results_in_unverifiable_never_supported(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "storage_local_root", str(tmp_path / "storage"))
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "nodata@example.com", "full_name": "No Data", "password": "StrongPass123!"},
    ).json()
    headers = {"Authorization": f"Bearer {reg['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    inv_id = client.post(
        f"/api/v1/workspaces/{ws_id}/investigations",
        json={"title": "Missing Dataset"},
        headers=headers,
    ).json()["id"]

    client.post(
        f"/api/v1/investigations/{inv_id}/claims",
        json={"claim_text": "Total revenue was $100 in 2026."},
        headers=headers,
    )
    run_data = client.post(
        f"/api/v1/investigations/{inv_id}/verify",
        json={},
        headers=headers,
    ).json()
    assert run_data["decisions"][0]["status"] == "Unverifiable"


def test_semantic_review_required_on_duplicate_rows(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "storage_local_root", str(tmp_path / "storage"))
    csv_bytes = b"year,revenue\n2026,100\n2026,100\n"
    token, _ws_id, dv_id, inv_id = _upload_csv_and_create_investigation(
        client, "dup_sem@example.com", csv_bytes
    )
    headers = {"Authorization": f"Bearer {token}"}
    client.post(
        f"/api/v1/investigations/{inv_id}/claims",
        json={"claim_text": "Total revenue was $200 in 2026."},
        headers=headers,
    )
    run_data = client.post(
        f"/api/v1/investigations/{inv_id}/verify",
        json={"dataset_version_id": dv_id},
        headers=headers,
    ).json()
    assert run_data["decisions"][0]["status"] == "Review required"


def test_statistical_verifier_pearson_and_sample_size_guard() -> None:
    df = pd.DataFrame({"ad_spend": [10, 20, 30, 40], "revenue": [100, 200, 300, 400]})
    res = verify_statistics(
        df=df,
        claim_text="Ad spend correlation with revenue was 1.0.",
        extracted_fields={"metric": "ad_spend", "secondary_metric": "revenue", "value": 1.0},
    )
    assert res is not None
    assert res.status == "pass"
    assert res.actual_value is not None
    assert res.actual_value["effect_size_r"] == pytest.approx(1.0)
    assert "causation" in " ".join(res.limitations).lower()

    small_df = pd.DataFrame({"ad_spend": [10, 20], "revenue": [100, 200]})
    small_res = verify_statistics(
        df=small_df,
        claim_text="Ad spend correlation with revenue was 1.0.",
        extracted_fields={"metric": "ad_spend", "secondary_metric": "revenue", "value": 1.0},
    )
    assert small_res is not None
    assert small_res.status == "review_required"


def test_cross_workspace_verification_blocked(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "storage_local_root", str(tmp_path / "storage"))
    csv_bytes = b"year,revenue\n2026,100\n"
    token_a, _ws_a, dv_a, inv_a = _upload_csv_and_create_investigation(
        client, "ver_a@example.com", csv_bytes
    )
    reg_b = client.post(
        "/api/v1/auth/register",
        json={"email": "ver_b@example.com", "full_name": "User B", "password": "StrongPass123!"},
    ).json()
    headers_b = {"Authorization": f"Bearer {reg_b['access_token']}"}

    assert (
        client.post(
            f"/api/v1/investigations/{inv_a}/verify",
            json={"dataset_version_id": dv_a},
            headers=headers_b,
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/investigations/{inv_a}/evidence-graph", headers=headers_b
        ).status_code
        == 403
    )
    _ = token_a
