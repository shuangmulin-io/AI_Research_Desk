"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, DocumentPreview, DocumentPreviewBlock } from "@/lib/api";
import {
  X, FileText, MapPin, Search, ChevronLeft, ChevronRight, ChevronUp, ChevronDown,
  AlertTriangle, ExternalLink, Loader2, LocateFixed, BookOpen
} from "lucide-react";

export interface DocumentViewerTarget {
  documentId: string;
  title: string;
  locator?: string;
  passage?: string;
  claimId?: string;
  sourceUrl?: string;
}

interface Props {
  target: DocumentViewerTarget;
  onClose: () => void;
}

interface MatchRange {
  start: number;
  end: number;
  kind: "cited" | "search";
}

function findWhitespaceNormalizedRange(haystack: string, needle: string): { start: number; end: number } | null {
  const normChars: string[] = [];
  const origIndices: number[] = [];
  let lastWasSpace = true;

  for (let i = 0; i < haystack.length; i++) {
    const ch = haystack[i];
    if (/\s/.test(ch)) {
      if (!lastWasSpace) {
        normChars.push(" ");
        origIndices.push(i);
        lastWasSpace = true;
      }
    } else {
      normChars.push(ch.toLowerCase());
      origIndices.push(i);
      lastWasSpace = false;
    }
  }
  const normHaystack = normChars.join("");
  const normNeedle = needle.replace(/\s+/g, " ").trim().toLowerCase();
  if (!normNeedle || normNeedle.length < 8) return null;

  const idx = normHaystack.indexOf(normNeedle);
  if (idx === -1) return null;
  const start = origIndices[idx];
  const endOrigIdx = idx + normNeedle.length - 1;
  const end = endOrigIdx < origIndices.length ? origIndices[endOrigIdx] + 1 : haystack.length;
  return { start, end };
}

function findCitedRange(text: string, passage?: string): { start: number; end: number } | null {
  if (!text || !passage) return null;
  const trimmed = passage.trim();
  if (!trimmed) return null;

  // 1. Exact case-insensitive substring
  const lowerText = text.toLowerCase();
  const lowerNeedle = trimmed.toLowerCase();
  const exactIdx = lowerText.indexOf(lowerNeedle);
  if (exactIdx !== -1) {
    return { start: exactIdx, end: exactIdx + trimmed.length };
  }

  // 2. Whitespace-normalized substring
  const normRange = findWhitespaceNormalizedRange(text, trimmed);
  if (normRange) return normRange;

  // 3. Longest sentence/clause anchor fallback (>= 24 chars)
  const candidates = trimmed
    .split(/(?<=[.!?])\s+|\n+/)
    .map((s) => s.trim())
    .filter((s) => s.length >= 24)
    .sort((a, b) => b.length - a.length);

  for (const clause of candidates.slice(0, 6)) {
    const cIdx = lowerText.indexOf(clause.toLowerCase());
    if (cIdx !== -1) {
      return { start: cIdx, end: cIdx + clause.length };
    }
    const cNorm = findWhitespaceNormalizedRange(text, clause);
    if (cNorm) return cNorm;
  }

  return null;
}

function countSearchMatchesInText(
  text: string,
  citedPassage: string | undefined,
  searchQuery: string
): number {
  const sq = searchQuery.trim().toLowerCase();
  if (!text || sq.length < 2) return 0;

  const cited = findCitedRange(text, citedPassage);
  const lowerText = text.toLowerCase();
  let pos = 0;
  let count = 0;
  while (pos < lowerText.length && count < 40) {
    const idx = lowerText.indexOf(sq, pos);
    if (idx === -1) break;
    const overlapsCited = cited ? idx < cited.end && idx + sq.length > cited.start : false;
    if (!overlapsCited) {
      count += 1;
    }
    pos = idx + sq.length;
  }
  return count;
}

function countSearchMatchesInPreview(
  preview: DocumentPreview | null,
  searchQuery: string,
  citedPassage?: string
): number {
  if (!preview || searchQuery.trim().length < 2) return 0;
  let total = 0;
  for (const sec of preview.sections) {
    for (const block of sec.blocks) {
      if (block.content_type === "table") {
        const parsed = parseMarkdownTable(block.text);
        if (parsed) {
          for (const h of parsed.headers) {
            total += countSearchMatchesInText(h, citedPassage, searchQuery);
          }
          for (const row of parsed.rows) {
            for (const cell of row) {
              total += countSearchMatchesInText(cell, citedPassage, searchQuery);
            }
          }
          continue;
        }
      }
      total += countSearchMatchesInText(block.text, citedPassage, searchQuery);
    }
  }
  return total;
}

function renderHighlightedText(
  text: string,
  citedPassage: string | undefined,
  searchQuery: string,
  isFirstCitedRef: { used: boolean },
  searchCounter?: { count: number },
  activeSearchIndex?: number
): React.ReactNode {
  if (!text) return null;

  const ranges: MatchRange[] = [];

  const cited = findCitedRange(text, citedPassage);
  if (cited) {
    ranges.push({ start: cited.start, end: cited.end, kind: "cited" });
  }

  const sq = searchQuery.trim().toLowerCase();
  if (sq.length >= 2) {
    const lowerText = text.toLowerCase();
    let pos = 0;
    let count = 0;
    while (pos < lowerText.length && count < 40) {
      const idx = lowerText.indexOf(sq, pos);
      if (idx === -1) break;
      const overlapsCited = ranges.some(
        (r) => r.kind === "cited" && idx < r.end && idx + sq.length > r.start
      );
      if (!overlapsCited) {
        ranges.push({ start: idx, end: idx + sq.length, kind: "search" });
        count += 1;
      }
      pos = idx + sq.length;
    }
  }

  if (ranges.length === 0) return text;

  ranges.sort((a, b) => a.start - b.start);

  const nodes: React.ReactNode[] = [];
  let cursor = 0;
  for (let i = 0; i < ranges.length; i++) {
    const r = ranges[i];
    if (r.start < cursor) continue;
    if (r.start > cursor) {
      nodes.push(<React.Fragment key={`t_${i}`}>{text.slice(cursor, r.start)}</React.Fragment>);
    }
    const slice = text.slice(r.start, r.end);
    if (r.kind === "cited") {
      const isFirst = !isFirstCitedRef.used;
      isFirstCitedRef.used = true;
      nodes.push(
        <mark
          key={`c_${i}`}
          data-cited-highlight={isFirst ? "true" : "secondary"}
          className="bg-amber-400/25 text-amber-100 border border-amber-400/50 rounded px-1 py-0.5 scroll-mt-24"
        >
          {slice}
        </mark>
      );
    } else {
      const matchIdx = searchCounter ? searchCounter.count++ : -1;
      const isActiveMatch = matchIdx >= 0 && matchIdx === activeSearchIndex;
      nodes.push(
        <mark
          key={`s_${i}`}
          data-search-match-index={matchIdx}
          className={
            isActiveMatch
              ? "bg-cyan-400/40 text-white ring-2 ring-cyan-300/90 rounded px-0.5 scroll-mt-24"
              : "bg-blue-500/30 text-blue-100 rounded px-0.5 scroll-mt-24"
          }
        >
          {slice}
        </mark>
      );
    }
    cursor = r.end;
  }
  if (cursor < text.length) {
    nodes.push(<React.Fragment key="tail">{text.slice(cursor)}</React.Fragment>);
  }
  return nodes;
}

function parseMarkdownTable(raw: string): { headers: string[]; rows: string[][] } | null {
  const lines = raw
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l.startsWith("|"));
  if (lines.length < 2) return null;

  const splitRow = (line: string) =>
    line
      .replace(/^\|/, "")
      .replace(/\|$/, "")
      .split(/(?<!\\)\|/)
      .map((cell) => cell.replace(/\\\|/g, "|").trim());

  const headers = splitRow(lines[0]);
  const startIdx = /^[\s|:-]+$/.test(lines[1]) ? 2 : 1;
  const rows = lines.slice(startIdx).map(splitRow);
  return { headers, rows };
}

function formatMimeBadge(mime: string): string {
  switch (mime) {
    case "application/pdf":
      return "PDF";
    case "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
      return "DOCX";
    case "text/markdown":
      return "MD";
    case "text/html":
      return "WEB";
    default:
      return "TXT";
  }
}

export const DocumentViewerModal: React.FC<Props> = ({ target, onClose }) => {
  const [preview, setPreview] = useState<DocumentPreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [activeSearchIndex, setActiveSearchIndex] = useState(0);
  const [activeSectionIndex, setActiveSectionIndex] = useState<number>(0);

  const readerRef = useRef<HTMLDivElement>(null);
  const sectionRefs = useRef<Map<number, HTMLElement>>(new Map());
  const scrollAttemptedRef = useRef(false);
  const backdropMouseDownRef = useRef(false);

  const SECTION_WINDOW_SIZE = 50;

  // Initial fetch centered around target.locator if provided
  useEffect(() => {
    let cancelled = false;
    api
      .getDocumentPreview(target.documentId, {
        locator: target.locator,
        sectionOffset: 0,
        sectionLimit: SECTION_WINDOW_SIZE,
      })
      .then((data) => {
        if (cancelled) return;
        setPreview(data);
        setLoading(false);
        const initialIdx =
          data.matched_section_index !== null
            ? data.matched_section_index
            : data.sections[0]?.index ?? 0;
        setActiveSectionIndex(initialIdx);
      })
      .catch((err: any) => {
        if (cancelled) return;
        setError(err?.message || "Could not load document preview.");
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [target.documentId, target.locator]);

  // Escape closes ONLY this top modal
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [onClose]);

  // Auto-scroll to first cited highlight once preview renders
  useEffect(() => {
    if (!preview || loading || scrollAttemptedRef.current) return;
    scrollAttemptedRef.current = true;
    const timer = window.setTimeout(() => {
      const container = readerRef.current;
      if (!container) return;
      const mark = container.querySelector<HTMLElement>('[data-cited-highlight="true"]');
      if (mark) {
        mark.scrollIntoView({ behavior: "smooth", block: "center" });
        return;
      }
      if (preview.matched_section_index !== null) {
        const secEl = sectionRefs.current.get(preview.matched_section_index);
        secEl?.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    }, 60);
    return () => window.clearTimeout(timer);
  }, [preview, loading]);

  const jumpToCitedPassage = () => {
    if (!preview) return;
    const container = readerRef.current;
    const mark = container?.querySelector<HTMLElement>('[data-cited-highlight="true"]');
    if (mark) {
      mark.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    if (preview.matched_section_index !== null) {
      navigateToSection(preview.matched_section_index);
    }
  };

  const navigateToSection = (sectionIndex: number) => {
    if (!preview) return;
    const bounded = Math.max(0, Math.min(preview.total_sections - 1, sectionIndex));
    setActiveSectionIndex(bounded);

    const isLoaded = preview.sections.some((s) => s.index === bounded);
    if (isLoaded) {
      const el = sectionRefs.current.get(bounded);
      el?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }

    const newOffset = Math.max(0, Math.floor(bounded / SECTION_WINDOW_SIZE) * SECTION_WINDOW_SIZE);
    setLoading(true);
    api
      .getDocumentPreview(target.documentId, {
        locator: target.locator,
        sectionOffset: newOffset,
        sectionLimit: SECTION_WINDOW_SIZE,
      })
      .then((data) => {
        setPreview(data);
        setLoading(false);
        window.setTimeout(() => {
          const el = sectionRefs.current.get(bounded);
          el?.scrollIntoView({ behavior: "smooth", block: "start" });
        }, 40);
      })
      .catch((err: any) => {
        setError(err?.message || "Failed to load section.");
        setLoading(false);
      });
  };

  const safeExternalUrl = useMemo(() => {
    const raw = preview?.source_url || target.sourceUrl || "";
    try {
      const parsed = new URL(raw);
      return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : "";
    } catch {
      return "";
    }
  }, [preview?.source_url, target.sourceUrl]);

  const totalSearchMatches = useMemo(
    () => countSearchMatchesInPreview(preview, searchQuery, target.passage),
    [preview, searchQuery, target.passage]
  );

  const boundedSearchIndex =
    totalSearchMatches > 0 ? Math.min(activeSearchIndex, totalSearchMatches - 1) : 0;

  const goToNextMatch = () => {
    if (totalSearchMatches === 0) return;
    setActiveSearchIndex((prev) => (prev + 1) % totalSearchMatches);
  };

  const goToPrevMatch = () => {
    if (totalSearchMatches === 0) return;
    setActiveSearchIndex((prev) => (prev - 1 + totalSearchMatches) % totalSearchMatches);
  };

  // Auto-scroll to active search match & keep TOC synced
  useEffect(() => {
    if (searchQuery.trim().length < 2 || totalSearchMatches === 0 || !preview) return;
    const container = readerRef.current;
    if (!container) return;
    const el = container.querySelector<HTMLElement>(
      `[data-search-match-index="${boundedSearchIndex}"]`
    );
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      const secAttr = el.closest<HTMLElement>("[data-section-index]")?.dataset.sectionIndex;
      if (secAttr !== undefined) {
        const parsedSec = Number(secAttr);
        if (!Number.isNaN(parsedSec)) {
          setActiveSectionIndex(parsedSec);
        }
      }
    }
  }, [searchQuery, boundedSearchIndex, preview, totalSearchMatches]);

  const citedRefCounter = { used: false };
  const searchCounter = { count: 0 };

  const renderBlock = (block: DocumentPreviewBlock) => {
    if (block.content_type === "table") {
      const parsed = parseMarkdownTable(block.text);
      if (parsed) {
        return (
          <div key={block.block_id} className="space-y-1.5">
            <div className="flex items-center gap-2 text-[10px] font-mono text-slate-500">
              <span className="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
                TABLE
              </span>
              {block.locator && <span className="truncate">{block.locator}</span>}
            </div>
            <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/80">
              <table className="min-w-full divide-y divide-slate-800 text-xs">
                <thead className="bg-slate-900">
                  <tr>
                    {parsed.headers.map((h, i) => (
                      <th
                        key={i}
                        className="px-3 py-2 text-left font-bold text-slate-200 uppercase tracking-wider text-[10px]"
                      >
                        {renderHighlightedText(
                          h,
                          target.passage,
                          searchQuery,
                          citedRefCounter,
                          searchCounter,
                          boundedSearchIndex
                        )}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {parsed.rows.map((row, rIdx) => (
                    <tr key={rIdx} className="hover:bg-slate-900/40">
                      {row.map((cell, cIdx) => (
                        <td key={cIdx} className="px-3 py-2 text-slate-300 align-top">
                          {renderHighlightedText(
                            cell,
                            target.passage,
                            searchQuery,
                            citedRefCounter,
                            searchCounter,
                            boundedSearchIndex
                          )}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        );
      }
    }

    return (
      <div key={block.block_id} className="space-y-1">
        {(block.ocr || (block.heading && block.content_type === "ocr_text")) && (
          <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-mono bg-amber-500/15 text-amber-300 border border-amber-500/30">
            OCR
          </span>
        )}
        <p className="text-sm text-slate-200 leading-7 whitespace-pre-wrap break-words font-sans">
          {renderHighlightedText(
            block.text,
            target.passage,
            searchQuery,
            citedRefCounter,
            searchCounter,
            boundedSearchIndex
          )}
        </p>
      </div>
    );
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="source-viewer-title"
      onMouseDown={(e) => {
        backdropMouseDownRef.current = e.target === e.currentTarget;
      }}
      onClick={(e) => {
        if (backdropMouseDownRef.current && e.target === e.currentTarget) {
          onClose();
        }
        backdropMouseDownRef.current = false;
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-md p-3 md:p-6"
    >
      <div className="bg-slate-950 border border-slate-700/90 rounded-3xl shadow-2xl w-full max-w-6xl h-[88vh] flex flex-col overflow-hidden text-slate-100">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 border-b border-slate-800 bg-slate-900/80">
          <div className="flex items-center gap-3 min-w-0 flex-1">
            <div className="p-2 rounded-xl bg-blue-500/15 border border-blue-500/30 shrink-0">
              <BookOpen className="w-4 h-4 text-blue-400" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2
                  id="source-viewer-title"
                  className="text-sm md:text-base font-bold text-white truncate max-w-md"
                  title={preview?.filename || target.title}
                >
                  {preview?.filename || target.title}
                </h2>
                {preview && (
                  <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded-full bg-slate-800 text-blue-300 border border-slate-700">
                    {formatMimeBadge(preview.mime_type)}
                  </span>
                )}
                {target.claimId && (
                  <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">
                    Cited by {target.claimId}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-3 text-[11px] text-slate-400 font-mono mt-0.5 flex-wrap">
                {preview && (
                  <span>
                    {preview.word_count.toLocaleString()} words • {preview.total_sections}{" "}
                    {preview.sections.some((s) => s.page !== null) ? "pages" : "sections"}
                  </span>
                )}
                {target.locator && (
                  <span className="flex items-center gap-1 text-emerald-400 truncate max-w-sm">
                    <MapPin className="w-3 h-3 shrink-0" />
                    <span className="truncate">{target.locator}</span>
                  </span>
                )}
                {safeExternalUrl && (
                  <a
                    href={safeExternalUrl}
                    target="_blank"
                    rel="noopener noreferrer nofollow"
                    className="inline-flex items-center gap-1 text-blue-400 hover:text-blue-300 underline"
                  >
                    <span>Original URL</span>
                    <ExternalLink className="w-3 h-3" />
                  </a>
                )}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0 flex-wrap justify-end">
            <div className="flex items-center gap-1 rounded-xl bg-slate-950 border border-slate-700 focus-within:border-blue-500 px-2 py-1">
              <Search className="w-3.5 h-3.5 text-slate-500 shrink-0" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => {
                  setSearchQuery(e.target.value);
                  setActiveSearchIndex(0);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && totalSearchMatches > 0) {
                    e.preventDefault();
                    if (e.shiftKey) {
                      goToPrevMatch();
                    } else {
                      goToNextMatch();
                    }
                  }
                }}
                placeholder="Find in view..."
                aria-label="Search within loaded document sections"
                className="py-0.5 px-1 w-28 sm:w-36 bg-transparent text-xs text-slate-200 placeholder-slate-500 focus:outline-none"
              />
              {searchQuery.trim().length >= 2 && (
                <div className="flex items-center gap-0.5 border-l border-slate-800 pl-1.5 shrink-0">
                  <span
                    className={`text-[10px] font-mono px-1 whitespace-nowrap ${
                      totalSearchMatches > 0 ? "text-cyan-300" : "text-rose-300"
                    }`}
                  >
                    {totalSearchMatches > 0 ? `${boundedSearchIndex + 1} / ${totalSearchMatches}` : "0 / 0"}
                  </span>
                  <button
                    type="button"
                    disabled={totalSearchMatches === 0}
                    onClick={goToPrevMatch}
                    title="Previous match (Shift+Enter)"
                    aria-label="Previous search match"
                    className="p-0.5 rounded hover:bg-slate-800 text-slate-400 hover:text-white disabled:opacity-30 cursor-pointer"
                  >
                    <ChevronUp className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    disabled={totalSearchMatches === 0}
                    onClick={goToNextMatch}
                    title="Next match (Enter)"
                    aria-label="Next search match"
                    className="p-0.5 rounded hover:bg-slate-800 text-slate-400 hover:text-white disabled:opacity-30 cursor-pointer"
                  >
                    <ChevronDown className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setSearchQuery("");
                      setActiveSearchIndex(0);
                    }}
                    title="Clear search"
                    aria-label="Clear search"
                    className="p-0.5 rounded hover:bg-slate-800 text-slate-500 hover:text-slate-200 cursor-pointer"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              )}
            </div>

            {(target.passage || preview?.matched_section_index !== null) && preview && (
              <button
                type="button"
                onClick={jumpToCitedPassage}
                title="Jump to cited passage"
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/40 text-amber-200 text-xs font-semibold transition-colors cursor-pointer"
              >
                <LocateFixed className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Jump to Cited</span>
              </button>
            )}

            <button
              type="button"
              onClick={onClose}
              aria-label="Close document viewer"
              title="Close (Esc)"
              className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white transition-colors cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 flex min-h-0 overflow-hidden">
          {loading && !preview ? (
            <div className="flex-1 flex flex-col items-center justify-center gap-3 text-slate-400">
              <Loader2 className="w-7 h-7 animate-spin text-blue-400" />
              <span className="text-xs font-mono">Loading source document...</span>
            </div>
          ) : error && !preview ? (
            <div className="flex-1 flex items-center justify-center p-8">
              <div className="max-w-xl w-full rounded-2xl border border-amber-500/40 bg-amber-950/20 p-6 space-y-4">
                <div className="flex items-start gap-3">
                  <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
                  <div className="space-y-1">
                    <h3 className="text-sm font-bold text-amber-200">Source document unavailable</h3>
                    <p className="text-xs text-slate-300 leading-relaxed">
                      {error} This can happen if the document was deleted from the collection after this run was saved.
                    </p>
                  </div>
                </div>
                {target.passage && (
                  <div className="p-3.5 rounded-xl bg-slate-950 border border-slate-800 space-y-1.5">
                    <div className="text-[10px] font-mono uppercase tracking-wider text-slate-500">
                      Saved Excerpt from Run Trace
                    </div>
                    <p className="text-xs text-slate-200 leading-relaxed italic">
                      &ldquo;{target.passage}&rdquo;
                    </p>
                  </div>
                )}
              </div>
            </div>
          ) : preview ? (
            <>
              {/* Left TOC Sidebar */}
              <aside className="hidden md:flex flex-col w-60 border-r border-slate-800 bg-slate-900/40 shrink-0">
                <div className="px-4 py-2.5 border-b border-slate-800 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                  Contents ({preview.toc.length})
                </div>
                <nav className="flex-1 overflow-y-auto p-2 space-y-1">
                  {preview.toc.map((item) => {
                    const isCited = preview.matched_section_index === item.index;
                    const isActive = activeSectionIndex === item.index;
                    return (
                      <button
                        key={item.index}
                        type="button"
                        onClick={() => navigateToSection(item.index)}
                        className={`w-full text-left px-3 py-2 rounded-xl text-xs transition-colors flex items-center justify-between gap-2 cursor-pointer ${
                          isActive
                            ? "bg-blue-500/15 text-blue-200 border border-blue-500/30"
                            : "text-slate-300 hover:bg-slate-800/70 border border-transparent"
                        }`}
                      >
                        <span className="truncate font-medium">{item.label}</span>
                        {isCited && (
                          <span
                            className="w-2 h-2 rounded-full bg-amber-400 shrink-0"
                            title="Contains cited passage"
                          />
                        )}
                      </button>
                    );
                  })}
                </nav>
              </aside>

              {/* Main Reader Pane */}
              <div ref={readerRef} className="flex-1 overflow-y-auto px-5 md:px-10 py-6 space-y-8">
                {preview.sections.length === 0 ? (
                  <div className="text-center py-12 text-xs text-slate-500">
                    No extracted text chunks available for this document.
                  </div>
                ) : (
                  preview.sections.map((sec) => {
                    const isCitedSec = preview.matched_section_index === sec.index;
                    return (
                      <section
                        key={sec.index}
                        data-section-index={sec.index}
                        ref={(el) => {
                          if (el) {
                            sectionRefs.current.set(sec.index, el);
                          } else {
                            sectionRefs.current.delete(sec.index);
                          }
                        }}
                        className={`space-y-4 pb-6 border-b border-slate-800/80 last:border-b-0 ${
                          isCitedSec ? "rounded-2xl bg-amber-500/[0.03] border border-amber-500/20 p-5" : ""
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <div className="flex items-center gap-2">
                            <FileText className="w-4 h-4 text-blue-400 shrink-0" />
                            <h3 className="text-sm font-bold text-white">{sec.label}</h3>
                            {sec.page !== null && sec.heading && (
                              <span className="text-xs text-slate-400 font-medium">— {sec.heading}</span>
                            )}
                          </div>
                          {isCitedSec && (
                            <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/40">
                              Cited Section
                            </span>
                          )}
                        </div>

                        <div className="space-y-4">
                          {sec.blocks.map((block) => renderBlock(block))}
                        </div>
                      </section>
                    );
                  })
                )}
              </div>
            </>
          ) : null}
        </div>

        {/* Footer navigation */}
        {preview && preview.total_sections > 1 && (
          <div className="px-5 py-2.5 border-t border-slate-800 bg-slate-900/70 flex items-center justify-between text-xs">
            <button
              type="button"
              disabled={activeSectionIndex <= 0}
              onClick={() => navigateToSection(activeSectionIndex - 1)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40 cursor-pointer transition-colors"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
              <span>Previous</span>
            </button>
            <span className="font-mono text-[11px] text-slate-400">
              Section {activeSectionIndex + 1} of {preview.total_sections}
            </span>
            <button
              type="button"
              disabled={activeSectionIndex >= preview.total_sections - 1}
              onClick={() => navigateToSection(activeSectionIndex + 1)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40 cursor-pointer transition-colors"
            >
              <span>Next</span>
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
