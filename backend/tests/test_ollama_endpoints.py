import json
import httpx
import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, AsyncMock, MagicMock
from app.core.config import settings
from app.crews.flow import LLMClient, LLMGenerationError
from app.main import app
from app.models.schemas import ClaimLedger, ResearchPlan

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


@pytest.mark.asyncio
async def test_ollama_timeout_produces_descriptive_error():
    prev_mode = settings.app_mode
    prev_model = settings.local_llm_model
    prev_url = settings.ollama_base_url
    settings.app_mode = "offline"
    settings.local_llm_model = "qwen3.5:latest"
    settings.ollama_base_url = "http://localhost:11434"
    try:
        with patch("httpx.AsyncClient.post", new_callable=AsyncMock, side_effect=httpx.ReadTimeout("")):
            with pytest.raises(LLMGenerationError) as exc_info:
                await LLMClient.generate_json("hello", ResearchPlan)
        msg = str(exc_info.value)
        assert "Ollama structured generation failed" in msg
        assert "timed out" in msg.lower()
        assert not msg.rstrip().endswith(":")
    finally:
        settings.app_mode = prev_mode
        settings.local_llm_model = prev_model
        settings.ollama_base_url = prev_url


@pytest.mark.asyncio
async def test_ollama_generate_json_sends_think_false_and_falls_back_on_400():
    prev_mode = settings.app_mode
    prev_model = settings.local_llm_model
    prev_url = settings.ollama_base_url
    settings.app_mode = "offline"
    settings.local_llm_model = "qwen3.5:latest"
    settings.ollama_base_url = "http://localhost:11434"

    sent_payloads = []
    valid_plan = {
        "question": "Test question",
        "scope": "Test scope",
        "subquestions": [
            {
                "id": "sq_001",
                "text": "Subquestion 1",
                "evidence_needed": ["facts"],
                "search_queries": ["test query"],
            }
        ],
        "exclusions": [],
        "status": "pending",
    }

    async def fake_post(url, json=None, **kwargs):
        sent_payloads.append(dict(json or {}))
        req = httpx.Request("POST", url)
        if len(sent_payloads) == 1:
            return httpx.Response(400, text="model does not support thinking", request=req)
        return httpx.Response(
            200,
            json={"message": {"content": __import__("json").dumps(valid_plan)}},
            request=req,
        )

    try:
        with patch("httpx.AsyncClient.post", side_effect=fake_post):
            result = await LLMClient.generate_json("Break down test question", ResearchPlan)
        assert isinstance(result, ResearchPlan)
        assert result.question == "Test question"
        assert len(sent_payloads) == 2
        assert sent_payloads[0].get("think") is False
        assert isinstance(sent_payloads[0].get("format"), dict)
        assert sent_payloads[0].get("options", {}).get("num_ctx") == settings.ollama_num_ctx
        assert "think" not in sent_payloads[1]
        assert sent_payloads[1].get("options", {}).get("num_ctx") == settings.ollama_num_ctx
    finally:
        settings.app_mode = prev_mode
        settings.local_llm_model = prev_model
        settings.ollama_base_url = prev_url


@pytest.mark.asyncio
async def test_ollama_generate_text_stream_sends_think_false():
    prev_mode = settings.app_mode
    prev_model = settings.local_llm_model
    prev_url = settings.ollama_base_url
    settings.app_mode = "offline"
    settings.local_llm_model = "qwen3.5:latest"
    settings.ollama_base_url = "http://localhost:11434"

    captured_payloads = []
    chunks = []

    class FakeStreamResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        async def aread(self):
            return b""

        async def aiter_lines(self):
            yield json.dumps({"message": {"content": "Hello "}, "done": False})
            yield json.dumps({"message": {"content": "world"}, "done": True, "prompt_eval_count": 5, "eval_count": 2})

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    def fake_stream(self, method, url, json=None, **kwargs):
        captured_payloads.append(dict(json or {}))
        return FakeStreamResponse()

    try:
        with patch("httpx.AsyncClient.stream", new=fake_stream):
            text = await LLMClient.generate_text_stream("Say hello", on_chunk=chunks.append)
        assert text == "Hello world"
        assert chunks == ["Hello ", "world"]
        assert len(captured_payloads) == 1
        assert captured_payloads[0].get("think") is False
        assert captured_payloads[0].get("stream") is True
        assert captured_payloads[0].get("options", {}).get("num_ctx") == settings.ollama_num_ctx
    finally:
        settings.app_mode = prev_mode
        settings.local_llm_model = prev_model
        settings.ollama_base_url = prev_url


@pytest.mark.asyncio
async def test_ollama_recovers_truncated_claim_ledger_json():
    prev_mode = settings.app_mode
    prev_model = settings.local_llm_model
    prev_url = settings.ollama_base_url
    settings.app_mode = "offline"
    settings.local_llm_model = "qwen3.5:latest"
    settings.ollama_base_url = "http://localhost:11434"

    truncated_json = (
        '{"claims": ['
        '{"claim_id": "clm_001", "text": "Refund window is 14 days.", "claim_type": "source_fact", '
        '"evidence_ids": ["ev_001"], "support_status": "supported", "confidence": 0.95, '
        '"verification_notes": "Matches ev_001.", "conflicting_evidence_ids": []}, '
        '{"claim_id": "clm_002", "text": "Annual discount is 12%.", "claim_type": "source_fact", '
        '"evidence_ids": ["ev_001"], "support_status": "supported", "confidence": 0.92, '
        '"verification_notes": "Matches ev_001.", "conflicting_evidence_ids": []}, '
        '{"claim_id": "clm_003", "text": "Cut off mid'
    )

    async def fake_post(url, json=None, **kwargs):
        req = httpx.Request("POST", url)
        return httpx.Response(
            200,
            json={"message": {"content": truncated_json}},
            request=req,
        )

    try:
        with patch("httpx.AsyncClient.post", side_effect=fake_post):
            ledger = await LLMClient.generate_json("verify", ClaimLedger)
        assert isinstance(ledger, ClaimLedger)
        assert len(ledger.claims) == 2
        assert [c.claim_id for c in ledger.claims] == ["clm_001", "clm_002"]
    finally:
        settings.app_mode = prev_mode
        settings.local_llm_model = prev_model
        settings.ollama_base_url = prev_url


def test_provider_status_offline_ready_and_down():
    prev_mode = settings.app_mode
    prev_model = settings.local_llm_model
    settings.app_mode = "offline"
    settings.local_llm_model = "qwen3.5:latest"
    try:
        mock_ok = MagicMock(status_code=200)
        mock_ok.json.return_value = {"models": [{"name": "qwen3.5:latest"}]}
        with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_ok):
            res = client.get("/api/provider/status")
        assert res.status_code == 200
        data = res.json()
        assert data["mode"] == "offline"
        assert data["ready"] is True
        assert data["status"] == "ready"
        assert data["model"] == "qwen3.5:latest"

        with patch("httpx.AsyncClient.get", side_effect=Exception("Connection refused")):
            res = client.get("/api/provider/status")
        assert res.status_code == 200
        data = res.json()
        assert data["ready"] is False
        assert data["status"] == "offline"
    finally:
        settings.app_mode = prev_mode
        settings.local_llm_model = prev_model


def test_provider_status_online_missing_valid_and_invalid():
    prev_mode = settings.app_mode
    prev_key = settings.gemini_api_key
    prev_model = settings.online_llm_model
    settings.app_mode = "online"
    settings.online_llm_model = "gemini-helium"
    try:
        # Missing key
        settings.gemini_api_key = ""
        res = client.get("/api/provider/status")
        assert res.status_code == 200
        assert res.json()["ready"] is False
        assert res.json()["status"] == "missing_key"

        # Valid key + model available
        settings.gemini_api_key = "fake-valid-key"

        async def _fake_list():
            m = MagicMock()
            m.name = "models/gemini-helium"
            m.supported_actions = ["generateContent"]

            async def _gen():
                yield m

            return _gen()

        mock_client = MagicMock()
        mock_client.aio.models.list = _fake_list
        with patch("google.genai.Client", return_value=mock_client):
            res = client.get("/api/provider/status")
        assert res.status_code == 200
        data = res.json()
        assert data["ready"] is True
        assert data["status"] == "ready"
        assert data["model"] == "gemini-helium"

        # Invalid key
        mock_bad = MagicMock()
        mock_bad.aio.models.list = AsyncMock(side_effect=Exception("API key not valid"))
        with patch("google.genai.Client", return_value=mock_bad):
            res = client.get("/api/provider/status")
        assert res.status_code == 200
        assert res.json()["ready"] is False
        assert res.json()["status"] == "invalid_key"
    finally:
        settings.app_mode = prev_mode
        settings.gemini_api_key = prev_key
        settings.online_llm_model = prev_model
