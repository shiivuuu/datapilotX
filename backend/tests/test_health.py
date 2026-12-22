from fastapi.testclient import TestClient


def test_health_endpoint_returns_ok_and_correlation_id(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"X-Correlation-ID": "test-corr-123"})
    assert response.status_code == 200
    assert response.headers["X-Correlation-ID"] == "test-corr-123"
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "DataPilot X"
    assert "timestamp" in body


def test_readiness_endpoint_verifies_database(client: TestClient) -> None:
    response = client.get("/api/v1/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["database"] == "ok"
    assert "X-Correlation-ID" in response.headers


def test_not_found_uses_consistent_error_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/nonexistent-route")
    assert response.status_code == 404
    body = response.json()
    assert "error" in body
    assert body["error"]["code"] == "HTTP_404"
    assert body["error"]["correlation_id"] == response.headers["X-Correlation-ID"]
