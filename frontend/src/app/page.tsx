"use client";

import React, { useState, useEffect, useRef } from "react";
import {
  api, Workspace, Collection, DocumentItem, FinalReport, ClaimItem, EvidenceItem,
  ResearchMode, SavedRunSummary, ProviderStatus, RunSpan, EmbeddingStatus, API_BASE_URL
} from "@/lib/api";
import { ClaimPill } from "@/components/ClaimPill";
import { ExecutionTimeline, TimelineEvent, TracePlan } from "@/components/ExecutionTimeline";
import { ComparisonModal } from "@/components/ComparisonModal";
import { SettingsModal } from "@/components/SettingsModal";
import { ResetModal } from "@/components/ResetModal";
import { ReportViewer } from "@/components/ReportViewer";
import { ClaimInspectorCard } from "@/components/ClaimInspectorCard";

import {
  Upload, FileText, Globe, Search, Play, Download, Sparkles,
  Layers, CheckCircle, AlertTriangle, ArrowRight, RefreshCw, Cpu, DollarSign, Clock, HelpCircle, Shield, Key, CornerDownRight, MessageSquare, PlusCircle, Trash2, Coins, Zap, Copy, Printer, Check, History, Square, Link2, FolderPlus
} from "lucide-react";

const STARTER_PROMPTS: Array<{ label: string; prompt: string; mode: ResearchMode }> = [
  {
    label: "Executive Summary",
    prompt: "Summarize the attached documents into clear main points, supporting each point with concrete evidence and details.",
    mode: "detailed",
  },
  {
    label: "Compare Sources",
    prompt: "Compare the key claims, methods, and recommendations across the attached sources. Highlight agreements and contradictions.",
    mode: "comparison",
  },
  {
    label: "Gap & Risk Audit",
    prompt: "Identify key risks, limitations, prerequisites, and unanswered gaps in the attached documents.",
    mode: "detailed",
  },
  {
    label: "Key Facts & Figures",
    prompt: "Extract the most important specific numbers, dates, names, and rules stated in the attached documents.",
    mode: "brief",
  },
];

const REPORT_MODES: Array<{ id: ResearchMode; label: string }> = [
  { id: "brief", label: "Brief" },
  { id: "detailed", label: "Detailed" },
  { id: "comparison", label: "Comparison" },
  { id: "answer_only", label: "Answer Only" },
];


export default function Home() {
  // State
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [selectedWorkspace, setSelectedWorkspace] = useState<string>("");
  const [collections, setCollections] = useState<Collection[]>([]);
  const [selectedCollection, setSelectedCollection] = useState<string>("");
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [totalDocuments, setTotalDocuments] = useState(0);
  const [hasMoreDocuments, setHasMoreDocuments] = useState(false);
  const [isLoadingMoreDocs, setIsLoadingMoreDocs] = useState(false);
  const [savedRuns, setSavedRuns] = useState<SavedRunSummary[]>([]);
  const [totalSavedRuns, setTotalSavedRuns] = useState(0);
  const [hasMoreRuns, setHasMoreRuns] = useState(false);
  const [isLoadingMoreRuns, setIsLoadingMoreRuns] = useState(false);
  const [isCreatingCollection, setIsCreatingCollection] = useState(false);
  const [newCollectionName, setNewCollectionName] = useState("");
  const [deletingRunId, setDeletingRunId] = useState<string | null>(null);
  const [embeddingStatus, setEmbeddingStatus] = useState<EmbeddingStatus | null>(null);
  const [isReindexing, setIsReindexing] = useState(false);
  const [reindexNotice, setReindexNotice] = useState<string | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [ingestUrlValue, setIngestUrlValue] = useState("");
  const [isIngestingUrl, setIsIngestingUrl] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  // Research Form
  const [question, setQuestion] = useState("");
  const [followUpQuestion, setFollowUpQuestion] = useState("");
  const [reportMode, setReportMode] = useState<ResearchMode>("detailed");
  const [enableWebSearch, setEnableWebSearch] = useState(false);
  const [compareSingleAgent, setCompareSingleAgent] = useState(false);
  const [isRunning, setIsRunning] = useState(false);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [streamingMarkdown, setStreamingMarkdown] = useState("");
  const [tracePlan, setTracePlan] = useState<TracePlan | null>(null);
  const [traceEvidence, setTraceEvidence] = useState<EvidenceItem[]>([]);
  const [traceSpans, setTraceSpans] = useState<RunSpan[]>([]);

  // Multi-Turn Thread
  const [researchThread, setResearchThread] = useState<FinalReport[]>([]);
  const [currentStage, setCurrentStage] = useState<string>("");
  const [timelineEvents, setTimelineEvents] = useState<TimelineEvent[]>([]);
  const [activeInspector, setActiveInspector] = useState<{
    claim: ClaimItem;
    claims: ClaimItem[];
    evidenceItems: EvidenceItem[];
  } | null>(null);
  const [comparisonReport, setComparisonReport] = useState<FinalReport | null>(null);
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isResetOpen, setIsResetOpen] = useState(false);
  const [healthInfo, setHealthInfo] = useState<any>(null);
  const [providerStatus, setProviderStatus] = useState<ProviderStatus | null>(null);
  const [isCheckingProvider, setIsCheckingProvider] = useState(false);
  const [copiedTurnId, setCopiedTurnId] = useState<string | null>(null);
  const [deletingDocId, setDeletingDocId] = useState<string | null>(null);




  const bottomThreadRef = useRef<HTMLDivElement>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const queryTextareaRef = useRef<HTMLTextAreaElement>(null);

  // Load initial data and clean up any active SSE stream on unmount
  useEffect(() => {
    loadHealthAndWorkspaces();
    return () => {
      eventSourceRef.current?.close();
      eventSourceRef.current = null;
    };
  }, []);

  const loadProviderStatus = async () => {
    setIsCheckingProvider(true);
    try {
      const status = await api.getProviderStatus();
      setProviderStatus(status);
    } catch {
      setProviderStatus({
        mode: (healthInfo?.app_mode ?? "online") as "online" | "offline",
        ready: false,
        status: "unreachable",
        model: healthInfo?.llm_model || "",
        detail: "Could not check provider status",
      });
    } finally {
      setIsCheckingProvider(false);
    }
  };

  const loadHealthAndWorkspaces = async () => {
    try {
      const health = await api.getHealth();
      setHealthInfo(health);
      loadProviderStatus();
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
      llm_model: newMode === "online" ? "gemini-helium" : "qwen3.5:latest"
    }));
    try {
      await fetch(`${API_BASE_URL}/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ app_mode: newMode }),
      });
      await loadHealthAndWorkspaces();
      if (selectedCollection) {
        await loadEmbeddingStatus(selectedCollection);
      }
    } catch (e) {
      console.error(e);
    }
  };

  const handleSettingsSaved = async (updatedData?: any) => {
    if (updatedData) {
      setHealthInfo((prev: any) => ({
        ...prev,
        app_mode: updatedData.app_mode,
        llm_model: updatedData.llm_model,
      }));
    }
    await loadHealthAndWorkspaces();
    if (selectedCollection) {
      await loadEmbeddingStatus(selectedCollection);
    }
  };

  const loadCollections = async (wsId: string) => {
    try {
      const cols = await api.getCollections(wsId);
      if (cols.length === 0) {
        const defaultCol = await api.createCollection(wsId, "Core Knowledge Base", "Default indexed collection");
        setCollections([defaultCol]);
        setSelectedCollection(defaultCol.id);
        loadDocuments(defaultCol.id);
        loadSavedRuns(defaultCol.id);
        loadEmbeddingStatus(defaultCol.id);
      } else {
        setCollections(cols);
        setSelectedCollection(cols[0].id);
        loadDocuments(cols[0].id);
        loadSavedRuns(cols[0].id);
        loadEmbeddingStatus(cols[0].id);
      }
    } catch (e) {
      console.error(e);
    }
  };

  const DOCS_PAGE_SIZE = 25;
  const RUNS_PAGE_SIZE = 15;

  const loadDocuments = async (colId: string) => {
    try {
      const page = await api.getDocumentsPage(colId, DOCS_PAGE_SIZE, 0);
      setDocuments(page.items);
      setTotalDocuments(page.total);
      setHasMoreDocuments(page.hasMore);
    } catch (e) {
      console.error(e);
    }
  };

  const handleLoadMoreDocuments = async () => {
    if (!selectedCollection || isLoadingMoreDocs || !hasMoreDocuments) return;
    setIsLoadingMoreDocs(true);
    try {
      const page = await api.getDocumentsPage(selectedCollection, DOCS_PAGE_SIZE, documents.length);
      setDocuments((prev) => [...prev, ...page.items]);
      setTotalDocuments(page.total);
      setHasMoreDocuments(page.hasMore);
    } catch (e) {
      console.error(e);
    } finally {
      setIsLoadingMoreDocs(false);
    }
  };

  const loadEmbeddingStatus = async (colId: string) => {
    try {
      const status = await api.getCollectionEmbeddingStatus(colId);
      setEmbeddingStatus(status);
    } catch {
      setEmbeddingStatus(null);
    }
  };

  const handleReindexCollection = async () => {
    if (!selectedCollection || isReindexing) return;
    setIsReindexing(true);
    setUploadError(null);
    setReindexNotice(null);
    try {
      const res = await api.reindexCollection(selectedCollection);
      await loadEmbeddingStatus(selectedCollection);
      if (res.status === "empty") {
        setReindexNotice("No chunks to re-index in this collection.");
      } else {
        setReindexNotice(
          `Re-indexed ${res.reindexed_chunks} chunks with ${res.embedding_model} (${res.embedding_dim}d) in ${(res.duration_ms / 1000).toFixed(2)}s.`
        );
      }
    } catch (err: any) {
      setUploadError(err.message || "Failed to re-index collection");
    } finally {
      setIsReindexing(false);
    }
  };

  const loadSavedRuns = async (colId: string) => {
    try {
      const page = await api.getCollectionRunsPage(colId, RUNS_PAGE_SIZE, 0);
      setSavedRuns(page.items);
      setTotalSavedRuns(page.total);
      setHasMoreRuns(page.hasMore);
    } catch (e) {
      console.error(e);
    }
  };

  const handleLoadMoreRuns = async () => {
    if (!selectedCollection || isLoadingMoreRuns || !hasMoreRuns) return;
    setIsLoadingMoreRuns(true);
    try {
      const page = await api.getCollectionRunsPage(selectedCollection, RUNS_PAGE_SIZE, savedRuns.length);
      setSavedRuns((prev) => [...prev, ...page.items]);
      setTotalSavedRuns(page.total);
      setHasMoreRuns(page.hasMore);
    } catch (e) {
      console.error(e);
    } finally {
      setIsLoadingMoreRuns(false);
    }
  };

  const handleSelectCollection = (colId: string) => {
    if (colId === selectedCollection) return;
    eventSourceRef.current?.close();
    eventSourceRef.current = null;
    setSelectedCollection(colId);
    setResearchThread([]);
    setActiveInspector(null);
    setComparisonReport(null);
    setTimelineEvents([]);
    setTracePlan(null);
    setTraceEvidence([]);
    setTraceSpans([]);
    setStreamingMarkdown("");
    setActiveRunId(null);
    setIsRunning(false);
    setUploadError(null);
    setReindexNotice(null);
    loadDocuments(colId);
    loadSavedRuns(colId);
    loadEmbeddingStatus(colId);
  };

  const handleCreateCollection = async () => {
    const trimmed = newCollectionName.trim();
    if (!trimmed || !selectedWorkspace) return;
    try {
      const created = await api.createCollection(selectedWorkspace, trimmed, "Custom research collection");
      setCollections((prev) => [created, ...prev]);
      setNewCollectionName("");
      setIsCreatingCollection(false);
      handleSelectCollection(created.id);
    } catch (err: any) {
      setUploadError(err.message || "Failed to create collection");
    }
  };

  const handleOpenSavedRun = async (run: SavedRunSummary) => {
    if (run.status !== "completed") return;
    try {
      const report = await api.getRunReport(run.id);
      if (report && report.answer_markdown) {
        setResearchThread([report]);
        setCurrentStage("completed");
        setTimelineEvents([]);
        setTracePlan(null);
        setTraceEvidence(report.evidence_packets || []);
        if (report.spans && report.spans.length > 0) {
          setTraceSpans(report.spans);
        } else {
          try {
            const spanRes = await api.getRunSpans(run.id);
            setTraceSpans(spanRes.spans || []);
          } catch {
            setTraceSpans([]);
          }
        }
        setActiveInspector(null);
        setComparisonReport(null);
        setUploadError(null);
      }
    } catch (err: any) {
      setUploadError(err.message || "Failed to load saved run");
    }
  };

  const handleDeleteSavedRun = async (runId: string) => {
    if (deletingRunId) return;
    setDeletingRunId(runId);
    try {
      await api.deleteRun(runId);
      setSavedRuns((prev) => prev.filter((r) => r.id !== runId));
      setResearchThread((prev) => prev.filter((r) => r.run_id !== runId));
    } catch (err: any) {
      setUploadError(err.message || "Failed to delete saved run");
    } finally {
      setDeletingRunId(null);
    }
  };

  const uploadFilesList = async (files: FileList | File[]) => {
    if (!files || files.length === 0 || !selectedCollection) return;
    setIsUploading(true);
    setUploadError(null);
    try {
      for (let i = 0; i < files.length; i++) {
        await api.uploadDocument(selectedCollection, files[i]);
      }
      await loadDocuments(selectedCollection);
      await loadEmbeddingStatus(selectedCollection);
    } catch (err: any) {
      setUploadError(err.message || "Failed to upload file");
    } finally {
      setIsUploading(false);
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      await uploadFilesList(e.target.files);
    }
    e.target.value = "";
  };

  const handleDropFiles = async (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      await uploadFilesList(e.dataTransfer.files);
    }
  };

  const handleIngestUrl = async () => {
    const trimmed = ingestUrlValue.trim();
    if (!trimmed || !selectedCollection || isIngestingUrl) return;
    setIsIngestingUrl(true);
    setUploadError(null);
    try {
      await api.ingestUrl(selectedCollection, trimmed);
      setIngestUrlValue("");
      await loadDocuments(selectedCollection);
      await loadEmbeddingStatus(selectedCollection);
    } catch (err: any) {
      setUploadError(err.message || "Failed to ingest web URL");
    } finally {
      setIsIngestingUrl(false);
    }
  };

  const handleDeleteDocument = async (docId: string) => {
    if (deletingDocId) return;
    setDeletingDocId(docId);
    try {
      await api.deleteDocument(docId);
      if (selectedCollection) {
        await loadDocuments(selectedCollection);
        await loadEmbeddingStatus(selectedCollection);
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
    setStreamingMarkdown("");
    setTracePlan(null);
    setTraceEvidence([]);
    setTraceSpans([]);
    setCurrentStage("planning");
    setUploadError(null);

    if (!isFollowUp) {
      setResearchThread([]);
      setActiveInspector(null);
      setComparisonReport(null);
    }

    try {
      const historyPayload = isFollowUp ? researchThread.map(turn => ({
        question: turn.question,
        summary: turn.answer_markdown.slice(0, 300)
      })) : undefined;

      const { run_id } = await api.startResearchRun({
        collection_id: selectedCollection,
        question: queryText.trim(),
        mode: reportMode,
        enable_web_search: enableWebSearch,
        compare_with_single_agent: compareSingleAgent,
        follow_up_previous_run_id: isFollowUp && researchThread.length > 0 ? researchThread[researchThread.length - 1].run_id : undefined,
        conversation_history: historyPayload
      });
      setActiveRunId(run_id);

      // Close any previous stream before opening a new one
      eventSourceRef.current?.close();

      // Connect to SSE stream
      const eventSource = new EventSource(`${API_BASE_URL}/research/stream/${run_id}`);
      eventSourceRef.current = eventSource;

      eventSource.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data);
          const { event: eventType, data } = payload;

          if (eventType === "planning_started") {
            setCurrentStage("planning");
            setTimelineEvents((prev) => [...prev, { stage: "planning", message: data.status || "Planning research scope..." }]);
          } else if (eventType === "planning_completed") {
            const sqCount = data.plan?.subquestions?.length || 0;
            setTracePlan(data.plan || null);
            setTimelineEvents((prev) => [...prev, { stage: "planning", message: `Generated ${sqCount} focused subquestions.` }]);
          } else if (eventType === "retrieval_started") {
            setCurrentStage("retrieval");
            setTimelineEvents((prev) => [...prev, { stage: "retrieval", message: "Executing parallel hybrid search (BM25 + vector + rerank)..." }]);
          } else if (eventType === "retrieval_completed") {
            setTraceEvidence(data.evidence_items || []);
            setTimelineEvents((prev) => [...prev, { stage: "retrieval", message: `Retrieved ${data.evidence_count} provenanced evidence passages.` }]);
          } else if (eventType === "verification_started") {
            setCurrentStage("verification");
            setTimelineEvents((prev) => [...prev, { stage: "verification", message: "Extracting candidate claims and verifying NLI entailment..." }]);
          } else if (eventType === "verification_completed") {
            const claimsCount = data.claims?.length || 0;
            setTimelineEvents((prev) => [...prev, { stage: "verification", message: `Verified ${claimsCount} candidate claims against evidence.` }]);
          } else if (eventType === "writing_started") {
            setCurrentStage("writing");
            setTimelineEvents((prev) => [...prev, { stage: "writing", message: "Grounded Report Writer assembling final narrative..." }]);
          } else if (eventType === "report_delta") {
            if (data?.delta) {
              setStreamingMarkdown((prev) => prev + data.delta);
            }
          } else if (eventType === "llm_fallback") {
            setTimelineEvents((prev) => [
              ...prev,
              {
                stage: "planning",
                message: `Model fallback: ${data.from_model} → ${data.to_model} (${data.reason || "transient error"})`,
              },
            ]);
          } else if (eventType === "span_recorded") {
            if (data?.span?.span_id) {
              setTraceSpans((prev) =>
                prev.some((s) => s.span_id === data.span.span_id) ? prev : [...prev, data.span]
              );
            }
          } else if (eventType === "run_completed") {
            setCurrentStage("completed");
            setResearchThread((prev) => [...prev, data.report]);
            if (data.report?.spans && data.report.spans.length > 0) {
              setTraceSpans(data.report.spans);
            }
            setStreamingMarkdown("");
            setActiveRunId(null);
            setIsRunning(false);
            if (isFollowUp) setFollowUpQuestion("");
            eventSource.close();
            eventSourceRef.current = null;
            if (selectedCollection) loadSavedRuns(selectedCollection);
            setTimeout(() => {
              bottomThreadRef.current?.scrollIntoView({ behavior: "smooth" });
            }, 100);
          } else if (eventType === "run_failed") {
            setCurrentStage("completed");
            setStreamingMarkdown("");
            setActiveRunId(null);
            setIsRunning(false);
            setUploadError(data.error || "Research run encountered an error");
            eventSource.close();
            eventSourceRef.current = null;
            if (selectedCollection) loadSavedRuns(selectedCollection);
          } else if (eventType === "run_cancelled") {
            setCurrentStage("completed");
            setStreamingMarkdown("");
            setActiveRunId(null);
            setIsRunning(false);
            setTimelineEvents((prev) => [...prev, { stage: "completed", message: "Research run cancelled by user." }]);
            eventSource.close();
            eventSourceRef.current = null;
            if (selectedCollection) loadSavedRuns(selectedCollection);
          }
        } catch (err) {
          console.error("SSE parse error", err);
        }
      };

      eventSource.onerror = () => {
        eventSource.close();
        eventSourceRef.current = null;
        setActiveRunId(null);
        setStreamingMarkdown("");
        setIsRunning(false);
        setUploadError("Lost connection to research event stream. Please try again.");
      };
    } catch (err: any) {
      setActiveRunId(null);
      setStreamingMarkdown("");
      setIsRunning(false);
      setUploadError(err.message || "Failed to start run");
    }
  };

  const handleCancelRun = async () => {
    if (!activeRunId) return;
    try {
      await api.cancelRun(activeRunId);
    } catch (err: any) {
      console.error("Failed to cancel run", err);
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

  const isOnline = (healthInfo?.app_mode ?? "online") === "online";
  const activeModelName = healthInfo?.llm_model || (isOnline ? "gemini-helium" : "qwen3.5:latest");
  const totalSessionCost = researchThread.reduce((sum, r) => sum + (r.metrics?.estimated_cost_usd || 0), 0);

  return (
    <div className="min-h-screen p-4 md:p-8 space-y-8 max-w-7xl mx-auto">
      {/* Top Navigation & Status Banner */}
      <div className="glass-panel no-print p-4 md:p-5 rounded-3xl flex flex-col lg:flex-row lg:items-center justify-between gap-4 border border-slate-800 shadow-2xl min-h-[76px]">
        {/* Left: Brand & Status */}
        <div className="flex items-center gap-3.5 min-w-0">
          <div className="p-2.5 rounded-2xl bg-blue-600/20 border border-blue-500/30 text-blue-400 shrink-0">
            <Layers className="w-5 h-5" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 leading-tight">
              <h1 className="text-base font-bold text-white tracking-tight whitespace-nowrap">
                Investigation Control Center
              </h1>
              <div className="inline-flex items-center gap-1 shrink-0">
                {isCheckingProvider ? (
                  <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-slate-900 border border-slate-700 text-[10px] font-semibold text-slate-300">
                    <RefreshCw className="w-3 h-3 animate-spin text-blue-400" />
                    <span>Checking status...</span>
                  </span>
                ) : providerStatus ? (
                  <button
                    type="button"
                    onClick={() => {
                      if (!providerStatus.ready && providerStatus.status !== "offline") {
                        setIsSettingsOpen(true);
                      } else {
                        loadProviderStatus();
                      }
                    }}
                    title={providerStatus.detail}
                    className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-semibold border transition-colors cursor-pointer whitespace-nowrap ${
                      providerStatus.ready
                        ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/20"
                        : providerStatus.status === "missing_key" ||
                          providerStatus.status === "model_missing" ||
                          providerStatus.status === "model_unavailable"
                        ? "bg-amber-500/10 border-amber-500/30 text-amber-300 hover:bg-amber-500/20"
                        : "bg-red-500/10 border-red-500/30 text-red-300 hover:bg-red-500/20"
                    }`}
                  >
                    <span
                      className={`w-1.5 h-1.5 rounded-full ${
                        providerStatus.ready
                          ? "bg-emerald-400"
                          : providerStatus.status === "missing_key" ||
                            providerStatus.status === "model_missing" ||
                            providerStatus.status === "model_unavailable"
                          ? "bg-amber-400"
                          : "bg-red-400"
                      }`}
                    />
                    <span>
                      {providerStatus.ready
                        ? providerStatus.mode === "offline"
                          ? `Ollama Ready`
                          : `API Key Valid`
                        : providerStatus.status === "missing_key"
                        ? "API Key Missing"
                        : providerStatus.status === "invalid_key"
                        ? "API Key Invalid"
                        : providerStatus.status === "model_missing"
                        ? "Model Missing"
                        : providerStatus.status === "model_unavailable"
                        ? "Model Unavailable"
                        : providerStatus.mode === "offline"
                        ? "Ollama Offline"
                        : "API Unreachable"}
                    </span>
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={loadProviderStatus}
                  disabled={isCheckingProvider}
                  title="Re-check provider & model status"
                  aria-label="Re-check provider status"
                  className="p-1 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/80 transition-colors cursor-pointer disabled:opacity-50"
                >
                  <RefreshCw className={`w-3 h-3 ${isCheckingProvider ? "animate-spin" : ""}`} />
                </button>
              </div>
            </div>
            <p className="text-xs text-slate-400 whitespace-nowrap leading-tight mt-1">
              Active Mode: <span className="font-semibold text-blue-400 uppercase">{healthInfo?.app_mode || "online"}</span> • Model: <span className="font-mono text-slate-300 font-medium">{activeModelName}</span>
            </p>
          </div>
        </div>

        {/* Right: Mode Switcher stacked above Actions & Cost Badge */}
        <div className="flex flex-col items-start lg:items-end gap-2.5">
          {/* Top row: 1-Click Mode Switcher Buttons */}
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

          {/* Bottom row: Actions & Cost Badge */}
          <div className="flex flex-wrap items-center gap-2">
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
              <span className="inline-flex items-center gap-1">
                <span>Cost:</span>
                <strong className="text-emerald-400 font-mono">
                  {isOnline
                    ? researchThread.length > 0
                      ? `~$${totalSessionCost.toFixed(4)}`
                      : "$0.0000"
                    : "$0.00"}
                </strong>
              </span>
            </div>
          </div>
        </div>

      </div>

      {/* Main Workspace Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        {/* Left Column: Sticky Claim Inspector, Collection, Ingestion & Saved Runs (4 cols) */}
        <div className="lg:col-span-4 space-y-6 no-print">
          {activeInspector && (
            <div className="hidden lg:block lg:sticky lg:top-20 z-30">
              <ClaimInspectorCard
                variant="docked"
                claim={activeInspector.claim}
                claims={activeInspector.claims}
                evidenceItems={activeInspector.evidenceItems}
                onSelectClaim={(c) =>
                  setActiveInspector((prev) => (prev ? { ...prev, claim: c } : null))
                }
                onClose={() => setActiveInspector(null)}
              />
            </div>
          )}

          <div className="glass-panel p-6 rounded-3xl space-y-5 border border-slate-800">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-white">
                <Layers className="w-4 h-4 text-blue-400" />
                <span>Collection Sources</span>
              </div>
              <span className="text-xs font-mono text-slate-400 bg-slate-900/80 px-2.5 py-1 rounded-full border border-slate-800">
                {totalDocuments} files
              </span>
            </div>

            {/* Active Collection Switcher */}
            <div className="space-y-2">
              <div className="flex items-center gap-2">
                <select
                  value={selectedCollection}
                  onChange={(e) => handleSelectCollection(e.target.value)}
                  className="flex-1 min-w-0 bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-slate-100 focus:outline-none focus:border-blue-500"
                  aria-label="Active collection"
                >
                  {collections.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => setIsCreatingCollection((v) => !v)}
                  className="px-2.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-700 text-xs font-semibold text-blue-300 flex items-center gap-1 shrink-0 cursor-pointer"
                  title="Create new collection"
                >
                  <FolderPlus className="w-3.5 h-3.5" />
                  <span>New</span>
                </button>
              </div>

              {isCreatingCollection && (
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={newCollectionName}
                    onChange={(e) => setNewCollectionName(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") handleCreateCollection();
                    }}
                    placeholder="Collection name..."
                    className="flex-1 bg-slate-950 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-blue-500"
                  />
                  <button
                    type="button"
                    onClick={handleCreateCollection}
                    disabled={!newCollectionName.trim()}
                    className="px-3 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-xs font-semibold text-white cursor-pointer"
                  >
                    Create
                  </button>
                </div>
              )}
            </div>

            {/* Embedding-Mode Sync Banner & 1-Click Re-index */}
            {embeddingStatus && embeddingStatus.total_chunks > 0 && (
              embeddingStatus.needs_reindex ? (
                <div className="p-3 rounded-2xl bg-amber-500/10 border border-amber-500/30 space-y-2 text-[11px]">
                  <div className="flex items-start gap-2 text-amber-300 font-semibold">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                    <span>
                      Embedding Mode Mismatch ({embeddingStatus.mismatched_chunks}/{embeddingStatus.total_chunks} chunks)
                    </span>
                  </div>
                  <p className="text-amber-200/80 leading-relaxed">
                    Indexed with <span className="font-mono">{Object.keys(embeddingStatus.indexed_models).join(", ")}</span>; active{" "}
                    <span className="font-mono">{embeddingStatus.active_mode}</span> mode expects{" "}
                    <span className="font-mono">{embeddingStatus.active_embedding_model}</span>. Semantic search falls back to BM25 until synced.
                  </p>
                  <button
                    type="button"
                    onClick={handleReindexCollection}
                    disabled={isReindexing}
                    className="w-full flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-xl bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-100 font-semibold transition-colors cursor-pointer disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${isReindexing ? "animate-spin" : ""}`} />
                    <span>
                      {isReindexing
                        ? "Re-indexing vectors..."
                        : `Re-index Collection (${embeddingStatus.total_chunks})`}
                    </span>
                  </button>
                </div>
              ) : (
                <div className="px-3 py-2 rounded-2xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-between gap-2 text-[11px]">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="w-2 h-2 rounded-full bg-emerald-400 shrink-0" />
                    <span className="text-emerald-200 font-mono truncate" title={embeddingStatus.active_embedding_model}>
                      Synced • {embeddingStatus.active_embedding_model}
                      {embeddingStatus.active_embedding_dim > 0 ? ` (${embeddingStatus.active_embedding_dim}d)` : ""}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={handleReindexCollection}
                    disabled={isReindexing}
                    className="flex items-center gap-1 px-2 py-1 rounded-lg bg-slate-900/70 hover:bg-slate-800 border border-slate-700 text-[10px] font-semibold text-slate-300 hover:text-white shrink-0 cursor-pointer disabled:opacity-50"
                    title="Re-compute embeddings for all chunks in this collection"
                  >
                    <RefreshCw className={`w-3 h-3 ${isReindexing ? "animate-spin" : ""}`} />
                    <span>{isReindexing ? "Syncing..." : "Re-index"}</span>
                  </button>
                </div>
              )
            )}

            {reindexNotice && (
              <div className="px-3 py-2 rounded-xl bg-emerald-500/10 border border-emerald-500/25 text-[11px] text-emerald-300 flex items-center justify-between gap-2">
                <span>{reindexNotice}</span>
                <button
                  type="button"
                  onClick={() => setReindexNotice(null)}
                  className="text-emerald-400 hover:text-emerald-200 cursor-pointer shrink-0"
                  aria-label="Dismiss re-index notice"
                >
                  ×
                </button>
              </div>
            )}

            {/* Document List */}
            <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
              {documents.length === 0 ? (
                <div className="p-4 rounded-2xl border border-dashed border-slate-800 text-center text-xs text-slate-500">
                  No documents in this collection yet. Upload a file or add a web URL to begin.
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
              {hasMoreDocuments && (
                <button
                  type="button"
                  onClick={handleLoadMoreDocuments}
                  disabled={isLoadingMoreDocs}
                  className="w-full py-2 rounded-xl bg-slate-900/80 hover:bg-slate-800 border border-slate-800 text-[11px] font-semibold text-blue-300 transition-colors cursor-pointer disabled:opacity-50"
                >
                  {isLoadingMoreDocs
                    ? "Loading..."
                    : `Load more documents (${documents.length} of ${totalDocuments})`}
                </button>
              )}
            </div>

            {/* Drag-and-Drop Upload Box */}
            <div
              className="relative"
              onDragOver={(e) => {
                e.preventDefault();
                e.stopPropagation();
                if (!isUploading) setIsDragging(true);
              }}
              onDragLeave={(e) => {
                e.preventDefault();
                e.stopPropagation();
                setIsDragging(false);
              }}
              onDrop={handleDropFiles}
            >
              <input
                type="file"
                multiple
                accept=".pdf,.md,.markdown,.txt,.docx"
                onChange={handleFileUpload}
                disabled={isUploading}
                className="absolute inset-0 w-full h-full opacity-0 cursor-pointer disabled:cursor-not-allowed z-10"
              />
              <div
                className={`p-5 rounded-2xl border-2 border-dashed text-center space-y-2.5 transition-all ${
                  isUploading
                    ? "border-blue-500 bg-blue-500/10 animate-pulse"
                    : isDragging
                    ? "border-blue-400 bg-blue-500/15 shadow-lg shadow-blue-500/20"
                    : "border-slate-700 hover:border-blue-500/50 hover:bg-slate-900/40"
                }`}
              >
                <Upload className={`w-5 h-5 mx-auto ${isDragging ? "text-blue-300" : "text-blue-400"}`} />
                <div className="text-xs font-semibold text-slate-200">
                  {isUploading
                    ? "Indexing & chunking documents..."
                    : isDragging
                    ? "Drop files to index..."
                    : "Drag & drop or click to upload"}
                </div>
                <div className="flex items-center justify-center gap-1.5 flex-wrap">
                  {[".PDF", ".MD", ".TXT", ".DOCX"].map((ext) => (
                    <span
                      key={ext}
                      className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-slate-950 border border-slate-800 text-slate-400"
                    >
                      {ext}
                    </span>
                  ))}
                </div>
                <p className="text-[11px] text-slate-500">Section &amp; heading locators extracted automatically</p>
              </div>
            </div>

            {/* Ingest Web URL */}
            <div className="flex items-center gap-2">
              <div className="relative flex-1 min-w-0">
                <Link2 className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="url"
                  value={ingestUrlValue}
                  onChange={(e) => setIngestUrlValue(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") handleIngestUrl();
                  }}
                  placeholder="https://example.com/article"
                  className="w-full bg-slate-950 border border-slate-800 rounded-xl pl-8 pr-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-blue-500"
                />
              </div>
              <button
                type="button"
                onClick={handleIngestUrl}
                disabled={isIngestingUrl || !ingestUrlValue.trim() || !selectedCollection}
                className="px-3 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-700 text-xs font-semibold text-blue-300 disabled:opacity-50 shrink-0 cursor-pointer flex items-center gap-1"
              >
                {isIngestingUrl ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <span>+ Add</span>}
              </button>
            </div>

            {uploadError && (
              <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-xs text-red-400">
                {uploadError}
              </div>
            )}
          </div>

          {/* Saved Research Runs Card */}
          <div className="glass-panel p-6 rounded-3xl space-y-4 border border-slate-800">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-white">
                <History className="w-4 h-4 text-emerald-400" />
                <span>Saved Runs</span>
              </div>
              <span className="text-xs font-mono text-slate-400 bg-slate-900/80 px-2.5 py-1 rounded-full border border-slate-800">
                {totalSavedRuns}
              </span>
            </div>

            <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
              {savedRuns.length === 0 ? (
                <div className="p-3.5 rounded-2xl border border-dashed border-slate-800 text-center text-xs text-slate-500">
                  Completed investigations for this collection will appear here.
                </div>
              ) : (
                savedRuns.map((run) => {
                  const isCompleted = run.status === "completed";
                  const statusClass = isCompleted
                    ? "bg-emerald-500/10 text-emerald-400 border-emerald-500/20"
                    : run.status === "cancelled"
                    ? "bg-amber-500/10 text-amber-400 border-amber-500/20"
                    : "bg-red-500/10 text-red-400 border-red-500/20";

                  return (
                    <div
                      key={run.id}
                      onClick={() => handleOpenSavedRun(run)}
                      className={`p-3 rounded-2xl bg-slate-900/60 border border-slate-800/80 flex items-start justify-between gap-2 text-xs transition-colors ${
                        isCompleted ? "hover:border-blue-500/40 cursor-pointer" : "opacity-75"
                      }`}
                    >
                      <div className="min-w-0 flex-1 space-y-1">
                        <p className="text-slate-200 font-medium truncate" title={run.question}>
                          {run.question}
                        </p>
                        <div className="flex items-center gap-2">
                          <span className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${statusClass}`}>
                            {run.status}
                          </span>
                          {run.created_at && (
                            <span className="text-[10px] text-slate-500 font-mono">
                              {new Date(run.created_at).toLocaleDateString()}
                            </span>
                          )}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDeleteSavedRun(run.id);
                        }}
                        disabled={deletingRunId === run.id}
                        className="p-1.5 rounded-lg text-slate-500 hover:text-red-400 hover:bg-red-950/40 shrink-0 cursor-pointer disabled:opacity-50"
                        title="Delete saved run"
                      >
                        {deletingRunId === run.id ? (
                          <RefreshCw className="w-3.5 h-3.5 animate-spin text-red-400" />
                        ) : (
                          <Trash2 className="w-3.5 h-3.5" />
                        )}
                      </button>
                    </div>
                  );
                })
              )}
              {hasMoreRuns && (
                <button
                  type="button"
                  onClick={handleLoadMoreRuns}
                  disabled={isLoadingMoreRuns}
                  className="w-full py-2 rounded-xl bg-slate-900/80 hover:bg-slate-800 border border-slate-800 text-[11px] font-semibold text-emerald-300 transition-colors cursor-pointer disabled:opacity-50"
                >
                  {isLoadingMoreRuns
                    ? "Loading..."
                    : `Load more runs (${savedRuns.length} of ${totalSavedRuns})`}
                </button>
              )}
            </div>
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
                    setTimelineEvents([]);
                    setTracePlan(null);
                    setTraceEvidence([]);
                    setTraceSpans([]);
                  }}
                  className="text-xs text-slate-400 hover:text-slate-200 flex items-center gap-1 transition-all"
                >
                  <RefreshCw className="w-3 h-3" />
                  <span>New Investigation Topic</span>
                </button>
              )}
            </div>

            {/* Starter Prompt Chips */}
            <div className="flex flex-wrap gap-1.5">
              {STARTER_PROMPTS.map((chip) => (
                <button
                  key={chip.label}
                  type="button"
                  onClick={() => {
                    setQuestion(chip.prompt);
                    setReportMode(chip.mode);
                    queryTextareaRef.current?.focus();
                  }}
                  className="px-2.5 py-1 rounded-xl bg-slate-900/80 hover:bg-slate-800 border border-slate-800 hover:border-blue-500/40 text-[11px] text-slate-300 hover:text-blue-200 transition-colors cursor-pointer"
                >
                  + {chip.label}
                </button>
              ))}
            </div>

            <textarea
              ref={queryTextareaRef}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g. summarize attached documents into main points. support each main points with details in bullet list"
              rows={3}
              className="w-full bg-slate-950/80 border border-slate-800 rounded-2xl p-4 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors font-sans resize-none"
            />

            {/* Report Mode Selector */}
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[11px] text-slate-500 font-medium">Mode:</span>
              <div className="inline-flex items-center gap-1 bg-slate-950/80 p-1 rounded-xl border border-slate-800">
                {REPORT_MODES.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => setReportMode(m.id)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold transition-all cursor-pointer ${
                      reportMode === m.id
                        ? "bg-blue-600 text-white shadow-sm"
                        : "text-slate-400 hover:text-slate-200 hover:bg-slate-900"
                    }`}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Options & Action */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-1">
              <div className="flex flex-wrap items-center gap-4">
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

              <div className="flex items-center gap-2 shrink-0">
                {isRunning && activeRunId && (
                  <button
                    type="button"
                    onClick={handleCancelRun}
                    className="flex items-center gap-1.5 px-4 py-2.5 rounded-2xl text-xs font-semibold bg-red-600/20 hover:bg-red-600 border border-red-500/40 text-red-300 hover:text-white transition-all cursor-pointer"
                  >
                    <Square className="w-3.5 h-3.5 fill-current" />
                    <span>Cancel Run</span>
                  </button>
                )}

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
          </div>

          {/* Active Live Timeline & Event Stream */}
          {(isRunning || timelineEvents.length > 0 || traceSpans.length > 0) && (
            <div className="space-y-4 no-print">
              <ExecutionTimeline
                currentStage={currentStage}
                events={timelineEvents}
                isRunning={isRunning}
                plan={tracePlan}
                retrievedEvidence={traceEvidence}
                spans={traceSpans}
              />
            </div>
          )}

          {/* Live Streaming Draft Preview */}
          {isRunning && streamingMarkdown && (
            <div className="glass-panel p-6 md:p-8 rounded-3xl space-y-4 border border-blue-500/30 shadow-xl no-print">
              <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                <div className="flex items-center gap-2 text-xs font-bold text-blue-300 uppercase tracking-wider">
                  <RefreshCw className="w-3.5 h-3.5 animate-spin text-blue-400" />
                  <span>Streaming Draft Preview</span>
                </div>
                <span className="text-[11px] text-slate-500 font-mono">
                  Quality Gate runs upon completion
                </span>
              </div>
              <ReportViewer
                markdown={streamingMarkdown}
                claims={[]}
                onSelectClaim={() => {}}
              />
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
                      onClick={() => setComparisonReport(turnReport)}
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
                      onClick={() =>
                        setActiveInspector({
                          claim,
                          claims: turnReport.claims,
                          evidenceItems: turnReport.evidence_packets || [],
                        })
                      }
                    />
                  ))}
                </div>
              </div>

              {/* Markdown Report Body */}
              <div className="border-t border-slate-800 pt-6">
                <ReportViewer
                  markdown={turnReport.answer_markdown}
                  claims={turnReport.claims}
                  onSelectClaim={(claim) =>
                    setActiveInspector({
                      claim,
                      claims: turnReport.claims,
                      evidenceItems: turnReport.evidence_packets || [],
                    })
                  }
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

          {/* Mobile/Tablet Fallback Claim Inspector Sheet */}
          <div className="lg:hidden">
            <ClaimInspectorCard
              variant="floating"
              claim={activeInspector?.claim || null}
              claims={activeInspector?.claims || []}
              evidenceItems={activeInspector?.evidenceItems || []}
              onSelectClaim={(c) =>
                setActiveInspector((prev) => (prev ? { ...prev, claim: c } : null))
              }
              onClose={() => setActiveInspector(null)}
            />
          </div>
        </div>
      </div>



      {/* Benchmark Comparison Modal */}
      {comparisonReport && (
        <ComparisonModal
          isOpen={Boolean(comparisonReport)}
          onClose={() => setComparisonReport(null)}
          singleAgentText={comparisonReport.single_agent_comparison || ""}
          multiCrewText={comparisonReport.answer_markdown}
          question={comparisonReport.question}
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
          setActiveInspector(null);
          setComparisonReport(null);
        }}
        onFullResetComplete={() => {
          setResearchThread([]);
          setQuestion("");
          setFollowUpQuestion("");
          setActiveInspector(null);
          setComparisonReport(null);
          loadHealthAndWorkspaces();
        }}
      />
    </div>
  );
}

