from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.crews.flow import LLMClient, LLMGenerationError, estimate_token_cost
from app.main import app
from app.services.resilience import (
    CircuitBreaker,
    CircuitBreakerRegistry,
    CircuitOpenError,
    LLMTarget,
    circuit_registry,
    execute_with_resilience,
    is_retryable_llm_error,
)
from app.services.tracing import RunTracer


@pytest.mark.asyncio
async def test_retry_succeeds_on_transient_429_and_503():
    attempts = 0
    delays = []

    async def fake_invoke(target: LLMTarget):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: rate limit exceeded")
        if attempts == 2:
            raise RuntimeError("503 UNAVAILABLE: backend overloaded")
        return "ok-value"

    async def fake_sleep(delay: float):
        delays.append(delay)

    reg = CircuitBreakerRegistry()
    outcome = await execute_with_resilience(
        targets=[LLMTarget("online", "gemini-helium")],
        invoke=fake_invoke,
        max_retries=2,
        base_delay_seconds=0.5,
        failure_threshold=5,
        cooldown_seconds=30.0,
        registry=reg,
        sleep_fn=fake_sleep,
    )

    assert outcome.value == "ok-value"
    assert outcome.model == "gemini-helium"
    assert outcome.retries == 2
    assert outcome.fallback_from is None
    assert attempts == 3
    assert len(delays) == 2 and all(d > 0 for d in delays)


@pytest.mark.asyncio
async def test_fail_fast_on_non_retryable_errors():
    req = httpx.Request("POST", "https://example.test/v1")
    non_retryable_cases = [
        httpx.HTTPStatusError("unauth", request=req, response=httpx.Response(401, request=req)),
        RuntimeError("API key not valid. Please pass a valid API key."),
        httpx.ReadTimeout(""),
        httpx.ConnectError("connection refused"),
    ]

    for err in non_retryable_cases:
        assert is_retryable_llm_error(err) is False
        calls = 0

        async def fail_once(_target: LLMTarget):
            nonlocal calls
            calls += 1
            raise err

        with pytest.raises(type(err)):
            await execute_with_resilience(
                targets=[
                    LLMTarget("online", "gemini-helium"),
                    LLMTarget("online", "gemini-3.5-flash-lite"),
                ],
                invoke=fail_once,
                max_retries=3,
                base_delay_seconds=0.1,
                failure_threshold=3,
                cooldown_seconds=30.0,
                registry=CircuitBreakerRegistry(),
                sleep_fn=AsyncMock(),
            )
        assert calls == 1


@pytest.mark.asyncio
async def test_circuit_breaker_closed_open_half_open_lifecycle():
    now = {"t": 100.0}
    breaker = CircuitBreaker(clock=lambda: now["t"])
    assert breaker.state == "closed"
    assert breaker.allow_request(cooldown_seconds=30.0) is True

    breaker.record_failure(threshold=3, error_msg="503")
    breaker.record_failure(threshold=3, error_msg="503")
    assert breaker.state == "closed"

    breaker.record_failure(threshold=3, error_msg="503")
    assert breaker.state == "open"
    assert breaker.allow_request(cooldown_seconds=30.0) is False

    # Still within cooldown
    now["t"] = 120.0
    assert breaker.allow_request(cooldown_seconds=30.0) is False

    # Cooldown elapsed -> half_open probe allowed
    now["t"] = 131.0
    assert breaker.allow_request(cooldown_seconds=30.0) is True
    assert breaker.state == "half_open"

    # Failed probe re-opens immediately
    breaker.record_failure(threshold=3, error_msg="still down")
    assert breaker.state == "open"

    # Next cooldown elapsed -> half_open probe succeeds -> closed
    now["t"] = 162.0
    assert breaker.allow_request(cooldown_seconds=30.0) is True
    breaker.record_success()
    assert breaker.state == "closed"
    assert breaker.failure_count == 0


@pytest.mark.asyncio
async def test_online_model_fallback_and_opt_in_offline_fallback():
    fallbacks = []

    async def fake_invoke(target: LLMTarget):
        if target.model == "gemini-helium":
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        return f"served-by-{target.model}"

    reg = CircuitBreakerRegistry()
    outcome = await execute_with_resilience(
        targets=[
            LLMTarget("online", "gemini-helium"),
            LLMTarget("online", "gemini-3.5-flash-lite"),
        ],
        invoke=fake_invoke,
        max_retries=1,
        base_delay_seconds=0.0,
        failure_threshold=2,
        cooldown_seconds=30.0,
        registry=reg,
        on_fallback=lambda f, n, r: fallbacks.append((f.model, n.model, r)),
        sleep_fn=AsyncMock(),
    )

    assert outcome.value == "served-by-gemini-3.5-flash-lite"
    assert outcome.model == "gemini-3.5-flash-lite"
    assert outcome.fallback_from == "gemini-helium"
    assert len(fallbacks) == 1
    assert fallbacks[0][0] == "gemini-helium" and fallbacks[0][1] == "gemini-3.5-flash-lite"
    # Primary breaker is now open, so next call short-circuits straight to fallback
    assert reg.get("online:gemini-helium").state == "open"

    prev_mode = settings.app_mode
    prev_key = settings.gemini_api_key
    prev_fb = settings.online_fallback_models
    prev_allow = settings.allow_offline_fallback
    settings.app_mode = "online"
    settings.gemini_api_key = "test-key"
    settings.online_fallback_models = ["gemini-3.5-flash-lite"]
    try:
        settings.allow_offline_fallback = False
        targets_no_off = await LLMClient._build_targets("gemini-helium")
        assert all(t.provider == "online" for t in targets_no_off)

        settings.allow_offline_fallback = True
        targets_with_off = await LLMClient._build_targets("gemini-helium")
        assert targets_with_off[-1].provider == "offline"

        # Offline mode MUST never add online fallback targets
        settings.app_mode = "offline"
        offline_targets = await LLMClient._build_targets()
        assert len(offline_targets) == 1 and offline_targets[0].provider == "offline"
    finally:
        settings.app_mode = prev_mode
        settings.gemini_api_key = prev_key
        settings.online_fallback_models = prev_fb
        settings.allow_offline_fallback = prev_allow


@pytest.mark.asyncio
async def test_streaming_does_not_retry_after_first_chunk_emitted():
    emitted = []
    calls = 0

    async def fail_mid_stream(_target: LLMTarget):
        nonlocal calls
        calls += 1
        emitted.append("Hello ")
        raise RuntimeError("503 UNAVAILABLE mid-stream")

    with pytest.raises(RuntimeError, match="mid-stream"):
        await execute_with_resilience(
            targets=[
                LLMTarget("online", "gemini-helium"),
                LLMTarget("online", "gemini-3.5-flash-lite"),
            ],
            invoke=fail_mid_stream,
            max_retries=2,
            base_delay_seconds=0.0,
            failure_threshold=5,
            cooldown_seconds=30.0,
            registry=CircuitBreakerRegistry(),
            can_retry_after_error=lambda: len(emitted) == 0,
            sleep_fn=AsyncMock(),
        )
    assert calls == 1
    assert emitted == ["Hello "]

    # Failure BEFORE first chunk retries cleanly without duplicate output
    calls_before = 0

    async def fail_before_chunk(_target: LLMTarget):
        nonlocal calls_before
        calls_before += 1
        if calls_before == 1:
            raise RuntimeError("503 UNAVAILABLE before first chunk")
        return "clean-stream"

    res = await execute_with_resilience(
        targets=[LLMTarget("online", "gemini-helium")],
        invoke=fail_before_chunk,
        max_retries=2,
        base_delay_seconds=0.0,
        failure_threshold=5,
        cooldown_seconds=30.0,
        registry=CircuitBreakerRegistry(),
        can_retry_after_error=lambda: True,
        sleep_fn=AsyncMock(),
    )
    assert res.value == "clean-stream"
    assert calls_before == 2


@pytest.mark.asyncio
async def test_llm_client_annotates_active_span_and_health_exposes_breakers():
    prev_mode = settings.app_mode
    prev_key = settings.gemini_api_key
    prev_model = settings.online_llm_model
    prev_fb = settings.online_fallback_models
    prev_delay = settings.llm_retry_base_delay_seconds
    prev_retries = settings.llm_max_retries
    settings.app_mode = "online"
    settings.gemini_api_key = "fake-key"
    settings.online_llm_model = "gemini-helium"
    settings.online_fallback_models = ["gemini-3.5-flash-lite"]
    settings.llm_retry_base_delay_seconds = 0.0
    settings.llm_max_retries = 1
    LLMClient._active_model = "gemini-helium"
    circuit_registry.reset()

    async def fake_gemini_text(model_name, prompt, thinking_level="LOW"):
        if model_name == "gemini-helium":
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        return "Fallback answer"

    tracer = RunTracer(
        run_id="run_res_001",
        usage_getter=lambda: (0, 0),
        cost_estimator=estimate_token_cost,
        default_model="gemini-helium",
        execution_mode="online",
    )

    try:
        with patch.object(LLMClient, "_invoke_gemini_text", side_effect=fake_gemini_text):
            async with tracer.span("writing", "Dossier Writing"):
                text = await LLMClient.generate_text("Write answer")

        assert text == "Fallback answer"
        assert len(tracer.spans) == 1
        span = tracer.spans[0]
        assert span.model == "gemini-3.5-flash-lite"
        assert span.attributes["fallback_from"] == "gemini-helium"
        assert span.attributes["retries"] >= 1

        client = TestClient(app)
        health = client.get("/api/health")
        assert health.status_code == 200
        body = health.json()
        assert "circuit_breakers" in body
        assert "online:gemini-3.5-flash-lite" in body["circuit_breakers"]
    finally:
        settings.app_mode = prev_mode
        settings.gemini_api_key = prev_key
        settings.online_llm_model = prev_model
        settings.online_fallback_models = prev_fb
        settings.llm_retry_base_delay_seconds = prev_delay
        settings.llm_max_retries = prev_retries
        LLMClient.reset_model_cache()
