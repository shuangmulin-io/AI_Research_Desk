import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock, MagicMock
from app.main import app

client = TestClient(app)

def test_ollama_status_offline_handling():
    # If Ollama is not running or mocked to fail
    with patch("httpx.AsyncClient.get", side_effect=Exception("Connection refused")):
        res = client.get("/api/ollama/status")
        assert res.status_code == 200
        data = res.json()
        assert data["running"] is False
        assert data["installed_models"] == []

def test_ollama_status_online_mocked():
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "models": [
            {"name": "qwen2.5:7b", "size": 4500000000},
            {"name": "llama3.2:3b", "size": 2000000000}
        ]
    }

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_response):
        res = client.get("/api/ollama/status")
        assert res.status_code == 200
        data = res.json()
        assert data["running"] is True
        assert "qwen2.5:7b" in data["installed_models"]
        assert "llama3.2:3b" in data["installed_models"]

def test_ollama_pull_rejects_invalid_characters():
    res = client.post("/api/ollama/pull", json={"model_name": "qwen2.5; rm -rf /"})
    assert res.status_code == 400
    assert "Invalid model identifier format" in res.json()["detail"]

    res_newline = client.post("/api/ollama/pull", json={"model_name": "qwen2.5\npull"})
    assert res_newline.status_code == 400

def test_ollama_pull_success_mocked():
    mock_response = MagicMock()
    mock_response.status_code = 200

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_response):
        res = client.post("/api/ollama/pull", json={"model_name": "qwen2.5:7b"})
        assert res.status_code == 200
        assert res.json()["status"] == "success"
        assert res.json()["model_name"] == "qwen2.5:7b"
