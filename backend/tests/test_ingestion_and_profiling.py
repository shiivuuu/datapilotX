import io
import zipfile
from pathlib import Path

import openpyxl
import pytest
from app.config.settings import get_settings
from app.ingestion.sanitizer import sanitize_export_rows, sanitize_spreadsheet_cell
from fastapi.testclient import TestClient


def _register_and_create_dataset(
    client: TestClient, email: str, name: str = "Sales"
) -> tuple[str, str, str]:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Ingestion User", "password": "StrongPass123!"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    ds_resp = client.post(
        f"/api/v1/workspaces/{ws_id}/datasets",
        json={"name": name},
        headers=headers,
    )
    assert ds_resp.status_code == 201
    return token, ws_id, ds_resp.json()["id"]


def _make_xlsx_bytes(rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_csv_upload_and_profiling_end_to_end(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "storage_local_root", str(tmp_path / "storage"))
    token, ws_id, ds_id = _register_and_create_dataset(client, "csv_user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    csv_bytes = (
        b"date,revenue,region,price\n"
        b"2026-01-01,100.5,North,$10\n"
        b"2026-01-02,200.5,South,\xe2\x82\xac20\n"
        b"2026-01-02,200.5,South,\xe2\x82\xac20\n"
        b"2026-01-03,,North,$30\n"
    )

    init_resp = client.post(
        f"/api/v1/workspaces/{ws_id}/datasets/{ds_id}/uploads/initiate",
        json={
            "format": "csv",
            "expected_bytes": len(csv_bytes),
            "original_filename": "../../evil/path.csv",
        },
        headers=headers,
    )
    assert init_resp.status_code == 201
    init_data = init_resp.json()
    version_id = init_data["version_id"]

    put_resp = client.put(init_data["upload_url"], content=csv_bytes)
    assert put_resp.status_code == 200
    assert put_resp.json()["status"] == "uploaded"

    # Single-use upload permission cannot be reused.
    replay_put = client.put(init_data["upload_url"], content=csv_bytes)
    assert replay_put.status_code == 409

    comp_resp = client.post(
        f"/api/v1/dataset-versions/{version_id}/complete",
        headers=headers,
    )
    assert comp_resp.status_code == 200
    comp_data = comp_resp.json()
    assert comp_data["status"] == "profiled"
    assert comp_data["row_count"] == 4
    assert comp_data["column_count"] == 4
    assert len(comp_data["content_sha256"]) == 64

    profile_resp = client.get(
        f"/api/v1/dataset-versions/{version_id}/profile",
        headers=headers,
    )
    assert profile_resp.status_code == 200
    profile = profile_resp.json()["profile_summary"]
    assert profile["duplicate_row_count"] == 1
    cols = {c["name"]: c for c in profile["columns"]}
    assert cols["revenue"]["missing_count"] == 1
    assert cols["revenue"]["numeric_summary"]["mean"] == pytest.approx(167.166666, rel=1e-4)
    assert "date_range" in cols["date"]
    assert len(profile["unit_inconsistencies"]) == 1

    # Ensure user-provided filename was never used on disk.
    assert not (tmp_path / "evil").exists()


def test_xlsx_upload_and_cross_workspace_isolation(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "storage_local_root", str(tmp_path / "storage"))
    token_a, ws_a, ds_a = _register_and_create_dataset(client, "xlsx_a@example.com")
    token_b, _ws_b, _ds_b = _register_and_create_dataset(client, "xlsx_b@example.com")

    xlsx_bytes = _make_xlsx_bytes([["item", "qty"], ["Widget", 10], ["Gadget", 25]])

    init_resp = client.post(
        f"/api/v1/workspaces/{ws_a}/datasets/{ds_a}/uploads/initiate",
        json={"format": "xlsx", "expected_bytes": len(xlsx_bytes)},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert init_resp.status_code == 201
    version_id = init_resp.json()["version_id"]

    assert client.put(init_resp.json()["upload_url"], content=xlsx_bytes).status_code == 200
    comp = client.post(
        f"/api/v1/dataset-versions/{version_id}/complete",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert comp.status_code == 200
    assert comp.json()["status"] == "profiled"
    assert comp.json()["row_count"] == 2

    # Tenant B cannot access Tenant A's dataset version or profile.
    headers_b = {"Authorization": f"Bearer {token_b}"}
    assert (
        client.get(f"/api/v1/dataset-versions/{version_id}", headers=headers_b).status_code == 403
    )
    assert (
        client.get(f"/api/v1/dataset-versions/{version_id}/profile", headers=headers_b).status_code
        == 403
    )


def test_reject_macro_enabled_xlsx_and_malformed_inputs(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "storage_local_root", str(tmp_path / "storage"))
    token, ws_id, ds_id = _register_and_create_dataset(client, "sec_ing@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Inject vbaProject.bin into an XLSX archive
    base_xlsx = _make_xlsx_bytes([["a"], [1]])
    macro_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base_xlsx), "r") as zin, zipfile.ZipFile(
        macro_buf, "w"
    ) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("xl/vbaProject.bin", b"fake-vba-macro")
    macro_bytes = macro_buf.getvalue()

    init_macro = client.post(
        f"/api/v1/workspaces/{ws_id}/datasets/{ds_id}/uploads/initiate",
        json={"format": "xlsx", "expected_bytes": len(macro_bytes)},
        headers=headers,
    ).json()
    client.put(init_macro["upload_url"], content=macro_bytes)
    comp_macro = client.post(
        f"/api/v1/dataset-versions/{init_macro['version_id']}/complete",
        headers=headers,
    )
    assert comp_macro.status_code == 200
    assert comp_macro.json()["status"] == "failed"
    prof_macro = client.get(
        f"/api/v1/dataset-versions/{init_macro['version_id']}/profile", headers=headers
    ).json()
    assert prof_macro["profile_summary"]["error"]["code"] == "FORBIDDEN_WORKBOOK_FEATURE"

    # 2. Inject XXE / DOCTYPE into xl/workbook.xml
    xxe_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base_xlsx), "r") as zin, zipfile.ZipFile(
        xxe_buf, "w"
    ) as zout:
        for item in zin.infolist():
            if item.filename == "xl/workbook.xml":
                zout.writestr(
                    item.filename,
                    b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "boom">]><workbook/>',
                )
            else:
                zout.writestr(item, zin.read(item.filename))
    xxe_bytes = xxe_buf.getvalue()

    init_xxe = client.post(
        f"/api/v1/workspaces/{ws_id}/datasets/{ds_id}/uploads/initiate",
        json={"format": "xlsx", "expected_bytes": len(xxe_bytes)},
        headers=headers,
    ).json()
    client.put(init_xxe["upload_url"], content=xxe_bytes)
    comp_xxe = client.post(
        f"/api/v1/dataset-versions/{init_xxe['version_id']}/complete",
        headers=headers,
    )
    assert comp_xxe.json()["status"] == "failed"
    prof_xxe = client.get(
        f"/api/v1/dataset-versions/{init_xxe['version_id']}/profile", headers=headers
    ).json()
    assert prof_xxe["profile_summary"]["error"]["code"] == "UNSAFE_XML"

    # 3. Signature mismatch: ZIP bytes uploaded as CSV
    init_sig = client.post(
        f"/api/v1/workspaces/{ws_id}/datasets/{ds_id}/uploads/initiate",
        json={"format": "csv", "expected_bytes": len(base_xlsx)},
        headers=headers,
    ).json()
    client.put(init_sig["upload_url"], content=base_xlsx)
    comp_sig = client.post(
        f"/api/v1/dataset-versions/{init_sig['version_id']}/complete",
        headers=headers,
    )
    assert comp_sig.json()["status"] == "failed"


def test_parser_row_limit_enforced(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path / "storage"))
    monkeypatch.setattr(settings, "max_dataset_rows", 3)

    token, ws_id, ds_id = _register_and_create_dataset(client, "limit_user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    csv_bytes = b"a,b\n1,2\n3,4\n5,6\n7,8\n"
    init_resp = client.post(
        f"/api/v1/workspaces/{ws_id}/datasets/{ds_id}/uploads/initiate",
        json={"format": "csv", "expected_bytes": len(csv_bytes)},
        headers=headers,
    ).json()
    client.put(init_resp["upload_url"], content=csv_bytes)
    comp_resp = client.post(
        f"/api/v1/dataset-versions/{init_resp['version_id']}/complete",
        headers=headers,
    )
    assert comp_resp.json()["status"] == "failed"
    prof = client.get(
        f"/api/v1/dataset-versions/{init_resp['version_id']}/profile", headers=headers
    ).json()
    assert prof["profile_summary"]["error"]["code"] == "ROW_LIMIT"


def test_spreadsheet_formula_injection_neutralization() -> None:
    assert sanitize_spreadsheet_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_spreadsheet_cell("+1+1") == "'+1+1"
    assert sanitize_spreadsheet_cell("-1+1") == "'-1+1"
    assert sanitize_spreadsheet_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert sanitize_spreadsheet_cell("Normal text") == "Normal text"
    assert sanitize_spreadsheet_cell(42) == 42
    assert sanitize_export_rows([["=1+1", "ok"]]) == [["'=1+1", "ok"]]
