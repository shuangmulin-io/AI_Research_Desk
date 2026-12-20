import asyncio
import json
import uuid
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import fitz
import pytest
from fastapi.testclient import TestClient

from app.api.router import _active_run_tasks
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.crews.flow import LLMClient, ResearchFlowOrchestrator
from app.main import app
from app.models.entities import CollectionEntity, ResearchRunEntity, WorkspaceEntity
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
from app.services.ingestion import DocumentIngestionService
from app.services.web_search import WebSearchService


@pytest.mark.asyncio
async def test_list_and_delete_collection_runs():
    ws_id = f"ws_{uuid.uuid4().hex[:8]}"
    col_id = f"col_{uuid.uuid4().hex[:8]}"
    run_ok = f"run_ok_{uuid.uuid4().hex[:6]}"
    run_fail = f"run_fail_{uuid.uuid4().hex[:6]}"

    async with AsyncSessionLocal() as session:
        session.add(WorkspaceEntity(id=ws_id, name="Runs WS"))
        session.add(CollectionEntity(id=col_id, workspace_id=ws_id, name="Runs Col"))
        session.add(ResearchRunEntity(
            id=run_ok,
            collection_id=col_id,
            question="First completed question",
            status="completed",
            report_json=json.dumps({"run_id": run_ok, "answer_markdown": "Answer"}),
            metrics_json=json.dumps({"duration_ms": 1200, "input_tokens": 50}),
        ))
        session.add(ResearchRunEntity(
            id=run_fail,
            collection_id=col_id,
            question="Second failed question",
            status="failed",
            report_json=json.dumps({"error": "timeout"}),
            metrics_json="{}",
        ))
        await session.commit()

    client = TestClient(app)
    res = client.get(f"/api/collections/{col_id}/runs")
    assert res.status_code == 200
    items = res.json()
    ids = {r["id"] for r in items}
    assert {run_ok, run_fail}.issubset(ids)
    ok_item = next(r for r in items if r["id"] == run_ok)
    assert ok_item["metrics"]["duration_ms"] == 1200

    del_res = client.delete(f"/api/research/runs/{run_fail}")
    assert del_res.status_code == 200
    assert del_res.json()["deleted_run_id"] == run_fail

    res_after = client.get(f"/api/collections/{col_id}/runs")
    assert all(r["id"] != run_fail for r in res_after.json())


def test_online_model_setting_validation_and_persistence():
    client = TestClient(app)
    LLMClient._active_model = "cached-old-model"

    bad = client.post("/api/settings", json={"online_llm_model": "gemini-4-hydrogen; rm -rf /"})
    assert bad.status_code == 400

    good = client.post("/api/settings", json={"online_llm_model": "gemini-4-hydrogen"})
    assert good.status_code == 200
    assert settings.online_llm_model == "gemini-4-hydrogen"
    assert LLMClient._active_model is None
    assert "ONLINE_LLM_MODEL=gemini-4-hydrogen" in settings.env_file_path.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_research_mode_prompt_and_streaming_deltas():
    captured_writing_prompt = []
    emitted_events = []

    async def fake_generate_json(prompt, schema_class):
        if schema_class is ResearchPlan:
            return ResearchPlan(
                question="Compare A vs B",
                scope="Comparison",
                subquestions=[SubQuestion(id="sq_001", text="Compare A and B", search_queries=["a b"])],
            )
        if schema_class is CandidateClaimList:
            return CandidateClaimList(claims=[
                CandidateClaim(claim_id="clm_001", text="A is faster than B.", evidence_ids=["ev_001"])
            ])
        return ClaimLedger(claims=[
            ClaimItem(
                claim_id="clm_001",
                text="A is faster than B.",
                evidence_ids=["ev_001"],
                support_status="supported",
                confidence=0.95,
            )
        ])

    async def fake_stream(prompt, on_chunk=None):
        captured_writing_prompt.append(prompt)
        for chunk in ["# Comp", "arison\n", "A beats B [clm_001]."]:
            if on_chunk:
                on_chunk(chunk)
        return "# Comparison\nA beats B [clm_001]."

    ev = [EvidenceItem(
        evidence_id="ev_001", source_id="src_1", source_title="bench.md",
        locator="Sec 1", passage="Benchmark shows A is faster than B.", retrieval_method="hybrid",
    )]

    with patch.object(LLMClient, "generate_json", side_effect=fake_generate_json), \
         patch.object(LLMClient, "generate_text_stream", side_effect=fake_stream), \
         patch.object(HybridSearchService, "search_multi_queries", new=AsyncMock(return_value=ev)):
        async with AsyncSessionLocal() as session:
            report = await ResearchFlowOrchestrator(session).execute_run(
                collection_id="col_cmp",
                question="Compare A vs B",
                mode="comparison",
                event_callback=lambda et, data: emitted_events.append((et, data)),
                run_id="run_cmp_stream",
            )

    assert "COMPARISON" in captured_writing_prompt[0]
    assert "Side-by-Side Comparison" in captured_writing_prompt[0]
    assert "|" in captured_writing_prompt[0]
    from app.crews.flow import _build_mode_report_layout
    assert "# Executive Research Brief" not in _build_mode_report_layout("answer_only", "Q")
    deltas = [d["delta"] for et, d in emitted_events if et == "report_delta"]
    assert "".join(deltas) == "# Comparison\nA beats B [clm_001]."
    assert report.run_id == "run_cmp_stream"


@pytest.mark.asyncio
async def test_cancel_running_research_run():
    async def slow_task():
        await asyncio.sleep(30)

    run_id = f"run_cancel_{uuid.uuid4().hex[:6]}"
    task = asyncio.create_task(slow_task())
    _active_run_tasks[run_id] = task
    try:
        client = TestClient(app)
        res = client.post(f"/api/research/runs/{run_id}/cancel")
        assert res.status_code == 200
        assert res.json()["status"] == "cancelling"
        await asyncio.sleep(0.05)
        assert task.cancelled()
    finally:
        _active_run_tasks.pop(run_id, None)
        if not task.done():
            task.cancel()


def test_structure_aware_pdf_heading_and_docx_parsing(tmp_path: Path):
    # Synthetic PDF with large heading + smaller body text
    pdf_path = tmp_path / "structured.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Methodology Overview", fontsize=22)
    page.insert_text((72, 140), "We evaluated retrieval precision across fifty test documents.", fontsize=11)
    doc.save(str(pdf_path))
    doc.close()

    pdf_chunks, pdf_words = DocumentIngestionService.parse_and_chunk(pdf_path, "structured.pdf")
    assert len(pdf_chunks) >= 1
    assert pdf_words > 0
    assert any("Methodology Overview" in c.locator for c in pdf_chunks)
    assert pdf_chunks[0].metadata.get("heading") == "Methodology Overview"

    # Synthetic DOCX (zip + word/document.xml)
    docx_path = tmp_path / "sample.docx"
    document_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r><w:t>Executive Summary</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>This section summarizes the key research findings clearly.</w:t></w:r>
    </w:p>
  </w:body>
</w:document>"""
    with zipfile.ZipFile(docx_path, "w") as zf:
        zf.writestr("word/document.xml", document_xml)

    docx_chunks, docx_words = DocumentIngestionService.parse_and_chunk(docx_path, "sample.docx")
    assert len(docx_chunks) == 1
    assert docx_words == 8
    assert "Executive Summary" in docx_chunks[0].locator
    assert "key research findings" in docx_chunks[0].text


def test_ingest_url_ssrf_blocked_and_success_mocked():
    client = TestClient(app)
    ws_id = client.post("/api/workspaces", json={"name": "URL WS"}).json()["id"]
    col_id = client.post("/api/collections", json={"workspace_id": ws_id, "name": "URL Col"}).json()["id"]

    blocked = client.post(
        f"/api/collections/{col_id}/ingest-url",
        json={"url": "http://127.0.0.1:8000/api/health"},
    )
    assert blocked.status_code == 400

    sample_html = (
        "<html><head><title>Solar Storage Guide</title></head>"
        "<body><article><p>Grid-scale batteries store surplus solar energy for peak demand hours.</p></article></body></html>"
    )
    with patch.object(WebSearchService, "is_safe_public_url_async", new=AsyncMock(return_value=True)), \
         patch.object(WebSearchService, "_safe_fetch_html", new=AsyncMock(return_value=sample_html)), \
         patch.object(EmbeddingService, "get_embeddings_batch_async", new=AsyncMock(return_value=[[0.1] * 8])):
        ok = client.post(
            f"/api/collections/{col_id}/ingest-url",
            json={"url": "https://example.com/solar-storage"},
        )
        assert ok.status_code == 200
        assert ok.json()["filename"] == "Solar Storage Guide"
        assert ok.json()["chunk_count"] >= 1

        dup = client.post(
            f"/api/collections/{col_id}/ingest-url",
            json={"url": "https://example.com/solar-storage"},
        )
        assert dup.status_code == 409


def test_model_pricing_estimation():
    from app.crews.flow import estimate_token_cost

    assert estimate_token_cost("gemini-3.5-flash-lite", 1_000_000, 1_000_000) == 2.8
    assert estimate_token_cost("gemini-helium", 1_000_000, 1_000_000) == 9.0
    assert estimate_token_cost("gemini-4-hydrogen", 1_000_000, 1_000_000) == 9.0
    assert estimate_token_cost("gemini-4-neon", 1_000_000, 1_000_000) == 18.0
