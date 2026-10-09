import pytest
import asyncio
from fastapi.testclient import TestClient
from app.main import app
from app.core.database import AsyncSessionLocal
from app.services.hybrid_search import HybridSearchService
from app.models.entities import WorkspaceEntity, CollectionEntity, DocumentEntity, ChunkEntity

@pytest.mark.asyncio
async def test_search_multi_queries_empty():
    async with AsyncSessionLocal() as session:
        results = await HybridSearchService.search_multi_queries(session, "dummy_col", [])
        assert results == []

import uuid

@pytest.mark.asyncio
async def test_search_multi_queries_with_data():
    async with AsyncSessionLocal() as session:
        ws_id = f"ws_{uuid.uuid4().hex[:8]}"
        col_id = f"col_{uuid.uuid4().hex[:8]}"
        doc_id = f"doc_{uuid.uuid4().hex[:8]}"
        chk1_id = f"chk_{uuid.uuid4().hex[:8]}"
        chk2_id = f"chk_{uuid.uuid4().hex[:8]}"
        
        session.add(WorkspaceEntity(id=ws_id, name="Test WS"))
        session.add(CollectionEntity(id=col_id, workspace_id=ws_id, name="Test Col"))
        session.add(DocumentEntity(id=doc_id, collection_id=col_id, filename="quantum.md", content_hash=f"hash_{uuid.uuid4().hex}", word_count=100))
        session.add(ChunkEntity(
            id=chk1_id,
            document_id=doc_id,
            collection_id=col_id,
            chunk_index=0,
            locator="quantum.md > Section 1",
            text="Quantum computing utilizes superconducting qubits and topological braids for error mitigation."
        ))
        session.add(ChunkEntity(
            id=chk2_id,
            document_id=doc_id,
            collection_id=col_id,
            chunk_index=1,
            locator="quantum.md > Section 2",
            text="Neutral atom quantum processors employ laser optical tweezers to trap rubidium atoms."
        ))
        await session.commit()

        # Run multi-query search
        queries = ["superconducting qubits", "optical tweezers rubidium", "quantum error mitigation"]
        results = await HybridSearchService.search_multi_queries(session, col_id, queries, top_k=5)
        
        assert len(results) >= 1
        assert any("quantum" in r.passage.lower() for r in results)
        
        # Test backward-compatible single query search
        single_result = await HybridSearchService.search(session, col_id, "qubits", top_k=2)
        assert len(single_result) >= 1
