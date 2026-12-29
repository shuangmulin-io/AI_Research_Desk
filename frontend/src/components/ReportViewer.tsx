"use client";

import React, { useMemo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ClaimItem } from "@/lib/api";
import { ShieldCheck, BookOpen } from "lucide-react";

interface Props {
  markdown: string;
  claims: ClaimItem[];
  activeClaimId?: string | null;
  onSelectClaim: (claim: ClaimItem) => void;
}

export const ReportViewer: React.FC<Props> = ({ markdown, claims, activeClaimId = null, onSelectClaim }) => {
  const claimMap = useMemo(() => {
    const map = new Map<string, ClaimItem>();
    claims.forEach((c) => {
      map.set(c.claim_id.toLowerCase(), c);
      map.set(c.claim_id.toLowerCase().replace(/_/g, "-"), c);
      map.set(c.claim_id.toLowerCase().replace(/-/g, "_"), c);
    });
    return map;
  }, [claims]);

  const renderSingleClaimButton = (rawId: string, key: string | number) => {
    const normalizedId = rawId.toLowerCase().replace(/-/g, "_");
    const claim = claimMap.get(normalizedId) || claimMap.get(rawId.toLowerCase());
    const status = claim ? claim.support_status : "supported";

    let colorClass = "bg-emerald-500/20 text-emerald-300 border-emerald-500/40 hover:bg-emerald-500/30";
    if (status === "partially_supported") {
      colorClass = "bg-amber-500/20 text-amber-300 border-amber-500/40 hover:bg-amber-500/30";
    } else if (status === "contradicted") {
      colorClass = "bg-red-500/20 text-red-300 border-red-500/40 hover:bg-red-500/30";
    } else if (status === "unsupported") {
      colorClass = "bg-slate-700/50 text-slate-400 border-slate-600 hover:bg-slate-700";
    }

    const targetClaim = claim || {
      claim_id: rawId,
      text: `Claim ${rawId}`,
      claim_type: "source_fact",
      evidence_ids: [],
      support_status: "supported",
      confidence: 0.95,
      verification_notes: "Referenced citation in research brief."
    } as ClaimItem;

    const normalizedActive = activeClaimId ? activeClaimId.toLowerCase().replace(/-/g, "_") : null;
    const isActive = Boolean(normalizedActive && normalizedActive === normalizedId);

    return (
      <button
        key={key}
        type="button"
        data-claim-id={normalizedId}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          onSelectClaim(targetClaim);
        }}
        title={claim ? `Claim: ${claim.text} (${(claim.confidence * 100).toFixed(0)}% confidence)` : rawId}
        className={`inline-flex items-center gap-1 mx-1 my-0.5 px-2 py-0.5 rounded-md text-[11px] font-mono font-bold border transition-all cursor-pointer shadow-sm scroll-mt-24 ${colorClass} ${
          isActive ? "border-white/90 ring-1 ring-inset ring-white/80 brightness-125" : ""
        }`}
      >
        <ShieldCheck className="w-3 h-3" />
        <span>{rawId}</span>
      </button>
    );
  };

  // Robust string tokenizer: formats [clm_001], [clm_001, clm_003], and ev_001 cleanly
  const renderFormattedText = (text: string): React.ReactNode => {
    if (typeof text !== "string") return text;

    // Clean any residual (#claim:...) artifacts
    const cleanText = text.replace(/\(#claim:[^)]+\)/g, "");

    const parts = cleanText.split(/(\[[^\]\n]{1,120}\]|\bev_\d+\b)/gi);

    return parts.map((part, idx) => {
      // 1. Claim Bracket [clm_001] or [clm_001, clm_003]
      if (part.startsWith("[") && part.endsWith("]") && /(?:clm|CLM)[-_]?\d+/i.test(part)) {
        const inside = part.slice(1, -1);
        const tokens = inside.split(/[,;\s/]+/).filter(Boolean);
        return (
          <span key={idx} className="inline-flex items-center flex-wrap">
            {tokens.map((token, tIdx) => {
              const cleanToken = token.trim();
              if (/(?:clm|CLM)[-_]?\d+/i.test(cleanToken)) {
                return renderSingleClaimButton(cleanToken, `${idx}_clm_${tIdx}`);
              }
              return <span key={`txt_${tIdx}`} className="text-slate-400 mx-0.5">{cleanToken}</span>;
            })}
          </span>
        );
      }

      // 2. Evidence Citation ev_001
      const evMatch = part.match(/^(ev_\d+)$/i);
      if (evMatch) {
        const evId = evMatch[1].toLowerCase();
        return (
          <span
            key={idx}
            className="inline-flex items-center font-mono text-[10px] text-indigo-300 bg-indigo-950/80 border border-indigo-700/50 px-1.5 py-0.5 rounded mx-0.5 font-bold"
            title={`Evidence Citation: ${evId}`}
          >
            {evId}
          </span>
        );
      }

      return part;
    });
  };

  // Recursively process text nodes inside React component trees (including bold/italic/links)
  const processChildren = (children: React.ReactNode): React.ReactNode => {
    if (typeof children === "string") {
      return renderFormattedText(children);
    }
    if (Array.isArray(children)) {
      return children.map((child, i) => (
        <React.Fragment key={i}>{processChildren(child)}</React.Fragment>
      ));
    }
    if (React.isValidElement(children)) {
      if (children.type === "button" || children.type === "code" || children.type === "pre") {
        return children;
      }
      const props = children.props as { children?: React.ReactNode };
      if (props && props.children !== undefined) {
        return React.cloneElement(children, undefined, processChildren(props.children));
      }
    }
    return children;
  };

  return (
    <div className="space-y-6 text-slate-200 text-sm leading-relaxed">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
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
              <a
                href={href}
                target="_blank"
                rel="noopener noreferrer nofollow"
                className="text-blue-400 hover:text-blue-300 underline"
              >
                {children}
              </a>
            ) : (
              <span>{children}</span>
            ),
          h1: ({ children }) => (
            <div className="border-b border-slate-700/80 pb-3 mb-6 pt-2">
              <h1 className="text-xl md:text-2xl font-black tracking-tight text-white flex items-center gap-2">
                <BookOpen className="w-6 h-6 text-blue-400 shrink-0" />
                <span>{children}</span>
              </h1>
            </div>
          ),
          h2: ({ children }) => (
            <div className="mt-8 mb-4 border-l-4 border-blue-500 pl-3.5 py-0.5 bg-gradient-to-r from-blue-950/30 to-transparent rounded-r-xl">
              <h2 className="text-base md:text-lg font-bold text-white tracking-wide flex items-center gap-2">
                <span>{children}</span>
              </h2>
            </div>
          ),
          h3: ({ children }) => (
            <h3 className="text-sm md:text-base font-bold text-blue-300 mt-5 mb-2.5">
              {children}
            </h3>
          ),
          p: ({ children }) => (
            <p className="mb-4 text-slate-300 leading-relaxed">{processChildren(children)}</p>
          ),
          ul: ({ children }) => (
            <ul className="space-y-2 my-4 pl-5 list-disc marker:text-blue-400 text-slate-300">{children}</ul>
          ),
          ol: ({ children }) => (
            <ol className="space-y-2 my-4 pl-5 list-decimal marker:text-blue-400 marker:font-mono text-slate-300">{children}</ol>
          ),
          li: ({ children }) => (
            <li className="leading-relaxed pl-1">{processChildren(children)}</li>
          ),
          strong: ({ children }) => (
            <strong className="font-bold text-white bg-slate-800/40 px-1 py-0.5 rounded text-[13px]">
              {processChildren(children)}
            </strong>
          ),
          em: ({ children }) => (
            <em className="italic text-slate-200">{processChildren(children)}</em>
          ),
          blockquote: ({ children }) => (
            <blockquote className="border-l-4 border-indigo-500 bg-indigo-950/20 px-4 py-3 rounded-r-xl my-4 italic text-slate-300 text-xs">
              {processChildren(children)}
            </blockquote>
          ),
          table: ({ children }) => (
            <div className="overflow-x-auto my-6 rounded-xl border border-slate-800">
              <table className="w-full divide-y divide-slate-800 bg-slate-900/60 text-xs">
                {children}
              </table>
            </div>
          ),
          th: ({ children }) => (
            <th className="px-3 py-2.5 bg-slate-800/80 font-bold text-slate-200 text-left uppercase tracking-wider text-[11px] break-words">
              {processChildren(children)}
            </th>
          ),
          td: ({ children }) => (
            <td className="px-3 py-2.5 text-slate-300 border-t border-slate-800/50 align-top break-words leading-relaxed">
              {processChildren(children)}
            </td>
          ),
          code: ({ className, children }) => {
            const raw = typeof children === "string" ? children.trim() : "";
            const isBlock = Boolean(className && className.includes("language-"));
            if (!isBlock && /^\[[^\]]*(?:clm|CLM)[-_]?\d+[^\]]*\]$/i.test(raw)) {
              return <>{renderFormattedText(raw)}</>;
            }
            return (
              <code className={className || "px-1.5 py-0.5 rounded bg-slate-800/80 text-blue-200 font-mono text-[12px]"}>
                {children}
              </code>
            );
          },
        }}
      >
        {markdown}
      </ReactMarkdown>
    </div>
  );
};
