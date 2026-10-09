import pytest
from app.models.schemas import (
    ResearchPlan, SubQuestion, EvidencePacket, EvidenceItem,
    ClaimLedger, ClaimItem, FinalReport, RunMetrics
)

def test_schemas_instantiation():
    plan = ResearchPlan(
        question="What is the architecture?",
        scope="Core MVP",
        subquestions=[
            SubQuestion(
                id="sq_001",
                text="What are the agent roles?",
                evidence_needed=["role list"],
                search_queries=["agent roles"]
            )
        ]
    )
    assert plan.question == "What is the architecture?"
    assert len(plan.subquestions) == 1

    ev_item = EvidenceItem(
        evidence_id="ev_001",
        source_id="src_001",
        source_title="PRD.md",
        locator="Section 9",
        passage="Crew A: Planning, Crew B: Retrieval",
        retrieval_method="hybrid",
        retrieval_score=0.95
    )
    assert ev_item.source_type == "internal_upload"

    claim = ClaimItem(
        claim_id="clm_001",
        text="Planning crew decomposes questions.",
        claim_type="source_fact",
        evidence_ids=["ev_001"],
        support_status="supported",
        confidence=0.98
    )
    assert claim.support_status == "supported"

    report = FinalReport(
        run_id="run_123",
        question="What is the architecture?",
        answer_markdown="# Architecture\nMulti-crew setup [clm_001].",
        claims=[claim],
        metrics=RunMetrics(duration_ms=1200, input_tokens=400, output_tokens=150)
    )
    assert report.run_id == "run_123"
