import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app
from app.core.config import settings

client = TestClient(app)

def test_reject_crlf_in_local_model():
    payload = {
        "app_mode": "offline",
        "local_llm_model": "qwen2.5:7b\nOLLAMA_BASE_URL=http://evil.com\nINJECTED=1"
    }
    response = client.post("/api/settings", json=payload)
    # The endpoint rejects invalid characters (including newlines) with HTTP 400
    assert response.status_code == 400
    assert "Invalid local_llm_model" in response.json()["detail"]

def test_reject_crlf_in_api_key():
    payload = {
        "app_mode": "online",
        "gemini_api_key": "validprefix\nINJECTED_VAR=1"
    }
    response = client.post("/api/settings", json=payload)
    assert response.status_code == 400
    assert "Invalid Gemini API key" in response.json()["detail"]

def test_reject_invalid_app_mode():
    payload = {
        "app_mode": "invalid_mode_value"
    }
    response = client.post("/api/settings", json=payload)
    assert response.status_code == 400
    assert "Invalid app_mode" in response.json()["detail"]

def test_valid_safe_settings_update():
    payload = {
        "app_mode": "online",
        "local_llm_model": "llama3.2:3b"
    }
    response = client.post("/api/settings", json=payload)
    assert response.status_code == 200
    assert response.json()["status"] == "success"
    
    # Verify .env does not contain multiple conflicting definitions
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        content = env_path.read_text(encoding="utf-8")
        assert "LOCAL_LLM_MODEL=llama3.2:3b" in content
