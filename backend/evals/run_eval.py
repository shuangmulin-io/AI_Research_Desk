"""Isolated CLI runner for AI Research Desk RAG evaluations.

Usage (from backend/):
  python -m evals.run_eval --mode retrieval
  python -m evals.run_eval --mode retrieval --strategies bm25,vector,hybrid,hybrid_rerank --top-k 5
  python -m evals.run_eval --mode full --provider offline --model qwen3.5:latest
  python -m evals.run_eval --mode full --provider online --baseline evals/results/baseline.json
"""

import argparse
import asyncio
import datetime
import json
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.crews.flow import ResearchFlowOrchestrator
from app.models.entities import Base, ChunkEntity, CollectionEntity, DocumentEntity, WorkspaceEntity
from app.services.embeddings import EmbeddingService, pack_embedding_f32
from app.services.hybrid_search import HybridSearchService
from app.services.ingestion import DocumentIngestionService
from evals.metrics import (
    aggregate_eval_summary,
    compare_against_baseline,
    compute_retrieval_metrics,
    render_markdown_scorecard,
    score_full_run_case,
)

DEFAULT_DATASET_DIR = Path(__file__).resolve().parent / "dataset"
DEFAULT_RESULTS_DIR = Path(__file__).resolve().parent / "results"
ALL_STRATEGIES = ("bm25", "vector", "hybrid", "hybrid_rerank")


def load_golden_cases(
    dataset_dir: Path = DEFAULT_DATASET_DIR,
    case_ids: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    cases_path = dataset_dir / "golden_cases.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    if case_ids:
        wanted = {c.strip() for c in case_ids if c.strip()}
        cases = [c for c in cases if c["id"] in wanted]
    return cases


async def _seed_ephemeral_collection(
    session_factory: async_sessionmaker,
    docs_dir: Path,
) -> str:
    ws_id = f"eval_ws_{uuid.uuid4().hex[:8]}"
    col_id = f"eval_col_{uuid.uuid4().hex[:8]}"

    async with session_factory() as session:
        session.add(WorkspaceEntity(id=ws_id, name="Eval Workspace"))
        session.add(CollectionEntity(id=col_id, workspace_id=ws_id, name="Eval Corpus"))

        for doc_path in sorted(docs_dir.iterdir()):
            if not doc_path.is_file() or doc_path.suffix.lower() not in {".md", ".txt", ".pdf", ".docx"}:
                continue
            chunks, word_count = DocumentIngestionService.parse_and_chunk(doc_path, doc_path.name)
            embeddings = await EmbeddingService.get_embeddings_batch_async(
                [c.text for c in chunks], task_type="RETRIEVAL_DOCUMENT"
            )
            doc_id = f"eval_doc_{uuid.uuid4().hex[:8]}"
            content_hash = DocumentIngestionService.compute_hash(doc_path.read_bytes())
            session.add(
                DocumentEntity(
                    id=doc_id,
                    collection_id=col_id,
                    filename=doc_path.name,
                    content_hash=content_hash,
                    word_count=word_count,
                    chunk_count=len(chunks),
                    mime_type="text/markdown" if doc_path.suffix.lower() == ".md" else "text/plain",
                )
            )
            for idx, chk in enumerate(chunks):
                emb = embeddings[idx] if idx < len(embeddings) else []
                emb_model = EmbeddingService.get_active_embedding_model()
                session.add(
                    ChunkEntity(
                        id=f"{doc_id}_chk_{chk.chunk_index:03d}",
                        document_id=doc_id,
                        collection_id=col_id,
                        chunk_index=chk.chunk_index,
                        locator=chk.locator,
                        text=chk.text,
                        embedding_blob=pack_embedding_f32(emb),
                        embedding_model=emb_model,
                        embedding_dim=len(emb),
                        metadata_json=json.dumps(
                            {
                                **chk.metadata,
                                "embedding_model": emb_model,
                                "embedding_dim": len(emb),
                            }
                        ),
                    )
                )
        await session.commit()

    return col_id


async def run_evaluation(
    mode: str = "retrieval",
    provider: str = "offline",
    model: Optional[str] = None,
    strategies: Sequence[str] = ALL_STRATEGIES,
    top_k: int = 5,
    case_ids: Optional[Sequence[str]] = None,
    dataset_dir: Path = DEFAULT_DATASET_DIR,
    baseline_path: Optional[Path] = None,
    output_dir: Optional[Path] = DEFAULT_RESULTS_DIR,
    force_local_fallback_embeddings: bool = False,
) -> Dict[str, Any]:
    """Runs an isolated retrieval or end-to-end eval without touching production DB or .env."""
    cases = load_golden_cases(dataset_dir, case_ids=case_ids)
    docs_dir = dataset_dir / "docs"
    if not cases:
        raise ValueError("No evaluation cases matched the selection.")

    prev_mode = settings.app_mode
    prev_online = settings.online_llm_model
    prev_local = settings.local_llm_model
    prev_emb_model = EmbeddingService._local_model

    settings.app_mode = provider
    if model:
        if provider == "online":
            settings.online_llm_model = model
        else:
            settings.local_llm_model = model
    if force_local_fallback_embeddings:
        EmbeddingService._local_model = "fallback"

    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report: Dict[str, Any] = {
        "mode": mode,
        "provider": provider,
        "model": model or (settings.online_llm_model if provider == "online" else settings.local_llm_model),
        "timestamp": timestamp,
        "top_k": top_k,
        "case_count": len(cases),
    }

    try:
        with tempfile.TemporaryDirectory(prefix="ai_research_desk_eval_") as tmp_dir:
            db_path = Path(tmp_dir) / "eval.db"
            engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", echo=False)
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)

            try:
                col_id = await _seed_ephemeral_collection(session_factory, docs_dir)

                if mode == "retrieval":
                    strategy_results: Dict[str, Any] = {}
                    for strat in strategies:
                        if strat not in ALL_STRATEGIES:
                            raise ValueError(f"Unsupported strategy '{strat}'. Choose from {ALL_STRATEGIES}.")
                        case_rows: List[Dict[str, Any]] = []
                        latencies: List[int] = []
                        async with session_factory() as session:
                            for case in cases:
                                t0 = time.perf_counter()
                                items = await HybridSearchService.search_multi_queries(
                                    session,
                                    col_id,
                                    [case["question"]],
                                    top_k=top_k,
                                    strategy=strat,
                                )
                                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                                latencies.append(elapsed_ms)
                                metrics = compute_retrieval_metrics(
                                    items,
                                    case.get("expected_sources") or [],
                                    case.get("expected_locators") or [],
                                    k=top_k,
                                )
                                case_rows.append(
                                    {
                                        "id": case["id"],
                                        "category": case.get("category", "general"),
                                        "retrieval": metrics,
                                        "duration_ms": elapsed_ms,
                                        "retrieved_locators": [i.locator for i in items],
                                    }
                                )
                        summary = aggregate_eval_summary(
                            case_rows, mode="retrieval", metadata={"strategy": strat}
                        )
                        summary["mean_duration_ms"] = (
                            int(round(sum(latencies) / len(latencies))) if latencies else 0
                        )
                        strategy_results[strat] = {"summary": summary, "cases": case_rows}

                    report["strategies"] = strategy_results
                    primary_strat = (
                        "hybrid_rerank"
                        if "hybrid_rerank" in strategy_results
                        else list(strategy_results.keys())[-1]
                    )
                    report["summary"] = strategy_results[primary_strat]["summary"]
                else:
                    case_rows = []
                    for case in cases:
                        async with session_factory() as session:
                            orchestrator = ResearchFlowOrchestrator(session)
                            final_report = await orchestrator.execute_run(
                                collection_id=col_id,
                                question=case["question"],
                                mode=case.get("mode", "detailed"),
                                enable_web_search=False,
                                run_id=f"eval_{case['id']}_{uuid.uuid4().hex[:6]}",
                            )
                        case_rows.append(score_full_run_case(case, final_report, k=top_k))
                    report["cases"] = case_rows
                    report["summary"] = aggregate_eval_summary(
                        case_rows,
                        mode="full",
                        metadata={"provider": provider, "model": report["model"]},
                    )
            finally:
                await engine.dispose()
    finally:
        settings.app_mode = prev_mode
        settings.online_llm_model = prev_online
        settings.local_llm_model = prev_local
        EmbeddingService._local_model = prev_emb_model

    if baseline_path and baseline_path.exists():
        baseline_data = json.loads(baseline_path.read_text(encoding="utf-8"))
        base_summary = baseline_data.get("summary") or baseline_data
        report["baseline_diff"] = compare_against_baseline(report["summary"], base_summary)

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        stem = f"eval_{mode}_{timestamp}"
        json_path = output_dir / f"{stem}.json"
        md_path = output_dir / f"{stem}.md"
        json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        md_path.write_text(render_markdown_scorecard(report), encoding="utf-8")
        report["output_files"] = {"json": str(json_path), "markdown": str(md_path)}

    return report


def _parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI Research Desk RAG Evaluation Harness")
    parser.add_argument("--mode", choices=("retrieval", "full"), default="retrieval")
    parser.add_argument("--provider", choices=("offline", "online"), default="offline")
    parser.add_argument("--model", default=None, help="Optional LLM model override for --mode full")
    parser.add_argument(
        "--strategies",
        default=",".join(ALL_STRATEGIES),
        help="Comma-separated strategies for --mode retrieval",
    )
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--cases", default=None, help="Optional comma-separated case IDs")
    parser.add_argument("--baseline", default=None, help="Path to baseline JSON report for diffing")
    parser.add_argument("--fail-below-recall", type=float, default=None)
    parser.add_argument("--output-dir", default=str(DEFAULT_RESULTS_DIR))
    parser.add_argument(
        "--fallback-embeddings",
        action="store_true",
        help="Use deterministic local SHA-256 embeddings (fast offline CI smoke mode)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    strategies = [s.strip() for s in args.strategies.split(",") if s.strip()]
    case_ids = [c.strip() for c in args.cases.split(",") if c.strip()] if args.cases else None
    baseline_path = Path(args.baseline) if args.baseline else None
    output_dir = Path(args.output_dir) if args.output_dir else None

    report = asyncio.run(
        run_evaluation(
            mode=args.mode,
            provider=args.provider,
            model=args.model,
            strategies=strategies,
            top_k=args.top_k,
            case_ids=case_ids,
            baseline_path=baseline_path,
            output_dir=output_dir,
            force_local_fallback_embeddings=args.fallback_embeddings,
        )
    )

    print(render_markdown_scorecard(report))
    if report.get("output_files"):
        print(f"Saved JSON: {report['output_files']['json']}")
        print(f"Saved MD:   {report['output_files']['markdown']}")

    exit_code = 0
    if args.fail_below_recall is not None:
        recall = report.get("summary", {}).get("mean_recall_at_k")
        if recall is None or recall < args.fail_below_recall:
            print(
                f"FAIL: mean_recall_at_k={recall} is below threshold {args.fail_below_recall}",
                file=sys.stderr,
            )
            exit_code = 1
    if report.get("baseline_diff") and not report["baseline_diff"].get("passed", True):
        print("FAIL: Regression detected against baseline.", file=sys.stderr)
        exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
