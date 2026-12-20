import pytest
import asyncio
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_research_run_rejects_missing_collection():
    response = client.post("/api/research/run", json={
        "collection_id": "non_existent_col_12345",
        "question": "What are the core facts?"
    })
    assert response.status_code == 404
    assert "Collection not found" in response.json()["detail"]

def test_research_run_starts_with_isolated_session():
    # First get or create collection
    cols_res = client.get("/api/collections")
    assert cols_res.status_code == 200
    cols = cols_res.json()
    if not cols:
        ws_res = client.post("/api/workspaces", json={"name": "Test WS"})
        ws_id = ws_res.json()["id"]
        col_res = client.post("/api/collections", json={"workspace_id": ws_id, "name": "Col 1"})
        col_id = col_res.json()["id"]
    else:
        col_id = cols[0]["id"]

    response = client.post("/api/research/run", json={
        "collection_id": col_id,
        "question": "Test question for session lifecycle verification."
    })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "running"
    assert "run_id" in data


@pytest.mark.asyncio
async def test_execute_run_preserves_run_id_and_uses_generic_prompts():
    from unittest.mock import AsyncMock, patch
    from app.core.database import AsyncSessionLocal
    from app.crews.flow import ResearchFlowOrchestrator, LLMClient
    from app.models.schemas import (
        ResearchPlan, SubQuestion, CandidateClaim, CandidateClaimList,
        ClaimLedger, ClaimItem, EvidenceItem
    )
    from app.services.hybrid_search import HybridSearchService

    captured_prompts = []
    captured_queries = []

    async def fake_generate_json(prompt, schema_class):
        captured_prompts.append(prompt)
        if schema_class is ResearchPlan:
            return ResearchPlan(
                question="Compare solar panel warranties",
                scope="Warranty terms",
                subquestions=[
                    SubQuestion(
                        id="sq_001",
                        text="What is the standard warranty length?",
                        search_queries=["solar panel warranty duration"]
                    )
                ]
            )
        if schema_class is CandidateClaimList:
            return CandidateClaimList(claims=[
                CandidateClaim(
                    claim_id="clm_001",
                    text="Panels include a 25-year performance warranty.",
                    evidence_ids=["ev_001"],
                )
            ])
        return ClaimLedger(claims=[
            ClaimItem(
                claim_id="clm_001",
                text="Panels include a 25-year performance warranty.",
                evidence_ids=["ev_001"],
                support_status="supported",
                confidence=0.95,
                verification_notes="Direct quote."
            )
        ])

    async def fake_generate_text(prompt):
        captured_prompts.append(prompt)
        return "# Executive Research Brief\nPanels include a 25-year warranty [clm_001]."

    async def fake_search(session, collection_id, queries, top_k=10, rrf_k=60):
        captured_queries.extend(queries)
        return [
            EvidenceItem(
                evidence_id="ev_001",
                source_id="src_1",
                source_title="warranty.pdf",
                locator="Page 1",
                passage="All panels carry a 25-year linear performance warranty.",
                retrieval_method="hybrid",
                retrieval_score=0.9,
            )
        ]

    with patch.object(LLMClient, "generate_json", side_effect=fake_generate_json), \
         patch.object(LLMClient, "generate_text", side_effect=fake_generate_text), \
         patch.object(HybridSearchService, "search_multi_queries", side_effect=fake_search):
        async with AsyncSessionLocal() as session:
            orchestrator = ResearchFlowOrchestrator(session)
            report = await orchestrator.execute_run(
                collection_id="col_test",
                question="Compare solar panel warranties",
                run_id="run_fixed123",
            )

    assert report.run_id == "run_fixed123"
    assert not any("syllabus" in q.lower() for q in captured_queries)
    assert "Compare solar panel warranties" in captured_queries
    joined_prompts = "\n".join(captured_prompts)
    assert "NTU" not in joined_prompts
    assert "NumPy" not in joined_prompts
    assert "Pandas" not in joined_prompts
