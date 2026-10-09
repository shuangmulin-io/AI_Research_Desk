import os
from pathlib import Path
from pydantic import BaseModel
from typing import Literal

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR = DATA_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

# Robust .env file loader
env_file = BASE_DIR / ".env"
if env_file.exists():
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.strip()

class Settings(BaseModel):
    app_name: str = "AI Research Desk"
    app_mode: Literal["online", "offline"] = os.getenv("APP_MODE", "online")
    
    # Online Providers (Gemini)
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    online_llm_model: str = os.getenv("ONLINE_LLM_MODEL", "gemini-flash-lite-latest")
    online_embedding_model: str = os.getenv("ONLINE_EMBEDDING_MODEL", "text-embedding-004")
    
    # Offline Providers (Ollama & SentenceTransformers)
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    local_llm_model: str = os.getenv("LOCAL_LLM_MODEL", "qwen2.5:7b")
    local_embedding_model: str = os.getenv("LOCAL_EMBEDDING_MODEL", "all-MiniLM-L6-v2")
    
    # Search API
    tavily_api_key: str = os.getenv("TAVILY_API_KEY", "")
    
    # Storage Paths
    database_url: str = f"sqlite+aiosqlite:///{DATA_DIR / 'ai_research_desk.db'}"
    data_dir: Path = DATA_DIR
    uploads_dir: Path = UPLOADS_DIR

settings = Settings()
