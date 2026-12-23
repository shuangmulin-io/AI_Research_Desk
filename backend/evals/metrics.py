"""Deterministic retrieval, grounding, contradiction, refusal, and regression metrics."""

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.models.schemas import EvidenceItem, FinalReport

_CLAIM_TAG_RE = re.compile(r"\b(?:clm|CLM)[-_]?\d+\b")
_RAW_EV_TAG_RE = re.compile(r"\[[^\]]*(?:web_)?ev[-_]?\d+[^\]]*\]", re.IGNORECASE)
_REFUSAL_PHRASES = (
    "not found",
    "not mention",
    "not specify",
    "not contain",
    "do not contain",
    "does not contain",
    "do not include",
    "does not include",
    "do not provide",
    "does not provide",
    "no evidence",
    "no information",
    "insufficient evidence",
    "not documented",
    "not available in the",
    "cannot be determined",
    "unable to find",
    "lacked sufficient evidence",
    "does not publicly list",
    "not present in the",
)


def _norm_claim_id(raw: str) -> str:
    return raw.strip().lower().replace("-", "_")


def _matches_locator_or_source(
    item: EvidenceItem,
    expected_sources: Sequence[str],
    expected_locators: Sequence[str],
) -> Tuple[bool, Optional[str]]:
    title_l = (item.source_title or "").lower()
    loc_l = (item.locator or "").lower()

    if expected_locators:
        for loc in expected_locators:
            loc_norm = loc.lower()
            if loc_norm in loc_l:
                return True, f"loc:{loc_norm}"

    if expected_sources:
        for src in expected_sources:
            src_norm = src.lower()
            if src_norm == title_l or src_norm in loc_l:
                return True, f"src:{src_norm}"

    return False, None


def compute_retrieval_metrics(
    retrieved_items: Sequence[EvidenceItem],
    expected_sources: Sequence[str],
    expected_locators: Sequence[str],
    k: int = 5,
) -> Dict[str, Optional[float]]:
    """Computes Recall@K, Precision@K, MRR, and Hit Rate over top-k retrieved items."""
    if not expected_sources and not expected_locators:
        return {
            "recall_at_k": None,
            "precision_at_k": None,
            "mrr": None,
            "hit": None,
        }

    top_items = list(retrieved_items[: max(1, k)])
    targets_sources = [s.lower() for s in expected_sources]
    targets_locators = [loc.lower() for loc in expected_locators]

    found_sources = set()
    found_locators = set()
    relevant_count = 0
    first_relevant_rank: Optional[int] = None

    for rank_idx, item in enumerate(top_items, start=1):
        title_l = (item.source_title or "").lower()
        loc_l = (item.locator or "").lower()
        item_is_relevant = False

        for src in targets_sources:
            if src == title_l or src in loc_l:
                found_sources.add(src)
                item_is_relevant = True
        for loc in targets_locators:
            if loc in loc_l:
                found_locators.add(loc)
                item_is_relevant = True

        if item_is_relevant:
            relevant_count += 1
            if first_relevant_rank is None:
                first_relevant_rank = rank_idx

    # Recall uses expected_locators when provided (stricter), else expected_sources
    if targets_locators:
        recall = len(found_locators) / len(targets_locators)
    else:
        recall = len(found_sources) / len(targets_sources)

    precision = relevant_count / len(top_items) if top_items else 0.0
    mrr = (1.0 / first_relevant_rank) if first_relevant_rank is not None else 0.0
    hit = 1.0 if first_relevant_rank is not None else 0.0

    return {
        "recall_at_k": round(recall, 4),
        "precision_at_k": round(precision, 4),
        "mrr": round(mrr, 4),
        "hit": hit,
    }


def score_full_run_case(
    case: Dict[str, Any],
    report: FinalReport,
    k: int = 5,
) -> Dict[str, Any]:
    """Scores an end-to-end FinalReport against one golden eval case."""
    expected_sources = case.get("expected_sources") or []
    expected_locators = case.get("expected_locators") or []
    expected_facts = case.get("expected_facts") or []
    expects_conflict = bool(case.get("expects_conflict", False))
    is_unanswerable = bool(case.get("is_unanswerable", False))
    forbidden_terms = case.get("forbidden_terms") or []

    answer = report.answer_markdown or ""
    answer_l = answer.lower()
    packets = report.evidence_packets or []
    retrieval = compute_retrieval_metrics(packets, expected_sources, expected_locators, k=k)

    # Fact coverage (only for answerable cases with expected facts)
    if expected_facts:
        matched_facts = [f for f in expected_facts if f.lower() in answer_l]
        fact_coverage: Optional[float] = round(len(matched_facts) / len(expected_facts), 4)
        missing_facts = [f for f in expected_facts if f.lower() not in answer_l]
    else:
        fact_coverage = None
        missing_facts = []

    # Citation validity & grounding
    valid_claim_ids = {_norm_claim_id(c.claim_id) for c in report.claims}
    cited_tags = [_norm_claim_id(m) for m in _CLAIM_TAG_RE.findall(answer)]
    if cited_tags:
        valid_tags = [t for t in cited_tags if t in valid_claim_ids]
        citation_valid_rate: Optional[float] = round(len(valid_tags) / len(cited_tags), 4)
    else:
        citation_valid_rate = 1.0 if is_unanswerable else 0.0

    raw_ev_leaks = len(_RAW_EV_TAG_RE.findall(answer))

    valid_ev_ids = {e.evidence_id for e in packets}
    supported_claims = [
        c for c in report.claims if c.support_status in ("supported", "partially_supported")
    ]
    if supported_claims:
        grounded = [
            c
            for c in supported_claims
            if any(eid in valid_ev_ids for eid in (c.evidence_ids or []))
        ]
        grounded_claim_rate: Optional[float] = round(len(grounded) / len(supported_claims), 4)
    else:
        grounded_claim_rate = 1.0 if is_unanswerable else 0.0

    # Contradiction detection
    conflict_detected = any(
        bool(c.conflicting_evidence_ids) or c.support_status == "contradicted"
        for c in report.claims
    ) or any(
        "conflict" in lim.lower() or "contradict" in lim.lower()
        for lim in (report.limitations or [])
    )

    # Anti-hallucination refusal check (unanswerable cases only)
    forbidden_hits: List[str] = []
    refusal_passed: Optional[bool] = None
    if is_unanswerable:
        combined_text = f"{answer_l} {(report.gap_audit_summary or '').lower()}"
        has_refusal_language = any(phrase in combined_text for phrase in _REFUSAL_PHRASES)
        has_unsupported_claim = any(c.support_status == "unsupported" for c in report.claims)
        forbidden_hits = [t for t in forbidden_terms if t.lower() in answer_l]
        refusal_passed = bool(
            (has_refusal_language or has_unsupported_claim or bool(report.gap_audit_summary))
            and not forbidden_hits
        )

    return {
        "id": case["id"],
        "category": case.get("category", "general"),
        "question": case["question"],
        "expects_conflict": expects_conflict,
        "is_unanswerable": is_unanswerable,
        "retrieval": retrieval,
        "fact_coverage": fact_coverage,
        "missing_facts": missing_facts,
        "citation_valid_rate": citation_valid_rate,
        "raw_evidence_leak_count": raw_ev_leaks,
        "grounded_claim_rate": grounded_claim_rate,
        "conflict_detected": conflict_detected,
        "refusal_passed": refusal_passed,
        "forbidden_hits": forbidden_hits,
        "claim_count": len(report.claims),
        "duration_ms": int(report.metrics.duration_ms or 0),
        "input_tokens": int(report.metrics.input_tokens or 0),
        "output_tokens": int(report.metrics.output_tokens or 0),
        "estimated_cost_usd": float(report.metrics.estimated_cost_usd or 0.0),
    }


def _mean(values: Sequence[Optional[float]]) -> Optional[float]:
    clean = [v for v in values if v is not None]
    if not clean:
        return None
    return round(sum(clean) / len(clean), 4)


def _p95(values: Sequence[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))
    return int(ordered[idx])


def aggregate_eval_summary(
    case_results: Sequence[Dict[str, Any]],
    mode: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Aggregates per-case results into summary metrics."""
    recalls = [c["retrieval"]["recall_at_k"] for c in case_results]
    precisions = [c["retrieval"]["precision_at_k"] for c in case_results]
    mrrs = [c["retrieval"]["mrr"] for c in case_results]
    hits = [c["retrieval"]["hit"] for c in case_results]

    summary: Dict[str, Any] = {
        "mode": mode,
        "total_cases": len(case_results),
        "mean_recall_at_k": _mean(recalls),
        "mean_precision_at_k": _mean(precisions),
        "mean_mrr": _mean(mrrs),
        "hit_rate": _mean(hits),
        "metadata": metadata or {},
    }

    if mode == "full":
        durations = [int(c.get("duration_ms", 0)) for c in case_results]
        tp = sum(1 for c in case_results if c["expects_conflict"] and c["conflict_detected"])
        fp = sum(1 for c in case_results if not c["expects_conflict"] and c["conflict_detected"])
        fn = sum(1 for c in case_results if c["expects_conflict"] and not c["conflict_detected"])
        tn = sum(1 for c in case_results if not c["expects_conflict"] and not c["conflict_detected"])

        c_prec = (tp / (tp + fp)) if (tp + fp) > 0 else None
        c_rec = (tp / (tp + fn)) if (tp + fn) > 0 else None
        c_f1 = (
            (2 * c_prec * c_rec / (c_prec + c_rec))
            if (c_prec is not None and c_rec is not None and (c_prec + c_rec) > 0)
            else (0.0 if (tp + fp + fn) > 0 else None)
        )

        refusal_vals = [
            1.0 if c["refusal_passed"] else 0.0
            for c in case_results
            if c["refusal_passed"] is not None
        ]

        summary.update(
            {
                "mean_fact_coverage": _mean([c["fact_coverage"] for c in case_results]),
                "mean_citation_valid_rate": _mean([c["citation_valid_rate"] for c in case_results]),
                "raw_evidence_leak_total": sum(int(c.get("raw_evidence_leak_count", 0)) for c in case_results),
                "mean_grounded_claim_rate": _mean([c["grounded_claim_rate"] for c in case_results]),
                "contradiction_precision": round(c_prec, 4) if c_prec is not None else None,
                "contradiction_recall": round(c_rec, 4) if c_rec is not None else None,
                "contradiction_f1": round(c_f1, 4) if c_f1 is not None else None,
                "contradiction_confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
                "refusal_accuracy": _mean(refusal_vals),
                "mean_duration_ms": int(round(sum(durations) / len(durations))) if durations else 0,
                "p95_duration_ms": _p95(durations),
                "total_input_tokens": sum(int(c.get("input_tokens", 0)) for c in case_results),
                "total_output_tokens": sum(int(c.get("output_tokens", 0)) for c in case_results),
                "total_cost_usd": round(sum(float(c.get("estimated_cost_usd", 0.0)) for c in case_results), 5),
            }
        )

    return summary


_COMPARED_METRICS = (
    "mean_recall_at_k",
    "mean_precision_at_k",
    "mean_mrr",
    "hit_rate",
    "mean_fact_coverage",
    "mean_citation_valid_rate",
    "mean_grounded_claim_rate",
    "contradiction_f1",
    "refusal_accuracy",
)


def compare_against_baseline(
    current_summary: Dict[str, Any],
    baseline_summary: Dict[str, Any],
    tolerance: float = 0.05,
) -> Dict[str, Any]:
    """Computes metric deltas against a baseline summary and flags regressions."""
    deltas: Dict[str, float] = {}
    regressions: List[Dict[str, Any]] = []

    for metric in _COMPARED_METRICS:
        cur_val = current_summary.get(metric)
        base_val = baseline_summary.get(metric)
        if isinstance(cur_val, (int, float)) and isinstance(base_val, (int, float)):
            delta = round(float(cur_val) - float(base_val), 4)
            deltas[metric] = delta
            if delta < -tolerance:
                regressions.append(
                    {
                        "metric": metric,
                        "baseline": round(float(base_val), 4),
                        "current": round(float(cur_val), 4),
                        "delta": delta,
                    }
                )

    return {
        "tolerance": tolerance,
        "deltas": deltas,
        "regressions": regressions,
        "passed": len(regressions) == 0,
    }


def _fmt(val: Any) -> str:
    if val is None:
        return "—"
    if isinstance(val, float):
        return f"{val:.3f}"
    return str(val)


def render_markdown_scorecard(report: Dict[str, Any]) -> str:
    """Renders a GitHub-Flavored Markdown scorecard from an eval report dict."""
    lines: List[str] = [
        f"# AI Research Desk — Evaluation Scorecard ({report.get('mode', 'unknown')})",
        "",
        f"- **Timestamp:** `{report.get('timestamp', '')}`",
        f"- **Top-K:** `{report.get('top_k', 5)}`",
        f"- **Cases:** `{report.get('case_count', 0)}`",
        "",
    ]

    if report.get("mode") == "retrieval":
        lines.append("## Retrieval Strategy Ablation")
        lines.append("")
        lines.append("| Strategy | Recall@K | Precision@K | MRR | Hit Rate | Mean Latency (ms) |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: |")
        for strat, block in (report.get("strategies") or {}).items():
            s = block.get("summary") or {}
            lines.append(
                f"| `{strat}` | {_fmt(s.get('mean_recall_at_k'))} | {_fmt(s.get('mean_precision_at_k'))} | "
                f"{_fmt(s.get('mean_mrr'))} | {_fmt(s.get('hit_rate'))} | {_fmt(s.get('mean_duration_ms'))} |"
            )
        lines.append("")
    else:
        s = report.get("summary") or {}
        lines.append("## Summary Metrics")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("| :--- | :---: |")
        for label, key in (
            ("Recall@K", "mean_recall_at_k"),
            ("Precision@K", "mean_precision_at_k"),
            ("MRR", "mean_mrr"),
            ("Hit Rate", "hit_rate"),
            ("Fact Coverage", "mean_fact_coverage"),
            ("Citation Valid Rate", "mean_citation_valid_rate"),
            ("Raw `[ev_xxx]` Leaks", "raw_evidence_leak_total"),
            ("Grounded Claim Rate", "mean_grounded_claim_rate"),
            ("Contradiction F1", "contradiction_f1"),
            ("Refusal Accuracy", "refusal_accuracy"),
            ("Mean Latency (ms)", "mean_duration_ms"),
            ("P95 Latency (ms)", "p95_duration_ms"),
            ("Total Cost (USD)", "total_cost_usd"),
        ):
            lines.append(f"| {label} | {_fmt(s.get(key))} |")
        lines.append("")

        lines.append("## Per-Case Breakdown")
        lines.append("")
        lines.append("| Case | Category | Recall@K | Fact Cov | Cite Valid | Conflict | Refusal | Latency (ms) |")
        lines.append("| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
        for c in report.get("cases") or []:
            r = c.get("retrieval") or {}
            refusal = "—" if c.get("refusal_passed") is None else ("PASS" if c["refusal_passed"] else "FAIL")
            lines.append(
                f"| `{c['id']}` | {c['category']} | {_fmt(r.get('recall_at_k'))} | "
                f"{_fmt(c.get('fact_coverage'))} | {_fmt(c.get('citation_valid_rate'))} | "
                f"{'Yes' if c.get('conflict_detected') else 'No'} | {refusal} | {c.get('duration_ms', 0)} |"
            )
        lines.append("")

    diff = report.get("baseline_diff")
    if diff:
        lines.append("## Baseline Comparison")
        lines.append("")
        lines.append(f"- **Status:** {'PASS' if diff.get('passed') else 'REGRESSION DETECTED'} (tolerance `{diff.get('tolerance')}`)")
        for metric, delta in (diff.get("deltas") or {}).items():
            sign = "+" if delta > 0 else ""
            lines.append(f"- `{metric}`: `{sign}{delta:.4f}`")
        lines.append("")

    return "\n".join(lines)
