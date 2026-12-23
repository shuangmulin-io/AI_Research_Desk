import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.main import app
from app.models.entities import ChunkEntity
from app.services.embeddings import EmbeddingService
from app.services.hybrid_search import HybridSearchService


@pytest.mark.asyncio
async def test_embedding_status_detects_mode_mismatch_and_reindex_restores_sync():
    prev_mode = settings.app_mode
    prev_key = settings.gemini_api_key
    prev_local = EmbeddingService._local_model

    client = TestClient(app)
    ws_id = client.post("/api/workspaces", json={"name": "Reindex WS"}).json()["id"]
    col_id = client.post(
        "/api/collections", json={"workspace_id": ws_id, "name": "Reindex Col"}
    ).json()["id"]

    try:
        # Simulate uploading in Online mode with 3072-d gemini-embedding-001 vectors
        settings.app_mode = "online"
        settings.gemini_api_key = "fake-key"
        fake_vec = [0.1] * 3072

        async def fake_online_batch(texts, task_type="RETRIEVAL_DOCUMENT", batch_size=64):
            return [list(fake_vec) for _ in texts], "gemini-embedding-001", 3072

        md_bytes = (
            b"# Security Overview\n\n"
            b"Helios Cloud enforces AES-256 encryption at rest and TLS 1.3 in transit.\n\n"
            b"## Availability SLA\n\n"
            b"The service guarantees 99.99% uptime across three availability zones.\n"
        )
        with patch.object(
            EmbeddingService,
            "get_embeddings_batch_with_meta_async",
            new=AsyncMock(side_effect=fake_online_batch),
        ):
            up = client.post(
                f"/api/collections/{col_id}/upload",
                files={"file": ("helios_reindex.md", io.BytesIO(md_bytes), "text/markdown")},
            )
        assert up.status_code == 200
        chunk_count = up.json()["chunk_count"]
        assert chunk_count >= 1

        # Switch to Offline mode using deterministic 128-d fallback embeddings
        settings.app_mode = "offline"
        EmbeddingService._local_model = "fallback"

        status_before = client.get(f"/api/collections/{col_id}/embedding-status")
        assert status_before.status_code == 200
        sb = status_before.json()
        assert sb["total_chunks"] == chunk_count
        assert sb["needs_reindex"] is True
        assert sb["mismatched_chunks"] == chunk_count
        assert sb["compatible_chunks"] == 0
        assert sb["indexed_models"]["gemini-embedding-001"] == chunk_count

        # 1-Click Re-index
        reindex_res = client.post(f"/api/collections/{col_id}/reindex")
        assert reindex_res.status_code == 200
        rr = reindex_res.json()
        assert rr["status"] == "success"
        assert rr["reindexed_chunks"] == chunk_count
        assert rr["embedding_model"] == "hash_fallback_128"
        assert rr["embedding_dim"] == 128

        # Status is now synced
        status_after = client.get(f"/api/collections/{col_id}/embedding-status")
        assert status_after.status_code == 200
        sa = status_after.json()
        assert sa["needs_reindex"] is False
        assert sa["compatible_chunks"] == chunk_count
        assert sa["mismatched_chunks"] == 0

        # Non-embedding metadata (heading) is preserved AND vector dim is updated
        async with AsyncSessionLocal() as session:
            rows = (
                await session.execute(
                    select(ChunkEntity).where(ChunkEntity.collection_id == col_id)
                )
            ).scalars().all()
            assert len(rows) == chunk_count
            for row in rows:
                meta = json.loads(row.metadata_json or "{}")
                assert meta["embedding_model"] == "hash_fallback_128"
                assert meta["embedding_dim"] == 128
                assert "embedding" not in meta
                assert row.embedding_blob is not None
                assert len(row.embedding_blob) == 128 * 4
                assert row.embedding_model == "hash_fallback_128"
                assert row.embedding_dim == 128
                assert "heading" in meta

            # Vector-only search now succeeds with matching 128-d embeddings
            hits = await HybridSearchService.search(
                session, col_id, "AES-256 encryption uptime", top_k=3, strategy="vector"
            )
            assert len(hits) >= 1
    finally:
        settings.app_mode = prev_mode
        settings.gemini_api_key = prev_key
        EmbeddingService._local_model = prev_local


def test_reindex_empty_collection_and_404():
    client = TestClient(app)
    assert client.get("/api/collections/nonexistent_col_xyz/embedding-status").status_code == 404
    assert client.post("/api/collections/nonexistent_col_xyz/reindex").status_code == 404

    ws_id = client.post("/api/workspaces", json={"name": "Empty Reindex WS"}).json()["id"]
    col_id = client.post(
        "/api/collections", json={"workspace_id": ws_id, "name": "Empty Col"}
    ).json()["id"]

    status_res = client.get(f"/api/collections/{col_id}/embedding-status")
    assert status_res.status_code == 200
    assert status_res.json()["total_chunks"] == 0
    assert status_res.json()["needs_reindex"] is False

    reindex_res = client.post(f"/api/collections/{col_id}/reindex")
    assert reindex_res.status_code == 200
    assert reindex_res.json()["status"] == "empty"
    assert reindex_res.json()["reindexed_chunks"] == 0


@pytest.mark.asyncio
async def test_batch_embedding_slices_large_lists_and_reports_truthful_fallback_model():
    prev_mode = settings.app_mode
    prev_key = settings.gemini_api_key
    prev_local = EmbeddingService._local_model
    settings.app_mode = "online"
    settings.gemini_api_key = "fake-key"
    EmbeddingService._local_model = "fallback"

    batch_sizes = []

    async def fake_embed_content(model, contents, config=None):
        batch_sizes.append(len(contents))
        return SimpleNamespace(
            embeddings=[SimpleNamespace(values=[0.25, 0.5, 0.75, 1.0]) for _ in contents]
        )

    fake_client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(embed_content=fake_embed_content)
        )
    )

    try:
        texts = [f"chunk {i}" for i in range(130)]
        with patch("google.genai.Client", return_value=fake_client):
            vectors, model_name, dim = await EmbeddingService.get_embeddings_batch_with_meta_async(
                texts, batch_size=64
            )
        assert batch_sizes == [64, 64, 2]
        assert len(vectors) == 130
        assert model_name == settings.online_embedding_model
        assert dim == 4

        # When Gemini fails, returned metadata MUST truthfully report fallback model & dim
        failing_client = SimpleNamespace(
            aio=SimpleNamespace(
                models=SimpleNamespace(
                    embed_content=AsyncMock(side_effect=RuntimeError("quota exceeded"))
                )
            )
        )
        with patch("google.genai.Client", return_value=failing_client):
            fb_vectors, fb_model, fb_dim = await EmbeddingService.get_embeddings_batch_with_meta_async(
                ["alpha beta", "gamma delta"]
            )
        assert len(fb_vectors) == 2
        assert fb_model == "hash_fallback_128"
        assert fb_dim == 128
    finally:
        settings.app_mode = prev_mode
        settings.gemini_api_key = prev_key
        EmbeddingService._local_model = prev_local
