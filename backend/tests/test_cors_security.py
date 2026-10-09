import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_cors_allows_localhost_3000():
    headers = {
        "Origin": "http://localhost:3000",
        "Access-Control-Request-Method": "GET"
    }
    response = client.get("/api/health", headers={"Origin": "http://localhost:3000"})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert response.headers.get("access-control-allow-credentials") == "true"

def test_cors_allows_127_0_0_1_3000():
    response = client.get("/api/health", headers={"Origin": "http://127.0.0.1:3000"})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"

def test_cors_blocks_unauthorized_external_origin():
    # Attempting cross-origin request from an untrusted web page
    response = client.get("/api/health", headers={"Origin": "http://evil-attacker.com"})
    assert response.status_code == 200
    # Starlette CORS middleware omits Access-Control-Allow-Origin header for rejected origins
    assert response.headers.get("access-control-allow-origin") is None
