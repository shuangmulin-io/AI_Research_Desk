import asyncio
import json
import logging
import random
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional

import httpx
from pydantic import ValidationError

logger = logging.getLogger(__name__)

CircuitState = Literal["closed", "open", "half_open"]

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_NON_RETRYABLE_STATUS_CODES = frozenset({400, 401, 403, 404})
_NON_RETRYABLE_TOKENS = (
    "api key",
    "invalid_argument",
    "permission_denied",
    "unauthenticated",
    "not_found",
    "401",
    "403",
    "400",
)
_RETRYABLE_TOKENS = (
    "429",
    "500",
    "502",
    "503",
    "504",
    "resource_exhausted",
    "rate limit",
    "quota",
    "unavailable",
    "overloaded",
    "deadline_exceeded",
    "temporarily",
    "try again",
)


class CircuitOpenError(RuntimeError):
    """Raised when a model circuit breaker is open and still in cooldown."""


@dataclass(frozen=True)
class LLMTarget:
    provider: Literal["online", "offline", "openai_compatible"]
    model: str

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass
class ResilienceOutcome:
    value: Any
    provider: str
    model: str
    retries: int
    fallback_from: Optional[str] = None
    fallback_reason: Optional[str] = None


def _summarize_fallback_reason(exc: Exception) -> str:
    msg = str(exc or "").lower()
    if "429" in msg or "resource_exhausted" in msg or "rate limit" in msg or "quota" in msg:
        return "it hit a temporary rate limit"
    if any(tok in msg for tok in ("503", "500", "502", "504", "unavailable", "overloaded")):
        return "it was temporarily busy or unavailable"
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)) or "timeout" in msg or "deadline_exceeded" in msg:
        return "it took too long to respond"
    if _is_model_unavailable_error(exc):
        return "it was unavailable on the provider"
    return "it ran into a temporary error"


def extract_retry_after_seconds(exc: Exception) -> Optional[float]:
    """Extracts a numeric Retry-After header value (clamped to 0..15s) when available."""
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None)
    if not headers:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if raw is None:
        return None
    try:
        delay = float(str(raw).strip())
    except ValueError:
        return None
    return max(0.0, min(15.0, delay))


def is_retryable_llm_error(exc: Exception) -> bool:
    """Classifies whether an LLM error is transient and safe to retry."""
    if isinstance(
        exc,
        (
            asyncio.CancelledError,
            json.JSONDecodeError,
            ValidationError,
            ValueError,
            TypeError,
            KeyError,
            CircuitOpenError,
            httpx.ConnectError,
            httpx.ReadTimeout,
        ),
    ):
        return False

    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in _RETRYABLE_STATUS_CODES

    if isinstance(
        exc,
        (httpx.ConnectTimeout, httpx.PoolTimeout, httpx.RemoteProtocolError, ConnectionResetError, BrokenPipeError),
    ):
        return True

    for attr in ("code", "status_code"):
        raw_code = getattr(exc, attr, None)
        if isinstance(raw_code, int):
            if raw_code in _RETRYABLE_STATUS_CODES:
                return True
            if raw_code in _NON_RETRYABLE_STATUS_CODES:
                return False

    msg = str(exc).lower()
    if any(tok in msg for tok in _NON_RETRYABLE_TOKENS):
        return False
    if any(tok in msg for tok in _RETRYABLE_TOKENS):
        return True
    return False


def _is_model_unavailable_error(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
        return True
    for attr in ("code", "status_code"):
        if getattr(exc, attr, None) == 404:
            return True
    msg = str(exc).lower()
    return "not_found" in msg or "model not found" in msg or "does not exist" in msg


class CircuitBreaker:
    """Per-model circuit breaker supporting closed -> open -> half_open transitions."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self.failure_count: int = 0
        self.opened_at: Optional[float] = None
        self.last_error: str = ""
        self.state: CircuitState = "closed"

    def allow_request(self, cooldown_seconds: float) -> bool:
        if self.state in ("closed", "half_open"):
            return True
        if self.opened_at is not None and (self._clock() - self.opened_at) >= cooldown_seconds:
            self.state = "half_open"
            return True
        return False

    def record_success(self) -> None:
        self.state = "closed"
        self.failure_count = 0
        self.opened_at = None
        self.last_error = ""

    def record_failure(self, threshold: int, error_msg: str = "") -> None:
        self.failure_count += 1
        self.last_error = (error_msg or "")[:200]
        if self.state == "half_open" or self.failure_count >= max(1, threshold):
            self.state = "open"
            self.opened_at = self._clock()

    def snapshot(self, cooldown_seconds: float) -> Dict[str, Any]:
        remaining = 0.0
        state = self.state
        if state == "open" and self.opened_at is not None:
            elapsed = max(0.0, self._clock() - self.opened_at)
            remaining = max(0.0, cooldown_seconds - elapsed)
            if remaining == 0.0:
                state = "half_open"
        return {
            "state": state,
            "failure_count": self.failure_count,
            "cooldown_remaining_s": round(remaining, 1),
        }


class CircuitBreakerRegistry:
    """Registry holding per-target CircuitBreaker instances."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._breakers: Dict[str, CircuitBreaker] = {}

    def get(self, key: str) -> CircuitBreaker:
        breaker = self._breakers.get(key)
        if breaker is None:
            breaker = CircuitBreaker(clock=self._clock)
            self._breakers[key] = breaker
        return breaker

    def reset(self) -> None:
        self._breakers.clear()

    def snapshot(self, cooldown_seconds: float) -> Dict[str, Dict[str, Any]]:
        return {
            key: breaker.snapshot(cooldown_seconds)
            for key, breaker in self._breakers.items()
        }


circuit_registry = CircuitBreakerRegistry()


async def execute_with_resilience(
    targets: List[LLMTarget],
    invoke: Callable[[LLMTarget], Awaitable[Any]],
    max_retries: int = 2,
    base_delay_seconds: float = 0.75,
    failure_threshold: int = 3,
    cooldown_seconds: float = 30.0,
    registry: Optional[CircuitBreakerRegistry] = None,
    can_retry_after_error: Optional[Callable[[], bool]] = None,
    on_retry: Optional[Callable[[LLMTarget, int, float, Exception], None]] = None,
    on_fallback: Optional[Callable[[LLMTarget, LLMTarget, str], None]] = None,
    sleep_fn: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> ResilienceOutcome:
    """Runs an LLM call across primary + fallback targets with retry, backoff, and circuit breaker."""
    if not targets:
        raise ValueError("execute_with_resilience requires at least one LLM target")

    active_registry = registry if registry is not None else circuit_registry
    primary = targets[0]
    total_retries = 0
    fallback_reason: Optional[str] = None
    last_exc: Optional[Exception] = None
    last_target: LLMTarget = primary

    for idx, target in enumerate(targets):
        breaker = active_registry.get(target.key)
        if not breaker.allow_request(cooldown_seconds):
            last_exc = CircuitOpenError(f"Circuit breaker open for {target.key}")
            last_target = target
            if fallback_reason is None:
                fallback_reason = "it was temporarily paused after repeated errors"
            logger.warning("Skipping %s because circuit breaker is open.", target.key)
            if idx + 1 < len(targets) and on_fallback is not None:
                on_fallback(target, targets[idx + 1], "circuit breaker open")
            continue

        for attempt in range(max_retries + 1):
            try:
                value = await invoke(target)
                breaker.record_success()
                return ResilienceOutcome(
                    value=value,
                    provider=target.provider,
                    model=target.model,
                    retries=total_retries,
                    fallback_from=primary.model if target.key != primary.key else None,
                    fallback_reason=fallback_reason if target.key != primary.key else None,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_exc = exc
                last_target = target
                retryable = is_retryable_llm_error(exc)
                stream_safe = can_retry_after_error() if can_retry_after_error is not None else True

                if retryable:
                    breaker.record_failure(failure_threshold, str(exc))

                if not stream_safe:
                    setattr(exc, "_llm_target", last_target)
                    raise

                if not retryable:
                    if _is_model_unavailable_error(exc) and idx + 1 < len(targets):
                        if fallback_reason is None:
                            fallback_reason = _summarize_fallback_reason(exc)
                        if on_fallback is not None:
                            on_fallback(target, targets[idx + 1], str(exc))
                        break
                    setattr(exc, "_llm_target", last_target)
                    raise

                if attempt < max_retries and breaker.allow_request(cooldown_seconds):
                    retry_after = extract_retry_after_seconds(exc)
                    delay = (
                        retry_after
                        if retry_after is not None
                        else max(0.0, base_delay_seconds) * (2 ** attempt) * random.uniform(0.5, 1.0)
                    )
                    total_retries += 1
                    logger.warning(
                        "Retry %d/%d for %s after transient error (%s); sleeping %.2fs",
                        attempt + 1,
                        max_retries,
                        target.key,
                        type(exc).__name__,
                        delay,
                    )
                    if on_retry is not None:
                        on_retry(target, attempt + 1, delay, exc)
                    if delay > 0:
                        await sleep_fn(delay)
                    continue

                if idx + 1 < len(targets):
                    if fallback_reason is None:
                        fallback_reason = _summarize_fallback_reason(exc)
                    if on_fallback is not None:
                        on_fallback(target, targets[idx + 1], str(exc))
                break

    assert last_exc is not None
    setattr(last_exc, "_llm_target", last_target)
    raise last_exc
