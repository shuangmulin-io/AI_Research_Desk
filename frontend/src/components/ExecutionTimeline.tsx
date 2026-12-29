"use client";

import React, { useState } from "react";
import { EvidenceItem, RunSpan } from "@/lib/api";
import {
  Brain,
  Search,
  ShieldCheck,
  PenTool,
  CheckCircle,
  Loader2,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Terminal,
  GitBranch,
  FileText,
  BarChart3,
  AlertTriangle,
  Slash,
} from "lucide-react";

export interface TimelineEvent {
  stage: "planning" | "retrieval" | "verification" | "writing" | "completed";
  message: string;
  details?: any;
}

export interface TracePlan {
  scope?: string;
  subquestions?: Array<{
    id: string;
    text: string;
    search_queries?: string[];
  }>;
}

interface Props {
  currentStage: string;
  runStatus?: "idle" | "running" | "completed" | "cancelled" | "failed";
  events: TimelineEvent[];
  isRunning?: boolean;
  plan?: TracePlan | null;
  retrievedEvidence?: EvidenceItem[];
  spans?: RunSpan[];
  onInspectEvidence?: (ev: EvidenceItem) => void;
}

const STAGE_STYLE: Record<string, { label: string; badge: string; bar: string }> = {
  planning: {
    label: "PLAN",
    badge: "bg-blue-500/15 text-blue-300 border-blue-500/30",
    bar: "bg-blue-500",
  },
  retrieval: {
    label: "RETR",
    badge: "bg-cyan-500/15 text-cyan-300 border-cyan-500/30",
    bar: "bg-cyan-500",
  },
  extract: {
    label: "EXTR",
    badge: "bg-violet-500/15 text-violet-300 border-violet-500/30",
    bar: "bg-violet-500",
  },
  verify: {
    label: "VERF",
    badge: "bg-amber-500/15 text-amber-300 border-amber-500/30",
    bar: "bg-amber-500",
  },
  writing: {
    label: "WRIT",
    badge: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
    bar: "bg-emerald-500",
  },
  single_agent: {
    label: "BASE",
    badge: "bg-indigo-500/15 text-indigo-300 border-indigo-500/30",
    bar: "bg-indigo-500",
  },
  url_verify: {
    label: "URLS",
    badge: "bg-sky-500/15 text-sky-300 border-sky-500/30",
    bar: "bg-sky-500",
  },
};

const formatDuration = (ms: number) => {
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)}s`;
  return `${Math.max(0, Math.round(ms))}ms`;
};

const formatTokenCount = (count: number) => {
  if (count >= 1000) return `${(count / 1000).toFixed(1)}k`;
  return `${count}`;
};

const PLAIN_ENGLISH_STAGE_HINTS: Record<string, string> = {
  planning: "Breaking your question into focused research sub-questions so nothing important is missed...",
  retrieval: "Searching your documents by both meaning and exact keywords, then reranking the strongest passages...",
  verification: "Extracting candidate claims and independently cross-checking each one against your sources...",
  writing: "Synthesizing your cited research brief strictly from verified claims...",
};

export const ExecutionTimeline: React.FC<Props> = ({
  currentStage,
  runStatus = "idle",
  events,
  isRunning = false,
  plan = null,
  retrievedEvidence = [],
  spans = [],
  onInspectEvidence,
}) => {
  const [showLogs, setShowLogs] = useState(true);
  const [activeTab, setActiveTab] = useState<"log" | "trace" | "spans" | null>(null);
  const [expandedSpanIds, setExpandedSpanIds] = useState<Set<string>>(() => new Set());

  const allSpansExpanded = spans.length > 0 && spans.every((s) => expandedSpanIds.has(s.span_id));
  const toggleSpanExpanded = (spanId: string) => {
    setExpandedSpanIds((prev) => {
      const next = new Set(prev);
      if (next.has(spanId)) {
        next.delete(spanId);
      } else {
        next.add(spanId);
      }
      return next;
    });
  };
  const toggleAllSpans = () => {
    if (allSpansExpanded) {
      setExpandedSpanIds(new Set());
    } else {
      setExpandedSpanIds(new Set(spans.map((s) => s.span_id)));
    }
  };

  const stages = [
    { id: "planning", step: "1", title: "Query Strategy", subtitle: "Decompose & Plan", icon: Brain },
    { id: "retrieval", step: "2", title: "Hybrid Retrieval", subtitle: "Vector + BM25 Search", icon: Search },
    { id: "verification", step: "3", title: "Fact Verification", subtitle: "NLI Entailment Audit", icon: ShieldCheck },
    { id: "writing", step: "4", title: "Dossier Synthesis", subtitle: "Evidence Brief", icon: PenTool },
  ];

  const getStageIndex = (stageId: string) => {
    switch (stageId) {
      case "planning":
        return 0;
      case "retrieval":
        return 1;
      case "verification":
        return 2;
      case "writing":
        return 3;
      case "completed":
        return 4;
      default:
        return -1;
    }
  };

  const currentIndex = getStageIndex(currentStage);
  const isCancelled = runStatus === "cancelled";
  const isFailed = runStatus === "failed";
  const isComplete = !isCancelled && !isFailed && (runStatus === "completed" || currentStage === "completed");
  const isTerminal = isComplete || isCancelled || isFailed;
  const activeHint = isRunning && !isTerminal ? PLAIN_ENGLISH_STAGE_HINTS[currentStage] : null;
  const hasTraceData = Boolean(plan?.subquestions?.length) || retrievedEvidence.length > 0;

  const effectiveTab: "log" | "trace" | "spans" =
    activeTab ?? (events.length === 0 && !hasTraceData && spans.length > 0 ? "spans" : "log");

  const totalSpanDurationMs =
    spans.length > 0
      ? Math.max(
          1,
          ...spans.map((s) => s.end_ms || 0),
          spans.reduce((acc, s) => acc + (s.duration_ms || 0), 0) === 0 ? 1 : 0
        )
      : 1;
  const totalInputTokens = spans.reduce((acc, s) => acc + (s.input_tokens || 0), 0);
  const totalOutputTokens = spans.reduce((acc, s) => acc + (s.output_tokens || 0), 0);
  const totalSpanCost = spans.reduce((acc, s) => acc + (s.estimated_cost_usd || 0), 0);
  const slowestSpan =
    spans.length > 0
      ? spans.reduce((prev, curr) => ((curr.duration_ms || 0) > (prev.duration_ms || 0) ? curr : prev))
      : null;
  const slowestPct =
    slowestSpan && totalSpanDurationMs > 0
      ? Math.min(100, Math.round(((slowestSpan.duration_ms || 0) / totalSpanDurationMs) * 100))
      : 0;

  return (
    <div className="glass-panel rounded-3xl p-6 mb-8 border border-slate-800/80 shadow-2xl bg-gradient-to-b from-slate-900/60 to-slate-950/90">
      {/* Header */}
      <div className="flex items-center justify-between mb-5">
        <div className="flex items-center gap-2">
          <div
            className={`w-2 h-2 rounded-full ${
              isComplete
                ? "bg-emerald-400"
                : isCancelled
                ? "bg-amber-400"
                : isFailed
                ? "bg-red-400"
                : "bg-blue-400 animate-ping"
            }`}
          />
          <h3 className="text-xs font-bold tracking-widest text-slate-300 uppercase">
            Agent Execution Pipeline
          </h3>
        </div>
        <span
          className={`text-xs font-mono px-3 py-1 rounded-full border transition-all ${
            isComplete
              ? "text-emerald-400 bg-emerald-500/10 border-emerald-500/30 font-semibold"
              : isCancelled
              ? "text-amber-300 bg-amber-500/10 border-amber-500/30 font-semibold"
              : isFailed
              ? "text-red-300 bg-red-500/10 border-red-500/30 font-semibold"
              : "text-blue-400 bg-blue-500/10 border-blue-500/30 animate-pulse"
          }`}
        >
          {isComplete
            ? "✓ Execution Complete"
            : isCancelled
            ? "Run Cancelled"
            : isFailed
            ? "Run Failed"
            : "⚡ Multi-Agent Streaming"}
        </span>
      </div>

      {/* 4 Functional Stage Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
        {stages.map((stage, idx) => {
          const Icon = stage.icon;
          const isDone = isComplete || currentIndex > idx;
          const isCurrent = !isTerminal && currentIndex === idx;
          const isCancelledStage = isCancelled && currentIndex === idx;
          const isFailedStage = isFailed && currentIndex === idx;
          const isSkipped = (isCancelled || isFailed) && currentIndex < idx;

          return (
            <div
              key={stage.id}
              className={`flex items-center gap-3.5 p-4 rounded-2xl border transition-all relative overflow-hidden ${
                isDone
                  ? "bg-emerald-950/20 border-emerald-500/30 text-emerald-300"
                  : isCancelledStage
                  ? "bg-amber-950/20 border-amber-500/40 text-amber-200"
                  : isFailedStage
                  ? "bg-red-950/20 border-red-500/40 text-red-200"
                  : isCurrent
                  ? "bg-blue-950/30 border-blue-500/60 text-blue-200 shadow-xl shadow-blue-500/10"
                  : isSkipped
                  ? "bg-slate-900/30 border-slate-800/60 text-slate-500 opacity-70"
                  : "bg-slate-900/40 border-slate-800/80 text-slate-500"
              }`}
            >
              <div
                className={`p-2.5 rounded-xl shrink-0 transition-all ${
                  isDone
                    ? "bg-emerald-500/20 text-emerald-400 border border-emerald-500/30"
                    : isCancelledStage
                    ? "bg-amber-500/20 text-amber-300 border border-amber-500/30"
                    : isFailedStage
                    ? "bg-red-500/20 text-red-300 border border-red-500/30"
                    : isCurrent
                    ? "bg-blue-500/20 text-blue-400 border border-blue-500/40 shadow-md shadow-blue-500/20"
                    : "bg-slate-800/80 text-slate-600 border border-slate-700/40"
                }`}
              >
                {isDone ? (
                  <CheckCircle className="w-5 h-5 text-emerald-400" />
                ) : isCancelledStage ? (
                  <Slash className="w-5 h-5 text-amber-400" />
                ) : isFailedStage ? (
                  <AlertTriangle className="w-5 h-5 text-red-400" />
                ) : isCurrent ? (
                  <Loader2 className="w-5 h-5 animate-spin text-blue-400" />
                ) : (
                  <Icon className="w-5 h-5" />
                )}
              </div>

              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  <span className="text-xs font-bold tracking-tight text-white block">
                    {stage.title}
                  </span>
                </div>
                <div
                  className={`text-[11px] leading-snug mt-0.5 ${
                    isDone
                      ? "text-emerald-400/80 font-medium"
                      : isCancelledStage
                      ? "text-amber-300 font-medium"
                      : isFailedStage
                      ? "text-red-300 font-medium"
                      : isCurrent
                      ? "text-blue-300 font-medium"
                      : "text-slate-500"
                  }`}
                >
                  {isDone
                    ? "Completed"
                    : isCancelledStage
                    ? "Cancelled"
                    : isFailedStage
                    ? "Failed"
                    : isCurrent
                    ? "In progress..."
                    : isSkipped
                    ? "Skipped"
                    : stage.subtitle}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Plain-English Active Stage Explanation */}
      {activeHint && (
        <div className="mt-4 px-4 py-2.5 rounded-2xl bg-blue-500/10 border border-blue-500/20 text-xs text-blue-200 flex items-center gap-2">
          <Loader2 className="w-3.5 h-3.5 animate-spin text-blue-400 shrink-0" />
          <span>{activeHint}</span>
        </div>
      )}

      {/* Collapsible Activity Log, Plan/Retrieval Trace & Span Waterfall Tabs */}
      {(events.length > 0 || hasTraceData || spans.length > 0) && (
        <div className="mt-5 pt-4 border-t border-slate-800/80">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setActiveTab("log");
                  setShowLogs(true);
                }}
                className={`flex items-center gap-1.5 px-3 py-1 rounded-xl text-xs font-mono transition-colors cursor-pointer border ${
                  effectiveTab === "log" && showLogs
                    ? "bg-slate-800 text-blue-300 border-slate-700"
                    : "text-slate-400 border-transparent hover:text-slate-200 hover:bg-slate-900"
                }`}
              >
                <Terminal className="w-3.5 h-3.5" />
                <span>Activity Log ({events.length})</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  setActiveTab("trace");
                  setShowLogs(true);
                }}
                className={`flex items-center gap-1.5 px-3 py-1 rounded-xl text-xs font-mono transition-colors cursor-pointer border ${
                  effectiveTab === "trace" && showLogs
                    ? "bg-slate-800 text-emerald-300 border-slate-700"
                    : "text-slate-400 border-transparent hover:text-slate-200 hover:bg-slate-900"
                }`}
              >
                <GitBranch className="w-3.5 h-3.5" />
                <span>Plan &amp; Retrieval Trace ({retrievedEvidence.length})</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  setActiveTab("spans");
                  setShowLogs(true);
                }}
                className={`flex items-center gap-1.5 px-3 py-1 rounded-xl text-xs font-mono transition-colors cursor-pointer border ${
                  effectiveTab === "spans" && showLogs
                    ? "bg-slate-800 text-violet-300 border-slate-700"
                    : "text-slate-400 border-transparent hover:text-slate-200 hover:bg-slate-900"
                }`}
              >
                <BarChart3 className="w-3.5 h-3.5" />
                <span>Span Waterfall ({spans.length})</span>
              </button>
            </div>

            <button
              type="button"
              onClick={() => setShowLogs(!showLogs)}
              className="flex items-center gap-1 text-xs font-mono text-slate-500 hover:text-slate-300 cursor-pointer"
            >
              <span>{showLogs ? "Hide" : "Show"}</span>
              {showLogs ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
            </button>
          </div>

          {showLogs && (
            <div className="h-80 rounded-2xl border border-slate-900 bg-slate-950/80 shadow-inner overflow-hidden">
          {effectiveTab === "log" && (
            <div className="h-full overflow-y-auto space-y-1.5 font-mono text-xs p-3.5">
              {events.length === 0 ? (
                <div className="text-slate-500 text-xs font-sans">
                  Live activity log entries are captured during active runs.
                </div>
              ) : (
                events.map((e, i) => (
                  <div key={i} className="flex items-start gap-2 text-slate-300 leading-relaxed">
                    <span className="text-blue-400 shrink-0 font-bold">❯</span>
                    <span className="break-all">{e.message}</span>
                  </div>
                ))
              )}
            </div>
          )}

          {effectiveTab === "trace" && (
            <div className="h-full overflow-y-auto space-y-3 p-4 text-xs">
              {plan?.subquestions && plan.subquestions.length > 0 && (
                <div className="space-y-2">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-blue-400">
                    Research Plan &amp; Sub-Questions
                  </div>
                  {plan.scope && <p className="text-slate-400 text-[11px]">Scope: {plan.scope}</p>}
                  <div className="space-y-1.5">
                    {plan.subquestions.map((sq) => (
                      <div key={sq.id} className="p-2.5 rounded-xl bg-slate-900/70 border border-slate-800 space-y-1">
                        <div className="text-slate-200 font-medium">
                          <span className="font-mono text-blue-400 mr-1.5">{sq.id}</span>
                          {sq.text}
                        </div>
                        {sq.search_queries && sq.search_queries.length > 0 && (
                          <div className="flex flex-wrap gap-1">
                            {sq.search_queries.map((q, qi) => (
                              <span
                                key={qi}
                                className="px-2 py-0.5 rounded-md bg-slate-950 border border-slate-800 text-[10px] font-mono text-slate-400"
                              >
                                {q}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {retrievedEvidence.length > 0 && (
                <div className="space-y-2 pt-1">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-emerald-400">
                    Retrieved Evidence Passages ({retrievedEvidence.length})
                  </div>
                  <div className="space-y-1.5">
                    {retrievedEvidence.map((ev) => (
                      <div key={ev.evidence_id} className="p-2.5 rounded-xl bg-slate-900/70 border border-slate-800 space-y-1">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-1.5 text-slate-200 font-semibold min-w-0">
                            <FileText className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                            <span className="font-mono text-emerald-400 text-[10px]">{ev.evidence_id}</span>
                            <span className="truncate">{ev.source_title}</span>
                          </div>
                          <div className="flex items-center gap-1.5 shrink-0 font-mono text-[10px]">
                            <span className="px-1.5 py-0.5 rounded bg-blue-500/10 text-blue-300 border border-blue-500/20">
                              {ev.retrieval_method}
                            </span>
                            <span className="px-1.5 py-0.5 rounded bg-slate-950 text-slate-300 border border-slate-800">
                              score {ev.retrieval_score.toFixed(4)}
                            </span>
                          </div>
                        </div>
                        <div className="flex items-center justify-between gap-2">
                          <div className="text-[10px] text-slate-500 font-mono truncate">{ev.locator}</div>
                          {onInspectEvidence && ev.source_type === "internal_upload" && ev.source_id && (
                            <button
                              type="button"
                              onClick={() => onInspectEvidence(ev)}
                              className="text-[10px] font-semibold text-blue-300 hover:text-blue-200 underline shrink-0 cursor-pointer"
                            >
                              View
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {!hasTraceData && (
                <div className="text-slate-500 text-xs">
                  Trace details will appear here as planning and retrieval complete.
                </div>
              )}
            </div>
          )}

          {effectiveTab === "spans" && (
            <div className="h-full overflow-y-auto space-y-2.5 p-4 text-xs">
              {spans.length === 0 ? (
                <div className="text-slate-500 text-xs">
                  Span timing and token breakdown will appear as each stage completes.
                </div>
              ) : (
                <>
                  {/* Summary Header */}
                  <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-slate-800/80 text-[11px] font-mono">
                    <div className="flex flex-wrap items-center gap-3 text-slate-300">
                      <span>Total: <strong className="text-white">{formatDuration(totalSpanDurationMs)}</strong></span>
                      {(totalInputTokens > 0 || totalOutputTokens > 0) && (
                        <span className="text-slate-400">
                          {formatTokenCount(totalInputTokens)} in / {formatTokenCount(totalOutputTokens)} out
                        </span>
                      )}
                      <span className="text-emerald-400">
                        {totalSpanCost > 0 ? `$${totalSpanCost.toFixed(4)}` : "$0.00 (Offline/Est.)"}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-[10px] text-slate-500 font-sans hidden sm:inline">
                        Click a stage for details
                      </span>
                      <button
                        type="button"
                        onClick={toggleAllSpans}
                        className="px-2 py-0.5 rounded-md bg-slate-900 hover:bg-slate-800 border border-slate-700/80 text-[10px] text-slate-300 hover:text-white cursor-pointer transition-colors"
                      >
                        {allSpansExpanded ? "Collapse all" : "Expand all"}
                      </button>
                      {slowestSpan && (
                        <span className="px-2 py-0.5 rounded-full bg-amber-500/10 border border-amber-500/30 text-amber-300 text-[10px]">
                          Slowest: {slowestSpan.stage} • {slowestPct}%
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Waterfall Rows */}
                  <div className="space-y-1.5">
                    {spans.map((sp) => {
                      const style = STAGE_STYLE[sp.stage] || {
                        label: sp.stage.slice(0, 4).toUpperCase(),
                        badge: "bg-slate-800 text-slate-300 border-slate-700",
                        bar: "bg-slate-500",
                      };
                      const barColor =
                        sp.status === "error"
                          ? "bg-red-500"
                          : sp.status === "cancelled"
                          ? "bg-amber-500"
                          : style.bar;
                      const offsetPct = Math.min(98, Math.max(0, ((sp.start_ms || 0) / totalSpanDurationMs) * 100));
                      const rawWidthPct = ((sp.duration_ms || 0) / totalSpanDurationMs) * 100;
                      const widthPct = Math.min(100 - offsetPct, Math.max(2, rawWidthPct));
                      const isExpanded = expandedSpanIds.has(sp.span_id);
                      const isOpen = isExpanded || sp.status !== "ok";
                      const attrEntries = Object.entries(sp.attributes || {});

                      return (
                        <div
                          key={sp.span_id}
                          className={`rounded-xl border transition-colors overflow-hidden ${
                            isOpen
                              ? "bg-slate-900/80 border-slate-700"
                              : "bg-slate-900/60 border-slate-800/80 hover:border-slate-700 hover:bg-slate-800/40"
                          }`}
                        >
                          <button
                            type="button"
                            aria-expanded={isOpen}
                            onClick={() => toggleSpanExpanded(sp.span_id)}
                            className="w-full px-3 py-2 grid grid-cols-12 items-center gap-2 text-left cursor-pointer"
                          >
                            <div className="col-span-5 sm:col-span-4 flex items-center gap-1.5 min-w-0">
                              {isOpen ? (
                                <ChevronDown className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                              ) : (
                                <ChevronRight className="w-3.5 h-3.5 text-slate-500 shrink-0" />
                              )}
                              <span className={`px-1.5 py-0.5 rounded border text-[9px] font-mono font-bold shrink-0 ${style.badge}`}>
                                {style.label}
                              </span>
                              <span className="text-slate-200 font-medium truncate text-[11px]" title={sp.name}>
                                {sp.name}
                              </span>
                            </div>

                            <div className="col-span-4 sm:col-span-5">
                              <div className="relative h-2.5 w-full rounded-full bg-slate-950 border border-slate-800/80 overflow-hidden">
                                <div
                                  className={`absolute top-0 bottom-0 rounded-full ${barColor} opacity-90 transition-all`}
                                  style={{ left: `${offsetPct}%`, width: `${widthPct}%` }}
                                  title={`${sp.start_ms}ms → ${sp.end_ms}ms (${sp.duration_ms}ms)`}
                                />
                              </div>
                            </div>

                            <div className="col-span-3 flex items-center justify-end gap-1.5 font-mono text-[10px] shrink-0">
                              <span className="text-slate-200">{formatDuration(sp.duration_ms || 0)}</span>
                              {(sp.input_tokens > 0 || sp.output_tokens > 0) && (
                                <span className="hidden md:inline text-slate-500">
                                  {formatTokenCount(sp.input_tokens + sp.output_tokens)} tok
                                </span>
                              )}
                              {sp.status === "ok" ? (
                                <CheckCircle className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                              ) : sp.status === "cancelled" ? (
                                <Slash className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                              ) : (
                                <AlertTriangle className="w-3.5 h-3.5 text-red-400 shrink-0" />
                              )}
                            </div>
                          </button>

                          {isOpen && (
                            <div className="px-3 pb-2.5 pt-1 border-t border-slate-800/60 flex flex-wrap items-center gap-1.5 text-[10px] font-mono">
                              <span className="px-1.5 py-0.5 rounded bg-slate-950 border border-slate-800 text-slate-400">
                                {sp.start_ms}ms → {sp.end_ms}ms
                              </span>
                              {sp.model && (
                                <span className="px-1.5 py-0.5 rounded bg-slate-950 border border-slate-800 text-blue-300">
                                  model: {sp.model}
                                </span>
                              )}
                              {(sp.input_tokens > 0 || sp.output_tokens > 0) && (
                                <span className="px-1.5 py-0.5 rounded bg-slate-950 border border-slate-800 text-slate-300">
                                  {sp.input_tokens} in / {sp.output_tokens} out
                                </span>
                              )}
                              {sp.estimated_cost_usd > 0 && (
                                <span className="px-1.5 py-0.5 rounded bg-slate-950 border border-slate-800 text-emerald-300">
                                  ${sp.estimated_cost_usd.toFixed(5)}
                                </span>
                              )}
                              {attrEntries.map(([k, v]) => (
                                <span
                                  key={k}
                                  className="px-1.5 py-0.5 rounded bg-slate-950 border border-slate-800 text-slate-400"
                                >
                                  {k}: {String(v)}
                                </span>
                              ))}
                              {sp.error_message && (
                                <span className="w-full mt-1 px-2 py-1 rounded bg-red-500/10 border border-red-500/20 text-red-300">
                                  {sp.error_message}
                                </span>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </>
              )}
            </div>
          )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
