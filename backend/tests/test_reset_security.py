import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_reject_bare_reset_post():
    # Attempting to call reset without required confirmation payload
    response = client.post("/api/reset-data")
    assert response.status_code in [400, 422]

def test_reject_invalid_confirmation_phrase():
    response = client.post("/api/reset-data", json={"confirm_phrase": "RESET_NOW"})
    assert response.status_code == 400
    assert "Confirmation phrase mismatch" in response.json()["detail"]

def test_allow_valid_confirmed_reset():
    response = client.post("/api/reset-data", json={"confirm_phrase": "CONFIRM_PERMANENT_RESET"})
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "workspace_id" in data
    assert "collection_id" in data
