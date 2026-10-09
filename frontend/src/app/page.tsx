"use client";

import React, { useState, useEffect, useRef } from "react";
import {
  api, Workspace, Collection, DocumentItem, FinalReport, ClaimItem, API_BASE_URL
} from "@/lib/api";
import { ClaimPill } from "@/components/ClaimPill";
import { ExecutionTimeline, TimelineEvent } from "@/components/ExecutionTimeline";
import { ComparisonModal } from "@/components/ComparisonModal";
import { SettingsModal } from "@/components/SettingsModal";
import { ResetModal } from "@/components/ResetModal";
import { ReportViewer } from "@/components/ReportViewer";
import { ClaimInspectorCard } from "@/components/ClaimInspectorCard";

import {
  Upload, FileText, Globe, Search, Play, Download, Sparkles,
  Layers, CheckCircle, AlertTriangle, ArrowRight, RefreshCw, Cpu, DollarSign, Clock, HelpCircle, Shield, Key, CornerDownRight, MessageSquare, PlusCircle, Trash2, Coins, Zap, Copy, Printer, Check
} from "lucide-react";


export default function Home() {
  // State
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [selectedWorkspace, setSelectedWorkspace] = useState<string>("");
  const [collections, setCollections] = useState<Collection[]>([]);
  const [selectedCollection, setSelectedCollection] = useState<string>("");
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  // Research Form
  const [question, setQuestion] = useState("");
  const [followUpQuestion, setFollowUpQuestion] = useState("");
  const [enableWebSearch, setEnableWebSearch] = useState(false);
  const [compareSingleAgent, setCompareSingleAgent] = useState(false);
  const [isRunning, setIsRunning] = useState(false);

  // Multi-Turn Thread
  const [researchThread, setResearchThread] = useState<FinalReport[]>([]);
  const [currentStage, setCurrentStage] = useState<string>("");
  const [timelineEvents, setTimelineEvents] = useState<TimelineEvent[]>([]);
  const [activeClaim, setActiveClaim] = useState<ClaimItem | null>(null);
  const [showComparison, setShowComparison] = useState(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isResetOpen, setIsResetOpen] = useState(false);
  const [healthInfo, setHealthInfo] = useState<any>(null);
  const [copiedTurnId, setCopiedTurnId] = useState<string | null>(null);
  const [deletingDocId, setDeletingDocId] = useState<string | null>(null);




  const bottomThreadRef = useRef<HTMLDivElement>(null);

  // Load initial data
  useEffect(() => {
    loadHealthAndWorkspaces();
  }, []);

  const loadHealthAndWorkspaces = async () => {
    try {
      const health = await api.getHealth();
      setHealthInfo(health);
      const wsList = await api.getWorkspaces();
      if (wsList.length === 0) {
        const defaultWs = await api.createWorkspace("Default Research Workspace", "Primary research environment");
        setWorkspaces([defaultWs]);
        setSelectedWorkspace(defaultWs.id);
        loadCollections(defaultWs.id);
      } else {
        setWorkspaces(wsList);
        setSelectedWorkspace(wsList[0].id);
        loadCollections(wsList[0].id);
      }
    } catch (e) {
      console.error(e);
    }
  };

  const handleQuickModeToggle = async (newMode: "online" | "offline") => {
    setHealthInfo((prev: any) => ({
      ...prev,
      app_mode: newMode,
      llm_model: newMode === "online" ? "gemini-flash-lite-latest" : "qwen2.5:7b"
    }));
    try {
      await fetch(`${API_BASE_URL}/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ app_mode: newMode }),
      });
      loadHealthAndWorkspaces();
    } catch (e) {
      console.error(e);
    }
  };

  const handleSettingsSaved = (updatedData?: any) => {
    if (updatedData) {
      setHealthInfo((prev: any) => ({
        ...prev,
        app_mode: updatedData.app_mode,
        llm_model: updatedData.llm_model,
      }));
    }
    loadHealthAndWorkspaces();
  };

  const loadCollections = async (wsId: string) => {
    try {
      const cols = await api.getCollections(wsId);
      if (cols.length === 0) {
        const defaultCol = await api.createCollection(wsId, "Core Knowledge Base", "Default indexed collection");
        setCollections([defaultCol]);
        setSelectedCollection(defaultCol.id);
        loadDocuments(defaultCol.id);
      } else {
        setCollections(cols);
        setSelectedCollection(cols[0].id);
        loadDocuments(cols[0].id);
      }
    } catch (e) {
      console.error(e);
    }
  };

  const loadDocuments = async (colId: string) => {
    try {
      const docs = await api.getDocuments(colId);
      setDocuments(docs);
    } catch (e) {
      console.error(e);
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files || files.length === 0 || !selectedCollection) return;

    setIsUploading(true);
    setUploadError(null);
    try {
      for (let i = 0; i < files.length; i++) {
        await api.uploadDocument(selectedCollection, files[i]);
      }
      await loadDocuments(selectedCollection);
    } catch (err: any) {
      setUploadError(err.message || "Failed to upload file");
    } finally {
      setIsUploading(false);
      e.target.value = "";
    }
  };

  const handleDeleteDocument = async (docId: string) => {
    if (deletingDocId) return;
    setDeletingDocId(docId);
    try {
      await api.deleteDocument(docId);
      if (selectedCollection) {
        await loadDocuments(selectedCollection);
      }
    } catch (err: any) {
      console.error("Failed to delete document", err);
      setUploadError(err.message || "Failed to remove document");
    } finally {
      setDeletingDocId(null);
    }
  };

  const runInvestigation = async (queryText: string, isFollowUp: boolean = false) => {
    if (!queryText.trim() || !selectedCollection || isRunning) return;

    setIsRunning(true);
    setTimelineEvents([]);
    setCurrentStage("planning");

    if (!isFollowUp) {
      setResearchThread([]);
    }

    try {
      const historyPayload = isFollowUp ? researchThread.map(turn => ({
        question: turn.question,
        summary: turn.answer_markdown.slice(0, 300)
      })) : undefined;

      const { run_id } = await api.startResearchRun({
        collection_id: selectedCollection,
        question: queryText.trim(),
        enable_web_search: enableWebSearch,
        compare_with_single_agent: compareSingleAgent,
        follow_up_previous_run_id: isFollowUp && researchThread.length > 0 ? researchThread[researchThread.length - 1].run_id : undefined,
        conversation_history: historyPayload
      });

      // Connect to SSE stream
      const eventSource = new EventSource(`${API_BASE_URL}/research/stream/${run_id}`);

      eventSource.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data);
          const { event: eventType, data } = payload;

          if (eventType === "planning_started") {
            setCurrentStage("planning");
            setTimelineEvents((prev) => [...prev, { stage: "planning", message: data.status || "Planning research scope..." }]);
          } else if (eventType === "planning_completed") {
            const sqCount = data.plan?.subquestions?.length || 0;
            setTimelineEvents((prev) => [...prev, { stage: "planning", message: `Generated ${sqCount} focused subquestions.` }]);
          } else if (eventType === "retrieval_started") {
            setCurrentStage("retrieval");
            setTimelineEvents((prev) => [...prev, { stage: "retrieval", message: "Executing parallel hybrid search (BM25 + vector)..." }]);
          } else if (eventType === "retrieval_completed") {
            setTimelineEvents((prev) => [...prev, { stage: "retrieval", message: `Retrieved ${data.evidence_count} provenanced evidence passages.` }]);
          } else if (eventType === "verification_started") {
            setCurrentStage("verification");
            setTimelineEvents((prev) => [...prev, { stage: "verification", message: "Contrarian & Citation Verifier evaluating NLI entailment..." }]);
          } else if (eventType === "verification_completed") {
            const claimsCount = data.claims?.length || 0;
            setTimelineEvents((prev) => [...prev, { stage: "verification", message: `Verified ${claimsCount} candidate claims against evidence.` }]);
          } else if (eventType === "writing_started") {
            setCurrentStage("writing");
            setTimelineEvents((prev) => [...prev, { stage: "writing", message: "Grounded Report Writer assembling final narrative..." }]);
          } else if (eventType === "run_completed") {
            setCurrentStage("completed");
            setResearchThread((prev) => [...prev, data.report]);
            setIsRunning(false);
            if (isFollowUp) setFollowUpQuestion("");
            eventSource.close();
            setTimeout(() => {
              bottomThreadRef.current?.scrollIntoView({ behavior: "smooth" });
            }, 100);
          } else if (eventType === "run_failed") {
            setCurrentStage("completed");
            setIsRunning(false);
            setUploadError(data.error || "Research run encountered an error");
            eventSource.close();
          }
        } catch (err) {
          console.error("SSE parse error", err);
        }
      };

      eventSource.onerror = () => {
        eventSource.close();
        setIsRunning(false);
      };
    } catch (err: any) {
      setIsRunning(false);
      setUploadError(err.message || "Failed to start run");
    }
  };

  const downloadReport = (reportItem: FinalReport, format: "markdown" | "json") => {
    let content = "";
    let filename = `research_report_${reportItem.run_id}.${format === "markdown" ? "md" : "json"}`;
    let type = "text/plain";

    if (format === "markdown") {
      content = `${reportItem.answer_markdown}\n\n## Verified Claims Ledger\n` +
        reportItem.claims.map(c => `- **[${c.claim_id}]** (${c.support_status}): ${c.text}\n  *Verification Note*: ${c.verification_notes}`).join("\n") +
        (reportItem.gap_audit_summary ? `\n\n## Gap Audit\n${reportItem.gap_audit_summary}` : "");
    } else {
      content = JSON.stringify(reportItem, null, 2);
      type = "application/json";
    }

    const blob = new Blob([content], { type });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCopyReport = async (reportItem: FinalReport) => {
    let content = `RESEARCH INVESTIGATION: ${reportItem.question}\n`;
    content += `Execution Mode: ${reportItem.metrics.execution_mode === "offline" ? "100% Offline Local AI" : "Online Cloud AI"}`;
    if (reportItem.metrics.model_used) content += ` • Model: ${reportItem.metrics.model_used}`;
    content += `\n\n=======================================================\n\n`;
    content += `${reportItem.answer_markdown}\n\n`;

    if (reportItem.claims && reportItem.claims.length > 0) {
      content += `## Verified Claims Ledger\n`;
      content += reportItem.claims
        .map((c) => `- [${c.claim_id}] (${c.support_status.toUpperCase()}): ${c.text}\n  *Verification Note*: ${c.verification_notes}`)
        .join("\n") + "\n\n";
    }

    if (reportItem.sources && reportItem.sources.length > 0) {
      content += `## Sources & References\n`;
      content += reportItem.sources.map((s) => `- ${s.title}${s.url ? ` (${s.url})` : ""}`).join("\n") + "\n\n";
    }

    if (reportItem.gap_audit_summary) {
      content += `## Gap Audit Summary\n${reportItem.gap_audit_summary}\n\n`;
    }

    content += `---\nGenerated with AI Research Desk (Evidence-First Verification)`;

    try {
      await navigator.clipboard.writeText(content);
      setCopiedTurnId(reportItem.run_id);
      setTimeout(() => {
        setCopiedTurnId(null);
      }, 2200);
    } catch (err) {
      console.error("Failed to copy report to clipboard", err);
    }
  };

  const handlePrintReport = () => {
    window.print();
  };

  const isOnline = healthInfo?.app_mode === "online";
  const activeModelName = healthInfo?.llm_model || (isOnline ? "gemini-flash-lite-latest" : "qwen2.5:7b");
  const latestReport = researchThread.length > 0 ? researchThread[researchThread.length - 1] : null;

  return (
    <div className="min-h-screen p-4 md:p-8 space-y-8 max-w-7xl mx-auto">
      {/* Top Navigation & Status Banner */}
      <div className="glass-panel no-print p-4 md:p-5 rounded-3xl flex flex-col xl:flex-row items-center justify-between gap-4 border border-slate-800 shadow-2xl min-h-[76px]">
        {/* Left: Brand & Status */}
        <div className="flex items-center gap-3.5 shrink-0">
          <div className="p-2.5 rounded-2xl bg-blue-600/20 border border-blue-500/30 text-blue-400">
            <Layers className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-base font-bold text-white tracking-tight flex items-center gap-2 leading-tight">
              <span>Investigation Control Center</span>
            </h1>
            <p className="text-xs text-slate-400 whitespace-nowrap leading-tight mt-0.5">
              Active Mode: <span className="font-semibold text-blue-400 uppercase">{healthInfo?.app_mode || "online"}</span> • Model: <span className="font-mono text-slate-300 font-medium">{activeModelName}</span>
            </p>
          </div>
        </div>

        {/* Center: 1-Click Mode Switcher Buttons */}
        <div className="flex items-center gap-1.5 bg-slate-950/80 p-1.5 rounded-2xl border border-slate-800 shrink-0">
          <button
            onClick={() => handleQuickModeToggle("online")}
            className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold transition-all cursor-pointer whitespace-nowrap ${
              isOnline
                ? "bg-blue-600 text-white shadow-lg shadow-blue-600/30 border border-blue-400/40"
                : "text-slate-400 hover:text-slate-200 hover:bg-slate-900"
            }`}
          >
            <Globe className="w-3.5 h-3.5" />
            <span>Online (Gemini)</span>
          </button>
          <button
            onClick={() => handleQuickModeToggle("offline")}
            className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold transition-all cursor-pointer whitespace-nowrap ${
              !isOnline
                ? "bg-emerald-600 text-white shadow-lg shadow-emerald-600/30 border border-emerald-400/40"
                : "text-slate-400 hover:text-slate-200 hover:bg-slate-900"
            }`}
          >
            <Shield className="w-3.5 h-3.5" />
            <span>100% Offline</span>
          </button>
        </div>

        {/* Right: Actions & Cost Badge */}
        <div className="flex items-center gap-2 shrink-0 whitespace-nowrap">
          <button
            onClick={() => setIsSettingsOpen(true)}
            className="flex items-center gap-1.5 px-3 py-2 rounded-2xl bg-slate-900/90 border border-slate-700 hover:border-slate-500 text-xs font-semibold text-slate-200 hover:text-white transition-all shadow-md cursor-pointer shrink-0"
          >
            <Key className="w-3.5 h-3.5 text-blue-400" />
            <span>API Keys & Models</span>
          </button>

          <button
            onClick={() => setIsResetOpen(true)}
            className="flex items-center gap-1.5 px-3 py-2 rounded-2xl bg-red-950/30 border border-red-900/40 hover:border-red-500/50 text-xs font-semibold text-red-300 hover:text-white transition-all shadow-md cursor-pointer shrink-0"
          >
            <Trash2 className="w-3.5 h-3.5 text-red-400" />
            <span>Reset / Start Over</span>
          </button>

          <div className="flex items-center gap-1.5 px-3 py-2 rounded-2xl bg-slate-900/80 border border-slate-800 text-xs text-slate-300 shrink-0">
            <DollarSign className="w-3.5 h-3.5 text-emerald-400" />
            <span>Cost: <strong className="text-emerald-400 font-mono">{isOnline ? "~$0.002" : "$0.00"}</strong></span>
          </div>
        </div>

      </div>

      {/* Main Workspace Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        {/* Left Column: Collection & Ingestion (4 cols) */}
        <div className="lg:col-span-4 space-y-6 no-print">
          <div className="glass-panel p-6 rounded-3xl space-y-5 border border-slate-800">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-white">
                <Layers className="w-4 h-4 text-blue-400" />
                <span>Collection Sources</span>
              </div>
              <span className="text-xs font-mono text-slate-400 bg-slate-900/80 px-2.5 py-1 rounded-full border border-slate-800">
                {documents.length} files
              </span>
            </div>

            {/* Document List */}
            <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
              {documents.length === 0 ? (
                <div className="p-4 rounded-2xl border border-dashed border-slate-800 text-center text-xs text-slate-500">
                  No documents in this collection yet. Upload a PDF or Markdown file to begin.
                </div>
              ) : (
                documents.map((doc) => (
                  <div
                    key={doc.id}
                    className="p-3 rounded-2xl bg-slate-900/60 border border-slate-800/80 flex items-center justify-between text-xs hover:border-slate-700 transition-colors group"
                  >
                    <div className="flex items-center gap-2 overflow-hidden pr-2 flex-1 min-w-0">
                      <FileText className="w-4 h-4 text-blue-400 shrink-0" />
                      <span className="truncate text-slate-100 font-semibold" title={doc.filename || doc.title || "Document"}>
                        {doc.filename || doc.title || "Document"}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <span className="text-[10px] text-slate-400 font-mono bg-slate-950 px-2 py-0.5 rounded-full shrink-0 border border-slate-800">
                        {doc.chunk_count} chunks
                      </span>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDeleteDocument(doc.id);
                        }}
                        disabled={deletingDocId === doc.id}
                        className="p-1.5 rounded-lg text-slate-500 hover:text-red-400 hover:bg-red-950/40 border border-transparent hover:border-red-900/40 transition-all cursor-pointer disabled:opacity-50"
                        title="Remove document from collection"
                      >
                        {deletingDocId === doc.id ? (
                          <RefreshCw className="w-3.5 h-3.5 animate-spin text-red-400" />
                        ) : (
                          <Trash2 className="w-3.5 h-3.5" />
                        )}
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>

            {/* Upload Box */}
            <div className="relative">
              <input
                type="file"
                multiple
                accept=".pdf,.md,.txt"
                onChange={handleFileUpload}
                disabled={isUploading}
                className="absolute inset-0 w-full h-full opacity-0 cursor-pointer disabled:cursor-not-allowed z-10"
              />
              <div className={`p-5 rounded-2xl border border-dashed text-center space-y-2 transition-all ${
                isUploading
                  ? "border-blue-500 bg-blue-500/5 animate-pulse"
                  : "border-slate-700 hover:border-blue-500/50 hover:bg-slate-900/40"
              }`}>
                <Upload className="w-5 h-5 mx-auto text-blue-400" />
                <div className="text-xs font-semibold text-slate-200">
                  {isUploading ? "Indexing & chunking documents..." : "Upload Document (PDF, MD, TXT)"}
                </div>
                <p className="text-[11px] text-slate-500">Section locators extracted automatically</p>
              </div>
            </div>

            {uploadError && (
              <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-xs text-red-400">
                {uploadError}
              </div>
            )}
          </div>
        </div>

        {/* Right Column: Research Query & Multi-Turn Dossier (8 cols) */}
        <div className="lg:col-span-8 space-y-6">
          {/* Query Formulation Card (Turn 1 / Fresh Inquiry) */}
          <div className="glass-panel no-print p-6 rounded-3xl space-y-4 border border-slate-800 shadow-xl">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-white">
                <Search className="w-4 h-4 text-blue-400" />
                <span>Research Investigation Query</span>
              </div>
              {researchThread.length > 0 && (
                <button
                  onClick={() => {
                    setResearchThread([]);
                    setQuestion("");
                  }}
                  className="text-xs text-slate-400 hover:text-slate-200 flex items-center gap-1 transition-all"
                >
                  <RefreshCw className="w-3 h-3" />
                  <span>New Investigation Topic</span>
                </button>
              )}
            </div>

            <textarea
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g. summarize attached documents into main points. support each main points with details in bullet list"
              rows={3}
              className="w-full bg-slate-950/80 border border-slate-800 rounded-2xl p-4 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors font-sans resize-none"
            />

            {/* Options & Action */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-1">
              <div className="flex items-center gap-4">
                <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={enableWebSearch}
                    onChange={(e) => setEnableWebSearch(e.target.checked)}
                    className="rounded bg-slate-900 border-slate-700 text-blue-600 focus:ring-0 cursor-pointer"
                  />
                  <Globe className="w-3.5 h-3.5 text-blue-400" />
                  <span>Enable Live Web Search (Opt-In)</span>
                </label>

                <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={compareSingleAgent}
                    onChange={(e) => setCompareSingleAgent(e.target.checked)}
                    className="rounded bg-slate-900 border-slate-700 text-indigo-600 focus:ring-0 cursor-pointer"
                  />
                  <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
                  <span>Benchmark vs Single-Agent</span>
                </label>
              </div>

              <button
                onClick={() => runInvestigation(question, false)}
                disabled={isRunning || !question.trim() || !selectedCollection}
                className="btn-primary flex items-center justify-center gap-2 px-6 py-2.5 rounded-2xl text-xs font-semibold disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer shadow-lg shadow-blue-600/20"
              >
                {isRunning ? (
                  <>
                    <RefreshCw className="w-4 h-4 animate-spin" />
                    <span>Executing Pipeline...</span>
                  </>
                ) : (
                  <>
                    <Play className="w-4 h-4 fill-white" />
                    <span>Run Research Desk</span>
                  </>
                )}
              </button>
            </div>
          </div>

          {/* Active Live Timeline & Event Stream */}
          {(isRunning || timelineEvents.length > 0) && (
            <div className="space-y-4 no-print">
              <ExecutionTimeline currentStage={currentStage} events={timelineEvents} isRunning={isRunning} />
            </div>
          )}

          {/* Multi-Turn Threaded Research Dossiers */}
          {researchThread.map((turnReport, idx) => (
            <div key={turnReport.run_id || idx} className="glass-panel p-6 md:p-8 rounded-3xl space-y-6 border border-slate-800 shadow-2xl relative">
              {/* Turn Header */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-800 pb-4">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-blue-400 bg-blue-500/10 px-2.5 py-0.5 rounded-full border border-blue-500/20">
                      {idx === 0 ? "Initial Investigation" : `Follow-Up Turn #${idx + 1}`}
                    </span>
                    <span className="text-xs text-slate-500 font-mono">{turnReport.run_id}</span>
                  </div>
                  <h2 className="text-base font-bold text-white">{turnReport.question}</h2>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {turnReport.single_agent_comparison && (
                    <button
                      onClick={() => setShowComparison(true)}
                      className="no-print px-3 py-1.5 rounded-xl bg-indigo-500/10 border border-indigo-500/30 text-indigo-400 hover:bg-indigo-500/20 text-xs font-semibold flex items-center gap-1.5 transition-all cursor-pointer"
                    >
                      <Sparkles className="w-3.5 h-3.5" />
                      <span>Compare Baseline</span>
                    </button>
                  )}

                  {/* 1-Click Copy to Clipboard Button */}
                  <button
                    onClick={() => handleCopyReport(turnReport)}
                    className={`no-print px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center gap-1.5 transition-all cursor-pointer shadow-sm ${
                      copiedTurnId === turnReport.run_id
                        ? "bg-emerald-600 text-white shadow-emerald-600/30"
                        : "bg-blue-600 hover:bg-blue-500 text-white shadow-blue-600/20"
                    }`}
                    title="Copy formatted executive brief to clipboard for Word, Docs, or Slack"
                  >
                    {copiedTurnId === turnReport.run_id ? (
                      <>
                        <Check className="w-3.5 h-3.5" />
                        <span>Copied to Clipboard!</span>
                      </>
                    ) : (
                      <>
                        <Copy className="w-3.5 h-3.5" />
                        <span>Copy Report</span>
                      </>
                    )}
                  </button>

                  {/* 1-Click Print / Save PDF Button */}
                  <button
                    onClick={handlePrintReport}
                    className="no-print px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium flex items-center gap-1.5 transition-all cursor-pointer border border-slate-700 hover:border-slate-500"
                    title="Open browser print dialog to print or save as PDF"
                  >
                    <Printer className="w-3.5 h-3.5 text-blue-400" />
                    <span>Print / Save PDF</span>
                  </button>

                  <span className="no-print text-slate-700 hidden sm:inline">•</span>

                  {/* Secondary Technical Exports */}
                  <button
                    onClick={() => downloadReport(turnReport, "markdown")}
                    className="no-print px-2.5 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-slate-400 hover:text-slate-200 text-xs font-medium flex items-center gap-1.5 transition-all cursor-pointer border border-slate-800"
                    title="Export raw markdown file"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>Export MD</span>
                  </button>
                  <button
                    onClick={() => downloadReport(turnReport, "json")}
                    className="no-print px-2.5 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-slate-400 hover:text-slate-200 text-xs font-medium flex items-center gap-1.5 transition-all cursor-pointer border border-slate-800"
                    title="Export raw JSON file"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>Export JSON</span>
                  </button>
                </div>
              </div>

              {/* Execution Metrics Bar */}
              <div className="flex flex-wrap items-center justify-between gap-3 p-3 rounded-xl bg-slate-950/70 border border-slate-800 text-xs">
                <div className="flex flex-wrap items-center gap-3">
                  <div className="flex items-center gap-1.5 text-slate-400 font-mono">
                    <Clock className="w-3.5 h-3.5 text-blue-400" />
                    <span>{(turnReport.metrics.duration_ms / 1000).toFixed(1)}s</span>
                  </div>
                  <span className="text-slate-700">•</span>
                  <div className="text-slate-400 font-mono">
                    <span>{((turnReport.metrics.input_tokens || 0) + (turnReport.metrics.output_tokens || 0)).toLocaleString()} tokens</span>
                  </div>
                  {turnReport.metrics.model_used && (
                    <>
                      <span className="text-slate-700">•</span>
                      <div className="text-slate-400 font-mono">
                        <span className="text-slate-500">Model:</span> <span className="text-slate-300 font-medium">{turnReport.metrics.model_used}</span>
                      </div>
                    </>
                  )}
                </div>

                {/* Prominent ROI / Cost Badge */}
                {turnReport.metrics.execution_mode === "offline" ? (
                  <div className="flex items-center gap-1.5 px-3 py-1 rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 font-mono text-xs shadow-sm shadow-emerald-500/10">
                    <Coins className="w-3.5 h-3.5 text-emerald-400" />
                    <span className="font-semibold text-emerald-400">Cost: $0.00</span>
                    <span className="text-emerald-600 font-bold">•</span>
                    <span className="text-emerald-200 font-medium">
                      Saved ~${(turnReport.metrics.estimated_cost_saved_usd ?? 0.02).toFixed(3)} vs Cloud
                    </span>
                  </div>
                ) : (
                  <div className="flex items-center gap-1.5 px-3 py-1 rounded-lg bg-blue-500/10 border border-blue-500/30 text-blue-300 font-mono text-xs shadow-sm shadow-blue-500/10">
                    <Zap className="w-3.5 h-3.5 text-blue-400" />
                    <span className="font-medium text-blue-300">
                      Cloud Cost: ~${(turnReport.metrics.estimated_cost_usd ?? 0).toFixed(4)}
                    </span>
                  </div>
                )}
              </div>

              {/* Verified Claim Pills Ledger */}
              <div className="space-y-3 pt-2">
                <h3 className="text-xs font-bold text-slate-400 uppercase tracking-wider flex items-center gap-1.5">
                  <Shield className="w-3.5 h-3.5 text-emerald-400" />
                  <span>Verified Claim Ledger ({turnReport.claims.length} Claims)</span>
                </h3>
                <div className="flex flex-wrap gap-2">
                  {turnReport.claims.map((claim) => (
                    <ClaimPill
                      key={claim.claim_id}
                      claim={claim}
                      onClick={() => setActiveClaim(claim)}
                    />
                  ))}
                </div>
              </div>

              {/* Markdown Report Body */}
              <div className="border-t border-slate-800 pt-6">
                <ReportViewer
                  markdown={turnReport.answer_markdown}
                  claims={turnReport.claims}
                  onSelectClaim={setActiveClaim}
                />
              </div>

              {/* Gap Audit Summary */}
              {turnReport.gap_audit_summary && (
                <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/20 text-xs text-amber-300 space-y-1">
                  <div className="flex items-center gap-1.5 font-bold">
                    <AlertTriangle className="w-4 h-4" />
                    <span>Investigation Gap Audit</span>
                  </div>
                  <p className="text-amber-200/90">{turnReport.gap_audit_summary}</p>
                </div>
              )}
            </div>
          ))}

          {/* Follow-up Inquiry Bar (Multi-Turn Thread Input) */}
          {researchThread.length > 0 && (
            <div ref={bottomThreadRef} className="glass-panel no-print p-6 rounded-3xl space-y-4 border border-blue-500/30 shadow-2xl bg-gradient-to-b from-slate-900/90 to-slate-950/90">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 text-sm font-bold text-blue-400">
                  <MessageSquare className="w-4 h-4" />
                  <span>Ask Follow-up Question (Turn #{researchThread.length + 1})</span>
                </div>
                <span className="text-[11px] text-slate-400">
                  Context preserved from Turn #{researchThread.length}
                </span>
              </div>

              <div className="flex items-center gap-3">
                <input
                  type="text"
                  value={followUpQuestion}
                  onChange={(e) => setFollowUpQuestion(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey && followUpQuestion.trim() && !isRunning) {
                      e.preventDefault();
                      runInvestigation(followUpQuestion, true);
                    }
                  }}
                  placeholder="Ask a follow-up inquiry bounded by previous findings & indexed documents..."
                  className="flex-1 bg-slate-950 border border-slate-800 rounded-2xl px-4 py-3.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-blue-500 font-sans shadow-inner"
                />

                <button
                  type="button"
                  onClick={() => runInvestigation(followUpQuestion, true)}
                  disabled={isRunning || !followUpQuestion.trim()}
                  className={`flex items-center gap-1.5 px-5 py-3 rounded-2xl text-xs font-semibold transition-all whitespace-nowrap shadow-lg ${
                    followUpQuestion.trim() && !isRunning
                      ? "bg-blue-600 hover:bg-blue-500 text-white shadow-blue-600/30 cursor-pointer border border-blue-400/40"
                      : "bg-slate-800 text-slate-500 border border-slate-700 cursor-not-allowed opacity-60"
                  }`}
                >
                  {isRunning ? (
                    <>
                      <RefreshCw className="w-4 h-4 animate-spin text-blue-400" />
                      <span>Running Follow-Up...</span>
                    </>
                  ) : (
                    <>
                      <CornerDownRight className="w-4 h-4" />
                      <span>Send Follow-Up</span>
                    </>
                  )}
                </button>
              </div>

            </div>
          )}

          {/* Floating High-Contrast Claim Inspector Card with Source Documents */}
          <ClaimInspectorCard
            claim={activeClaim}
            evidenceItems={researchThread.flatMap(t => t.evidence_packets || [])}
            onClose={() => setActiveClaim(null)}
          />
        </div>
      </div>



      {/* Benchmark Comparison Modal */}
      {latestReport && (
        <ComparisonModal
          isOpen={showComparison}
          onClose={() => setShowComparison(false)}
          singleAgentText={latestReport.single_agent_comparison || ""}
          multiCrewText={latestReport.answer_markdown}
          question={latestReport.question}
        />
      )}

      {/* In-App Settings Modal */}
      <SettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        onSettingsSaved={handleSettingsSaved}
      />

      {/* Reset / Start Over Modal */}
      <ResetModal
        isOpen={isResetOpen}
        onClose={() => setIsResetOpen(false)}
        onResetThread={() => {
          setResearchThread([]);
          setQuestion("");
          setFollowUpQuestion("");
        }}
        onFullResetComplete={() => {
          setResearchThread([]);
          setQuestion("");
          setFollowUpQuestion("");
          loadHealthAndWorkspaces();
        }}
      />
    </div>
  );
}

