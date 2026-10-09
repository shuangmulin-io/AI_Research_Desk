"use client";

import React, { useState } from "react";
import { ClaimItem, EvidenceItem } from "@/lib/api";
import { ShieldCheck, X, Check, Copy, AlertCircle, FileCheck, FileText, MapPin, Quote, Sparkles } from "lucide-react";

interface Props {
  claim: ClaimItem | null;
  evidenceItems?: EvidenceItem[];
  onClose: () => void;
}

export const ClaimInspectorCard: React.FC<Props> = ({ claim, evidenceItems = [], onClose }) => {
  const [copied, setCopied] = useState(false);

  if (!claim) return null;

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

  return (
    <div className="fixed bottom-6 right-6 z-50 w-full max-w-lg animate-in slide-in-from-bottom-5 duration-200">
      {/* 100% Solid Opaque High-Contrast Card */}
      <div className="bg-slate-950 border-2 border-slate-700/90 shadow-2xl shadow-black rounded-3xl p-6 space-y-4 text-slate-200 relative max-h-[80vh] overflow-y-auto">
        {/* Card Header */}
        <div className="flex items-center justify-between border-b border-slate-800 pb-3">
          <div className="flex items-center gap-2">
            <span className="font-mono font-bold text-xs text-blue-400 bg-blue-500/10 border border-blue-500/20 px-2.5 py-1 rounded-lg">
              {claim.claim_id}
            </span>
            {statusBadge}
          </div>

          <div className="flex items-center gap-1.5">
            <button
              onClick={handleCopy}
              title="Copy claim statement"
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-900 transition-all cursor-pointer"
            >
              {copied ? <Check className="w-4 h-4 text-emerald-400" /> : <Copy className="w-4 h-4" />}
            </button>
            <button
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-900 transition-all cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Claim Core Statement */}
        <div className="space-y-1.5">
          <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider flex items-center gap-1">
            <Quote className="w-3.5 h-3.5 text-blue-400" />
            <span>Verified Claim Statement</span>
          </span>
          <div className="p-3.5 rounded-2xl bg-slate-900/90 border border-slate-800 text-xs text-slate-100 font-medium leading-relaxed italic">
            "{claim.text}"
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
            <div className="space-y-2.5 max-h-48 overflow-y-auto pr-1">
              {matchedEvidence.map((ev) => (
                <div key={ev.evidence_id} className="p-3 rounded-2xl bg-slate-900/80 border border-slate-800 space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <div className="flex items-center gap-2 text-blue-300 font-semibold overflow-hidden">
                      <FileText className="w-4 h-4 text-blue-400 shrink-0" />
                      <span className="truncate">{ev.source_title}</span>
                    </div>
                    {ev.locator && (
                      <span className="flex items-center gap-1 text-[10px] text-slate-400 font-mono bg-slate-950 px-2 py-0.5 rounded-full border border-slate-800 shrink-0">
                        <MapPin className="w-3 h-3 text-emerald-400" />
                        <span>{ev.locator}</span>
                      </span>
                    )}
                  </div>

                  {/* Matched Excerpt Passage */}
                  {ev.passage && (
                    <div className="p-2.5 rounded-xl bg-slate-950/80 border border-slate-800 text-[11px] text-slate-300 leading-relaxed font-sans">
                      <span className="text-slate-500 font-semibold block mb-0.5">Exact Matched Excerpt:</span>
                      "{ev.passage}"
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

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

        {/* Confidence Gauge Footer */}
        <div className="pt-2.5 border-t border-slate-800 flex items-center justify-between text-xs">
          <div className="flex items-center gap-2">
            <span className="text-[11px] text-slate-500">Confidence:</span>
            <div className="w-20 h-2 rounded-full bg-slate-900 overflow-hidden border border-slate-800">
              <div
                className={`h-full rounded-full ${
                  isSupported ? "bg-emerald-500" : isPartial ? "bg-amber-500" : "bg-red-500"
                }`}
                style={{ width: `${confidencePct}%` }}
              />
            </div>
            <span className="font-mono text-[11px] font-bold text-slate-300">{confidencePct}%</span>
          </div>

          <div className="text-[11px] text-slate-500">
            Citations: <span className="font-mono text-slate-300">{claim.evidence_ids.join(", ") || "None"}</span>
          </div>
        </div>
      </div>
    </div>
  );
};
