import os
import re
from pathlib import Path
from urllib.parse import urlparse
from pydantic import BaseModel
from typing import List, Literal

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = Path(os.getenv("AI_RESEARCH_DESK_DATA_DIR", str(BASE_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR = DATA_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

_ALLOWED_ENV_KEYS = frozenset({
    "APP_MODE",
    "GEMINI_API_KEY",
    "ONLINE_LLM_MODEL",
    "ONLINE_EMBEDDING_MODEL",
    "OLLAMA_BASE_URL",
    "LOCAL_LLM_MODEL",
    "OLLAMA_NUM_CTX",
    "LOCAL_EMBEDDING_MODEL",
    "TAVILY_API_KEY",
    "ALLOWED_ORIGINS",
    "ALLOWED_HOSTS",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    "LLM_MAX_RETRIES",
    "LLM_RETRY_BASE_DELAY_SECONDS",
    "LLM_CIRCUIT_FAILURE_THRESHOLD",
    "LLM_CIRCUIT_COOLDOWN_SECONDS",
    "ONLINE_FALLBACK_MODELS",
    "ALLOW_OFFLINE_FALLBACK",
    "ENABLE_PDF_OCR",
})


def _validated_ollama_url(raw: str) -> str:
    candidate = (raw or "").strip()
    try:
        parsed = urlparse(candidate)
        if parsed.scheme in ("http", "https") and parsed.hostname:
            return candidate
    except Exception:
        pass
    return "http://localhost:11434"


def _validated_otlp_endpoint(raw: str) -> str:
    candidate = (raw or "").strip()
    if not candidate:
        return ""
    try:
        parsed = urlparse(candidate)
        if parsed.scheme in ("http", "https") and parsed.hostname:
            return candidate
    except Exception:
        pass
    return ""


def _parse_bounded_int(raw: str, default: int, lo: int, hi: int) -> int:
    try:
        val = int((raw or "").strip())
    except ValueError:
        return default
    return max(lo, min(hi, val))


def _parse_bounded_float(raw: str, default: float, lo: float, hi: float) -> float:
    try:
        val = float((raw or "").strip())
    except ValueError:
        return default
    return max(lo, min(hi, val))


def _parse_bool(raw: str, default: bool = False) -> bool:
    cleaned = (raw or "").strip().lower()
    if cleaned in ("1", "true", "yes", "on"):
        return True
    if cleaned in ("0", "false", "no", "off"):
        return False
    return default


def _parse_model_list(raw: str, default: str) -> List[str]:
    source = raw if raw and raw.strip() else default
    models: List[str] = []
    seen = set()
    for item in source.split(","):
        cleaned = item.strip()
        if cleaned and re.fullmatch(r"[a-zA-Z0-9_.:\-/]+", cleaned) and cleaned not in seen:
            seen.add(cleaned)
            models.append(cleaned)
    return models


# Robust .env file loader (allowlisted keys only, does not override OS env vars)
ENV_FILE = Path(os.getenv("AI_RESEARCH_DESK_ENV_FILE", str(BASE_DIR / ".env")))
if ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            k_clean = k.strip()
            if k_clean in _ALLOWED_ENV_KEYS:
                os.environ.setdefault(k_clean, v.strip())

class Settings(BaseModel):
    app_name: str = "AI Research Desk"
    app_mode: Literal["online", "offline"] = os.getenv("APP_MODE", "online")
    
    # Online Providers (Gemini)
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    online_llm_model: str = os.getenv("ONLINE_LLM_MODEL", "gemini-helium")
    online_embedding_model: str = os.getenv("ONLINE_EMBEDDING_MODEL", "gemini-embedding-001")
    
    # Offline Providers (Ollama & SentenceTransformers)
    ollama_base_url: str = _validated_ollama_url(os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))
    local_llm_model: str = os.getenv("LOCAL_LLM_MODEL", "qwen3.5:latest")
    ollama_num_ctx: int = int(os.getenv("OLLAMA_NUM_CTX", "8192"))
    local_embedding_model: str = os.getenv("LOCAL_EMBEDDING_MODEL", "all-MiniLM-L6-v2")
    
    # Search API
    tavily_api_key: str = os.getenv("TAVILY_API_KEY", "")

    # Optional OpenTelemetry OTLP/HTTP JSON Trace Export
    otel_exporter_otlp_endpoint: str = _validated_otlp_endpoint(
        os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    )
    otel_exporter_otlp_headers: str = os.getenv("OTEL_EXPORTER_OTLP_HEADERS", "").strip()

    # Optional LLM Retry, Circuit-Breaker & Model Fallback
    llm_max_retries: int = _parse_bounded_int(os.getenv("LLM_MAX_RETRIES", "2"), 2, 0, 5)
    llm_retry_base_delay_seconds: float = _parse_bounded_float(
        os.getenv("LLM_RETRY_BASE_DELAY_SECONDS", "0.75"), 0.75, 0.0, 10.0
    )
    llm_circuit_failure_threshold: int = _parse_bounded_int(
        os.getenv("LLM_CIRCUIT_FAILURE_THRESHOLD", "3"), 3, 1, 20
    )
    llm_circuit_cooldown_seconds: float = _parse_bounded_float(
        os.getenv("LLM_CIRCUIT_COOLDOWN_SECONDS", "30.0"), 30.0, 1.0, 300.0
    )
    online_fallback_models: List[str] = _parse_model_list(
        os.getenv("ONLINE_FALLBACK_MODELS", ""),
        "gemini-3.5-flash-lite,gemini-4-hydrogen",
    )
    allow_offline_fallback: bool = _parse_bool(os.getenv("ALLOW_OFFLINE_FALLBACK", "false"), False)

    # Optional Document Parsing
    enable_pdf_ocr: bool = _parse_bool(os.getenv("ENABLE_PDF_OCR", "true"), True)
    
    # Storage Paths
    database_url: str = f"sqlite+aiosqlite:///{DATA_DIR / 'ai_research_desk.db'}"
    data_dir: Path = DATA_DIR
    uploads_dir: Path = UPLOADS_DIR
    env_file_path: Path = ENV_FILE

settings = Settings()
