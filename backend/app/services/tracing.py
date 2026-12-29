import asyncio
import contextvars
import hashlib
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

from app.core.config import settings
from app.models.schemas import RunSpan, SpanStatus
from app.services.secrets import redact_sensitive_text

logger = logging.getLogger(__name__)

_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029]")
_current_span_var: contextvars.ContextVar[Optional["SpanRecorder"]] = contextvars.ContextVar(
    "current_span_recorder", default=None
)


def get_current_span() -> Optional["SpanRecorder"]:
    """Returns the currently active SpanRecorder in this async context, if any."""
    return _current_span_var.get()


class SpanRecorder:
    """Mutable handle yielded inside `async with tracer.span(...)`."""

    def __init__(self, model: str = "", attributes: Optional[Dict[str, Any]] = None):
        self.model: str = model
        self.attributes: Dict[str, Any] = dict(attributes or {})

    def set_attribute(self, key: str, value: Any) -> None:
        if key:
            self.attributes[key] = value

    def set_attributes(self, attrs: Dict[str, Any]) -> None:
        for k, v in attrs.items():
            if k:
                self.attributes[k] = v

    def set_model(self, model: str) -> None:
        self.model = model or ""


class RunTracer:
    """Collects per-stage spans with timing, token/cost deltas, and live SSE emission."""

    def __init__(
        self,
        run_id: str,
        usage_getter: Callable[[], Tuple[int, int]],
        cost_estimator: Callable[[str, int, int], float],
        default_model: str = "",
        execution_mode: str = "online",
        emit_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        is_local: bool = False,
    ):
        self.run_id = run_id
        self._usage_getter = usage_getter
        self._cost_estimator = cost_estimator
        self.default_model = default_model
        self.execution_mode = execution_mode
        self.is_local = is_local or execution_mode == "offline"
        self._emit_callback = emit_callback
        self.run_start_perf = time.perf_counter()
        self.run_start_unix_ns = time.time_ns()
        self.spans: List[RunSpan] = []
        self._stack: List[str] = []

    @asynccontextmanager
    async def span(
        self,
        stage: str,
        name: str,
        model: Optional[str] = None,
        attributes: Optional[Dict[str, Any]] = None,
    ):
        span_id = f"spn_{uuid.uuid4().hex[:12]}"
        parent_span_id = self._stack[-1] if self._stack else None
        start_ms = max(0, int((time.perf_counter() - self.run_start_perf) * 1000))
        in_before, out_before = self._usage_getter()
        recorder = SpanRecorder(
            model=self.default_model if model is None else model,
            attributes=attributes,
        )
        status: SpanStatus = "ok"
        error_message = ""
        self._stack.append(span_id)
        span_token = _current_span_var.set(recorder)
        try:
            yield recorder
        except asyncio.CancelledError:
            status = "cancelled"
            error_message = "Cancelled by user"
            raise
        except Exception as exc:
            status = "error"
            if type(exc).__name__ == "LLMGenerationError":
                error_message = redact_sensitive_text(str(exc))[:240]
            else:
                error_message = f"Stage error ({type(exc).__name__})"
            raise
        finally:
            _current_span_var.reset(span_token)
            if self._stack and self._stack[-1] == span_id:
                self._stack.pop()
            end_ms = max(start_ms, int((time.perf_counter() - self.run_start_perf) * 1000))
            duration_ms = max(0, end_ms - start_ms)
            in_after, out_after = self._usage_getter()
            in_delta = max(0, in_after - in_before)
            out_delta = max(0, out_after - out_before)
            span_model = recorder.model
            cost_usd = (
                self._cost_estimator(span_model or self.default_model, in_delta, out_delta)
                if (not self.is_local) and (in_delta > 0 or out_delta > 0)
                else 0.0
            )
            finished = RunSpan(
                span_id=span_id,
                parent_span_id=parent_span_id,
                run_id=self.run_id,
                stage=stage,
                name=name,
                start_ms=start_ms,
                end_ms=end_ms,
                duration_ms=duration_ms,
                input_tokens=in_delta,
                output_tokens=out_delta,
                estimated_cost_usd=cost_usd,
                model=span_model,
                status=status,
                error_message=error_message,
                attributes=recorder.attributes,
            )
            self.spans.append(finished)
            if self._emit_callback is not None:
                try:
                    self._emit_callback("span_recorded", {"span": finished.model_dump()})
                except Exception as emit_err:
                    logger.debug("Failed to emit span_recorded for %s: %s", span_id, emit_err)


def parse_otlp_headers(raw_headers: str) -> Dict[str, str]:
    """Parses comma-separated OTLP k=v headers while stripping control characters."""
    cleaned: Dict[str, str] = {}
    if not raw_headers:
        return cleaned
    for pair in raw_headers.split(","):
        if "=" not in pair:
            continue
        k, v = pair.split("=", 1)
        k_clean = _CTRL_CHARS_RE.sub("", k).strip()
        v_clean = _CTRL_CHARS_RE.sub("", v).strip()
        if k_clean and v_clean:
            cleaned[k_clean] = v_clean
    return cleaned


def _otlp_attr(key: str, value: Any) -> Dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    return {"key": key, "value": {"stringValue": str(value)}}


def _resolve_otlp_traces_url(endpoint: str) -> Optional[str]:
    candidate = (endpoint or "").strip()
    if not candidate:
        return None
    try:
        parsed = urlparse(candidate)
    except Exception:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    if parsed.path in ("", "/"):
        return f"{candidate.rstrip('/')}/v1/traces"
    return candidate


def _deterministic_hex(seed: str, length: int) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:length]


def build_otlp_payload(
    run_id: str,
    spans: List[RunSpan],
    run_start_unix_ns: int,
    service_name: str = "ai-research-desk",
    execution_mode: str = "online",
) -> Dict[str, Any]:
    """Builds a standard OTLP/HTTP JSON ExportTraceServiceRequest payload."""
    trace_id = _deterministic_hex(f"trace:{run_id}", 32)
    otlp_spans: List[Dict[str, Any]] = []

    for sp in spans:
        start_ns = run_start_unix_ns + (max(0, sp.start_ms) * 1_000_000)
        end_ns = run_start_unix_ns + (max(sp.start_ms, sp.end_ms) * 1_000_000)
        attrs: List[Dict[str, Any]] = [
            _otlp_attr("research.run_id", run_id),
            _otlp_attr("research.stage", sp.stage),
            _otlp_attr("research.execution_mode", execution_mode),
            _otlp_attr(
                "gen_ai.system",
                "google_genai"
                if execution_mode == "online"
                else ("ollama" if execution_mode == "offline" else "openai"),
            ),
            _otlp_attr("gen_ai.usage.input_tokens", sp.input_tokens),
            _otlp_attr("gen_ai.usage.output_tokens", sp.output_tokens),
            _otlp_attr("gen_ai.usage.estimated_cost_usd", sp.estimated_cost_usd),
        ]
        if sp.model:
            attrs.append(_otlp_attr("gen_ai.request.model", sp.model))
        for k, v in (sp.attributes or {}).items():
            if isinstance(v, (bool, int, float, str)):
                attrs.append(_otlp_attr(f"research.attr.{k}", v))

        span_obj: Dict[str, Any] = {
            "traceId": trace_id,
            "spanId": _deterministic_hex(f"span:{sp.span_id}", 16),
            "name": sp.name,
            "kind": 1,  # SPAN_KIND_INTERNAL
            "startTimeUnixNano": str(start_ns),
            "endTimeUnixNano": str(end_ns),
            "attributes": attrs,
            "status": (
                {"code": 1}
                if sp.status == "ok"
                else {"code": 2, "message": sp.error_message or sp.status}
            ),
        }
        if sp.parent_span_id:
            span_obj["parentSpanId"] = _deterministic_hex(f"span:{sp.parent_span_id}", 16)
        otlp_spans.append(span_obj)

    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        _otlp_attr("service.name", service_name),
                        _otlp_attr("service.version", "1.0.0"),
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "ai_research_desk.tracing", "version": "1.0.0"},
                        "spans": otlp_spans,
                    }
                ],
            }
        ]
    }


async def export_spans_otlp(
    run_id: str,
    spans: List[RunSpan],
    run_start_unix_ns: int,
    endpoint: Optional[str] = None,
    raw_headers: Optional[str] = None,
    execution_mode: str = "online",
) -> bool:
    """Exports spans to an OTLP/HTTP JSON collector. Silent no-op when unconfigured; never raises."""
    target_url = _resolve_otlp_traces_url(
        endpoint if endpoint is not None else settings.otel_exporter_otlp_endpoint
    )
    if not target_url or not spans:
        return False

    headers = {"Content-Type": "application/json"}
    headers.update(
        parse_otlp_headers(
            raw_headers if raw_headers is not None else settings.otel_exporter_otlp_headers
        )
    )
    payload = build_otlp_payload(
        run_id=run_id,
        spans=spans,
        run_start_unix_ns=run_start_unix_ns,
        execution_mode=execution_mode,
    )
    try:
        async with httpx.AsyncClient(timeout=3.0, trust_env=False) as client:
            resp = await client.post(target_url, json=payload, headers=headers)
            if 200 <= resp.status_code < 300:
                return True
            logger.warning(
                "OTLP trace export for run %s returned HTTP %s", run_id, resp.status_code
            )
            return False
    except Exception as exc:
        logger.warning(
            "OTLP trace export failed for run %s (%s)", run_id, type(exc).__name__
        )
        return False
