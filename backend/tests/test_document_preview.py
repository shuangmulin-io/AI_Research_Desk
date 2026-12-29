import io
import json
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import AsyncSessionLocal
from app.main import app
from app.models.entities import ChunkEntity, DocumentEntity
from app.services.document_preview import _merge_overlapping_texts
from app.services.embeddings import EmbeddingService


def _fake_embed_batch(texts, task_type="RETRIEVAL_DOCUMENT", batch_size=64):
    vecs = [[0.1, 0.2, 0.3, 0.4] for _ in texts]
    return vecs, "mock_embed_4", 4


def _create_ws_and_col(client: TestClient, name: str):
    ws_id = client.post("/api/workspaces", json={"name": f"{name} WS"}).json()["id"]
    col_id = client.post(
        "/api/collections", json={"workspace_id": ws_id, "name": f"{name} Col"}
    ).json()["id"]
    return ws_id, col_id


def test_merge_overlapping_texts_removes_shared_word_tail():
    part1 = "alpha beta gamma delta epsilon zeta eta theta iota kappa"
    part2 = "eta theta iota kappa lambda mu nu xi omicron pi"
    merged = _merge_overlapping_texts([part1, part2])
    assert merged == "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi"


def test_markdown_preview_stitches_overlapping_parent_child_chunks():
    client = TestClient(app)
    _, col_id = _create_ws_and_col(client, "MDPreview")

    # Build a ~420-word section with unique sentinel markers so parent-child chunking overlaps
    sentences = [
        f"Sentence marker_{i:03d} explains how research verification tracks exact evidence passages cleanly."
        for i in range(1, 36)
    ]
    md_content = "# Overview\n\n" + " ".join(sentences) + "\n\n## Conclusion\n\nFinal summary sentence."

    with patch.object(
        EmbeddingService,
        "get_embeddings_batch_with_meta_async",
        new=AsyncMock(side_effect=_fake_embed_batch),
    ):
        up = client.post(
            f"/api/collections/{col_id}/upload",
            files={"file": ("notes.md", io.BytesIO(md_content.encode("utf-8")), "text/markdown")},
        )
    assert up.status_code == 200
    doc_id = up.json()["document_id"]
    assert up.json()["chunk_count"] >= 2

    res = client.get(
        f"/api/documents/{doc_id}/preview",
        params={"locator": "notes.md > Section 'Conclusion'"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["document_id"] == doc_id
    assert body["total_sections"] == 2
    assert body["matched_section_index"] == 1
    assert len(body["toc"]) == 2
    assert body["toc"][1]["heading"] == "Conclusion"

    overview_text = " ".join(b["text"] for b in body["sections"][0]["blocks"])
    # Every unique sentence marker must appear once (no duplicated 30-word overlap tail)
    for i in range(1, 36):
        marker = f"marker_{i:03d}"
        assert overview_text.count(marker) == 1, f"Expected {marker} once, got {overview_text.count(marker)}"


@pytest.mark.asyncio
async def test_pdf_preview_groups_pages_tables_and_windows_locator():
    client = TestClient(app)
    _, col_id = _create_ws_and_col(client, "PDFPreview")
    doc_id = f"pdf_{uuid.uuid4().hex[:8]}"

    async with AsyncSessionLocal() as session:
        session.add(
            DocumentEntity(
                id=doc_id,
                collection_id=col_id,
                filename="spec.pdf",
                content_hash=uuid.uuid4().hex,
                word_count=40,
                chunk_count=3,
                mime_type="application/pdf",
            )
        )
        session.add_all([
            ChunkEntity(
                id=f"{doc_id}_c0",
                document_id=doc_id,
                collection_id=col_id,
                chunk_index=0,
                locator="spec.pdf (Page 1 > Intro)",
                text="Intro text on page one.",
                metadata_json=json.dumps({"page": 1, "heading": "Intro"}),
            ),
            ChunkEntity(
                id=f"{doc_id}_c1",
                document_id=doc_id,
                collection_id=col_id,
                chunk_index=1,
                locator="spec.pdf (Page 2 > Pricing [Table 1])",
                text="| Plan | Price |\n| --- | --- |\n| Pro | $20 |",
                metadata_json=json.dumps({"page": 2, "heading": "Pricing", "content_type": "table"}),
            ),
            ChunkEntity(
                id=f"{doc_id}_c2",
                document_id=doc_id,
                collection_id=col_id,
                chunk_index=2,
                locator="spec.pdf (Page 3 > SLA)",
                text="Uptime target is 99.9%.",
                metadata_json=json.dumps({"page": 3, "heading": "SLA"}),
            ),
        ])
        await session.commit()

    # Window of 1 centered on Page 2 locator
    res = client.get(
        f"/api/documents/{doc_id}/preview",
        params={"locator": "spec.pdf (Page 2 > Pricing [Table 1])", "section_limit": 1},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total_sections"] == 3
    assert body["matched_section_index"] == 1
    assert body["section_offset"] == 1
    assert len(body["toc"]) == 3
    assert len(body["sections"]) == 1
    assert body["sections"][0]["page"] == 2
    assert body["sections"][0]["blocks"][0]["content_type"] == "table"


@pytest.mark.asyncio
async def test_url_ingested_preview_and_404_missing_doc():
    client = TestClient(app)
    _, col_id = _create_ws_and_col(client, "URLPreview")
    doc_id = f"url_{uuid.uuid4().hex[:8]}"

    async with AsyncSessionLocal() as session:
        session.add(
            DocumentEntity(
                id=doc_id,
                collection_id=col_id,
                filename="Example Docs",
                content_hash=uuid.uuid4().hex,
                word_count=12,
                chunk_count=1,
                mime_type="text/html",
            )
        )
        session.add(
            ChunkEntity(
                id=f"{doc_id}_c0",
                document_id=doc_id,
                collection_id=col_id,
                chunk_index=0,
                locator="Example Docs (https://example.org/docs) [Part 1]",
                text="Web document text with no physical file on disk.",
                metadata_json=json.dumps({"url": "https://example.org/docs", "title": "Example Docs"}),
            )
        )
        await session.commit()

    res = client.get(f"/api/documents/{doc_id}/preview")
    assert res.status_code == 200
    body = res.json()
    assert body["source_url"] == "https://example.org/docs"
    assert body["mime_type"] == "text/html"
    assert "no physical file on disk" in body["sections"][0]["blocks"][0]["text"]

    missing = client.get("/api/documents/does-not-exist-xyz/preview")
    assert missing.status_code == 404
