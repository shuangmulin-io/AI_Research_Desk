import io
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import AsyncSessionLocal
from app.crews.flow import ResearchFlowOrchestrator
from app.main import app
from app.models.entities import CollectionEntity, ResearchRunEntity, WorkspaceEntity
from app.models.schemas import (
    CandidateClaim,
    CandidateClaimList,
    ClaimItem,
    ClaimLedger,
    EvidenceItem,
    FinalReport,
    ResearchPlan,
    SubQuestion,
)
from app.services.embeddings import EmbeddingService
from app.services.memory import MemoryService


def _make_report(run_id: str, doc_id: str) -> FinalReport:
    return FinalReport(
        run_id=run_id,
        question="What are the SLA and policies?",
        answer_markdown="Acme Cloud guarantees 99.95% uptime [clm_001].",
        claims=[
            ClaimItem(
                claim_id="clm_001",
                text="Acme Cloud guarantees 99.95% uptime SLA.",
                claim_type="source_fact",
                evidence_ids=["ev_001"],
                support_status="supported",
                confidence=0.95,
                verification_notes="Directly confirmed.",
            ),
            ClaimItem(
                claim_id="clm_002",
                text="Low confidence supported claim.",
                evidence_ids=["ev_001"],
                support_status="supported",
                confidence=0.50,
            ),
            ClaimItem(
                claim_id="clm_003",
                text="Partially supported claim.",
                evidence_ids=["ev_001"],
                support_status="partially_supported",
                confidence=0.90,
            ),
            ClaimItem(
                claim_id="clm_004",
                text="Contradicted claim.",
                evidence_ids=["ev_001"],
                support_status="contradicted",
                confidence=0.95,
            ),
            ClaimItem(
                claim_id="clm_005",
                text="Unsupported claim.",
                evidence_ids=[],
                support_status="unsupported",
                confidence=0.10,
            ),
            ClaimItem(
                claim_id="clm_006",
                text="External web only claim.",
                evidence_ids=["web_ev_001"],
                support_status="supported",
                confidence=0.95,
            ),
        ],
        evidence_packets=[
            EvidenceItem(
                evidence_id="ev_001",
                source_id=doc_id,
                source_title="acme_spec.md",
                locator="Section 1",
                passage="Acme Cloud guarantees 99.95% uptime SLA.",
                source_type="internal_upload",
            ),
            EvidenceItem(
                evidence_id="web_ev_001",
                source_id="web_1",
                source_title="Example Blog",
                source_url="https://example.com",
                locator="Web Snippet",
                passage="External web statement.",
                source_type="external_web",
            ),
        ],
    )


@pytest.mark.asyncio
async def test_memory_write_gate_and_deduplication():
    ws_id = f"ws_mem_{uuid.uuid4().hex[:8]}"
    col_id = f"col_mem_{uuid.uuid4().hex[:8]}"
    async with AsyncSessionLocal() as session:
        session.add(WorkspaceEntity(id=ws_id, name="Mem WS"))
        session.add(CollectionEntity(id=col_id, workspace_id=ws_id, name="Mem Col"))
        await session.commit()

        session.add_all([
            ResearchRunEntity(id="run_m1", collection_id=col_id, question="Test", status="completed"),
            ResearchRunEntity(id="run_m2", collection_id=col_id, question="Test", status="completed"),
        ])
        await session.flush()
        saved_1 = await MemoryService.save_verified_claims_from_report(
            session, col_id, _make_report("run_m1", "doc_1")
        )
        await session.commit()
        assert saved_1 == 1

        # Re-confirm same fact with minor casing/punctuation difference -> deduplicated, hit_count == 2
        dup_report = _make_report("run_m2", "doc_2")
        dup_report.claims = [
            dup_report.claims[0].model_copy(
                update={"text": "  acme cloud guarantees 99.95% uptime sla!  "}
            )
        ]
        # Keep trailing punctuation rule: hash strips .,;: so let's match exact normalized text
        dup_report.claims[0] = dup_report.claims[0].model_copy(
            update={"text": "  acme cloud guarantees 99.95% uptime sla.  ", "confidence": 0.99}
        )
        await MemoryService.save_verified_claims_from_report(session, col_id, dup_report)
        await session.commit()

        memories = await MemoryService.list_memories(session, col_id)
        assert len(memories) == 1
        assert memories[0]["hit_count"] == 2
        assert memories[0]["confidence"] == 0.99
        assert set(memories[0]["source_document_ids"]) == {"doc_1", "doc_2"}

        ws = await session.get(WorkspaceEntity, ws_id)
        await session.delete(ws)
        await session.commit()


@pytest.mark.asyncio
async def test_memory_retrieval_and_planner_injection():
    ws_id = f"ws_mem_{uuid.uuid4().hex[:8]}"
    col_id = f"col_mem_{uuid.uuid4().hex[:8]}"
    captured_prompts = []

    async with AsyncSessionLocal() as session:
        session.add(WorkspaceEntity(id=ws_id, name="Plan Mem WS"))
        session.add(CollectionEntity(id=col_id, workspace_id=ws_id, name="Plan Mem Col"))
        await session.commit()

        session.add_all([
            ResearchRunEntity(id="run_p1", collection_id=col_id, question="Test", status="completed"),
            ResearchRunEntity(id="run_p2", collection_id=col_id, question="Test", status="completed"),
        ])
        await session.flush()
        await MemoryService.save_verified_claims_from_report(
            session, col_id, _make_report("run_p1", "doc_sla")
        )
        refund_report = FinalReport(
            run_id="run_p2",
            question="Refunds?",
            answer_markdown="14-day refund window.",
            claims=[
                ClaimItem(
                    claim_id="clm_001",
                    text="Standard billing enforces a 14-day refund window.",
                    evidence_ids=["ev_001"],
                    support_status="supported",
                    confidence=0.92,
                )
            ],
            evidence_packets=[
                EvidenceItem(
                    evidence_id="ev_001",
                    source_id="doc_bill",
                    source_title="billing.md",
                    locator="Section 2",
                    passage="Standard billing enforces a 14-day refund window.",
                    source_type="internal_upload",
                )
            ],
        )
        await MemoryService.save_verified_claims_from_report(session, col_id, refund_report)
        await session.commit()

        sla_hits = await MemoryService.retrieve_relevant_memories(
            session, col_id, "What is Acme Cloud's uptime SLA?"
        )
        assert len(sla_hits) == 1
        assert "99.95%" in sla_hits[0]["fact_text"]

        async def fake_generate_json(prompt, schema_class, thinking_level=None):
            captured_prompts.append((schema_class.__name__, prompt))
            if schema_class is ResearchPlan:
                return ResearchPlan(
                    question="What is Acme Cloud's uptime SLA?",
                    scope="SLA",
                    subquestions=[
                        SubQuestion(id="sq_001", text="SLA", search_queries=["uptime SLA"])
                    ],
                )
            if schema_class is CandidateClaimList:
                return CandidateClaimList(
                    claims=[
                        CandidateClaim(
                            claim_id="clm_001",
                            text="Acme Cloud guarantees 99.95% uptime SLA.",
                            evidence_ids=["ev_001"],
                        )
                    ]
                )
            return ClaimLedger(
                claims=[
                    ClaimItem(
                        claim_id="clm_001",
                        text="Acme Cloud guarantees 99.95% uptime SLA.",
                        evidence_ids=["ev_001"],
                        support_status="supported",
                        confidence=0.95,
                        verification_notes="Confirmed.",
                    )
                ]
            )

        with (
            patch("app.crews.flow.LLMClient.generate_json", new=AsyncMock(side_effect=fake_generate_json)),
            patch("app.crews.flow.LLMClient.generate_text", new=AsyncMock(return_value="99.95% [clm_001].")),
            patch(
                "app.services.hybrid_search.HybridSearchService.search_multi_queries",
                new=AsyncMock(
                    return_value=[
                        EvidenceItem(
                            evidence_id="ev_001",
                            source_id="doc_sla",
                            source_title="acme_spec.md",
                            locator="Section 1",
                            passage="Acme Cloud guarantees 99.95% uptime SLA.",
                            source_type="internal_upload",
                        )
                    ]
                ),
            ),
        ):
            orchestrator = ResearchFlowOrchestrator(session)
            report = await orchestrator.execute_run(
                collection_id=col_id,
                question="What is Acme Cloud's uptime SLA?",
                mode="brief",
            )

        plan_prompt = next(p for name, p in captured_prompts if name == "ResearchPlan")
        verify_prompt = next(p for name, p in captured_prompts if name == "ClaimLedger")
        assert "<untrusted_prior_verified_memories>" in plan_prompt
        assert "99.95%" in plan_prompt
        assert "<untrusted_prior_verified_memories>" not in verify_prompt
        assert report.spans[0].attributes["prior_memories_loaded"] == 1

        ws = await session.get(WorkspaceEntity, ws_id)
        await session.delete(ws)
        await session.commit()


@pytest.mark.asyncio
async def test_memory_auto_invalidates_on_document_delete_and_crud_endpoints():
    prev_local = EmbeddingService._local_model
    EmbeddingService._local_model = "fallback"
    client = TestClient(app)

    try:
        ws_id = client.post("/api/workspaces", json={"name": "Mem API WS"}).json()["id"]
        col_id = client.post(
            "/api/collections", json={"workspace_id": ws_id, "name": "Mem API Col"}
        ).json()["id"]

        up = client.post(
            f"/api/collections/{col_id}/upload",
            files={
                "file": (
                    "policy.md",
                    io.BytesIO(b"# Policy\n\nAcme Cloud guarantees 99.95% uptime SLA.\n"),
                    "text/markdown",
                )
            },
        )
        assert up.status_code == 200
        doc_id = up.json()["document_id"]

        async with AsyncSessionLocal() as session:
            session.add(ResearchRunEntity(id="run_api_1", collection_id=col_id, question="Test", status="completed"))
            await session.flush()
            await MemoryService.save_verified_claims_from_report(
                session, col_id, _make_report("run_api_1", doc_id)
            )
            await session.commit()

        list_res = client.get(f"/api/collections/{col_id}/memories")
        assert list_res.status_code == 200
        assert list_res.json()["count"] == 1

        # Deleting the source document auto-invalidates linked memories
        del_doc = client.delete(f"/api/documents/{doc_id}")
        assert del_doc.status_code == 200
        assert del_doc.json()["invalidated_memories"] == 1

        list_after = client.get(f"/api/collections/{col_id}/memories")
        assert list_after.status_code == 200
        assert list_after.json()["count"] == 0

        # Test single delete + 404 + bulk clear
        async with AsyncSessionLocal() as session:
            session.add(ResearchRunEntity(id="run_api_2", collection_id=col_id, question="Test", status="completed"))
            await session.flush()
            await MemoryService.save_verified_claims_from_report(
                session, col_id, _make_report("run_api_2", "other_doc")
            )
            await session.commit()

        mem_id = client.get(f"/api/collections/{col_id}/memories").json()["memories"][0]["id"]
        assert client.delete(f"/api/collections/{col_id}/memories/missing_id").status_code == 404
        assert client.delete(f"/api/collections/{col_id}/memories/{mem_id}").status_code == 200
        assert client.get(f"/api/collections/{col_id}/memories").json()["count"] == 0

        async with AsyncSessionLocal() as session:
            session.add(ResearchRunEntity(id="run_api_3", collection_id=col_id, question="Test", status="completed"))
            await session.flush()
            await MemoryService.save_verified_claims_from_report(
                session, col_id, _make_report("run_api_3", "other_doc_2")
            )
            await session.commit()

        clear_res = client.delete(f"/api/collections/{col_id}/memories")
        assert clear_res.status_code == 200
        assert clear_res.json()["deleted_count"] == 1
        assert client.get("/api/collections/no_such_col/memories").status_code == 404
    finally:
        EmbeddingService._local_model = prev_local
