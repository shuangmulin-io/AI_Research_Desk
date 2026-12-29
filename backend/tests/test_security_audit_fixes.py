import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.router import _sanitize_upload_filename
from app.api.sse import MAX_QUEUES, SSEManager
from app.core.config import (
    is_blocked_metadata_or_special_ip,
    normalize_url_origin,
    settings,
    strip_url_userinfo,
    validate_openai_compat_base_url,
)
from app.crews.flow import _format_llm_error, enforce_report_citation_gate
from app.main import app
from app.models.schemas import ResearchRunRequest
from app.services.secrets import SecretStore, redact_sensitive_text
from app.services.tracing import RunTracer
from app.services.web_search import _is_public_ip, is_safe_public_url


def test_openai_compat_url_blocks_ssrf_bypasses():
    for bad in (
        "https://user:secret@api.openai.com/v1",
        "https://api.openai.com/v1?foo=bar",
        "https://api.openai.com/v1#frag",
        "http://2852039166/v1",
        "http://0xa9fea9fe/v1",
        "http://169.254.43518/v1",
        "http://[fd00:ec2::254]/v1",
        "http://100.64.0.1/v1",
        "http://[64:ff9b::169.254.169.254]/v1",
        "http://metadata.google.internal/computeMetadata/v1",
    ):
        with pytest.raises(ValueError):
            validate_openai_compat_base_url(bad)

    assert strip_url_userinfo("https://user:pass@api.example.com:8443/v1") == "https://api.example.com:8443/v1"
    assert normalize_url_origin("https://API.Example.COM/v1") == ("https", "api.example.com", 443)
    assert normalize_url_origin("http://localhost:1234/v1") == ("http", "localhost", 1234)


def test_nat64_and_special_ips_blocked_in_web_search():
    for ip in (
        "64:ff9b::169.254.169.254",
        "64:ff9b::127.0.0.1",
        "fd00:ec2::254",
        "100.64.0.1",
        "2002:a9fe:a9fe::",
        "2001::1",
    ):
        assert is_blocked_metadata_or_special_ip(ip) is True
        assert _is_public_ip(ip) is False
    assert is_safe_public_url("http://[64:ff9b::169.254.169.254]/latest/meta-data/") is False


def test_verify_openai_compat_does_not_leak_saved_key_to_other_origin():
    client = TestClient(app)
    orig_url = settings.openai_compat_base_url
    orig_key = settings.openai_compat_api_key
    try:
        settings.openai_compat_base_url = "https://api.openai.com/v1"
        settings.openai_compat_api_key = "sk-saved-secret-key"

        seen_auth_headers = []

        async def fake_get(self, url, headers=None):
            seen_auth_headers.append((url, (headers or {}).get("Authorization")))
            return httpx.Response(
                200,
                json={"data": [{"id": "m1"}]},
                request=httpx.Request("GET", url),
            )

        with patch("httpx.AsyncClient.get", new=fake_get):
            # Different origin -> saved key must NOT be sent
            res_other = client.post(
                "/api/settings/verify-openai-compat",
                json={"base_url": "https://attacker.example.com/v1"},
            )
            assert res_other.status_code == 200
            assert seen_auth_headers[-1][1] is None

            # Same origin -> saved key IS reused
            res_same = client.post(
                "/api/settings/verify-openai-compat",
                json={"base_url": "https://api.openai.com/v1"},
            )
            assert res_same.status_code == 200
            assert seen_auth_headers[-1][1] == "Bearer sk-saved-secret-key"

        # Changing base URL origin in /api/settings clears old saved key
        upd = client.post(
            "/api/settings",
            json={"openai_compat_base_url": "https://other-provider.example.com/v1"},
        )
        assert upd.status_code == 200
        assert settings.openai_compat_api_key == ""
    finally:
        settings.openai_compat_base_url = orig_url
        settings.openai_compat_api_key = orig_key


def test_csrf_middleware_and_security_headers():
    client = TestClient(app)

    res_cross = client.post(
        "/api/research/runs/run_fake/cancel",
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert res_cross.status_code == 403

    res_evil_origin = client.post(
        "/api/collections/col_fake/reindex",
        headers={"Origin": "https://evil.example"},
    )
    assert res_evil_origin.status_code == 403

    res_ok_origin = client.post(
        "/api/research/runs/run_fake/cancel",
        headers={"Origin": "http://localhost:3000"},
    )
    assert res_ok_origin.status_code == 200

    res_health = client.get("/api/health")
    assert res_health.headers.get("x-frame-options") == "DENY"
    assert res_health.headers.get("referrer-policy") == "no-referrer"
    assert res_health.headers.get("x-content-type-options") == "nosniff"


@pytest.mark.asyncio
async def test_error_leakage_and_redaction():
    req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    resp = httpx.Response(500, text="SUPER_SECRET_INTERNAL_TRACE_sk-1234567890abcd", request=req)
    http_err = httpx.HTTPStatusError("err", request=req, response=resp)
    formatted = _format_llm_error(http_err, "BYO Endpoint")
    assert "SUPER_SECRET_INTERNAL_TRACE" not in formatted
    assert formatted == "HTTP 500 from BYO Endpoint"

    redacted = redact_sensitive_text("Authorization: Bearer abc.def.ghi https://u:p@host/x?api_key=AIzaSy1234567890")
    assert "abc.def.ghi" not in redacted
    assert "u:p@" not in redacted
    assert "AIzaSy1234567890" not in redacted

    tracer = RunTracer("run_test", lambda: (0, 0), lambda *_: 0.0)
    with pytest.raises(RuntimeError):
        async with tracer.span("retrieval", "db_step"):
            raise RuntimeError("C:\\secret\\path\\db.sqlite internal SQL error")
    assert len(tracer.spans) == 1
    assert "secret" not in tracer.spans[0].error_message
    assert "RuntimeError" in tracer.spans[0].error_message


def test_citation_gate_redos_bounded():
    adversarial = "[" * 5000 + "clm_001"
    t0 = time.perf_counter()
    cleaned, stripped = enforce_report_citation_gate(adversarial, {"clm_001"})
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 200.0
    assert isinstance(cleaned, str)
    assert isinstance(stripped, list)


def test_sse_manager_caps_queues():
    mgr = SSEManager()
    for i in range(MAX_QUEUES + 25):
        mgr.create_stream(f"run_{i}")
    assert len(mgr._queues) <= MAX_QUEUES


def test_secret_store_rejects_plaintext_keyring():
    fake_backend = type("PlaintextKeyring", (), {"priority": 0.5})()
    fake_backend.__module__ = "keyrings.alt.file"
    fake_module = SimpleNamespace(get_keyring=lambda: fake_backend)
    with patch("app.services.secrets._load_keyring_module", return_value=fake_module):
        assert SecretStore.is_keyring_available(use_os_keyring=True) is False


def test_sanitize_upload_filename_and_history_bounds():
    long_name = "a" * 300 + ".pdf"
    safe = _sanitize_upload_filename(long_name, ".pdf")
    assert safe.endswith(".pdf")
    assert len(safe) <= 125

    with pytest.raises(ValidationError):
        ResearchRunRequest(
            collection_id="col_1",
            question="hi",
            conversation_history=[{"question": "x" * 5000, "summary": "ok"}],
        )
