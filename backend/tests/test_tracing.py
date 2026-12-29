import asyncio
import json
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal, init_db
from app.crews.flow import ResearchFlowOrchestrator, estimate_token_cost
from app.main import app
from app.models.entities import (
    ChunkEntity,
    CollectionEntity,
    DocumentEntity,
    ResearchRunEntity,
    RunSpanEntity,
    WorkspaceEntity,
)
from app.models.schemas import (
    CandidateClaim,
    CandidateClaimList,
    ClaimItem,
    ClaimLedger,
    ResearchPlan,
    RunSpan,
    SubQuestion,
)
from app.services.tracing import (
    RunTracer,
    build_otlp_payload,
    export_spans_otlp,
    parse_otlp_headers,
)


@pytest.mark.asyncio
async def test_run_tracer_records_deltas_attributes_and_events():
    tokens = {"in": 0, "out": 0}
    emitted = []

    tracer = RunTracer(
        run_id="run_test_001",
        usage_getter=lambda: (tokens["in"], tokens["out"]),
        cost_estimator=estimate_token_cost,
        default_model="gemini-helium",
        execution_mode="online",
        emit_callback=lambda et, data: emitted.append((et, data)),
    )

    async with tracer.span("planning", "Plan Step", attributes={"mode": "brief"}) as sp:
        await asyncio.sleep(0.01)
        tokens["in"] += 500
        tokens["out"] += 150
        sp.set_attribute("subquestions_count", 2)

    async with tracer.span("verify", "Verify Step") as sp:
        tokens["in"] += 1000
        tokens["out"] += 300
        sp.set_attribute("verified_claims_count", 4)

    assert len(tracer.spans) == 2
    s1, s2 = tracer.spans
    assert s1.stage == "planning"
    assert s1.input_tokens == 500 and s1.output_tokens == 150
    assert s1.estimated_cost_usd > 0
    assert s1.attributes["subquestions_count"] == 2
    assert s1.duration_ms >= 0 and s1.end_ms >= s1.start_ms

    assert s2.stage == "verify"
    assert s2.input_tokens == 1000 and s2.output_tokens == 300
    assert s2.start_ms >= s1.start_ms
    assert len(emitted) == 2
    assert emitted[0][0] == "span_recorded"
    assert emitted[0][1]["span"]["span_id"] == s1.span_id


@pytest.mark.asyncio
async def test_run_tracer_captures_error_and_cancelled_spans():
    tracer = RunTracer(
        run_id="run_err_001",
        usage_getter=lambda: (0, 0),
        cost_estimator=estimate_token_cost,
        default_model="qwen3.5:latest",
        execution_mode="offline",
    )

    async with tracer.span("planning", "Plan OK"):
        pass

    with pytest.raises(RuntimeError, match="boom"):
        async with tracer.span("extract", "Extract Fail"):
            raise RuntimeError("boom")

    with pytest.raises(asyncio.CancelledError):
        async with tracer.span("verify", "Verify Cancelled"):
            raise asyncio.CancelledError()

    assert [s.status for s in tracer.spans] == ["ok", "error", "cancelled"]
    assert tracer.spans[1].error_message == "Stage error (RuntimeError)"
    assert tracer.spans[2].error_message == "Cancelled by user"
    assert all(s.estimated_cost_usd == 0.0 for s in tracer.spans)


@pytest.mark.asyncio
async def test_orchestrator_populates_all_pipeline_spans():
    await init_db()
    ws_id = f"ws_{uuid.uuid4().hex[:8]}"
    col_id = f"col_{uuid.uuid4().hex[:8]}"
    doc_id = f"doc_{uuid.uuid4().hex[:8]}"
    chunk_id = f"chk_{uuid.uuid4().hex[:8]}"

    async with AsyncSessionLocal() as session:
        session.add(WorkspaceEntity(id=ws_id, name="Trace WS"))
        session.add(CollectionEntity(id=col_id, workspace_id=ws_id, name="Trace Col"))
        session.add(
            DocumentEntity(
                id=doc_id,
                collection_id=col_id,
                filename="trace_doc.md",
                content_hash="abc123",
                word_count=20,
                chunk_count=1,
                mime_type="text/markdown",
            )
        )
        session.add(
            ChunkEntity(
                id=chunk_id,
                document_id=doc_id,
                collection_id=col_id,
                chunk_index=0,
                locator="Section 1",
                text="Acme Cloud maintains a 99.95% uptime SLA and uses AES-256 encryption at rest.",
                metadata_json="{}",
            )
        )
        await session.commit()

    fake_plan = ResearchPlan(
        question="What is Acme Cloud's SLA?",
        scope="SLA and security",
        subquestions=[
            SubQuestion(
                id="sq_001",
                text="What is the SLA?",
                evidence_needed=["sla"],
                search_queries=["Acme Cloud SLA"],
            )
        ],
    )
    fake_candidates = CandidateClaimList(
        claims=[
            CandidateClaim(
                claim_id="clm_001",
                text="Acme Cloud maintains a 99.95% uptime SLA.",
                claim_type="source_fact",
                evidence_ids=["ev_001"],
            )
        ]
    )
    fake_ledger = ClaimLedger(
        claims=[
            ClaimItem(
                claim_id="clm_001",
                text="Acme Cloud maintains a 99.95% uptime SLA.",
                claim_type="source_fact",
                evidence_ids=["ev_001"],
                support_status="supported",
                confidence=0.98,
                verification_notes="Directly stated in ev_001.",
            )
        ]
    )

    async def fake_generate_json(prompt, schema_class, thinking_level=None):
        if schema_class is ResearchPlan:
            return fake_plan
        if schema_class is CandidateClaimList:
            return fake_candidates
        if schema_class is ClaimLedger:
            return fake_ledger
        raise AssertionError(f"Unexpected schema: {schema_class}")

    trace_out = {}
    try:
        async with AsyncSessionLocal() as session:
            orchestrator = ResearchFlowOrchestrator(session)
            with (
                patch(
                    "app.crews.flow.LLMClient.generate_json",
                    new=AsyncMock(side_effect=fake_generate_json),
                ),
                patch(
                    "app.crews.flow.LLMClient.generate_text",
                    new=AsyncMock(return_value="Acme Cloud offers a 99.95% uptime SLA [clm_001]."),
                ),
                patch(
                    "app.crews.flow.LLMClient.generate_text_stream",
                    new=AsyncMock(return_value="Acme Cloud offers a 99.95% uptime SLA [clm_001]."),
                ),
                patch(
                    "app.services.hybrid_search.HybridSearchService.search_multi_queries",
                    new=AsyncMock(
                        return_value=[
                            {
                                "evidence_id": "ev_001",
                                "source_id": doc_id,
                                "source_title": "trace_doc.md",
                                "source_url": "",
                                "locator": "Section 1",
                                "passage": "Acme Cloud maintains a 99.95% uptime SLA and uses AES-256 encryption at rest.",
                                "retrieval_method": "hybrid",
                                "retrieval_score": 0.91,
                                "source_type": "internal_upload",
                            }
                        ]
                    ),
                ),
            ):
                from app.models.schemas import EvidenceItem

                # Provide real EvidenceItem instance for retrieval mock
                with patch(
                    "app.services.hybrid_search.HybridSearchService.search_multi_queries",
                    new=AsyncMock(
                        return_value=[
                            EvidenceItem(
                                evidence_id="ev_001",
                                source_id=doc_id,
                                source_title="trace_doc.md",
                                source_url="",
                                locator="Section 1",
                                passage="Acme Cloud maintains a 99.95% uptime SLA and uses AES-256 encryption at rest.",
                                retrieval_method="hybrid",
                                retrieval_score=0.91,
                                source_type="internal_upload",
                            )
                        ]
                    ),
                ):
                    report = await orchestrator.execute_run(
                        collection_id=col_id,
                        question="What is Acme Cloud's SLA?",
                        mode="brief",
                        trace_out=trace_out,
                    )

        stages = [s.stage for s in report.spans]
        assert stages == ["planning", "retrieval", "extract", "verify", "writing"]
        assert "tracer" in trace_out
        assert report.spans[1].attributes["evidence_count"] == 1
        assert report.spans[3].attributes["supported_count"] == 1
    finally:
        async with AsyncSessionLocal() as cleanup:
            ws = await cleanup.get(WorkspaceEntity, ws_id)
            if ws:
                await cleanup.delete(ws)
                await cleanup.commit()


@pytest.mark.asyncio
async def test_spans_api_endpoint_and_cascade_delete():
    await init_db()
    ws_id = f"ws_{uuid.uuid4().hex[:8]}"
    col_id = f"col_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:12]}"

    async with AsyncSessionLocal() as session:
        session.add(WorkspaceEntity(id=ws_id, name="Span API WS"))
        session.add(CollectionEntity(id=col_id, workspace_id=ws_id, name="Span API Col"))
        session.add(
            ResearchRunEntity(
                id=run_id,
                collection_id=col_id,
                question="Trace API test?",
                status="completed",
                report_json=json.dumps({"run_id": run_id}),
                metrics_json="{}",
            )
        )
        session.add(
            RunSpanEntity(
                id=f"spn_b_{uuid.uuid4().hex[:6]}",
                run_id=run_id,
                stage="verify",
                name="Verify",
                start_ms=200,
                end_ms=500,
                duration_ms=300,
                input_tokens=400,
                output_tokens=100,
                status="ok",
                attributes_json=json.dumps({"verified_claims_count": 3}),
            )
        )
        session.add(
            RunSpanEntity(
                id=f"spn_a_{uuid.uuid4().hex[:6]}",
                run_id=run_id,
                stage="planning",
                name="Plan",
                start_ms=0,
                end_ms=200,
                duration_ms=200,
                input_tokens=100,
                output_tokens=50,
                status="ok",
                attributes_json=json.dumps({"subquestions_count": 2}),
            )
        )
        await session.commit()

    client = TestClient(app)
    res_404 = client.get("/api/research/runs/run_missing_xyz/spans")
    assert res_404.status_code == 404

    res = client.get(f"/api/research/runs/{run_id}/spans")
    assert res.status_code == 200
    body = res.json()
    assert body["run_id"] == run_id
    assert [s["stage"] for s in body["spans"]] == ["planning", "verify"]
    assert body["spans"][0]["attributes"]["subquestions_count"] == 2

    del_res = client.delete(f"/api/research/runs/{run_id}")
    assert del_res.status_code == 200

    async with AsyncSessionLocal() as session:
        rem = await session.execute(select(RunSpanEntity).where(RunSpanEntity.run_id == run_id))
        assert rem.scalars().all() == []
        ws = await session.get(WorkspaceEntity, ws_id)
        if ws:
            await session.delete(ws)
            await session.commit()


def test_otlp_payload_and_header_sanitization():
    headers = parse_otlp_headers("Authorization=Bearer abc\r\n,X-Custom=123\x00")
    assert headers == {"Authorization": "Bearer abc", "X-Custom": "123"}

    spans = [
        RunSpan(
            span_id="spn_1",
            run_id="run_otlp",
            stage="planning",
            name="Query Strategy",
            start_ms=0,
            end_ms=250,
            duration_ms=250,
            input_tokens=120,
            output_tokens=40,
            estimated_cost_usd=0.0005,
            model="gemini-helium",
            status="ok",
            attributes={"subquestions_count": 2},
        )
    ]
    payload = build_otlp_payload("run_otlp", spans, 1_700_000_000_000_000_000, execution_mode="online")
    otlp_span = payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    assert len(otlp_span["traceId"]) == 32
    assert len(otlp_span["spanId"]) == 16
    assert otlp_span["status"] == {"code": 1}
    attr_keys = {a["key"] for a in otlp_span["attributes"]}
    assert "gen_ai.request.model" in attr_keys
    assert "gen_ai.usage.input_tokens" in attr_keys
    assert "research.attr.subquestions_count" in attr_keys


@pytest.mark.asyncio
async def test_otlp_export_noop_and_failure_safe():
    spans = [
        RunSpan(
            span_id="spn_1",
            run_id="run_noop",
            stage="planning",
            name="Plan",
            start_ms=0,
            end_ms=10,
            duration_ms=10,
        )
    ]
    assert await export_spans_otlp("run_noop", spans, 1_700_000_000_000_000_000, endpoint="") is False

    with patch("app.services.tracing.httpx.AsyncClient.post", new=AsyncMock(side_effect=OSError("down"))):
        ok = await export_spans_otlp(
            "run_noop",
            spans,
            1_700_000_000_000_000_000,
            endpoint="http://127.0.0.1:4318/v1/traces",
        )
        assert ok is False
