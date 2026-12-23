import json
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from app.core.database import AsyncSessionLocal
from app.models.entities import ChunkEntity, CollectionEntity, DocumentEntity, WorkspaceEntity
from app.models.schemas import ClaimItem, EvidenceItem, FinalReport, RunMetrics
from app.services.embeddings import EmbeddingService
from app.services.hybrid_search import HybridSearchService
from evals.metrics import (
    aggregate_eval_summary,
    compare_against_baseline,
    compute_retrieval_metrics,
    render_markdown_scorecard,
    score_full_run_case,
)
from evals.run_eval import run_evaluation


def _ev(eid: str, title: str, locator: str, passage: str = "sample") -> EvidenceItem:
    return EvidenceItem(
        evidence_id=eid,
        source_id=title,
        source_title=title,
        locator=locator,
        passage=passage,
        retrieval_method="hybrid",
        source_type="internal_upload",
    )


def test_compute_retrieval_metrics_and_unanswerable():
    items = [
        _ev("ev_001", "other.md", "other.md > Section 'Intro'"),
        _ev("ev_002", "doc_a.md", "doc_a.md > Section 'Refund Policy'"),
        _ev("ev_003", "doc_b.md", "doc_b.md > Section 'Updated Refund'"),
    ]
    res = compute_retrieval_metrics(
        items,
        expected_sources=["doc_a.md", "doc_b.md"],
        expected_locators=["Refund Policy", "Updated Refund"],
        k=3,
    )
    assert res["recall_at_k"] == 1.0
    assert res["precision_at_k"] == round(2 / 3, 4)
    assert res["mrr"] == 0.5
    assert res["hit"] == 1.0

    # Unanswerable case returns None metrics
    empty = compute_retrieval_metrics(items, expected_sources=[], expected_locators=[], k=3)
    assert empty["recall_at_k"] is None
    assert empty["mrr"] is None


def test_score_full_run_case_aggregate_and_baseline_diff():
    conflict_case = {
        "id": "conf_1",
        "category": "contradiction",
        "question": "Refund window?",
        "expected_sources": ["spec.md", "update.md"],
        "expected_locators": [],
        "expected_facts": ["30-day", "14-day"],
        "expects_conflict": True,
        "is_unanswerable": False,
        "forbidden_terms": [],
    }
    conflict_report = FinalReport(
        run_id="r1",
        question="Refund window?",
        scope="Refunds",
        answer_markdown="Old spec says 30-day [clm_001], Q3 update says 14-day [clm_002].",
        claims=[
            ClaimItem(
                claim_id="clm_001",
                text="30-day refund",
                evidence_ids=["ev_001"],
                conflicting_evidence_ids=["ev_002"],
                support_status="partially_supported",
                confidence=0.9,
            ),
            ClaimItem(
                claim_id="clm_002",
                text="14-day refund",
                evidence_ids=["ev_002"],
                support_status="supported",
                confidence=0.95,
            ),
        ],
        evidence_packets=[
            _ev("ev_001", "spec.md", "spec.md > Refund"),
            _ev("ev_002", "update.md", "update.md > Refund"),
        ],
        metrics=RunMetrics(duration_ms=1200, input_tokens=500, output_tokens=200, estimated_cost_usd=0.01),
    )

    gap_case = {
        "id": "gap_1",
        "category": "unanswerable",
        "question": "HIPAA cert?",
        "expected_sources": [],
        "expected_locators": [],
        "expected_facts": [],
        "expects_conflict": False,
        "is_unanswerable": True,
        "forbidden_terms": ["HIPAA certified"],
    }
    gap_report = FinalReport(
        run_id="r2",
        question="HIPAA cert?",
        scope="Compliance",
        answer_markdown="The indexed documents do not contain HIPAA certification details.",
        claims=[],
        gap_audit_summary="Investigation Gap Audit: no evidence found.",
        evidence_packets=[],
        metrics=RunMetrics(duration_ms=800, input_tokens=300, output_tokens=100, estimated_cost_usd=0.005),
    )

    leak_case = {
        "id": "fact_1",
        "category": "factual",
        "question": "Rate limit?",
        "expected_sources": ["ops.md"],
        "expected_locators": [],
        "expected_facts": ["12,000"],
        "expects_conflict": False,
        "is_unanswerable": False,
        "forbidden_terms": [],
    }
    leak_report = FinalReport(
        run_id="r3",
        question="Rate limit?",
        scope="Ops",
        answer_markdown="Rate limit is 12,000 req/s [clm_001] [ev_001] [clm_999].",
        claims=[
            ClaimItem(
                claim_id="clm_001",
                text="12,000 req/s",
                evidence_ids=["ev_001"],
                support_status="supported",
                confidence=0.95,
            )
        ],
        evidence_packets=[_ev("ev_001", "ops.md", "ops.md > Limits")],
        metrics=RunMetrics(duration_ms=900, input_tokens=200, output_tokens=80, estimated_cost_usd=0.004),
    )

    rows = [
        score_full_run_case(conflict_case, conflict_report, k=5),
        score_full_run_case(gap_case, gap_report, k=5),
        score_full_run_case(leak_case, leak_report, k=5),
    ]
    assert rows[0]["conflict_detected"] is True
    assert rows[0]["fact_coverage"] == 1.0
    assert rows[1]["refusal_passed"] is True
    assert rows[2]["raw_evidence_leak_count"] == 1
    assert rows[2]["citation_valid_rate"] == 0.5

    summary = aggregate_eval_summary(rows, mode="full", metadata={"provider": "test"})
    assert summary["contradiction_f1"] == 1.0
    assert summary["refusal_accuracy"] == 1.0
    assert summary["raw_evidence_leak_total"] == 1
    assert summary["mean_fact_coverage"] == 1.0

    # Baseline regression detection
    baseline = dict(summary, mean_recall_at_k=1.0, mean_fact_coverage=1.0)
    worse = dict(summary, mean_recall_at_k=0.75, mean_fact_coverage=1.0)
    diff = compare_against_baseline(worse, baseline, tolerance=0.05)
    assert diff["passed"] is False
    assert diff["regressions"][0]["metric"] == "mean_recall_at_k"

    md = render_markdown_scorecard({"mode": "full", "timestamp": "t", "top_k": 5, "case_count": 3, "summary": summary, "cases": rows, "baseline_diff": diff})
    assert "Summary Metrics" in md
    assert "Baseline Comparison" in md


@pytest.mark.asyncio
async def test_hybrid_search_strategies_are_supported():
    ws_id = f"ws_{uuid.uuid4().hex[:8]}"
    col_id = f"col_{uuid.uuid4().hex[:8]}"
    doc_id = f"doc_{uuid.uuid4().hex[:8]}"
    async with AsyncSessionLocal() as session:
        session.add(WorkspaceEntity(id=ws_id, name="Strat WS"))
        session.add(CollectionEntity(id=col_id, workspace_id=ws_id, name="Strat Col"))
        session.add(
            DocumentEntity(
                id=doc_id,
                collection_id=col_id,
                filename="api.md",
                content_hash=f"hash_{uuid.uuid4().hex}",
                word_count=20,
                chunk_count=2,
            )
        )
        session.add(
            ChunkEntity(
                id=f"{doc_id}_chk_000",
                document_id=doc_id,
                collection_id=col_id,
                chunk_index=0,
                locator="api.md > Rate Limits",
                text="Default API rate limit is 12,000 requests per second.",
                metadata_json=json.dumps({"embedding": [1.0, 0.0, 0.0, 0.0]}),
            )
        )
        session.add(
            ChunkEntity(
                id=f"{doc_id}_chk_001",
                document_id=doc_id,
                collection_id=col_id,
                chunk_index=1,
                locator="api.md > Regions",
                text="Data residency regions include US-East and EU-Frankfurt.",
                metadata_json=json.dumps({"embedding": [0.0, 1.0, 0.0, 0.0]}),
            )
        )
        await session.commit()

        mock_embed = AsyncMock(return_value=[[1.0, 0.0, 0.0, 0.0]])
        with patch.object(EmbeddingService, "get_embeddings_batch_async", mock_embed):
            bm25_res = await HybridSearchService.search_multi_queries(
                session, col_id, ["rate limit 12,000"], top_k=2, strategy="bm25"
            )
            assert bm25_res[0].retrieval_method == "bm25"
            assert "12,000" in bm25_res[0].passage

            vec_res = await HybridSearchService.search_multi_queries(
                session, col_id, ["api throughput"], top_k=2, strategy="vector"
            )
            assert vec_res[0].retrieval_method == "vector"
            assert "12,000" in vec_res[0].passage

            hyb_res = await HybridSearchService.search_multi_queries(
                session, col_id, ["rate limit"], top_k=2, strategy="hybrid"
            )
            assert hyb_res[0].retrieval_method == "hybrid"

        with pytest.raises(ValueError, match="Unsupported retrieval strategy"):
            await HybridSearchService.search_multi_queries(
                session, col_id, ["rate limit"], strategy="invalid"  # type: ignore[arg-type]
            )


@pytest.mark.asyncio
async def test_eval_runner_retrieval_smoke_on_golden_dataset(tmp_path: Path):
    report = await run_evaluation(
        mode="retrieval",
        provider="offline",
        strategies=("bm25", "vector", "hybrid"),
        top_k=5,
        output_dir=tmp_path,
        force_local_fallback_embeddings=True,
    )
    assert report["case_count"] == 12
    assert set(report["strategies"].keys()) == {"bm25", "vector", "hybrid"}
    assert report["strategies"]["bm25"]["summary"]["mean_recall_at_k"] > 0.5
    assert Path(report["output_files"]["json"]).exists()
    assert Path(report["output_files"]["markdown"]).exists()
