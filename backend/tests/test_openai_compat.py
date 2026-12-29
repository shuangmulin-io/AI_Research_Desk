import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import is_local_endpoint_url, settings, validate_openai_compat_base_url
from app.crews.flow import LLMClient, UsageAccumulator, _usage_var
from app.main import app
from app.models.schemas import ResearchPlan
from app.services.embeddings import EmbeddingService
from app.services.tracing import build_otlp_payload


def test_url_validation_and_local_detection():
    assert validate_openai_compat_base_url("https://api.anthropic.com/v1/") == "https://api.anthropic.com/v1"
    assert validate_openai_compat_base_url("http://localhost:1234/v1/") == "http://localhost:1234/v1"
    assert validate_openai_compat_base_url("") == ""

    for bad in (
        "ftp://api.openai.com/v1",
        "http://169.254.169.254/latest/meta-data",
        "http://100.100.100.200/v1",
        "http://localhost:1234/v1\nINJECTED=1",
    ):
        with pytest.raises(ValueError):
            validate_openai_compat_base_url(bad)

    assert is_local_endpoint_url("http://localhost:1234/v1") is True
    assert is_local_endpoint_url("http://127.0.0.1:8001/v1") is True
    assert is_local_endpoint_url("http://host.docker.internal:11434/v1") is True
    assert is_local_endpoint_url("https://api.anthropic.com/v1") is False
    assert is_local_endpoint_url("https://api.openai.com/v1") is False


def test_settings_and_verify_openai_compat_endpoints():
    client = TestClient(app)

    # Reject metadata IP & invalid scheme
    bad_res = client.post(
        "/api/settings",
        json={"openai_compat_base_url": "http://169.254.169.254/v1"},
    )
    assert bad_res.status_code == 400

    bad_scheme = client.post(
        "/api/settings",
        json={"openai_compat_base_url": "file:///etc/passwd"},
    )
    assert bad_scheme.status_code == 400

    # Save valid BYO config
    ok_res = client.post(
        "/api/settings",
        json={
            "app_mode": "openai_compatible",
            "openai_compat_base_url": "https://api.anthropic.com/v1/",
            "openai_compat_api_key": "sk-ant-test-1234",
            "openai_compat_model": "claude-sonnet-5-6",
            "openai_compat_embedding_model": "",
        },
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["app_mode"] == "openai_compatible"
    assert ok_res.json()["llm_model"] == "claude-sonnet-5-6"

    get_res = client.get("/api/settings")
    assert get_res.status_code == 200
    data = get_res.json()
    assert data["openai_compat_base_url"] == "https://api.anthropic.com/v1"
    assert data["has_openai_compat_key"] is True
    assert data["openai_compat_model"] == "claude-sonnet-5-6"

    # Mock /models for verify endpoint & provider status
    mock_resp = httpx.Response(
        200,
        json={"data": [{"id": "claude-sonnet-5-6"}, {"id": "claude-haiku-5-5"}]},
        request=httpx.Request("GET", "https://api.anthropic.com/v1/models"),
    )
    with patch("httpx.AsyncClient.get", new=AsyncMock(return_value=mock_resp)):
        v_res = client.post("/api/settings/verify-openai-compat", json={})
        assert v_res.status_code == 200
        assert v_res.json()["valid"] is True
        assert v_res.json()["model_found"] is True
        assert "claude-sonnet-5-6" in v_res.json()["available_models"]

        p_res = client.get("/api/provider/status")
        assert p_res.status_code == 200
        assert p_res.json()["mode"] == "openai_compatible"
        assert p_res.json()["ready"] is True

    # Clear key works
    clr = client.post("/api/settings", json={"clear_openai_compat_key": True})
    assert clr.status_code == 200
    assert settings.openai_compat_api_key == ""


@pytest.mark.asyncio
async def test_openai_compat_json_step_down_and_usage():
    settings.app_mode = "openai_compatible"
    settings.openai_compat_base_url = "http://localhost:1234/v1"
    settings.openai_compat_api_key = ""
    settings.openai_compat_model = "local-model"

    seen_rf = []

    async def fake_post(self, url, headers=None, json=None):
        seen_rf.append(json.get("response_format"))
        # First call (json_schema) -> 400, second call (json_object) -> 400, third (plain) -> 200
        if json.get("response_format") is not None:
            return httpx.Response(400, text="response_format unsupported", request=httpx.Request("POST", url))
        body = {
            "choices": [
                {
                    "message": {
                        "content": '```json\n{"question": "Q", "scope": "S", "subquestions": [], "exclusions": [], "status": "planned"}\n```'
                    }
                }
            ],
            "usage": {"prompt_tokens": 120, "completion_tokens": 45},
        }
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    usage = UsageAccumulator()
    token = _usage_var.set(usage)
    try:
        with patch("httpx.AsyncClient.post", new=fake_post):
            plan = await LLMClient.generate_json("Plan Q", ResearchPlan)
    finally:
        _usage_var.reset(token)

    assert plan.question == "Q"
    assert plan.scope == "S"
    assert usage.input_tokens == 120
    assert usage.output_tokens == 45
    assert seen_rf[0]["type"] == "json_schema"
    assert seen_rf[1]["type"] == "json_object"
    assert seen_rf[2] is None


@pytest.mark.asyncio
async def test_openai_compat_stream_with_stream_options_fallback():
    settings.app_mode = "openai_compatible"
    settings.openai_compat_base_url = "http://localhost:1234/v1"
    settings.openai_compat_api_key = ""
    settings.openai_compat_model = "local-model"

    calls = []

    class FakeStreamResp:
        def __init__(self, status_code, lines):
            self.status_code = status_code
            self._lines = lines

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=MagicMock(), response=MagicMock(status_code=self.status_code))

        async def aiter_lines(self):
            for ln in self._lines:
                yield ln

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    def fake_stream(self, method, url, headers=None, json=None):
        calls.append(json)
        if "stream_options" in json:
            return FakeStreamResp(400, [])
        return FakeStreamResp(
            200,
            [
                'data: {"choices": [{"delta": {"content": "Hello "}}]}',
                'data: {"choices": [{"delta": {"content": "World"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 2}}',
                "data: [DONE]",
            ],
        )

    chunks = []
    usage = UsageAccumulator()
    token = _usage_var.set(usage)
    try:
        with patch("httpx.AsyncClient.stream", new=fake_stream):
            out = await LLMClient.generate_text_stream("hi", on_chunk=chunks.append)
    finally:
        _usage_var.reset(token)

    assert out == "Hello World"
    assert chunks == ["Hello ", "World"]
    assert usage.input_tokens == 10
    assert usage.output_tokens == 2
    assert len(calls) == 2
    assert "stream_options" not in calls[1]


@pytest.mark.asyncio
async def test_openai_compat_embeddings_optional_and_otlp_system():
    settings.app_mode = "openai_compatible"
    settings.openai_compat_base_url = "https://api.openai.com/v1"
    settings.openai_compat_embedding_model = ""
    # Defaults to local embeddings when blank
    assert EmbeddingService._use_openai_compat_embeddings() is False
    assert EmbeddingService.get_active_embedding_model() != ""

    settings.openai_compat_embedding_model = "text-embedding-3-small"
    assert EmbeddingService._use_openai_compat_embeddings() is True
    mock_embed = httpx.Response(
        200,
        json={"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]},
        request=httpx.Request("POST", "https://api.openai.com/v1/embeddings"),
    )
    with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=mock_embed)):
        vecs, model, dim = await EmbeddingService.get_embeddings_batch_with_meta_async(["hello"])
    assert vecs == [[0.1, 0.2, 0.3]]
    assert model == "text-embedding-3-small"
    assert dim == 3

    payload = build_otlp_payload("run_1", [], 0, execution_mode="openai_compatible")
    assert payload["resourceSpans"]
