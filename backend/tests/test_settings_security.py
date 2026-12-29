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
    
    # Verify isolated .env does not contain multiple conflicting definitions
    env_path = settings.env_file_path
    if env_path.exists():
        content = env_path.read_text(encoding="utf-8")
        assert "LOCAL_LLM_MODEL=llama3.2:3b" in content


def test_update_local_model_preserves_offline_mode():
    res1 = client.post("/api/settings", json={"app_mode": "offline"})
    assert res1.status_code == 200
    assert res1.json()["app_mode"] == "offline"

    # Updating local_llm_model without app_mode keeps offline mode
    res2 = client.post("/api/settings", json={"local_llm_model": "mistral:7b"})
    assert res2.status_code == 200
    assert res2.json()["app_mode"] == "offline"
    assert settings.app_mode == "offline"
    assert "APP_MODE=offline" in settings.env_file_path.read_text(encoding="utf-8")

    # Updating local_llm_model with explicit offline mode also preserves it
    res3 = client.post("/api/settings", json={"app_mode": "offline", "local_llm_model": "qwen2.5:7b"})
    assert res3.status_code == 200
    assert res3.json()["app_mode"] == "offline"
    assert settings.app_mode == "offline"


def test_update_gemini_key_invalidates_model_cache():
    from app.crews.flow import LLMClient

    LLMClient._active_model = "stale-model"
    res = client.post("/api/settings", json={"app_mode": "online", "gemini_api_key": "AIzaSyTestKey_12345"})
    assert res.status_code == 200
    assert LLMClient._active_model is None


def test_update_env_file_retries_transient_windows_permission_error(tmp_path: Path, monkeypatch):
    import os
    from app.api.router import update_env_file

    env_path = tmp_path / ".env"
    env_path.write_text("APP_MODE=online\n", encoding="utf-8")

    # Case 1: first 2 os.replace calls fail with WinError 5, 3rd succeeds
    real_replace = os.replace
    attempts = {"count": 0}

    def flaky_replace(src, dst):
        attempts["count"] += 1
        if attempts["count"] <= 2:
            raise PermissionError(5, "Access is denied")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky_replace)
    update_env_file(env_path, {"APP_MODE": "openai_compatible"})
    assert attempts["count"] == 3
    assert "APP_MODE=openai_compatible" in env_path.read_text(encoding="utf-8")
    assert list(tmp_path.glob(".env.tmp.*")) == []

    # Case 2: persistent PermissionError falls back to direct write without orphan temp files
    def always_denied(src, dst):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(os, "replace", always_denied)
    update_env_file(env_path, {"APP_MODE": "offline"})
    assert "APP_MODE=offline" in env_path.read_text(encoding="utf-8")
    assert list(tmp_path.glob(".env.tmp.*")) == []
