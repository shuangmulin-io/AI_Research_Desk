import os
from pathlib import Path
from urllib.parse import urlparse
from pydantic import BaseModel
from typing import Literal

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
    
    # Storage Paths
    database_url: str = f"sqlite+aiosqlite:///{DATA_DIR / 'ai_research_desk.db'}"
    data_dir: Path = DATA_DIR
    uploads_dir: Path = UPLOADS_DIR
    env_file_path: Path = ENV_FILE

settings = Settings()
