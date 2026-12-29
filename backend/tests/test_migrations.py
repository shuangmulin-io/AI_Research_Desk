from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, pool, text

from app.core.database import build_alembic_config, run_migrations, to_sync_database_url
from app.models.entities import Base


def _async_url(db_path: Path) -> str:
    return f"sqlite+aiosqlite:///{db_path.as_posix()}"


def _sync_url(db_path: Path) -> str:
    return to_sync_database_url(_async_url(db_path))


def _current_revision(db_path: Path) -> str | None:
    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            if "alembic_version" not in inspect(conn).get_table_names():
                return None
            return conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    finally:
        eng.dispose()


def test_fresh_db_upgrades_to_head(tmp_path: Path):
    db_path = tmp_path / "fresh.db"
    run_migrations(_async_url(db_path))

    assert _current_revision(db_path) == "0007_add_auth_rbac_and_workspace_isolation"

    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            insp = inspect(conn)
            tables = set(insp.get_table_names())
            assert {
                "alembic_version",
                "users",
                "user_sessions",
                "workspaces",
                "collections",
                "documents",
                "chunks",
                "research_runs",
                "run_spans",
                "collection_memories",
                "query_cache",
                "memory_edges",
            }.issubset(tables)
            ws_cols = {c["name"] for c in insp.get_columns("workspaces")}
            assert {"owner_id", "is_demo_public"}.issubset(ws_cols)
            col_cols = {c["name"] for c in insp.get_columns("collections")}
            assert "version" in col_cols
            chunk_cols = {c["name"] for c in insp.get_columns("chunks")}
            assert {"embedding_blob", "embedding_model", "embedding_dim"}.issubset(chunk_cols)
            chunk_indexes = {idx["name"] for idx in insp.get_indexes("chunks")}
            span_indexes = {idx["name"] for idx in insp.get_indexes("run_spans")}
            mem_indexes = {idx["name"] for idx in insp.get_indexes("collection_memories")}
            cache_indexes = {idx["name"] for idx in insp.get_indexes("query_cache")}
            edge_indexes = {idx["name"] for idx in insp.get_indexes("memory_edges")}
            assert "ix_chunks_collection_id" in chunk_indexes
            assert "ix_run_spans_run_id" in span_indexes
            assert "ix_collection_memories_collection_id" in mem_indexes
            assert "ix_collection_memories_fact_hash" in mem_indexes
            assert "ix_query_cache_collection_id" in cache_indexes
            assert "ix_query_cache_cache_key" in cache_indexes
            assert {
                "ix_memory_edges_collection_id",
                "ix_memory_edges_memory_id",
                "ix_memory_edges_document_id",
                "ix_memory_edges_subject_norm",
                "ix_memory_edges_object_norm",
                "ix_memory_edges_edge_hash",
            }.issubset(edge_indexes)
    finally:
        eng.dispose()


def test_legacy_v1_db_auto_stamps_and_upgrades_preserving_data(tmp_path: Path):
    db_path = tmp_path / "legacy_v1.db"
    cfg = build_alembic_config(_async_url(db_path))

    # Build the 5 v1.0 tables without alembic_version or run_spans
    command.upgrade(cfg, "0001_initial_v1_schema")
    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.begin() as conn:
            conn.execute(text("DROP TABLE alembic_version"))
            conn.execute(
                text("INSERT INTO workspaces (id, name, description) VALUES ('ws_1', 'Legacy WS', '')")
            )
            conn.execute(
                text(
                    "INSERT INTO collections (id, workspace_id, name, description) "
                    "VALUES ('col_1', 'ws_1', 'Legacy Col', '')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO research_runs (id, collection_id, question, status, report_json, metrics_json) "
                    "VALUES ('run_1', 'col_1', 'Preserved question?', 'completed', '{}', '{}')"
                )
            )
    finally:
        eng.dispose()

    run_migrations(_async_url(db_path))
    assert _current_revision(db_path) == "0007_add_auth_rbac_and_workspace_isolation"

    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            assert "run_spans" in inspect(conn).get_table_names()
            assert "collection_memories" in inspect(conn).get_table_names()
            assert "query_cache" in inspect(conn).get_table_names()
            assert "memory_edges" in inspect(conn).get_table_names()
            assert "users" in inspect(conn).get_table_names()
            assert "user_sessions" in inspect(conn).get_table_names()
            col_cols = {c["name"] for c in inspect(conn).get_columns("collections")}
            assert "version" in col_cols
            chunk_cols = {c["name"] for c in inspect(conn).get_columns("chunks")}
            assert "embedding_blob" in chunk_cols
            ws_name = conn.execute(
                text("SELECT name FROM workspaces WHERE id='ws_1'")
            ).scalar_one()
            run_q = conn.execute(
                text("SELECT question FROM research_runs WHERE id='run_1'")
            ).scalar_one()
            assert ws_name == "Legacy WS"
            assert run_q == "Preserved question?"
    finally:
        eng.dispose()


def test_legacy_post_rank3_db_auto_stamps_preserving_spans(tmp_path: Path):
    db_path = tmp_path / "legacy_post_rank3.db"
    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        Base.metadata.create_all(eng)
        with eng.begin() as conn:
            conn.execute(
                text("INSERT INTO workspaces (id, name, description) VALUES ('ws_2', 'Post R3 WS', '')")
            )
            conn.execute(
                text(
                    "INSERT INTO collections (id, workspace_id, name, description) "
                    "VALUES ('col_2', 'ws_2', 'Post R3 Col', '')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO research_runs (id, collection_id, question, status, report_json, metrics_json) "
                    "VALUES ('run_2', 'col_2', 'Q?', 'completed', '{}', '{}')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO run_spans (id, run_id, stage, name, start_ms, end_ms, duration_ms, status) "
                    "VALUES ('spn_keep', 'run_2', 'planning', 'Plan', 0, 120, 120, 'ok')"
                )
            )
    finally:
        eng.dispose()

    run_migrations(_async_url(db_path))
    assert _current_revision(db_path) == "0007_add_auth_rbac_and_workspace_isolation"

    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            span_stage = conn.execute(
                text("SELECT stage FROM run_spans WHERE id='spn_keep'")
            ).scalar_one()
            assert span_stage == "planning"
    finally:
        eng.dispose()


def test_downgrade_and_reupgrade_roundtrip(tmp_path: Path):
    db_path = tmp_path / "roundtrip.db"
    cfg = build_alembic_config(_async_url(db_path))

    command.upgrade(cfg, "head")
    assert _current_revision(db_path) == "0007_add_auth_rbac_and_workspace_isolation"

    command.downgrade(cfg, "0006_add_memory_edges")
    assert _current_revision(db_path) == "0006_add_memory_edges"
    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert "users" not in tables
            assert "user_sessions" not in tables
            ws_cols = {c["name"] for c in inspect(conn).get_columns("workspaces")}
            assert "owner_id" not in ws_cols
            assert "is_demo_public" not in ws_cols
    finally:
        eng.dispose()

    command.downgrade(cfg, "0005_add_collection_version_and_query_cache")
    assert _current_revision(db_path) == "0005_add_collection_version_and_query_cache"
    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            assert "memory_edges" not in inspect(conn).get_table_names()
    finally:
        eng.dispose()

    command.downgrade(cfg, "0004_add_binary_chunk_embeddings")
    assert _current_revision(db_path) == "0004_add_binary_chunk_embeddings"
    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            assert "query_cache" not in inspect(conn).get_table_names()
            col_cols = {c["name"] for c in inspect(conn).get_columns("collections")}
            assert "version" not in col_cols
    finally:
        eng.dispose()

    command.downgrade(cfg, "0003_add_collection_memories")
    assert _current_revision(db_path) == "0003_add_collection_memories"
    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            chunk_cols = {c["name"] for c in inspect(conn).get_columns("chunks")}
            assert "embedding_blob" not in chunk_cols
    finally:
        eng.dispose()

    command.downgrade(cfg, "0002_add_run_spans")
    assert _current_revision(db_path) == "0002_add_run_spans"
    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert "run_spans" in tables
            assert "collection_memories" not in tables
    finally:
        eng.dispose()

    command.downgrade(cfg, "0001_initial_v1_schema")
    assert _current_revision(db_path) == "0001_initial_v1_schema"
    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert "workspaces" in tables
            assert "run_spans" not in tables
    finally:
        eng.dispose()

    command.downgrade(cfg, "base")
    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert "workspaces" not in tables
            assert "run_spans" not in tables
    finally:
        eng.dispose()

    command.upgrade(cfg, "head")
    assert _current_revision(db_path) == "0007_add_auth_rbac_and_workspace_isolation"


def test_no_schema_drift_between_models_and_migrations(tmp_path: Path):
    db_path = tmp_path / "drift.db"
    run_migrations(_async_url(db_path))

    eng = create_engine(_sync_url(db_path), poolclass=pool.NullPool)
    try:
        with eng.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={"compare_type": True})
            diffs = compare_metadata(ctx, Base.metadata)
            assert diffs == [], f"Schema drift detected: {diffs}"
    finally:
        eng.dispose()
