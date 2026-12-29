"use client";

import React, { useEffect, useRef, useState } from "react";
import { ClaimItem, EvidenceItem } from "@/lib/api";
import {
  ShieldCheck, X, Check, Copy, AlertCircle, FileCheck, FileText, MapPin, Quote,
  ChevronLeft, ChevronRight, BookOpen, ExternalLink
} from "lucide-react";

interface Props {
  claim: ClaimItem | null;
  claims?: ClaimItem[];
  evidenceItems?: EvidenceItem[];
  onSelectClaim?: (claim: ClaimItem) => void;
  onInspectEvidence?: (ev: EvidenceItem, claimId: string) => void;
  disableEscape?: boolean;
  variant?: "docked" | "floating";
  onClose: () => void;
}

function safeHttpUrl(raw?: string): string {
  if (!raw) return "";
  try {
    const parsed = new URL(raw);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : "";
  } catch {
    return "";
  }
}

export const ClaimInspectorCard: React.FC<Props> = ({
  claim,
  claims = [],
  evidenceItems = [],
  onSelectClaim,
  onInspectEvidence,
  disableEscape = false,
  variant = "docked",
  onClose,
}) => {
  const [copied, setCopied] = useState(false);
  const bodyScrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (bodyScrollRef.current) {
      bodyScrollRef.current.scrollTop = 0;
    }
  }, [claim?.claim_id]);

  useEffect(() => {
    if (!claim || disableEscape) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [claim, disableEscape, onClose]);

  if (!claim) return null;

  const currentIdx = claims.findIndex((c) => c.claim_id === claim.claim_id);
  const canStep = claims.length > 1 && Boolean(onSelectClaim) && currentIdx !== -1;

  const handleStep = (delta: number) => {
    if (!canStep || !onSelectClaim) return;
    const nextIdx = (currentIdx + delta + claims.length) % claims.length;
    onSelectClaim(claims[nextIdx]);
  };

  const handleCopy = () => {
    navigator.clipboard.writeText(claim.text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const isSupported = claim.support_status === "supported";
  const isPartial = claim.support_status === "partially_supported";
  const isContradicted = claim.support_status === "contradicted";

  let statusBadge = (
    <span className="flex items-center gap-1 text-[11px] font-bold text-emerald-400 bg-emerald-500/10 border border-emerald-500/30 px-2.5 py-0.5 rounded-full">
      <ShieldCheck className="w-3.5 h-3.5" />
      <span>Fully Supported</span>
    </span>
  );

  if (isPartial) {
    statusBadge = (
      <span className="flex items-center gap-1 text-[11px] font-bold text-amber-400 bg-amber-500/10 border border-amber-500/30 px-2.5 py-0.5 rounded-full">
        <AlertCircle className="w-3.5 h-3.5" />
        <span>Partially Supported</span>
      </span>
    );
  } else if (isContradicted) {
    statusBadge = (
      <span className="flex items-center gap-1 text-[11px] font-bold text-red-400 bg-red-500/10 border border-red-500/30 px-2.5 py-0.5 rounded-full">
        <AlertCircle className="w-3.5 h-3.5" />
        <span>Contradicted by Source</span>
      </span>
    );
  }

  const confidencePct = Math.round(claim.confidence * 100);

  // Match evidence items linked to this claim
  const matchedEvidence = evidenceItems.filter(e => 
    claim.evidence_ids.includes(e.evidence_id)
  );
  const conflictingIds = claim.conflicting_evidence_ids || [];
  const conflictingEvidence = evidenceItems.filter(e =>
    conflictingIds.includes(e.evidence_id)
  );

  const wrapperClass =
    variant === "docked"
      ? "w-full animate-in fade-in slide-in-from-left-3 duration-200"
      : "fixed bottom-4 inset-x-4 z-50 max-w-lg mx-auto animate-in slide-in-from-bottom-5 duration-200";

  const cardClass =
    variant === "docked"
      ? "bg-slate-950 border-2 border-slate-700/90 shadow-2xl shadow-black/80 rounded-3xl text-slate-200 relative h-[min(680px,calc(100vh-6.5rem))] flex flex-col overflow-hidden"
      : "bg-slate-950 border-2 border-slate-700/90 shadow-2xl shadow-black rounded-3xl text-slate-200 relative max-h-[70vh] flex flex-col overflow-hidden";

  return (
    <div className={wrapperClass} role="region" aria-label={`Claim inspector for ${claim.claim_id}`}>
      {/* 100% Solid Opaque High-Contrast Card */}
      <div className={cardClass}>
        {/* Pinned Card Header */}
        <div className="shrink-0 px-5 pt-4 pb-3 border-b border-slate-800 bg-slate-950 flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-2">
            <span className="font-mono font-bold text-xs text-blue-400 bg-blue-500/10 border border-blue-500/20 px-2.5 py-1 rounded-lg">
              {claim.claim_id}
            </span>
            {statusBadge}
          </div>

          <div className="flex items-center gap-1">
            {canStep && (
              <div className="flex items-center gap-0.5 mr-1 bg-slate-900 border border-slate-800 rounded-lg px-1 py-0.5">
                <button
                  type="button"
                  onClick={() => handleStep(-1)}
                  title="Previous claim"
                  aria-label="Previous claim"
                  className="p-1 rounded text-slate-400 hover:text-white hover:bg-slate-800 transition-all cursor-pointer"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                </button>
                <span className="text-[10px] font-mono text-slate-400 px-1 select-none">
                  {currentIdx + 1}/{claims.length}
                </span>
                <button
                  type="button"
                  onClick={() => handleStep(1)}
                  title="Next claim"
                  aria-label="Next claim"
                  className="p-1 rounded text-slate-400 hover:text-white hover:bg-slate-800 transition-all cursor-pointer"
                >
                  <ChevronRight className="w-3.5 h-3.5" />
                </button>
              </div>
            )}
            <button
              type="button"
              onClick={handleCopy}
              title="Copy claim statement"
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-900 transition-all cursor-pointer"
            >
              {copied ? <Check className="w-4 h-4 text-emerald-400" /> : <Copy className="w-4 h-4" />}
            </button>
            <button
              type="button"
              onClick={onClose}
              title="Close inspector (Esc)"
              aria-label="Close claim inspector"
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-900 transition-all cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Scrollable Middle Body */}
        <div ref={bodyScrollRef} className="flex-1 min-h-0 overflow-y-auto px-5 py-4 space-y-4">
        {/* Claim Core Statement */}
        <div className="space-y-1.5">
          <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider flex items-center gap-1">
            <Quote className="w-3.5 h-3.5 text-blue-400" />
            <span>Verified Claim Statement</span>
          </span>
          <div className="p-3.5 rounded-2xl bg-slate-900/90 border border-slate-800 text-xs text-slate-100 font-medium leading-relaxed italic">
            &ldquo;{claim.text}&rdquo;
          </div>
        </div>

        {/* Source Document & Provenance Locators */}
        <div className="space-y-2 pt-1">
          <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider flex items-center gap-1">
            <FileText className="w-3.5 h-3.5 text-blue-400" />
            <span>Source Documents & Locators ({matchedEvidence.length || claim.evidence_ids.length})</span>
          </span>

          {matchedEvidence.length === 0 ? (
            <div className="p-3 rounded-2xl bg-slate-900/60 border border-slate-800 text-xs text-slate-400 space-y-1">
              <div className="flex items-center gap-2 text-slate-300">
                <FileText className="w-3.5 h-3.5 text-blue-400" />
                <span className="font-semibold">Matched Source ID:</span>
                <span className="font-mono text-slate-300">{claim.evidence_ids.join(", ") || "Indexed Document"}</span>
              </div>
              <p className="text-[11px] text-slate-500">
                {claim.verification_notes || "Verified against active document collection."}
              </p>
            </div>
          ) : (
            <div className="space-y-2.5">
              {matchedEvidence.map((ev) => {
                const isInternal = ev.source_type === "internal_upload" && Boolean(ev.source_id);
                const extUrl = !isInternal ? safeHttpUrl(ev.source_url) : "";
                return (
                <div key={ev.evidence_id} className="p-3 rounded-2xl bg-slate-900/80 border border-slate-800 space-y-2">
                  <div className="flex items-center justify-between gap-2 text-xs flex-wrap">
                    <div className="flex items-center gap-2 text-blue-300 font-semibold overflow-hidden min-w-0">
                      <FileText className="w-4 h-4 text-blue-400 shrink-0" />
                      <span className="truncate">{ev.source_title}</span>
                    </div>
                    {ev.locator && (
                      isInternal && onInspectEvidence ? (
                        <button
                          type="button"
                          onClick={() => onInspectEvidence(ev, claim.claim_id)}
                          title="Open in source document viewer"
                          className="flex items-center gap-1 text-[10px] text-emerald-300 hover:text-emerald-200 font-mono bg-slate-950 hover:bg-emerald-950/40 px-2 py-0.5 rounded-full border border-slate-800 hover:border-emerald-500/40 shrink-0 transition-colors cursor-pointer"
                        >
                          <MapPin className="w-3 h-3 text-emerald-400" />
                          <span className="truncate max-w-[140px]">{ev.locator}</span>
                        </button>
                      ) : (
                        <span className="flex items-center gap-1 text-[10px] text-slate-400 font-mono bg-slate-950 px-2 py-0.5 rounded-full border border-slate-800 shrink-0">
                          <MapPin className="w-3 h-3 text-emerald-400" />
                          <span>{ev.locator}</span>
                        </span>
                      )
                    )}
                  </div>

                  {/* Matched Excerpt Passage */}
                  {ev.passage && (
                    <div className="p-2.5 rounded-xl bg-slate-950/80 border border-slate-800 text-[11px] text-slate-300 leading-relaxed font-sans break-words">
                      <span className="text-slate-500 font-semibold block mb-0.5">Exact Matched Excerpt:</span>
                      &ldquo;{ev.passage}&rdquo;
                    </div>
                  )}

                  {isInternal && onInspectEvidence && (
                    <button
                      type="button"
                      onClick={() => onInspectEvidence(ev, claim.claim_id)}
                      className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-blue-300 hover:text-blue-200 transition-colors cursor-pointer"
                    >
                      <BookOpen className="w-3.5 h-3.5" />
                      <span>View in Source</span>
                    </button>
                  )}
                  {extUrl && (
                    <a
                      href={extUrl}
                      target="_blank"
                      rel="noopener noreferrer nofollow"
                      className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-400 hover:text-blue-300 underline"
                    >
                      <ExternalLink className="w-3 h-3" />
                      <span>Open Web Source</span>
                    </a>
                  )}
                </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Conflicting Evidence Warning */}
        {conflictingIds.length > 0 && (
          <div className="space-y-2 pt-1">
            <span className="text-[11px] font-bold text-red-400 uppercase tracking-wider flex items-center gap-1">
              <AlertCircle className="w-3.5 h-3.5 text-red-400" />
              <span>Conflicting Evidence Detected ({conflictingIds.length})</span>
            </span>
            <div className="space-y-2">
              {conflictingEvidence.length > 0 ? conflictingEvidence.map((ev) => {
                const isInternal = ev.source_type === "internal_upload" && Boolean(ev.source_id);
                const extUrl = !isInternal ? safeHttpUrl(ev.source_url) : "";
                return (
                <div key={ev.evidence_id} className="p-2.5 rounded-xl bg-red-950/25 border border-red-500/30 text-[11px] text-red-200 space-y-1.5">
                  <div className="font-semibold text-red-300">{ev.source_title} ({ev.evidence_id})</div>
                  {ev.passage && <p className="leading-relaxed">&ldquo;{ev.passage}&rdquo;</p>}
                  {isInternal && onInspectEvidence && (
                    <button
                      type="button"
                      onClick={() => onInspectEvidence(ev, claim.claim_id)}
                      className="inline-flex items-center gap-1 text-[10px] font-semibold text-red-200 hover:text-white underline cursor-pointer"
                    >
                      <BookOpen className="w-3 h-3" />
                      <span>View in Source</span>
                    </button>
                  )}
                  {extUrl && (
                    <a
                      href={extUrl}
                      target="_blank"
                      rel="noopener noreferrer nofollow"
                      className="inline-flex items-center gap-1 text-[10px] font-semibold text-red-200 hover:text-white underline"
                    >
                      <ExternalLink className="w-3 h-3" />
                      <span>Open Web Source</span>
                    </a>
                  )}
                </div>
                );
              }) : (
                <div className="p-2.5 rounded-xl bg-red-950/25 border border-red-500/30 text-[11px] text-red-300 font-mono">
                  {conflictingIds.join(", ")}
                </div>
              )}
            </div>
          </div>
        )}

        {/* Verification Note & Audit Assessment */}
        <div className="space-y-1 text-xs pt-1">
          <span className="font-bold text-slate-400 text-[11px] uppercase tracking-wider flex items-center gap-1">
            <FileCheck className="w-3.5 h-3.5 text-emerald-400" />
            <span>NLI Entailment Audit Note</span>
          </span>
          <p className="text-slate-300 text-xs pl-0.5 leading-relaxed">
            {claim.verification_notes || "Direct quote matched in document collection."}
          </p>
        </div>
        </div>

        {/* Pinned Confidence & Citations Footer */}
        <div className="shrink-0 px-5 py-3.5 border-t border-slate-800 bg-slate-900/40 space-y-2">
          <div className="flex items-center gap-2.5">
            <span className="text-[11px] text-slate-400 shrink-0">Confidence</span>
            <div className="flex-1 h-2 rounded-full bg-slate-900 overflow-hidden border border-slate-800">
              <div
                className={`h-full rounded-full transition-all ${
                  isSupported ? "bg-emerald-500" : isPartial ? "bg-amber-500" : "bg-red-500"
                }`}
                style={{ width: `${confidencePct}%` }}
              />
            </div>
            <span className="font-mono text-[11px] font-bold text-slate-200 shrink-0 w-9 text-right">
              {confidencePct}%
            </span>
          </div>

          <div className="flex items-center justify-between gap-2 flex-wrap">
            <span className="text-[11px] text-slate-400 shrink-0">Citations</span>
            {claim.evidence_ids.length > 0 ? (
              <div className="flex flex-wrap items-center gap-1.5 justify-end">
                {claim.evidence_ids.map((id) => (
                  <span
                    key={id}
                    className="px-2 py-0.5 rounded-md bg-slate-900 border border-slate-800 font-mono text-[10px] text-slate-300"
                  >
                    {id}
                  </span>
                ))}
              </div>
            ) : (
              <span className="font-mono text-[10px] text-slate-500">None</span>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
