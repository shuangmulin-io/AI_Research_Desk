import pytest
import uuid
from fastapi.testclient import TestClient
from app.main import app
from app.core.database import AsyncSessionLocal
from app.models.entities import WorkspaceEntity, CollectionEntity, DocumentEntity, ChunkEntity
from sqlalchemy import select

client = TestClient(app)

@pytest.mark.asyncio
async def test_delete_document_success_and_cascade():
    ws_id = str(uuid.uuid4())
    col_id = str(uuid.uuid4())
    doc_id = str(uuid.uuid4())
    chk_id = f"{doc_id}_chk_000"

    async with AsyncSessionLocal() as session:
        ws = WorkspaceEntity(id=ws_id, name="Test WS")
        col = CollectionEntity(id=col_id, workspace_id=ws_id, name="Test Col")
        doc = DocumentEntity(
            id=doc_id,
            collection_id=col_id,
            filename="sample_delete.pdf",
            content_hash="dummy_hash_123",
            word_count=50,
            chunk_count=1
        )
        chk = ChunkEntity(
            id=chk_id,
            document_id=doc_id,
            collection_id=col_id,
            chunk_index=0,
            locator="Page 1",
            text="This is chunk text to be deleted."
        )
        session.add_all([ws, col, doc, chk])
        await session.commit()

    # Call delete endpoint
    res = client.delete(f"/api/documents/{doc_id}")
    assert res.status_code == 200
    assert res.json()["status"] == "success"
    assert res.json()["deleted_document_id"] == doc_id

    # Verify document and chunk are gone from database
    async with AsyncSessionLocal() as session:
        doc_check = await session.execute(select(DocumentEntity).where(DocumentEntity.id == doc_id))
        assert doc_check.scalar_one_or_none() is None

        chk_check = await session.execute(select(ChunkEntity).where(ChunkEntity.document_id == doc_id))
        assert chk_check.scalar_one_or_none() is None

def test_delete_document_not_found():
    random_id = str(uuid.uuid4())
    res = client.delete(f"/api/documents/{random_id}")
    assert res.status_code == 404
    assert res.json()["detail"] == "Document not found"


@pytest.mark.asyncio
async def test_delete_document_survives_unlink_error():
    from pathlib import Path
    from unittest.mock import patch
    from app.core.config import settings

    ws_id = str(uuid.uuid4())
    col_id = str(uuid.uuid4())
    doc_id = str(uuid.uuid4())
    filename = "locked_file.txt"
    physical_file = settings.uploads_dir / f"{doc_id}_{filename}"
    physical_file.write_text("locked content", encoding="utf-8")

    async with AsyncSessionLocal() as session:
        ws = WorkspaceEntity(id=ws_id, name="Test WS Lock")
        col = CollectionEntity(id=col_id, workspace_id=ws_id, name="Test Col Lock")
        doc = DocumentEntity(
            id=doc_id,
            collection_id=col_id,
            filename=filename,
            content_hash=f"hash_{doc_id}",
            word_count=2,
            chunk_count=0
        )
        session.add_all([ws, col, doc])
        await session.commit()

    with patch.object(Path, "unlink", side_effect=PermissionError("File in use")):
        res = client.delete(f"/api/documents/{doc_id}")

    assert res.status_code == 200
    assert res.json()["deleted_document_id"] == doc_id

    async with AsyncSessionLocal() as session:
        doc_check = await session.execute(select(DocumentEntity).where(DocumentEntity.id == doc_id))
        assert doc_check.scalar_one_or_none() is None

    if physical_file.exists():
        physical_file.unlink()
