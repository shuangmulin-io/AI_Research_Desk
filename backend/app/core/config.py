import ipaddress
import os
import re
import socket
from pathlib import Path
from urllib.parse import urlparse, urlunparse
from pydantic import BaseModel
from typing import List, Literal, Optional, Tuple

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
    "OPENAI_COMPAT_BASE_URL",
    "OPENAI_COMPAT_API_KEY",
    "OPENAI_COMPAT_MODEL",
    "OPENAI_COMPAT_EMBEDDING_MODEL",
    "DEBUG",
    "USE_OS_KEYRING",
    "AUTH_MODE",
    "SESSION_TTL_HOURS",
    "GUEST_WORKSPACE_TTL_HOURS",
    "COOKIE_SECURE",
    "COOKIE_SAMESITE",
    "ALLOW_SELF_SIGNUP",
    "SANDBOX_ACCESS_CODE",
    "BOOTSTRAP_ADMIN_USERNAME",
    "BOOTSTRAP_ADMIN_PASSWORD",
    "RATE_LIMIT_ENABLED",
    "RATE_LIMIT_RUNS_PER_HOUR",
    "RATE_LIMIT_UPLOADS_PER_HOUR",
    "RATE_LIMIT_AUTH_PER_5MIN",
    "RATE_LIMIT_REINDEX_PER_HOUR",
    "TRUSTED_PROXY_IPS",
    "MAX_ACTIVE_GUESTS",
    "ALLOW_GUEST_WEB_SEARCH",
})

_INTERNAL_SECRET_ENV_KEYS = frozenset({
    "BOOTSTRAP_ADMIN_PASSWORD",
    "SANDBOX_ACCESS_CODE",
})


_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_AWS_IMDSV6_NET = ipaddress.ip_network("fd00:ec2::/32")
_NAT64_NET = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL_NET = ipaddress.ip_network("64:ff9b:1::/48")
_6TO4_NET = ipaddress.ip_network("2002::/16")
_TEREDO_NET = ipaddress.ip_network("2001::/32")

_BLOCKED_METADATA_HOSTS = frozenset({
    "169.254.169.254",
    "100.100.100.200",
    "metadata.google.internal",
    "metadata.goog",
    "metadata.azure.internal",
    "instance-data",
})


def is_blocked_metadata_or_special_ip(ip_str: str) -> bool:
    """Returns True for cloud metadata, link-local, CGNAT, NAT64, 6to4, Teredo, multicast, or unspecified IPs."""
    ip = ipaddress.ip_address(ip_str)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
        return True
    if isinstance(ip, ipaddress.IPv4Address):
        if ip in _CGNAT_NET:
            return True
    else:
        if (
            ip in _AWS_IMDSV6_NET
            or ip in _NAT64_NET
            or ip in _NAT64_LOCAL_NET
            or ip in _6TO4_NET
            or ip in _TEREDO_NET
        ):
            return True
    return False


def strip_url_userinfo(url: str) -> str:
    """Strips embedded username:password@ from a URL for safe display/error messages."""
    if not url:
        return ""
    try:
        parsed = urlparse(url)
        if parsed.username is None and parsed.password is None:
            return url
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = f"{host}:{parsed.port}" if parsed.port is not None else host
        return urlunparse(parsed._replace(netloc=netloc))
    except Exception:
        return ""


def normalize_url_origin(url: str) -> Optional[Tuple[str, str, int]]:
    """Returns normalized (scheme, hostname, effective_port) or None if invalid."""
    if not url:
        return None
    try:
        parsed = urlparse(url.strip())
        scheme = (parsed.scheme or "").lower()
        host = (parsed.hostname or "").lower()
        if scheme not in ("http", "https") or not host:
            return None
        port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
        return (scheme, host, port)
    except Exception:
        return None


def validate_openai_compat_base_url(raw: str) -> str:
    """Validates a BYO OpenAI-compatible base URL (allows public HTTP/S & localhost, blocks metadata/special IPs & embedded creds)."""
    candidate = (raw or "").strip()
    if not candidate:
        return ""
    if re.search(r"[\x00-\x1f\x7f\s]", candidate):
        raise ValueError("Base URL must not contain whitespace or control characters.")
    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError("Base URL must start with http:// or https:// and include a hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Embedded credentials in base URL are not allowed.")
    if parsed.query or parsed.fragment:
        raise ValueError("Query strings and fragments are not allowed in base URL.")
    host = parsed.hostname.lower()
    if host in _BLOCKED_METADATA_HOSTS:
        raise ValueError("Cloud metadata endpoints are not allowed as LLM base URLs.")
    try:
        is_blocked = is_blocked_metadata_or_special_ip(host)
    except ValueError:
        # Not a canonical IP literal — reject non-canonical IPv4 encodings (decimal/hex/octal/shorthand)
        try:
            socket.inet_aton(host)
        except OSError:
            pass
        else:
            raise ValueError("Non-canonical IP addresses are not allowed.")
    else:
        if is_blocked:
            raise ValueError("Link-local, metadata, CGNAT, multicast, or unspecified IPs are not allowed.")
    return candidate.rstrip("/")


def _safe_openai_compat_base_url(raw: str) -> str:
    try:
        return validate_openai_compat_base_url(raw)
    except ValueError:
        return ""


def is_local_endpoint_url(url: str) -> bool:
    """Returns True for loopback / local Docker host endpoints."""
    if not url:
        return False
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if host in ("localhost", "127.0.0.1", "::1", "host.docker.internal") or host.endswith(".localhost"):
            return True
        ip = ipaddress.ip_address(host)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        return ip.is_loopback
    except Exception:
        return False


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


from app.services.secrets import SECRET_ENV_KEYS, SecretStore

# Snapshot explicit OS/container environment values BEFORE reading .env so empty
# scrubbed keys in backend/.env never shadow secrets stored in the OS keyring.
_EXPLICIT_SECRET_ENV = {k: os.environ.get(k, "").strip() for k in SECRET_ENV_KEYS}
_EXPLICIT_INTERNAL_SECRET_ENV = {
    k: os.environ.get(k, "") for k in _INTERNAL_SECRET_ENV_KEYS
}
_ENV_FILE_SECRET_VALUES: dict[str, str] = {}

# Robust .env file loader (allowlisted keys only, does not override OS env vars)
ENV_FILE = Path(os.getenv("AI_RESEARCH_DESK_ENV_FILE", str(BASE_DIR / ".env")))
if ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            k_clean = k.strip()
            if k_clean in _ALLOWED_ENV_KEYS:
                if k_clean in SECRET_ENV_KEYS or k_clean in _INTERNAL_SECRET_ENV_KEYS:
                    _ENV_FILE_SECRET_VALUES[k_clean] = v.strip()
                else:
                    os.environ.setdefault(k_clean, v.strip())

_USE_OS_KEYRING = _parse_bool(os.getenv("USE_OS_KEYRING", "true"), True)

def _validated_app_mode(raw: str) -> str:
    cleaned = (raw or "").strip().lower()
    if cleaned in ("online", "offline", "openai_compatible"):
        return cleaned
    return "online"


def _validated_auth_mode(raw: str) -> str:
    cleaned = (raw or "").strip().lower()
    if not cleaned:
        return "local"
    if cleaned in ("local", "multiuser"):
        return cleaned
    raise ValueError(f"Invalid AUTH_MODE '{raw}'. Must be 'local' or 'multiuser'.")


def _validated_cookie_samesite(raw: str, *, cookie_secure: bool = False) -> str:
    cleaned = (raw or "").strip().lower()
    if cleaned not in ("lax", "strict", "none"):
        cleaned = "lax"
    if cleaned == "none" and not cookie_secure:
        raise ValueError("COOKIE_SAMESITE='none' requires COOKIE_SECURE=true.")
    return cleaned


def _parse_ip_networks(raw: str) -> List[str]:
    result: List[str] = []
    for item in (raw or "").split(","):
        cleaned = item.strip()
        if not cleaned:
            continue
        try:
            net = ipaddress.ip_network(cleaned, strict=False)
            result.append(str(net))
        except ValueError:
            continue
    return result


class Settings(BaseModel):
    app_name: str = "AI Research Desk"
    debug: bool = _parse_bool(os.getenv("DEBUG", "false"), False)
    use_os_keyring: bool = _USE_OS_KEYRING
    app_mode: Literal["online", "offline", "openai_compatible"] = _validated_app_mode(
        os.getenv("APP_MODE", "online")
    )  # type: ignore[assignment]
    
    # Online Providers (Gemini)
    gemini_api_key: str = SecretStore.resolve_secret(
        "GEMINI_API_KEY",
        _EXPLICIT_SECRET_ENV["GEMINI_API_KEY"],
        _ENV_FILE_SECRET_VALUES.get("GEMINI_API_KEY", ""),
        use_os_keyring=_USE_OS_KEYRING,
    )
    online_llm_model: str = os.getenv("ONLINE_LLM_MODEL", "gemini-helium")
    online_embedding_model: str = os.getenv("ONLINE_EMBEDDING_MODEL", "gemini-embedding-001")
    
    # Offline Providers (Ollama & SentenceTransformers)
    ollama_base_url: str = _validated_ollama_url(os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))
    local_llm_model: str = os.getenv("LOCAL_LLM_MODEL", "qwen3.5:latest")
    ollama_num_ctx: int = int(os.getenv("OLLAMA_NUM_CTX", "8192"))
    local_embedding_model: str = os.getenv("LOCAL_EMBEDDING_MODEL", "all-MiniLM-L6-v2")

    # OpenAI-Compatible Provider (BYO Endpoint: OpenAI, Anthropic, OpenRouter, Groq, LM Studio, vLLM)
    openai_compat_base_url: str = _safe_openai_compat_base_url(
        os.getenv("OPENAI_COMPAT_BASE_URL", "")
    )
    openai_compat_api_key: str = SecretStore.resolve_secret(
        "OPENAI_COMPAT_API_KEY",
        _EXPLICIT_SECRET_ENV["OPENAI_COMPAT_API_KEY"],
        _ENV_FILE_SECRET_VALUES.get("OPENAI_COMPAT_API_KEY", ""),
        use_os_keyring=_USE_OS_KEYRING,
    )
    openai_compat_model: str = os.getenv("OPENAI_COMPAT_MODEL", "")
    openai_compat_embedding_model: str = os.getenv("OPENAI_COMPAT_EMBEDDING_MODEL", "")

    @property
    def active_llm_model(self) -> str:
        if self.app_mode == "online":
            return self.online_llm_model
        if self.app_mode == "offline":
            return self.local_llm_model
        return self.openai_compat_model or "unconfigured"
    
    # Search API
    tavily_api_key: str = SecretStore.resolve_secret(
        "TAVILY_API_KEY",
        _EXPLICIT_SECRET_ENV["TAVILY_API_KEY"],
        _ENV_FILE_SECRET_VALUES.get("TAVILY_API_KEY", ""),
        use_os_keyring=_USE_OS_KEYRING,
    )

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

    # Authentication, RBAC & Guest Sandbox (Zero-PII)
    # Default 'local' keeps desktop single-user mode frictionless; set 'multiuser' for hosted deployments.
    auth_mode: Literal["local", "multiuser"] = _validated_auth_mode(
        os.getenv("AUTH_MODE", "local")
    )  # type: ignore[assignment]
    session_ttl_hours: int = _parse_bounded_int(os.getenv("SESSION_TTL_HOURS", "168"), 168, 1, 720)
    guest_workspace_ttl_hours: int = _parse_bounded_int(
        os.getenv("GUEST_WORKSPACE_TTL_HOURS", "12"), 12, 1, 168
    )
    cookie_secure: bool = _parse_bool(os.getenv("COOKIE_SECURE", "false"), False)
    cookie_samesite: Literal["lax", "strict", "none"] = _validated_cookie_samesite(
        os.getenv("COOKIE_SAMESITE", "lax"),
        cookie_secure=_parse_bool(os.getenv("COOKIE_SECURE", "false"), False),
    )  # type: ignore[assignment]
    allow_self_signup: bool = _parse_bool(os.getenv("ALLOW_SELF_SIGNUP", "false"), False)
    allow_guest_web_search: bool = _parse_bool(os.getenv("ALLOW_GUEST_WEB_SEARCH", "false"), False)
    max_active_guests: int = _parse_bounded_int(os.getenv("MAX_ACTIVE_GUESTS", "50"), 50, 1, 5000)
    sandbox_access_code: str = (
        _EXPLICIT_INTERNAL_SECRET_ENV["SANDBOX_ACCESS_CODE"]
        or _ENV_FILE_SECRET_VALUES.get("SANDBOX_ACCESS_CODE", "")
    ).strip()
    bootstrap_admin_username: str = os.getenv("BOOTSTRAP_ADMIN_USERNAME", "").strip()
    bootstrap_admin_password: str = (
        _EXPLICIT_INTERNAL_SECRET_ENV["BOOTSTRAP_ADMIN_PASSWORD"]
        or _ENV_FILE_SECRET_VALUES.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    )
    trusted_proxy_ips: List[str] = _parse_ip_networks(os.getenv("TRUSTED_PROXY_IPS", ""))

    # Sliding-Window Rate Limiting (enforced primarily in multiuser mode or when enabled)
    rate_limit_enabled: bool = _parse_bool(os.getenv("RATE_LIMIT_ENABLED", "true"), True)
    rate_limit_runs_per_hour: int = _parse_bounded_int(
        os.getenv("RATE_LIMIT_RUNS_PER_HOUR", "15"), 15, 1, 1000
    )
    rate_limit_uploads_per_hour: int = _parse_bounded_int(
        os.getenv("RATE_LIMIT_UPLOADS_PER_HOUR", "20"), 20, 1, 1000
    )
    rate_limit_auth_per_5min: int = _parse_bounded_int(
        os.getenv("RATE_LIMIT_AUTH_PER_5MIN", "10"), 10, 1, 200
    )
    rate_limit_reindex_per_hour: int = _parse_bounded_int(
        os.getenv("RATE_LIMIT_REINDEX_PER_HOUR", "3"), 3, 1, 100
    )
    
    # Storage Paths
    database_url: str = f"sqlite+aiosqlite:///{DATA_DIR / 'ai_research_desk.db'}"
    data_dir: Path = DATA_DIR
    uploads_dir: Path = UPLOADS_DIR
    env_file_path: Path = ENV_FILE

settings = Settings()
