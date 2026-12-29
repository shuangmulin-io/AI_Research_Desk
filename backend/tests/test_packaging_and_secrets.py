from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app, create_app
from app.services import secrets as secrets_module
from app.services.secrets import KEYRING_SERVICE_NAME, SecretStore


class _FakeKeyringBackend:
    priority = 1


class _FakeKeyringModule:
    def __init__(self, backend=None):
        self._backend = backend if backend is not None else _FakeKeyringBackend()
        self.store: dict[tuple[str, str], str] = {}

    def get_keyring(self):
        return self._backend

    def get_password(self, service: str, username: str):
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str):
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str):
        if (service, username) not in self.store:
            err_cls = type("PasswordDeleteError", (Exception,), {})
            raise err_cls("Not found")
        del self.store[(service, username)]


def test_openapi_docs_disabled_by_default():
    prod_client = TestClient(create_app(debug=False))
    assert prod_client.get("/api/health").status_code == 200
    assert prod_client.get("/docs").status_code == 404
    assert prod_client.get("/redoc").status_code == 404
    assert prod_client.get("/openapi.json").status_code == 404


def test_openapi_docs_enabled_in_debug_mode():
    debug_client = TestClient(create_app(debug=True))
    assert debug_client.get("/docs").status_code == 200
    assert debug_client.get("/redoc").status_code == 200
    assert debug_client.get("/openapi.json").status_code == 200


def test_secret_store_keyring_save_load_delete_and_precedence(monkeypatch):
    fake_kr = _FakeKeyringModule()
    monkeypatch.setattr(secrets_module, "_load_keyring_module", lambda: fake_kr)

    assert SecretStore.is_keyring_available(use_os_keyring=True) is True
    assert SecretStore.active_backend(use_os_keyring=True) == "os_keyring"
    assert SecretStore.is_keyring_available(use_os_keyring=False) is False
    assert SecretStore.active_backend(use_os_keyring=False) == "env_file"

    assert SecretStore.set_secret("GEMINI_API_KEY", "kr_secret_123", use_os_keyring=True) is True
    assert SecretStore.get_secret("GEMINI_API_KEY", use_os_keyring=True) == "kr_secret_123"

    # Precedence: explicit env > keyring > env_file
    assert (
        SecretStore.resolve_secret("GEMINI_API_KEY", "env_override", "file_val", use_os_keyring=True)
        == "env_override"
    )
    assert (
        SecretStore.resolve_secret("GEMINI_API_KEY", "", "file_val", use_os_keyring=True)
        == "kr_secret_123"
    )

    assert SecretStore.delete_secret("GEMINI_API_KEY", use_os_keyring=True) is True
    assert SecretStore.get_secret("GEMINI_API_KEY", use_os_keyring=True) is None
    # Deleting absent key is idempotent
    assert SecretStore.delete_secret("GEMINI_API_KEY", use_os_keyring=True) is True
    assert (
        SecretStore.resolve_secret("GEMINI_API_KEY", "", "file_val", use_os_keyring=True)
        == "file_val"
    )


def test_secret_store_graceful_fallback_on_fail_keyring(monkeypatch):
    fail_cls = type("FailKeyring", (), {"priority": 0})
    fake_kr = _FakeKeyringModule(backend=fail_cls())
    monkeypatch.setattr(secrets_module, "_load_keyring_module", lambda: fake_kr)

    assert SecretStore.is_keyring_available(use_os_keyring=True) is False
    assert SecretStore.active_backend(use_os_keyring=True) == "env_file"
    assert SecretStore.set_secret("GEMINI_API_KEY", "abc", use_os_keyring=True) is False
    assert SecretStore.get_secret("GEMINI_API_KEY", use_os_keyring=True) is None
    assert (
        SecretStore.resolve_secret("GEMINI_API_KEY", "", "fallback_env_key", use_os_keyring=True)
        == "fallback_env_key"
    )


def test_settings_endpoint_uses_keyring_and_scrubs_env_file(monkeypatch):
    fake_kr = _FakeKeyringModule()
    monkeypatch.setattr(secrets_module, "_load_keyring_module", lambda: fake_kr)
    settings.use_os_keyring = True

    client = TestClient(app)
    res_save = client.post(
        "/api/settings",
        json={
            "gemini_api_key": "AIzaSyKeyringTest_123",
            "tavily_api_key": "tvly-KeyringTest_456",
            "openai_compat_api_key": "sk-KeyringTest_789",
        },
    )
    assert res_save.status_code == 200
    assert res_save.json()["secret_storage_backend"] == "os_keyring"

    # Keys stored in keyring
    assert fake_kr.store[(KEYRING_SERVICE_NAME, "GEMINI_API_KEY")] == "AIzaSyKeyringTest_123"
    assert fake_kr.store[(KEYRING_SERVICE_NAME, "TAVILY_API_KEY")] == "tvly-KeyringTest_456"
    assert fake_kr.store[(KEYRING_SERVICE_NAME, "OPENAI_COMPAT_API_KEY")] == "sk-KeyringTest_789"

    # Plaintext values scrubbed from .env
    env_text = settings.env_file_path.read_text(encoding="utf-8")
    assert "AIzaSyKeyringTest_123" not in env_text
    assert "tvly-KeyringTest_456" not in env_text
    assert "sk-KeyringTest_789" not in env_text
    assert "GEMINI_API_KEY=" in env_text

    res_get = client.get("/api/settings")
    assert res_get.status_code == 200
    assert res_get.json()["secret_storage_backend"] == "os_keyring"
    assert res_get.json()["has_gemini_key"] is True
    assert res_get.json()["has_tavily_key"] is True
    assert res_get.json()["has_openai_compat_key"] is True

    # Clearing removes from both keyring and .env
    res_clear = client.post(
        "/api/settings",
        json={
            "clear_gemini_key": True,
            "clear_tavily_key": True,
            "clear_openai_compat_key": True,
        },
    )
    assert res_clear.status_code == 200
    assert fake_kr.store == {}
    assert settings.gemini_api_key == ""
    assert settings.tavily_api_key == ""
    assert settings.openai_compat_api_key == ""


def test_frontend_has_static_sw_cleanup_and_no_inline_script():
    repo_root = Path(__file__).resolve().parents[2]
    sw_cleanup = repo_root / "frontend" / "public" / "sw-cleanup.js"
    layout_tsx = repo_root / "frontend" / "src" / "app" / "layout.tsx"

    assert sw_cleanup.exists()
    sw_content = sw_cleanup.read_text(encoding="utf-8")
    assert "serviceWorker" in sw_content
    assert "unregister" in sw_content

    layout_content = layout_tsx.read_text(encoding="utf-8")
    assert 'src="/sw-cleanup.js"' in layout_content
    assert "dangerouslySetInnerHTML" not in layout_content
