import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import AsyncSessionLocal
from app.crews.flow import LLMClient, ResearchFlowOrchestrator
from app.main import app
from app.models.entities import CollectionEntity, DocumentEntity, ResearchRunEntity, WorkspaceEntity
from app.models.schemas import (
    ClaimItem,
    ClaimLedger,
    EvidenceItem,
    FinalReport,
    ResearchPlan,
    SubQuestion,
)
from app.services.graph_memory import GraphMemoryService, extract_triples_from_claim
from app.services.hybrid_search import HybridSearchService
from app.services.memory import MemoryService


def test_extract_triples_from_claim():
    triples = extract_triples_from_claim("Project Helios uses Billing Engine v2.")
    assert triples == [("Project Helios", "uses", "Billing Engine v2")]

    multi = extract_triples_from_claim(
        "Billing Engine v2 enforces a 15-day refund window; Enterprise SLA guarantees 99.9% uptime."
    )
    assert len(multi) == 2
    assert multi[0][1] == "enforces"
    assert multi[1][1] == "guarantees"

    assert extract_triples_from_claim("") == []
    assert extract_triples_from_claim("No relation verb here") == []


@pytest.mark.asyncio
async def test_two_hop_cross_doc_traversal_cycle_safety_and_invalidation():
    ws_id = f"ws_g_{uuid.uuid4().hex[:6]}"
    col_id = f"col_g_{uuid.uuid4().hex[:6]}"
    doc_a = f"doc_a_{uuid.uuid4().hex[:6]}"
    doc_b = f"doc_b_{uuid.uuid4().hex[:6]}"

    async with AsyncSessionLocal() as session:
        session.add(WorkspaceEntity(id=ws_id, name="Graph WS"))
        session.add(CollectionEntity(id=col_id, workspace_id=ws_id, name="Graph Col"))
        session.add_all([
            DocumentEntity(id=doc_a, collection_id=col_id, filename="a.md", content_hash=uuid.uuid4().hex),
            DocumentEntity(id=doc_b, collection_id=col_id, filename="b.md", content_hash=uuid.uuid4().hex),
        ])
        await session.commit()

        report = FinalReport(
            run_id=f"run_g_{uuid.uuid4().hex[:6]}",
            question="Test",
            answer_markdown="ok",
            claims=[
                ClaimItem(
                    claim_id="clm_001",
                    text="Project Helios uses Billing Engine v2.",
                    evidence_ids=["ev_001"],
                    support_status="supported",
                    confidence=0.92,
                ),
                ClaimItem(
                    claim_id="clm_002",
                    text="Billing Engine v2 enforces 15-day refund window.",
                    evidence_ids=["ev_002"],
                    support_status="supported",
                    confidence=0.90,
                ),
                # Cycle edge
                ClaimItem(
                    claim_id="clm_003",
                    text="Billing Engine v2 depends on Project Helios.",
                    evidence_ids=["ev_002"],
                    support_status="supported",
                    confidence=0.80,
                ),
                # Must NOT create edges (web-only & low-confidence)
                ClaimItem(
                    claim_id="clm_004",
                    text="FakeWebEntity uses UntrustedService.",
                    evidence_ids=["web_ev_001"],
                    support_status="supported",
                    confidence=0.99,
                ),
                ClaimItem(
                    claim_id="clm_005",
                    text="WeakEntity uses IgnoredService.",
                    evidence_ids=["ev_001"],
                    support_status="supported",
                    confidence=0.40,
                ),
            ],
            evidence_packets=[
                EvidenceItem(
                    evidence_id="ev_001",
                    source_id=doc_a,
                    source_title="a.md",
                    locator="Sec 1",
                    passage="Project Helios uses Billing Engine v2.",
                    source_type="internal_upload",
                ),
                EvidenceItem(
                    evidence_id="ev_002",
                    source_id=doc_b,
                    source_title="b.md",
                    locator="Sec 2",
                    passage="Billing Engine v2 enforces 15-day refund window.",
                    source_type="internal_upload",
                ),
                EvidenceItem(
                    evidence_id="web_ev_001",
                    source_id="web_1",
                    source_title="Web",
                    locator="Web",
                    passage="FakeWebEntity uses UntrustedService.",
                    source_type="external_web",
                ),
            ],
        )

        session.add(ResearchRunEntity(id=report.run_id, collection_id=col_id, question="Test", status="completed"))
        await session.flush()
        saved = await MemoryService.save_verified_claims_from_report(session, col_id, report)
        assert saved == 3
        await session.commit()

        # 2-hop cross-document bridge discovery
        paths = await GraphMemoryService.traverse_for_question(
            session, col_id, "What refund window applies to Project Helios?", max_hops=2, limit=8
        )
        two_hop = [p for p in paths if p["hops"] == 2 and "15-day refund window" in p["summary"]]
        assert len(two_hop) >= 1
        assert two_hop[0]["bridge"] == "Billing Engine v2"
        assert set(two_hop[0]["document_ids"]) == {doc_a, doc_b}

        # Graph API with query traversal
        client = TestClient(app)
        gres = client.get(f"/api/collections/{col_id}/graph", params={"q": "Project Helios refund"})
        assert gres.status_code == 200
        gdata = gres.json()
        assert gdata["edge_count"] == 3
        assert len(gdata["matched_paths"]) >= 1
        assert not any("FakeWebEntity" in e["subject"] for e in gdata["edges"])
        assert not any("WeakEntity" in e["subject"] for e in gdata["edges"])

        # Planner injects <untrusted_entity_graph_paths> and records span metric
        seen_prompts = []

        async def fake_gen_json(prompt, schema_class, **kwargs):
            seen_prompts.append(prompt)
            if schema_class is ResearchPlan:
                return ResearchPlan(
                    question="What refund window applies to Project Helios?",
                    scope="s",
                    subquestions=[SubQuestion(id="sq_1", text="refund", search_queries=["refund"])],
                )
            if schema_class is ClaimLedger:
                return ClaimLedger(claims=[])
            return schema_class()

        with (
            patch.object(LLMClient, "generate_json", new=AsyncMock(side_effect=fake_gen_json)),
            patch.object(LLMClient, "generate_text", new=AsyncMock(return_value="Done.")),
            patch.object(LLMClient, "generate_text_stream", new=AsyncMock(return_value="Done.")),
            patch.object(HybridSearchService, "search_multi_queries", new=AsyncMock(return_value=[])),
        ):
            orch = ResearchFlowOrchestrator(session)
            rep = await orch.execute_run(
                collection_id=col_id,
                question="What refund window applies to Project Helios?",
            )

        assert any("<untrusted_entity_graph_paths>" in p for p in seen_prompts)
        plan_span = next(s for s in rep.spans if s.stage == "planning")
        assert plan_span.attributes.get("graph_paths_loaded", 0) >= 1

        # Deleting doc_a invalidates doc_a edges automatically
        del_res = client.delete(f"/api/documents/{doc_a}")
        assert del_res.status_code == 200
        after_del = client.get(f"/api/collections/{col_id}/graph").json()
        assert all(e["document_id"] != doc_a for e in after_del["edges"])

        # Clear remaining graph edges
        clr = client.delete(f"/api/collections/{col_id}/graph")
        assert clr.status_code == 200
        assert client.get(f"/api/collections/{col_id}/graph").json()["edge_count"] == 0
