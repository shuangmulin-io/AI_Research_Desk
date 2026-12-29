import logging
import re
from typing import Literal, Optional

logger = logging.getLogger(__name__)

KEYRING_SERVICE_NAME = "ai-research-desk"
SECRET_ENV_KEYS = ("GEMINI_API_KEY", "TAVILY_API_KEY", "OPENAI_COMPAT_API_KEY")

SecretBackendName = Literal["os_keyring", "env_file"]

_BEARER_RE = re.compile(r"Bearer\s+\S+", re.IGNORECASE)
_KNOWN_KEY_RE = re.compile(
    r"(?:AIza[0-9A-Za-z\-_]{10,}|sk-[0-9A-Za-z\-_]{10,}|tvly-[0-9A-Za-z\-_]{10,})"
)
_URL_SECRET_PARAM_RE = re.compile(r"([?&](?:api_?key|key|token)=)[^&\s]+", re.IGNORECASE)
_URL_USERINFO_RE = re.compile(r"(https?://)[^/\s@]+@", re.IGNORECASE)


def redact_sensitive_text(text: str) -> str:
    """Redacts Bearer tokens, common API keys, secret URL params, and embedded userinfo."""
    if not text:
        return ""
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", str(text))
    cleaned = _KNOWN_KEY_RE.sub("[REDACTED_KEY]", cleaned)
    cleaned = _URL_SECRET_PARAM_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _URL_USERINFO_RE.sub(r"\1[REDACTED]@", cleaned)
    return cleaned


def _load_keyring_module():
    """Imports keyring safely; returns None if not installed."""
    try:
        import keyring

        return keyring
    except Exception:
        return None


class SecretStore:
    """OS credential vault wrapper with automatic graceful .env fallback."""

    @staticmethod
    def is_keyring_available(use_os_keyring: bool = True) -> bool:
        if not use_os_keyring:
            return False
        kr = _load_keyring_module()
        if kr is None:
            return False
        try:
            backend = kr.get_keyring()
            if backend is None:
                return False
            cls_name = type(backend).__name__
            module_name = type(backend).__module__ or ""
            if cls_name in ("FailKeyring", "NullKeyring"):
                return False
            cls_lower = cls_name.lower()
            if "plaintext" in cls_lower or "unencrypted" in cls_lower:
                return False
            if (
                module_name.startswith("keyring.backends.fail")
                or module_name.startswith("keyring.backends.null")
                or module_name.startswith("keyrings.alt")
            ):
                return False
            priority = getattr(backend, "priority", 1)
            if isinstance(priority, (int, float)) and priority <= 0:
                return False
            return True
        except Exception as exc:
            logger.debug("OS keyring unavailable (%s); falling back to .env.", type(exc).__name__)
            return False

    @staticmethod
    def active_backend(use_os_keyring: bool = True) -> SecretBackendName:
        return "os_keyring" if SecretStore.is_keyring_available(use_os_keyring) else "env_file"

    @staticmethod
    def get_secret(key_name: str, use_os_keyring: bool = True) -> Optional[str]:
        if key_name not in SECRET_ENV_KEYS or not SecretStore.is_keyring_available(use_os_keyring):
            return None
        kr = _load_keyring_module()
        if kr is None:
            return None
        try:
            value = kr.get_password(KEYRING_SERVICE_NAME, key_name)
            cleaned = (value or "").strip()
            return cleaned or None
        except Exception as exc:
            logger.warning(
                "Failed to read '%s' from OS keyring (%s); falling back to .env.",
                key_name,
                type(exc).__name__,
            )
            return None

    @staticmethod
    def set_secret(key_name: str, value: str, use_os_keyring: bool = True) -> bool:
        cleaned = (value or "").strip()
        if key_name not in SECRET_ENV_KEYS or not cleaned:
            return False
        if not SecretStore.is_keyring_available(use_os_keyring):
            return False
        kr = _load_keyring_module()
        if kr is None:
            return False
        try:
            kr.set_password(KEYRING_SERVICE_NAME, key_name, cleaned)
            return True
        except Exception as exc:
            logger.warning(
                "Failed to store '%s' in OS keyring (%s); falling back to .env.",
                key_name,
                type(exc).__name__,
            )
            return False

    @staticmethod
    def delete_secret(key_name: str, use_os_keyring: bool = True) -> bool:
        if key_name not in SECRET_ENV_KEYS or not SecretStore.is_keyring_available(use_os_keyring):
            return False
        kr = _load_keyring_module()
        if kr is None:
            return False
        try:
            kr.delete_password(KEYRING_SERVICE_NAME, key_name)
            return True
        except Exception as exc:
            exc_name = type(exc).__name__
            if exc_name == "PasswordDeleteError":
                return True
            logger.warning(
                "Failed to delete '%s' from OS keyring (%s).",
                key_name,
                exc_name,
            )
            return False

    @staticmethod
    def resolve_secret(
        key_name: str,
        explicit_env_value: str,
        env_file_value: str,
        use_os_keyring: bool = True,
    ) -> str:
        """Precedence: explicit OS/Docker env var > OS keyring > .env fallback."""
        explicit = (explicit_env_value or "").strip()
        if explicit:
            return explicit
        kr_value = SecretStore.get_secret(key_name, use_os_keyring=use_os_keyring)
        if kr_value:
            return kr_value
        return (env_file_value or "").strip()
