import asyncio
from pathlib import Path
from typing import Optional

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, pool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.models.entities import Base  # noqa: F401 (ensures model metadata is registered)

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
ALEMBIC_INI_PATH = BACKEND_DIR / "alembic.ini"
ALEMBIC_DIR = BACKEND_DIR / "alembic"

engine = create_async_engine(settings.database_url, echo=False)
if settings.database_url.startswith("sqlite"):
    @event.listens_for(engine.sync_engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def to_sync_database_url(database_url: str) -> str:
    """Convert an async SQLAlchemy URL into its synchronous equivalent for Alembic."""
    if database_url.startswith("sqlite+aiosqlite://"):
        return "sqlite://" + database_url[len("sqlite+aiosqlite://") :]
    if database_url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + database_url[len("postgresql+asyncpg://") :]
    return database_url


def build_alembic_config(database_url: Optional[str] = None) -> Config:
    """Build an Alembic Config bound to the given (or active settings) database URL."""
    cfg = Config(str(ALEMBIC_INI_PATH))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    sync_url = to_sync_database_url(database_url or settings.database_url)
    cfg.set_main_option("sqlalchemy.url", sync_url.replace("%", "%%"))
    cfg.attributes["sqlalchemy_url"] = sync_url
    cfg.attributes["skip_logging_config"] = True
    return cfg


def run_migrations(database_url: Optional[str] = None) -> None:
    """Apply Alembic migrations safely, auto-stamping pre-Alembic SQLite databases without data loss."""
    cfg = build_alembic_config(database_url)
    sync_url = cfg.attributes["sqlalchemy_url"]

    inspect_engine = create_engine(sync_url, poolclass=pool.NullPool)
    try:
        with inspect_engine.connect() as conn:
            insp = inspect(conn)
            existing_tables = set(insp.get_table_names())
            chunk_cols = (
                {c["name"] for c in insp.get_columns("chunks")}
                if "chunks" in existing_tables
                else set()
            )
            col_cols = (
                {c["name"] for c in insp.get_columns("collections")}
                if "collections" in existing_tables
                else set()
            )
            ws_cols = (
                {c["name"] for c in insp.get_columns("workspaces")}
                if "workspaces" in existing_tables
                else set()
            )
    finally:
        inspect_engine.dispose()

    if "alembic_version" not in existing_tables and "workspaces" in existing_tables:
        if (
            "users" in existing_tables
            and "user_sessions" in existing_tables
            and "owner_id" in ws_cols
            and "is_demo_public" in ws_cols
        ):
            command.stamp(cfg, "0007_add_auth_rbac_and_workspace_isolation")
        elif "memory_edges" in existing_tables and "query_cache" in existing_tables and "version" in col_cols:
            command.stamp(cfg, "0006_add_memory_edges")
        elif "query_cache" in existing_tables and "version" in col_cols:
            command.stamp(cfg, "0005_add_collection_version_and_query_cache")
        elif "collection_memories" in existing_tables and "embedding_blob" in chunk_cols:
            command.stamp(cfg, "0004_add_binary_chunk_embeddings")
        elif "collection_memories" in existing_tables:
            command.stamp(cfg, "0003_add_collection_memories")
        elif "run_spans" in existing_tables:
            command.stamp(cfg, "0002_add_run_spans")
        else:
            command.stamp(cfg, "0001_initial_v1_schema")

    command.upgrade(cfg, "head")


async def init_db():
    await asyncio.to_thread(run_migrations, settings.database_url)


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
