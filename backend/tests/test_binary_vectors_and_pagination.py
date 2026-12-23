import io
import json
import uuid

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.main import app
from app.models.entities import ChunkEntity, DocumentEntity, ResearchRunEntity
from app.services.embeddings import (
    EmbeddingService,
    cosine_similarities_batch,
    pack_embedding_f32,
    unpack_embedding_f32,
)
from app.services.hybrid_search import HybridSearchService


def test_pack_unpack_f32_and_vectorized_cosine_parity():
    rng = np.random.default_rng(42)
    vec = rng.normal(size=3072).astype(float).tolist()
    packed = pack_embedding_f32(vec)
    assert packed is not None
    assert len(packed) == 3072 * 4
    json_size = len(json.dumps(vec).encode("utf-8"))
    assert len(packed) < json_size / 3.5

    unpacked = unpack_embedding_f32(packed)
    assert unpacked.shape == (3072,)
    assert np.allclose(unpacked, np.asarray(vec, dtype=np.float32), atol=1e-6)

    query = rng.normal(size=3072).astype(float).tolist()
    zero_row = np.zeros((3072,), dtype=np.float32)
    mat = np.vstack([unpacked, zero_row, -unpacked]).astype(np.float32)
    batch_scores = cosine_similarities_batch(query, mat)
    assert not np.isnan(batch_scores).any()
    assert abs(float(batch_scores[0]) - EmbeddingService.cosine_similarity(query, vec)) < 1e-5
    assert float(batch_scores[1]) == 0.0
    assert abs(float(batch_scores[2]) + float(batch_scores[0])) < 1e-5


@pytest.mark.asyncio
async def test_upload_stores_binary_blob_and_hybrid_search_reads_both_binary_and_legacy_json():
    prev_local = EmbeddingService._local_model
    EmbeddingService._local_model = "fallback"
    client = TestClient(app)

    try:
        ws_id = client.post("/api/workspaces", json={"name": "BinVec WS"}).json()["id"]
        col_id = client.post(
            "/api/collections", json={"workspace_id": ws_id, "name": "BinVec Col"}
        ).json()["id"]

        up = client.post(
            f"/api/collections/{col_id}/upload",
            files={
                "file": (
                    "binary_doc.md",
                    io.BytesIO(b"# Alpha\n\nQuantum storage uses binary float32 vectors.\n"),
                    "text/markdown",
                )
            },
        )
        assert up.status_code == 200
        doc_id = up.json()["document_id"]

        async with AsyncSessionLocal() as session:
            bin_rows = (
                await session.execute(select(ChunkEntity).where(ChunkEntity.document_id == doc_id))
            ).scalars().all()
            assert len(bin_rows) >= 1
            for r in bin_rows:
                assert r.embedding_blob is not None
                assert r.embedding_dim == 128
                assert r.embedding_model == "hash_fallback_128"
                meta = json.loads(r.metadata_json or "{}")
                assert "embedding" not in meta

            # Insert a legacy JSON-only chunk (embedding_blob=None) in the same collection
            legacy_doc_id = f"doc_legacy_{uuid.uuid4().hex[:8]}"
            session.add(
                DocumentEntity(
                    id=legacy_doc_id,
                    collection_id=col_id,
                    filename="legacy_doc.md",
                    content_hash=f"hash_{uuid.uuid4().hex}",
                    word_count=10,
                    chunk_count=1,
                    mime_type="text/markdown",
                )
            )
            legacy_vec = EmbeddingService._get_local_embedding("Legacy fallback JSON vector entry")
            session.add(
                ChunkEntity(
                    id=f"{legacy_doc_id}_chk_000",
                    document_id=legacy_doc_id,
                    collection_id=col_id,
                    chunk_index=0,
                    locator="Legacy Sec",
                    text="Legacy fallback JSON vector entry",
                    embedding_blob=None,
                    metadata_json=json.dumps(
                        {
                            "embedding": legacy_vec,
                            "embedding_model": "hash_fallback_128",
                            "embedding_dim": 128,
                        }
                    ),
                )
            )
            await session.commit()

            hits = await HybridSearchService.search(
                session,
                col_id,
                "Quantum storage binary float32 vectors",
                top_k=5,
                strategy="vector",
            )
            assert len(hits) == 2
            titles = {h.source_title for h in hits}
            assert "binary_doc.md" in titles and "legacy_doc.md" in titles
    finally:
        EmbeddingService._local_model = prev_local


@pytest.mark.asyncio
async def test_paginated_list_endpoints_headers_and_slices():
    prev_local = EmbeddingService._local_model
    EmbeddingService._local_model = "fallback"
    client = TestClient(app)

    try:
        ws_ids = []
        for i in range(4):
            res = client.post("/api/workspaces", json={"name": f"Pag WS {i}"})
            assert res.status_code == 200
            ws_ids.append(res.json()["id"])

        ws_p1 = client.get("/api/workspaces?limit=2&offset=0")
        ws_p2 = client.get("/api/workspaces?limit=2&offset=2")
        assert ws_p1.status_code == 200 and ws_p2.status_code == 200
        assert len(ws_p1.json()) == 2 and len(ws_p2.json()) == 2
        assert int(ws_p1.headers["X-Total-Count"]) >= 4
        assert ws_p1.headers["X-Has-More"] == "true"
        assert {w["id"] for w in ws_p1.json()}.isdisjoint({w["id"] for w in ws_p2.json()})
        assert client.get("/api/workspaces?limit=0").status_code == 422
        assert client.get("/api/workspaces?limit=500").status_code == 422

        target_ws = ws_ids[0]
        col_ids = [
            client.post(
                "/api/collections", json={"workspace_id": target_ws, "name": f"Pag Col {i}"}
            ).json()["id"]
            for i in range(4)
        ]
        col_p1 = client.get(f"/api/collections?workspace_id={target_ws}&limit=2&offset=0")
        col_p2 = client.get(f"/api/collections?workspace_id={target_ws}&limit=2&offset=2")
        assert col_p1.headers["X-Total-Count"] == "4"
        assert col_p1.headers["X-Has-More"] == "true"
        assert col_p2.headers["X-Has-More"] == "false"
        assert len(col_p1.json()) == 2 and len(col_p2.json()) == 2

        target_col = col_ids[0]
        for i in range(4):
            up = client.post(
                f"/api/collections/{target_col}/upload",
                files={
                    "file": (
                        f"pag_{i}.md",
                        io.BytesIO(f"# Doc {i}\n\nUnique pagination content token_{i}\n".encode()),
                        "text/markdown",
                    )
                },
            )
            assert up.status_code == 200

        doc_p1 = client.get(f"/api/collections/{target_col}/documents?limit=2&offset=0")
        doc_p2 = client.get(f"/api/collections/{target_col}/documents?limit=2&offset=2")
        assert doc_p1.headers["X-Total-Count"] == "4"
        assert doc_p1.headers["X-Has-More"] == "true"
        assert doc_p2.headers["X-Has-More"] == "false"
        assert {d["id"] for d in doc_p1.json()}.isdisjoint({d["id"] for d in doc_p2.json()})

        async with AsyncSessionLocal() as session:
            for i in range(4):
                session.add(
                    ResearchRunEntity(
                        id=f"run_pag_{i}_{uuid.uuid4().hex[:6]}",
                        collection_id=target_col,
                        question=f"Question {i}?",
                        status="completed",
                        report_json="{}",
                        metrics_json="{}",
                    )
                )
            await session.commit()

        run_p1 = client.get(f"/api/collections/{target_col}/runs?limit=2&offset=0")
        run_p2 = client.get(f"/api/collections/{target_col}/runs?limit=2&offset=2")
        assert run_p1.headers["X-Total-Count"] == "4"
        assert run_p1.headers["X-Has-More"] == "true"
        assert run_p2.headers["X-Has-More"] == "false"
        assert {r["id"] for r in run_p1.json()}.isdisjoint({r["id"] for r in run_p2.json()})
    finally:
        EmbeddingService._local_model = prev_local
