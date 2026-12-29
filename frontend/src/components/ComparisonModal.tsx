"use client";

import React, { useEffect, useRef } from "react";
import { X, CheckCircle, AlertCircle, ArrowRight } from "lucide-react";
import ReactMarkdown from "react-markdown";

interface Props {
  isOpen: boolean;
  onClose: () => void;
  singleAgentText: string;
  multiCrewText: string;
  question: string;
}

export const ComparisonModal: React.FC<Props> = ({
  isOpen,
  onClose,
  singleAgentText,
  multiCrewText,
  question,
}) => {
  const backdropMouseDownRef = useRef(false);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Benchmark Comparison"
      onMouseDown={(e) => {
        backdropMouseDownRef.current = e.target === e.currentTarget;
      }}
      onClick={(e) => {
        if (backdropMouseDownRef.current && e.target === e.currentTarget) {
          onClose();
        }
        backdropMouseDownRef.current = false;
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-md p-6 overflow-y-auto"
    >
      <div className="glass-panel rounded-3xl w-full max-w-6xl max-h-[90vh] flex flex-col overflow-hidden border border-slate-700 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between px-8 py-5 border-b border-slate-800 bg-slate-900/60">
          <div>
            <h2 className="text-lg font-bold text-white flex items-center gap-2">
              <span>Benchmark Comparison: Single-Agent vs Multi-Crew RAG</span>
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">Question: &ldquo;{question}&rdquo;</p>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-400 hover:text-white transition-all"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Side-by-side content */}
        <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-800 flex-1 overflow-y-auto p-6 gap-6">
          {/* Single-Agent Baseline */}
          <div className="flex flex-col">
            <div className="flex items-center justify-between pb-3 border-b border-slate-800 mb-4">
              <div className="flex items-center gap-2">
                <AlertCircle className="w-4 h-4 text-amber-400" />
                <span className="text-sm font-semibold text-amber-300">Baseline: Single-Agent 1-Shot RAG</span>
              </div>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-amber-500/10 text-amber-400 border border-amber-500/20">
                Unverified Output
              </span>
            </div>
            <div className="prose prose-invert prose-sm text-slate-300 overflow-y-auto pr-2 leading-relaxed">
              <ReactMarkdown
                disallowedElements={["img"]}
                unwrapDisallowed
                urlTransform={(url) => {
                  try {
                    const parsed = new URL(url, typeof window !== "undefined" ? window.location.origin : "http://localhost");
                    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : "";
                  } catch {
                    return "";
                  }
                }}
                components={{
                  a: ({ href, children }) =>
                    href ? (
                      <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="text-blue-400 hover:text-blue-300 underline">
                        {children}
                      </a>
                    ) : (
                      <span>{children}</span>
                    ),
                }}
              >
                {singleAgentText || "No single-agent comparison baseline recorded."}
              </ReactMarkdown>
            </div>
          </div>

          {/* Multi-Crew Verified Desk */}
          <div className="flex flex-col">
            <div className="flex items-center justify-between pb-3 border-b border-slate-800 mb-4">
              <div className="flex items-center gap-2">
                <CheckCircle className="w-4 h-4 text-emerald-400" />
                <span className="text-sm font-semibold text-emerald-300">AI Research Desk: 5-Crew Flow</span>
              </div>
              <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                100% Claim Verified
              </span>
            </div>
            <div className="prose prose-invert prose-sm text-slate-300 overflow-y-auto pr-2 leading-relaxed">
              <ReactMarkdown
                disallowedElements={["img"]}
                unwrapDisallowed
                urlTransform={(url) => {
                  try {
                    const parsed = new URL(url, typeof window !== "undefined" ? window.location.origin : "http://localhost");
                    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : "";
                  } catch {
                    return "";
                  }
                }}
                components={{
                  a: ({ href, children }) =>
                    href ? (
                      <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="text-blue-400 hover:text-blue-300 underline">
                        {children}
                      </a>
                    ) : (
                      <span>{children}</span>
                    ),
                }}
              >
                {multiCrewText}
              </ReactMarkdown>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="px-8 py-4 border-t border-slate-800 bg-slate-900/60 flex items-center justify-between text-xs text-slate-400">
          <span>Notice how the Multi-Crew desk enforces verified claim citations and highlights missing evidence.</span>
          <button
            onClick={onClose}
            className="px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl font-medium transition-all"
          >
            Close Comparison
          </button>
        </div>
      </div>
    </div>
  );
};
