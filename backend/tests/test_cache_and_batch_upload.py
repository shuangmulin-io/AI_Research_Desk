import asyncio
import io
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.crews.flow import ResearchFlowOrchestrator
from app.main import app
from app.models.schemas import FinalReport, RunMetrics
from app.services.embeddings import EmbeddingService


def _fake_embed_batch(texts, task_type="RETRIEVAL_DOCUMENT", batch_size=64):
    return [[0.1, 0.2, 0.3, 0.4] for _ in texts], "mock_embed_4", 4


async def _create_ws_col(client: httpx.AsyncClient, prefix: str):
    ws_id = (await client.post("/api/workspaces", json={"name": f"{prefix} WS"})).json()["id"]
    col_id = (
        await client.post(
            "/api/collections", json={"workspace_id": ws_id, "name": f"{prefix} Col"}
        )
    ).json()["id"]
    return ws_id, col_id


def _make_report(run_id: str, question: str) -> FinalReport:
    return FinalReport(
        run_id=run_id,
        question=question,
        answer_markdown="Cached answer body [clm_001].",
        metrics=RunMetrics(
            duration_ms=500,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_usd=0.01,
            model_used="mock-model",
            execution_mode="online",
        ),
    )


@pytest.mark.asyncio
async def test_query_cache_hit_bypass_and_invalidation():
    call_count = 0

    async def fake_execute(self, **kwargs):
        nonlocal call_count
        call_count += 1
        return _make_report(kwargs.get("run_id") or f"run_{call_count}", kwargs["question"])

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
        _, col_id = await _create_ws_col(client, "Cache")

        with patch.object(ResearchFlowOrchestrator, "execute_run", new=fake_execute):
            # 1. First run (cache miss)
            r1 = await client.post(
                "/api/research/run",
                json={"collection_id": col_id, "question": "What is the SLA?", "mode": "detailed"},
            )
            assert r1.status_code == 200
            assert r1.json().get("cached") is not True
            await asyncio.sleep(0.15)
            assert call_count == 1

            # 2. Second identical run (case/whitespace normalized -> cache hit!)
            r2 = await client.post(
                "/api/research/run",
                json={"collection_id": col_id, "question": "  what is   the sla? ", "mode": "detailed"},
            )
            assert r2.status_code == 200
            assert r2.json()["cached"] is True
            assert call_count == 1

            rep2 = (await client.get(f"/api/research/runs/{r2.json()['run_id']}")).json()
            assert rep2["cached"] is True
            assert rep2["metrics"]["estimated_cost_usd"] == 0.0
            assert rep2["cache_collection_version"] == 1

            stats = (await client.get(f"/api/collections/{col_id}/cache/stats")).json()
            assert stats["collection_version"] == 1
            assert stats["cached_entries"] == 1
            assert stats["total_hits"] == 1

            # 3. bypass_cache=True skips cache
            r3 = await client.post(
                "/api/research/run",
                json={
                    "collection_id": col_id,
                    "question": "What is the SLA?",
                    "mode": "detailed",
                    "bypass_cache": True,
                },
            )
            assert r3.status_code == 200
            assert r3.json().get("cached") is not True
            await asyncio.sleep(0.15)
            assert call_count == 2

            # 4. Web search always bypasses cache
            r4 = await client.post(
                "/api/research/run",
                json={
                    "collection_id": col_id,
                    "question": "What is the SLA?",
                    "mode": "detailed",
                    "enable_web_search": True,
                },
            )
            assert r4.status_code == 200
            assert r4.json().get("cached") is not True
            await asyncio.sleep(0.15)
            assert call_count == 3

            # 5. Uploading a doc bumps collection.version and invalidates cache
            with patch.object(
                EmbeddingService,
                "get_embeddings_batch_with_meta_async",
                new=AsyncMock(side_effect=_fake_embed_batch),
            ):
                up = await client.post(
                    f"/api/collections/{col_id}/upload",
                    files={"file": ("sla.md", io.BytesIO(b"# SLA\n99.9% uptime."), "text/markdown")},
                )
            assert up.status_code == 200
            stats_after_up = (await client.get(f"/api/collections/{col_id}/cache/stats")).json()
            assert stats_after_up["collection_version"] == 2
            assert stats_after_up["cached_entries"] == 0

            # Deleting the doc bumps version again to 3
            del_res = await client.delete(f"/api/documents/{up.json()['document_id']}")
            assert del_res.status_code == 200
            stats_after_del = (await client.get(f"/api/collections/{col_id}/cache/stats")).json()
            assert stats_after_del["collection_version"] == 3

            # Clear cache endpoint works cleanly
            clr = await client.delete(f"/api/collections/{col_id}/cache")
            assert clr.status_code == 200


@pytest.mark.asyncio
async def test_async_batch_upload_handles_mixed_valid_duplicate_and_invalid():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
        _, col_id = await _create_ws_col(client, "Batch")

        with patch.object(
            EmbeddingService,
            "get_embeddings_batch_with_meta_async",
            new=AsyncMock(side_effect=_fake_embed_batch),
        ):
            res = await client.post(
                f"/api/collections/{col_id}/upload-batch",
                files=[
                    ("files", ("alpha.md", io.BytesIO(b"# Alpha\nUnique content one."), "text/markdown")),
                    ("files", ("alpha_dup.md", io.BytesIO(b"# Alpha\nUnique content one."), "text/markdown")),
                    ("files", ("bad.exe", io.BytesIO(b"MZfake"), "application/octet-stream")),
                ],
            )
            assert res.status_code == 202
            batch_id = res.json()["batch_id"]
            assert res.json()["total_files"] == 3

            status = None
            for _ in range(40):
                await asyncio.sleep(0.05)
                status = (await client.get(f"/api/uploads/batches/{batch_id}")).json()
                if status["status"] == "completed":
                    break

        assert status is not None
        assert status["status"] == "completed"
        assert status["succeeded"] == 1
        assert status["duplicates"] == 1
        assert status["failed"] == 1
        assert status["completed_files"] == 3
        assert status["collection_version"] == 2

        # SSE stream returns terminal batch_completed snapshot even after completion
        sse_res = await client.get(f"/api/uploads/batches/{batch_id}/stream")
        assert sse_res.status_code == 200
        assert "batch_completed" in sse_res.text

        # Unknown batch returns 404
        assert (await client.get("/api/uploads/batches/batch_missing_xyz")).status_code == 404


@pytest.mark.asyncio
async def test_batch_completed_sse_payload_always_carries_completed_status():
    import json
    from app.services.batch_upload import BatchUploadManager

    mgr = BatchUploadManager()
    job = mgr.create_batch("col_test", ["doc1.pdf"])
    bid = job["batch_id"]
    mgr.mark_file(bid, 0, "completed", document_id="doc_1", chunk_count=2, word_count=40)

    # Simulate router capturing snapshot before emit() sets job["status"] = "completed"
    pre_emit_snapshot = mgr.get_batch(bid)
    assert pre_emit_snapshot is not None
    assert pre_emit_snapshot["status"] == "running"

    await mgr.emit(bid, "batch_completed", pre_emit_snapshot)
    q = mgr.get_stream(bid)
    assert q is not None
    event_type, sse_chunk = await q.get()
    assert event_type == "batch_completed"
    payload = json.loads(sse_chunk.removeprefix("data: ").strip())
    assert payload["data"]["status"] == "completed"
    assert payload["data"]["succeeded"] == 1
    assert payload["data"]["completed_files"] == 1
