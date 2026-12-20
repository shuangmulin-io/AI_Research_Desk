import asyncio
import io
import time

import pytest
from fastapi.testclient import TestClient

from app.api.router import MAX_CONCURRENT_RUNS, _active_run_tasks, _extract_html_text_and_title
from app.api.sse import sse_manager
from app.core.config import settings
from app.main import app


def test_html_extractor_strips_scripts_and_handles_unclosed_tags_linearly():
    raw = (
        "<html><head><title>Safe &amp; Clean\x00Title</title>"
        "<script>alert(1)</script><style>.a{color:red}</style></head>"
        "<body><h1>Hello</h1><p>World</p></body></html>"
    )
    text, title = _extract_html_text_and_title(raw)
    assert "alert(1)" not in text
    assert "color:red" not in text
    assert "Hello" in text and "World" in text
    assert title == "Safe & Clean Title"

    # Pathological unclosed <script> tags must complete rapidly (no ReDoS)
    t0 = time.monotonic()
    _extract_html_text_and_title("<script>" * 2000 + "payload")
    assert (time.monotonic() - t0) < 1.0


def test_sse_stream_returns_404_for_unknown_run_and_protects_active_runs():
    client = TestClient(app)
    res = client.get("/api/research/stream/run_does_not_exist_xyz")
    assert res.status_code == 404

    active_id = "run_active_keep"
    stale_id = "run_inactive_drop"
    sse_manager.create_stream(active_id)
    sse_manager.create_stream(stale_id)
    sse_manager._created_at[active_id] -= 1200.0
    sse_manager._created_at[stale_id] -= 1200.0

    removed = sse_manager.cleanup_stale(max_age_seconds=600.0, active_run_ids={active_id})
    assert removed >= 1
    assert active_id in sse_manager._queues
    assert stale_id not in sse_manager._queues
    sse_manager.close_stream(active_id)


@pytest.mark.asyncio
async def test_research_run_concurrency_limit_and_question_max_length():
    client = TestClient(app)
    ws_res = client.post("/api/workspaces", json={"name": "Cap WS"})
    ws_id = ws_res.json()["id"]
    col_res = client.post("/api/collections", json={"workspace_id": ws_id, "name": "Cap Col"})
    col_id = col_res.json()["id"]

    # Oversized question rejected with 422
    res_big = client.post(
        "/api/research/run",
        json={"collection_id": col_id, "question": "a" * 4001},
    )
    assert res_big.status_code == 422

    # Concurrency limit returns 429
    dummy_tasks = {}
    try:
        for i in range(MAX_CONCURRENT_RUNS):
            t = asyncio.create_task(asyncio.sleep(30))
            dummy_tasks[f"run_dummy_{i}"] = t
            _active_run_tasks[f"run_dummy_{i}"] = t
        res_429 = client.post(
            "/api/research/run",
            json={"collection_id": col_id, "question": "Valid question"},
        )
        assert res_429.status_code == 429
    finally:
        for rid, t in dummy_tasks.items():
            _active_run_tasks.pop(rid, None)
            t.cancel()


def test_settings_update_is_atomic_on_validation_error():
    prev_mode = settings.app_mode
    prev_local = settings.local_llm_model
    settings.app_mode = "offline"
    settings.local_llm_model = "qwen3.5:latest"
    try:
        client = TestClient(app)
        res = client.post(
            "/api/settings",
            json={"app_mode": "online", "local_llm_model": "bad model; rm -rf /"},
        )
        assert res.status_code == 400
        # Mode MUST NOT have changed because the request failed validation
        assert settings.app_mode == "offline"
        assert settings.local_llm_model == "qwen3.5:latest"
    finally:
        settings.app_mode = prev_mode
        settings.local_llm_model = prev_local


def test_upload_rejects_mismatched_magic_bytes_and_null_text():
    client = TestClient(app)
    ws_res = client.post("/api/workspaces", json={"name": "Magic WS"})
    ws_id = ws_res.json()["id"]
    col_res = client.post("/api/collections", json={"workspace_id": ws_id, "name": "Magic Col"})
    col_id = col_res.json()["id"]

    res_pdf = client.post(
        f"/api/collections/{col_id}/upload",
        files={"file": ("fake.pdf", io.BytesIO(b"not really a pdf"), "application/pdf")},
    )
    assert res_pdf.status_code == 400
    assert "does not match" in res_pdf.json()["detail"]

    res_txt = client.post(
        f"/api/collections/{col_id}/upload",
        files={"file": ("bin.txt", io.BytesIO(b"hello\x00world"), "text/plain")},
    )
    assert res_txt.status_code == 400
    assert "does not match" in res_txt.json()["detail"]


def test_security_headers_clear_gemini_key_and_ollama_url_validation():
    from app.core.config import _validated_ollama_url

    client = TestClient(app)
    res_health = client.get("/api/health")
    assert res_health.status_code == 200
    assert res_health.headers.get("x-content-type-options") == "nosniff"
    assert res_health.headers.get("cache-control") == "no-store"

    assert _validated_ollama_url("ftp://bad:11434") == "http://localhost:11434"
    assert _validated_ollama_url("http://127.0.0.1:11434") == "http://127.0.0.1:11434"

    prev_key = settings.gemini_api_key
    settings.gemini_api_key = "AIzaSyTempKey_ToClear"
    try:
        res_clear = client.post("/api/settings", json={"clear_gemini_key": True})
        assert res_clear.status_code == 200
        assert settings.gemini_api_key == ""
    finally:
        settings.gemini_api_key = prev_key
