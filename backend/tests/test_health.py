"""Tests for the /health endpoint."""


def test_health_returns_ok(test_client):
    """GET /health must return 200 with status='ok'."""
    response = test_client.get("/health")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert "db" in body
    assert "timestamp" in body


def test_health_db_ok(test_client):
    """DB field must report 'ok' when SQLite is reachable."""
    response = test_client.get("/health")
    assert response.json()["db"] == "ok"
