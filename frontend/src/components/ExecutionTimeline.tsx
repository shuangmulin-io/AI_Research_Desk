"use client";

import React, { useState } from "react";
import { Brain, Search, ShieldCheck, PenTool, CheckCircle, Loader2, ChevronDown, ChevronUp, Terminal, Sparkles } from "lucide-react";

export interface TimelineEvent {
  stage: "planning" | "retrieval" | "verification" | "writing" | "completed";
  message: string;
  details?: any;
}

interface Props {
  currentStage: string;
  events: TimelineEvent[];
  isRunning?: boolean;
}

export const ExecutionTimeline: React.FC<Props> = ({ currentStage, events, isRunning = false }) => {
  const [showLogs, setShowLogs] = useState(true);

  const stages = [
    { id: "planning", step: "1", title: "Query Strategy", subtitle: "Decompose & Plan", icon: Brain },
    { id: "retrieval", step: "2", title: "Hybrid Retrieval", subtitle: "Vector + BM25 Search", icon: Search },
    { id: "verification", step: "3", title: "Fact Verification", subtitle: "NLI Entailment Audit", icon: ShieldCheck },
    { id: "writing", step: "4", title: "Dossier Synthesis", subtitle: "Evidence Brief", icon: PenTool },
  ];

  const getStageIndex = (stageId: string) => {
    switch (stageId) {
      case "planning": return 0;
      case "retrieval": return 1;
      case "verification": return 2;
      case "writing": return 3;
      case "completed": return 4;
      default: return -1;
    }
  };

  const currentIndex = getStageIndex(currentStage);
  const isComplete = currentStage === "completed";

  return (
    <div className="glass-panel rounded-3xl p-6 mb-8 border border-slate-800/80 shadow-2xl bg-gradient-to-b from-slate-900/60 to-slate-950/90">
      {/* Header */}
      <div className="flex items-center justify-between mb-5">
        <div className="flex items-center gap-2">
          <div className="w-2 h-2 rounded-full bg-blue-400 animate-ping" />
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

      {/* 4 Functional Stage Cards (Non-Truncating Grid) */}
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
              {/* Icon Container */}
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

              {/* Title & Subtitle */}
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
                  {isDone ? "Completed" : isCurrent ? "Executing..." : stage.subtitle}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Activity Log Feed (Collapsible) */}
      {events.length > 0 && (
        <div className="mt-5 pt-4 border-t border-slate-800/80">
          <div className="flex items-center justify-between mb-2">
            <button
              onClick={() => setShowLogs(!showLogs)}
              className="flex items-center gap-2 text-xs font-mono text-slate-400 hover:text-slate-200 transition-colors cursor-pointer"
            >
              <Terminal className="w-3.5 h-3.5 text-blue-400" />
              <span>Live Agent Stream ({events.length} events)</span>
              {showLogs ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
            </button>
          </div>

          {showLogs && (
            <div className="max-h-36 overflow-y-auto space-y-1.5 font-mono text-xs pr-1 bg-slate-950/80 p-3.5 rounded-2xl border border-slate-900 shadow-inner">
              {events.map((e, i) => (
                <div key={i} className="flex items-start gap-2 text-slate-300 leading-relaxed">
                  <span className="text-blue-400 shrink-0 font-bold">❯</span>
                  <span className="break-all">{e.message}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
