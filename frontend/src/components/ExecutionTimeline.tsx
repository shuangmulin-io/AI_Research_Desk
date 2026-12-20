"use client";

import React, { useState } from "react";
import { EvidenceItem } from "@/lib/api";
import {
  Brain,
  Search,
  ShieldCheck,
  PenTool,
  CheckCircle,
  Loader2,
  ChevronDown,
  ChevronUp,
  Terminal,
  GitBranch,
  FileText,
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
  events: TimelineEvent[];
  isRunning?: boolean;
  plan?: TracePlan | null;
  retrievedEvidence?: EvidenceItem[];
}

const PLAIN_ENGLISH_STAGE_HINTS: Record<string, string> = {
  planning: "Breaking your question into focused research sub-questions so nothing important is missed...",
  retrieval: "Searching your documents by both meaning and exact keywords, then reranking the strongest passages...",
  verification: "Extracting candidate claims and independently cross-checking each one against your sources...",
  writing: "Synthesizing your cited research brief strictly from verified claims...",
};

export const ExecutionTimeline: React.FC<Props> = ({
  currentStage,
  events,
  isRunning = false,
  plan = null,
  retrievedEvidence = [],
}) => {
  const [showLogs, setShowLogs] = useState(true);
  const [activeTab, setActiveTab] = useState<"log" | "trace">("log");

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
  const isComplete = currentStage === "completed";
  const activeHint = isRunning && !isComplete ? PLAIN_ENGLISH_STAGE_HINTS[currentStage] : null;
  const hasTraceData = Boolean(plan?.subquestions?.length) || retrievedEvidence.length > 0;

  return (
    <div className="glass-panel rounded-3xl p-6 mb-8 border border-slate-800/80 shadow-2xl bg-gradient-to-b from-slate-900/60 to-slate-950/90">
      {/* Header */}
      <div className="flex items-center justify-between mb-5">
        <div className="flex items-center gap-2">
          <div className={`w-2 h-2 rounded-full ${isComplete ? "bg-emerald-400" : "bg-blue-400 animate-ping"}`} />
          <h3 className="text-xs font-bold tracking-widest text-slate-300 uppercase">
            Agent Execution Pipeline
          </h3>
        </div>
        <span
          className={`text-xs font-mono px-3 py-1 rounded-full border transition-all ${
            isComplete
              ? "text-emerald-400 bg-emerald-500/10 border-emerald-500/30 font-semibold"
              : "text-blue-400 bg-blue-500/10 border-blue-500/30 animate-pulse"
          }`}
        >
          {isComplete ? "✓ Execution Complete" : "⚡ Multi-Agent Streaming"}
        </span>
      </div>

      {/* 4 Functional Stage Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
        {stages.map((stage, idx) => {
          const Icon = stage.icon;
          const isDone = currentIndex > idx || isComplete;
          const isCurrent = currentIndex === idx && !isComplete;

          return (
            <div
              key={stage.id}
              className={`flex items-center gap-3.5 p-4 rounded-2xl border transition-all relative overflow-hidden ${
                isDone
                  ? "bg-emerald-950/20 border-emerald-500/30 text-emerald-300"
                  : isCurrent
                  ? "bg-blue-950/30 border-blue-500/60 text-blue-200 shadow-xl shadow-blue-500/10"
                  : "bg-slate-900/40 border-slate-800/80 text-slate-500"
              }`}
            >
              <div
                className={`p-2.5 rounded-xl shrink-0 transition-all ${
                  isDone
                    ? "bg-emerald-500/20 text-emerald-400 border border-emerald-500/30"
                    : isCurrent
                    ? "bg-blue-500/20 text-blue-400 border border-blue-500/40 shadow-md shadow-blue-500/20"
                    : "bg-slate-800/80 text-slate-600 border border-slate-700/40"
                }`}
              >
                {isDone ? (
                  <CheckCircle className="w-5 h-5 text-emerald-400" />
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
                      : isCurrent
                      ? "text-blue-300 font-medium"
                      : "text-slate-500"
                  }`}
                >
                  {isDone ? "Completed" : isCurrent ? "In progress..." : stage.subtitle}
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

      {/* Collapsible Activity Log & Plan/Retrieval Trace Tabs */}
      {(events.length > 0 || hasTraceData) && (
        <div className="mt-5 pt-4 border-t border-slate-800/80">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setActiveTab("log");
                  setShowLogs(true);
                }}
                className={`flex items-center gap-1.5 px-3 py-1 rounded-xl text-xs font-mono transition-colors cursor-pointer border ${
                  activeTab === "log" && showLogs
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
                  activeTab === "trace" && showLogs
                    ? "bg-slate-800 text-emerald-300 border-slate-700"
                    : "text-slate-400 border-transparent hover:text-slate-200 hover:bg-slate-900"
                }`}
              >
                <GitBranch className="w-3.5 h-3.5" />
                <span>Plan &amp; Retrieval Trace ({retrievedEvidence.length})</span>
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

          {showLogs && activeTab === "log" && (
            <div className="max-h-36 overflow-y-auto space-y-1.5 font-mono text-xs pr-1 bg-slate-950/80 p-3.5 rounded-2xl border border-slate-900 shadow-inner">
              {events.map((e, i) => (
                <div key={i} className="flex items-start gap-2 text-slate-300 leading-relaxed">
                  <span className="text-blue-400 shrink-0 font-bold">❯</span>
                  <span className="break-all">{e.message}</span>
                </div>
              ))}
            </div>
          )}

          {showLogs && activeTab === "trace" && (
            <div className="max-h-60 overflow-y-auto space-y-3 bg-slate-950/80 p-4 rounded-2xl border border-slate-900 shadow-inner text-xs">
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
                        <div className="text-[10px] text-slate-500 font-mono truncate">{ev.locator}</div>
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
        </div>
      )}
    </div>
  );
};
