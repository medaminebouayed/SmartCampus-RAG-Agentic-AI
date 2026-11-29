import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_liveness_probe():
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "UP"

def test_readiness_probe():
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "READY"

def test_visitor_session_creation():
    response = client.post("/api/v1/auth/visitor")
    assert response.status_code == 200
    data = response.json()
    assert "session_token" in data
    assert data["expires_in_days"] == 30

def test_unauthorized_responsable_access():
    response = client.get("/api/v1/admin/agents/status")
    # Un visiteur anonyme tentant d'accéder à une route réservée à R est refusé.
    assert response.status_code in [401, 403]
