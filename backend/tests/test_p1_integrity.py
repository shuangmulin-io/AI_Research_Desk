import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.sse import sse_manager
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.crews.flow import LLMClient, LLMGenerationError, ResearchFlowOrchestrator
from app.main import app
from app.models.entities import ChunkEntity, CollectionEntity, DocumentEntity, WorkspaceEntity
from app.models.schemas import (
    CandidateClaim,
    CandidateClaimList,
    ClaimItem,
    ClaimLedger,
    EvidenceItem,
    ResearchPlan,
    SubQuestion,
)
from app.services.embeddings import EmbeddingService
from app.services.hybrid_search import HybridSearchService
from app.services.web_search import WebSearchService


@pytest.mark.asyncio
async def test_llm_client_raises_on_missing_key_instead_of_fake_claim():
    settings.app_mode = "online"
    settings.gemini_api_key = ""

    with pytest.raises(LLMGenerationError, match="No Gemini API key configured"):
        await LLMClient.generate_json("Test prompt", ClaimLedger)

    with pytest.raises(LLMGenerationError, match="No Gemini API key configured"):
        await LLMClient.generate_text("Test prompt")

    settings.app_mode = "offline"
    with patch("httpx.AsyncClient.post", side_effect=httpx.ConnectError("Connection refused")):
        with pytest.raises(LLMGenerationError, match="Ollama structured generation failed"):
            await LLMClient.generate_json("Test prompt", ClaimLedger)


@pytest.mark.asyncio
async def test_embedding_deterministic_fallback_and_dim_mismatch_search():
    prev_model = EmbeddingService._local_model
    EmbeddingService._local_model = "fallback"
    try:
        v1 = EmbeddingService._get_local_embedding("solar panels warranty")
        v2 = EmbeddingService._get_local_embedding("solar panels warranty")
        assert len(v1) == 128
        assert v1 == v2
    finally:
        EmbeddingService._local_model = prev_model

    # Seed chunks with 768-d embeddings and mock query returning 384-d embeddings
    ws_id = f"ws_{uuid.uuid4().hex[:8]}"
    col_id = f"col_{uuid.uuid4().hex[:8]}"
    doc_id = f"doc_{uuid.uuid4().hex[:8]}"
    async with AsyncSessionLocal() as session:
        session.add(WorkspaceEntity(id=ws_id, name="Mismatch WS"))
        session.add(CollectionEntity(id=col_id, workspace_id=ws_id, name="Mismatch Col"))
        session.add(DocumentEntity(
            id=doc_id, collection_id=col_id, filename="battery.md",
            content_hash=f"hash_{uuid.uuid4().hex}", word_count=20, chunk_count=2
        ))
        session.add(ChunkEntity(
            id=f"{doc_id}_chk_000", document_id=doc_id, collection_id=col_id,
            chunk_index=0, locator="battery.md > Sec 1",
            text="Lithium iron phosphate battery lasts 3000 cycles.",
            metadata_json=json.dumps({"embedding": [0.1] * 768}),
        ))
        session.add(ChunkEntity(
            id=f"{doc_id}_chk_001", document_id=doc_id, collection_id=col_id,
            chunk_index=1, locator="battery.md > Sec 2",
            text="Unrelated gardening advice about growing tomatoes.",
            metadata_json=json.dumps({"embedding": [0.2] * 768}),
        ))
        await session.commit()

        mock_embed = AsyncMock(return_value=[[0.1] * 384])
        with patch.object(EmbeddingService, "get_embeddings_batch_async", mock_embed), \
             patch.object(HybridSearchService, "_get_reranker", return_value=None):
            results = await HybridSearchService.search_multi_queries(
                session, col_id, ["lithium battery cycles"], top_k=2
            )

    assert mock_embed.call_args.kwargs.get("task_type") == "RETRIEVAL_QUERY"
    assert len(results) == 2
    assert "lithium" in results[0].passage.lower()
    # BM25-only RRF top rank score = 1/(60+0) ~= 0.0167 (no vector rank pollution)
    assert abs(results[0].retrieval_score - (1.0 / 60.0)) < 1e-3


@pytest.mark.asyncio
async def test_parallel_web_search_evidence_ids_are_unique():
    async def fake_generate_json(prompt, schema_class):
        if schema_class is ResearchPlan:
            return ResearchPlan(
                question="Compare EV range",
                scope="EV range",
                subquestions=[
                    SubQuestion(id="sq_001", text="EV A range", search_queries=["ev a"]),
                    SubQuestion(id="sq_002", text="EV B range", search_queries=["ev b"]),
                ],
            )
        if schema_class is CandidateClaimList:
            return CandidateClaimList(claims=[
                CandidateClaim(
                    claim_id="clm_001",
                    text="EV A gets 300 miles.",
                    evidence_ids=["web_ev_001"],
                )
            ])
        return ClaimLedger(claims=[
            ClaimItem(
                claim_id="clm_001",
                text="EV A gets 300 miles.",
                evidence_ids=["web_ev_001"],
                support_status="supported",
                confidence=0.9,
            )
        ])

    async def fake_web_search(query, max_results=3):
        return [
            EvidenceItem(
                evidence_id="web_ev_001",
                source_id="web_a",
                source_title=f"Source 1 for {query}",
                source_url=f"https://example.com/{query.replace(' ', '_')}_1",
                locator="Web",
                passage=f"Passage 1 for {query}",
                retrieval_method="web",
                source_type="external_web",
            ),
            EvidenceItem(
                evidence_id="web_ev_002",
                source_id="web_b",
                source_title=f"Source 2 for {query}",
                source_url=f"https://example.com/{query.replace(' ', '_')}_2",
                locator="Web",
                passage=f"Passage 2 for {query}",
                retrieval_method="web",
                source_type="external_web",
            ),
        ]

    mock_verify = AsyncMock(return_value=True)
    with patch.object(LLMClient, "generate_json", side_effect=fake_generate_json), \
         patch.object(LLMClient, "generate_text", new=AsyncMock(return_value="Report")), \
         patch.object(HybridSearchService, "search_multi_queries", new=AsyncMock(return_value=[])), \
         patch.object(WebSearchService, "search", side_effect=fake_web_search), \
         patch.object(WebSearchService, "verify_url", mock_verify):
        async with AsyncSessionLocal() as session:
            report = await ResearchFlowOrchestrator(session).execute_run(
                collection_id="col_web_test",
                question="Compare EV range",
                enable_web_search=True,
                run_id="run_web_unique",
            )

    web_ids = [e.evidence_id for e in report.evidence_packets]
    assert web_ids == ["web_ev_001", "web_ev_002", "web_ev_003", "web_ev_004"]
    assert mock_verify.await_count == 4
    assert all(s.is_verified for s in report.sources)


@pytest.mark.asyncio
async def test_sse_does_not_terminate_on_payload_substring_and_evicts_stale():
    run_id = "run_sse_test_1"
    sse_manager.create_stream(run_id)
    await sse_manager.emit(
        run_id,
        "retrieval_completed",
        {"note": "Document mentions run_completed and run_failed literals"},
    )
    await sse_manager.emit(run_id, "run_completed", {"ok": True})

    client = TestClient(app)
    with client.stream("GET", f"/api/research/stream/{run_id}") as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())

    assert "retrieval_completed" in body
    assert '"ok": true' in body

    # Stale queue eviction
    stale_id = "run_stale_old"
    sse_manager.create_stream(stale_id)
    sse_manager._created_at[stale_id] -= 1000.0
    removed = sse_manager.cleanup_stale(max_age_seconds=600.0)
    assert removed >= 1
    assert stale_id not in sse_manager._queues


@pytest.mark.asyncio
async def test_ssrf_redirect_to_loopback_blocked():
    class FakeRedirectResp:
        status_code = 302
        headers = {"location": "http://127.0.0.1:8000/api/settings"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    fetched_urls = []

    def fake_stream(self, method, url, **kwargs):
        fetched_urls.append(url)
        return FakeRedirectResp()

    async def fake_is_safe(url):
        return "example.com" in url

    with patch("app.services.web_search.is_safe_public_url_async", side_effect=fake_is_safe), \
         patch("httpx.AsyncClient.stream", new=fake_stream):
        html = await WebSearchService._safe_fetch_html("https://example.com/start")

    assert html is None
    assert fetched_urls == ["https://example.com/start"]
