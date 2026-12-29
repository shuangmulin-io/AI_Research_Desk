import asyncio
import os
import sys
import tempfile
from pathlib import Path

_BACKEND_DIR = str(Path(__file__).resolve().parent.parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

import pytest

# Create isolated temporary workspace BEFORE any app.* module is imported.
_TEST_TMP_DIR = tempfile.TemporaryDirectory(prefix="ai_research_desk_test_")
_TEST_ROOT = Path(_TEST_TMP_DIR.name)
_TEST_DATA_DIR = _TEST_ROOT / "data"
_TEST_UPLOADS_DIR = _TEST_DATA_DIR / "uploads"
_TEST_ENV_FILE = _TEST_ROOT / ".env"

_TEST_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
_TEST_ENV_FILE.write_text(
    "APP_MODE=online\n"
    "GEMINI_API_KEY=\n"
    "TAVILY_API_KEY=\n"
    "ONLINE_LLM_MODEL=gemini-helium\n"
    "OLLAMA_BASE_URL=http://localhost:11434\n"
    "LOCAL_LLM_MODEL=qwen3.5:latest\n"
    "LOCAL_EMBEDDING_MODEL=all-MiniLM-L6-v2\n",
    encoding="utf-8",
)

os.environ["AI_RESEARCH_DESK_DATA_DIR"] = str(_TEST_DATA_DIR)
os.environ["AI_RESEARCH_DESK_ENV_FILE"] = str(_TEST_ENV_FILE)
os.environ["APP_MODE"] = "online"
os.environ["DEBUG"] = "false"
os.environ["USE_OS_KEYRING"] = "false"
os.environ["GEMINI_API_KEY"] = ""
os.environ["TAVILY_API_KEY"] = ""

from app.core.config import settings
from app.core.database import engine, init_db
from app.crews.flow import LLMClient


@pytest.fixture(scope="session", autouse=True)
def isolated_database():
    """Initialize tables in the isolated temporary SQLite DB before any tests run."""
    asyncio.run(init_db())
    yield
    asyncio.run(engine.dispose())
    _TEST_TMP_DIR.cleanup()


@pytest.fixture(autouse=True)
def restore_settings_and_cache():
    """Snapshot and restore mutable in-memory settings and LLM model cache per test."""
    snapshot = {
        "app_mode": settings.app_mode,
        "debug": settings.debug,
        "use_os_keyring": settings.use_os_keyring,
        "gemini_api_key": settings.gemini_api_key,
        "tavily_api_key": settings.tavily_api_key,
        "local_llm_model": settings.local_llm_model,
        "online_llm_model": settings.online_llm_model,
        "openai_compat_base_url": settings.openai_compat_base_url,
        "openai_compat_api_key": settings.openai_compat_api_key,
        "openai_compat_model": settings.openai_compat_model,
        "openai_compat_embedding_model": settings.openai_compat_embedding_model,
    }
    LLMClient.reset_model_cache()
    yield
    for key, value in snapshot.items():
        setattr(settings, key, value)
    LLMClient.reset_model_cache()
