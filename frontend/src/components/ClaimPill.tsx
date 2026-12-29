"use client";

import React from "react";
import { ClaimItem } from "@/lib/api";
import { CheckCircle2, AlertTriangle, XCircle, HelpCircle } from "lucide-react";

interface Props {
  claim: ClaimItem;
  isActive?: boolean;
  onClick?: () => void;
}

export const ClaimPill: React.FC<Props> = ({ claim, isActive = false, onClick }) => {
  const getStatusConfig = () => {
    switch (claim.support_status) {
      case "supported":
        return {
          bg: "bg-emerald-500/10 border-emerald-500/30 text-emerald-400 hover:bg-emerald-500/20",
          icon: <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />,
          label: "Supported"
        };
      case "partially_supported":
        return {
          bg: "bg-amber-500/10 border-amber-500/30 text-amber-400 hover:bg-amber-500/20",
          icon: <AlertTriangle className="w-3.5 h-3.5 text-amber-400" />,
          label: "Partial"
        };
      case "contradicted":
        return {
          bg: "bg-rose-500/10 border-rose-500/30 text-rose-400 hover:bg-rose-500/20",
          icon: <XCircle className="w-3.5 h-3.5 text-rose-400" />,
          label: "Contradicted"
        };
      default:
        return {
          bg: "bg-slate-500/10 border-slate-500/30 text-slate-400 hover:bg-slate-500/20",
          icon: <HelpCircle className="w-3.5 h-3.5 text-slate-400" />,
          label: "Unsupported"
        };
    }
  };

  const config = getStatusConfig();

  return (
    <button
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border transition-all cursor-pointer ${config.bg} ${
        isActive ? "ring-2 ring-white/80 ring-offset-1 ring-offset-slate-950 brightness-110 shadow-md" : ""
      }`}
      title={`Click to inspect evidence for ${claim.claim_id}: ${claim.verification_notes || claim.text}`}
    >
      {config.icon}
      <span>{claim.claim_id}</span>
      <span className="opacity-60">• {config.label}</span>
    </button>
  );
};
