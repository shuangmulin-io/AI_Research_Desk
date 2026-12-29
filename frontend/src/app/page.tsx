"use client";

import React, { useState, useEffect, useRef } from "react";
import {
  api, AppMode, AuthMeResponse, Collection, DocumentItem, FinalReport, ClaimItem, EvidenceItem,
  ResearchMode, SavedRunSummary, ProviderStatus, RunSpan, EmbeddingStatus, BatchUploadJob, Workspace, API_BASE_URL
} from "@/lib/api";
import { ClaimPill } from "@/components/ClaimPill";
import { ExecutionTimeline, TimelineEvent, TracePlan } from "@/components/ExecutionTimeline";
import { ComparisonModal } from "@/components/ComparisonModal";
import { SettingsModal } from "@/components/SettingsModal";
import { ResetModal } from "@/components/ResetModal";
import { AuthModal, AuthModalTab } from "@/components/AuthModal";
import { ReportViewer } from "@/components/ReportViewer";
import { ClaimInspectorCard } from "@/components/ClaimInspectorCard";
import { DocumentViewerModal, DocumentViewerTarget } from "@/components/DocumentViewerModal";

import {
  Upload, FileText, Globe, Search, Play, Download, Sparkles,
  Layers, AlertTriangle, RefreshCw, DollarSign, Clock, Shield, Key, CornerDownRight, MessageSquare, Trash2, Coins, Zap, Copy, Printer, Check, History, Square, Link2, FolderPlus, Eye, Plug, LogIn, LogOut, Lock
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
  // Auth & Workspace State
  const [authState, setAuthState] = useState<AuthMeResponse | null>(null);
  const [isAuthLoading, setIsAuthLoading] = useState(true);
  const [backendOfflineError, setBackendOfflineError] = useState<string | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authModalTab, setAuthModalTab] = useState<AuthModalTab>("sandbox");
  const [isTogglingDemo, setIsTogglingDemo] = useState(false);

  // State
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
  const [batchUploadJob, setBatchUploadJob] = useState<BatchUploadJob | null>(null);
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
  const [runStatus, setRunStatus] = useState<"idle" | "running" | "completed" | "cancelled" | "failed">("idle");
  const [timelineEvents, setTimelineEvents] = useState<TimelineEvent[]>([]);
  const [activeInspector, setActiveInspector] = useState<{
    claim: ClaimItem;
    claims: ClaimItem[];
    evidenceItems: EvidenceItem[];
  } | null>(null);
  const [viewerTarget, setViewerTarget] = useState<DocumentViewerTarget | null>(null);
  const [comparisonReport, setComparisonReport] = useState<FinalReport | null>(null);

  const handleInspectEvidence = (ev: EvidenceItem, claimId?: string) => {
    if (ev.source_type !== "internal_upload" || !ev.source_id) return;
    setViewerTarget({
      documentId: ev.source_id,
      title: ev.source_title || "Source Document",
      locator: ev.locator,
      passage: ev.passage,
      claimId,
      sourceUrl: ev.source_url,
    });
  };
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [settingsInitialTab, setSettingsInitialTab] = useState<AppMode | undefined>(undefined);
  const [isResetOpen, setIsResetOpen] = useState(false);

  const openSettings = (tab?: AppMode) => {
    setSettingsInitialTab(tab);
    setIsSettingsOpen(true);
  };
  const [healthInfo, setHealthInfo] = useState<any>(null);
  const [providerStatus, setProviderStatus] = useState<ProviderStatus | null>(null);
  const [isCheckingProvider, setIsCheckingProvider] = useState(false);
  const [copiedTurnId, setCopiedTurnId] = useState<string | null>(null);
  const [deletingDocId, setDeletingDocId] = useState<string | null>(null);




  const bottomThreadRef = useRef<HTMLDivElement>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const batchEventSourceRef = useRef<EventSource | null>(null);
  const queryTextareaRef = useRef<HTMLTextAreaElement>(null);
  const providerStatusSeqRef = useRef(0);
  const pendingModeRef = useRef<AppMode | null>(null);
  const isModeSyncingRef = useRef(false);

  // Clean up any active SSE streams on unmount
  useEffect(() => {
    return () => {
      eventSourceRef.current?.close();
      eventSourceRef.current = null;
      batchEventSourceRef.current?.close();
      batchEventSourceRef.current = null;
    };
  }, []);

  const loadProviderStatus = async () => {
    const checkSeq = ++providerStatusSeqRef.current;
    setIsCheckingProvider(true);
    try {
      const status = await api.getProviderStatus();
      if (checkSeq !== providerStatusSeqRef.current) return;
      setProviderStatus(status);
    } catch {
      if (checkSeq !== providerStatusSeqRef.current) return;
      setProviderStatus({
        mode: (healthInfo?.app_mode ?? "online") as AppMode,
        ready: false,
        status: "unreachable",
        model: healthInfo?.llm_model || "",
        detail: "Could not check provider status",
      });
    } finally {
      if (checkSeq === providerStatusSeqRef.current) {
        setIsCheckingProvider(false);
      }
    }
  };

  const loadHealthAndWorkspaces = async () => {
    try {
      setBackendOfflineError(null);
      const [health, me] = await Promise.all([api.getHealth(), api.getAuthMe()]);
      setHealthInfo(health);
      setAuthState(me);

      const isAdminUser = me.auth_mode === "local" || me.user?.role === "admin";
      if (isAdminUser) {
        loadProviderStatus();
      } else {
        setProviderStatus(null);
      }

      const wsList = await api.getWorkspaces();
      if (wsList.length === 0) {
        if (isAdminUser) {
          const defaultWs = await api.createWorkspace("Default Research Workspace", "Primary research environment");
          setWorkspaces([defaultWs]);
          setSelectedWorkspace(defaultWs.id);
          // eslint-disable-next-line react-hooks/immutability
          loadCollections(defaultWs.id);
        } else {
          setWorkspaces([]);
          setSelectedWorkspace("");
          setCollections([]);
          setSelectedCollection("");
          setDocuments([]);
          setTotalDocuments(0);
          setHasMoreDocuments(false);
          setSavedRuns([]);
          setTotalSavedRuns(0);
          setHasMoreRuns(false);
          setEmbeddingStatus(null);
        }
      } else {
        setWorkspaces(wsList);
        const preferredWs = wsList.find((w) => !w.read_only) || wsList[0];
        setSelectedWorkspace(preferredWs.id);
        loadCollections(preferredWs.id);
      }
    } catch (e) {
      console.error(e);
      setBackendOfflineError(
        "Unable to reach the backend API server. Check that the backend service is running and NEXT_PUBLIC_API_URL is configured."
      );
      setAuthState(null);
      setHealthInfo(null);
    } finally {
      setIsAuthLoading(false);
    }
  };

  const openAuthModal = (tab: AuthModalTab) => {
    setAuthModalTab(tab);
    setIsAuthModalOpen(true);
  };

  const handleLogout = async (deleteSandbox: boolean = false) => {
    try {
      await api.logout(deleteSandbox);
      eventSourceRef.current?.close();
      eventSourceRef.current = null;
      batchEventSourceRef.current?.close();
      batchEventSourceRef.current = null;
      clearThreadState(true);
      setBatchUploadJob(null);
      setIngestUrlValue("");
      setUploadError(null);
      setReindexNotice(null);
      setComparisonReport(null);
      setIsSettingsOpen(false);
      setIsResetOpen(false);
      setDocuments([]);
      setTotalDocuments(0);
      setHasMoreDocuments(false);
      setSavedRuns([]);
      setTotalSavedRuns(0);
      setHasMoreRuns(false);
      setViewerTarget(null);
      await loadHealthAndWorkspaces();
    } catch (e) {
      console.error(e);
    }
  };

  const handleSelectWorkspace = (wsId: string) => {
    setSelectedWorkspace(wsId);
    setResearchThread([]);
    setTimelineEvents([]);
    setActiveInspector(null);
    loadCollections(wsId);
  };

  const handleTogglePublicDemo = async () => {
    const activeWs = workspaces.find((w) => w.id === selectedWorkspace);
    if (!activeWs || isTogglingDemo) return;
    setIsTogglingDemo(true);
    try {
      const nextValue = !activeWs.is_demo_public;
      const updated = await api.setWorkspaceDemoVisibility(activeWs.id, nextValue);
      setWorkspaces((prev) =>
        prev.map((w) => (w.id === activeWs.id ? { ...w, is_demo_public: updated.is_demo_public } : w))
      );
    } catch (err: any) {
      setUploadError(err?.message || "Could not update public demo visibility.");
    } finally {
      setIsTogglingDemo(false);
    }
  };

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadHealthAndWorkspaces();
    }, 0);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const refreshRuntimeState = async (collectionId?: string) => {
    try {
      const health = await api.getHealth();
      setHealthInfo(health);
      if (authState?.auth_mode !== "multiuser" || authState?.user?.role === "admin") {
        await loadProviderStatus();
      }
      if (collectionId) {
        await loadEmbeddingStatus(collectionId);
      }
    } catch {
      // Non-fatal background refresh
    }
  };

  const handleQuickModeToggle = async (newMode: AppMode) => {
    setUploadError(null);
    providerStatusSeqRef.current += 1;
    setProviderStatus(null);
    setIsCheckingProvider(true);
    setHealthInfo((prev: any) => ({
      ...prev,
      app_mode: newMode,
      llm_model:
        newMode === "online"
          ? "gemini-helium"
          : newMode === "offline"
          ? "qwen3.5:latest"
          : prev?.llm_model || "Not configured",
    }));

    pendingModeRef.current = newMode;
    if (isModeSyncingRef.current) {
      return;
    }

    isModeSyncingRef.current = true;
    try {
      while (pendingModeRef.current !== null) {
        const targetMode = pendingModeRef.current;
        pendingModeRef.current = null;

        try {
          const res = await fetch(`${API_BASE_URL}/settings`, {
            method: "POST",
            credentials: "include",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ app_mode: targetMode }),
          });
          if (pendingModeRef.current !== null) {
            continue;
          }
          if (!res.ok) {
            setUploadError("Could not switch mode — please try again.");
          }
          await refreshRuntimeState(selectedCollection);
        } catch {
          if (pendingModeRef.current !== null) {
            continue;
          }
          setUploadError("Could not switch mode — please try again.");
          await refreshRuntimeState(selectedCollection);
        }
      }
    } finally {
      isModeSyncingRef.current = false;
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
    await refreshRuntimeState(selectedCollection);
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

  const formatSyncModeLabel = (mode: string) => {
    if (mode === "offline") return "100% Offline";
    if (mode === "openai_compatible") return "Custom Provider";
    return "Online (Gemini)";
  };

  const formatSyncShortModeLabel = (mode: string) => {
    if (mode === "offline") return "Offline";
    if (mode === "openai_compatible") return "Custom";
    return "Online";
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
        setReindexNotice("No files to sync in this collection yet.");
      } else {
        const passageWord = res.reindexed_chunks === 1 ? "passage is" : "passages are";
        setReindexNotice(
          `Search index updated — all ${res.reindexed_chunks} ${passageWord} ready for ${formatSyncModeLabel(activeMode)} mode (${(res.duration_ms / 1000).toFixed(1)}s).`
        );
      }
    } catch (err: any) {
      setUploadError(err.message || "Could not update search index");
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

  const clearThreadState = (clearQuestion: boolean = true) => {
    eventSourceRef.current?.close();
    eventSourceRef.current = null;
    setResearchThread([]);
    if (clearQuestion) setQuestion("");
    setFollowUpQuestion("");
    setActiveInspector(null);
    setComparisonReport(null);
    setTimelineEvents([]);
    setTracePlan(null);
    setTraceEvidence([]);
    setTraceSpans([]);
    setStreamingMarkdown("");
    setActiveRunId(null);
    setCurrentStage("");
    setRunStatus("idle");
    setIsRunning(false);
    setUploadError(null);
  };

  const handleSelectCollection = (colId: string) => {
    if (colId === selectedCollection) return;
    clearThreadState(false);
    setSelectedCollection(colId);
    setViewerTarget(null);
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
        setRunStatus("completed");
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
    const fileArr = Array.from(files);
    setIsUploading(true);
    setUploadError(null);

    if (fileArr.length === 1) {
      try {
        await api.uploadDocument(selectedCollection, fileArr[0]);
        await loadDocuments(selectedCollection);
        await loadEmbeddingStatus(selectedCollection);
      } catch (err: any) {
        setUploadError(err.message || "Failed to upload file");
      } finally {
        setIsUploading(false);
      }
      return;
    }

    try {
      const targetCol = selectedCollection;
      const job = await api.uploadDocumentsBatch(targetCol, fileArr);
      setBatchUploadJob(job);
      batchEventSourceRef.current?.close();

      const es = new EventSource(
        `${API_BASE_URL}/uploads/batches/${encodeURIComponent(job.batch_id)}/stream`,
        { withCredentials: true }
      );
      batchEventSourceRef.current = es;

      es.onmessage = (event) => {
        try {
          const payload = JSON.parse(event.data);
          const { event: eventType, data } = payload;
          if (eventType === "batch_completed") {
            setBatchUploadJob({ ...data, status: "completed" });
            setIsUploading(false);
            es.close();
            batchEventSourceRef.current = null;
            void loadDocuments(targetCol);
            void loadEmbeddingStatus(targetCol);
          } else if (data && typeof data.index === "number") {
            setBatchUploadJob((prev) => {
              if (!prev) return prev;
              const nextFiles = prev.files.map((f) => (f.index === data.index ? { ...f, ...data } : f));
              const succeeded = nextFiles.filter((f) => f.status === "completed").length;
              const duplicates = nextFiles.filter((f) => f.status === "duplicate").length;
              const failed = nextFiles.filter((f) => f.status === "failed").length;
              return {
                ...prev,
                files: nextFiles,
                succeeded,
                duplicates,
                failed,
                completed_files: succeeded + duplicates + failed,
              };
            });
          }
        } catch (err) {
          console.error("Batch SSE parse error", err);
        }
      };

      es.onerror = () => {
        es.close();
        batchEventSourceRef.current = null;
        setIsUploading(false);
        void loadDocuments(targetCol);
        void loadEmbeddingStatus(targetCol);
      };
    } catch (err: any) {
      setUploadError(err.message || "Failed to start batch upload");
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

  const runInvestigation = async (queryText: string, isFollowUp: boolean = false, bypassCache: boolean = false) => {
    if (!queryText.trim() || !selectedCollection || isRunning) return;

    setIsRunning(true);
    setTimelineEvents([]);
    setStreamingMarkdown("");
    setTracePlan(null);
    setTraceEvidence([]);
    setTraceSpans([]);
    setCurrentStage("planning");
    setRunStatus("running");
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
        conversation_history: historyPayload,
        bypass_cache: bypassCache,
      });
      setActiveRunId(run_id);

      // Close any previous stream before opening a new one
      eventSourceRef.current?.close();

      // Connect to SSE stream
      const eventSource = new EventSource(`${API_BASE_URL}/research/stream/${run_id}`, {
        withCredentials: true,
      });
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
          } else if (eventType === "cache_hit") {
            setTimelineEvents((prev) => [
              ...prev,
              {
                stage: "completed",
                message: `⚡ Instant cache hit (collection v${data.collection_version || 1} • ${data.duration_ms || 0}ms • $0.00)`,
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
            setRunStatus("completed");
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
            setRunStatus("failed");
            setStreamingMarkdown("");
            setActiveRunId(null);
            setIsRunning(false);
            setUploadError(data.error || "Research run encountered an error");
            eventSource.close();
            eventSourceRef.current = null;
            if (selectedCollection) loadSavedRuns(selectedCollection);
          } else if (eventType === "run_cancelled") {
            setRunStatus("cancelled");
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
        setRunStatus("failed");
        setIsRunning(false);
        setUploadError("Lost connection to research event stream. Please try again.");
      };
    } catch (err: any) {
      setActiveRunId(null);
      setStreamingMarkdown("");
      setRunStatus("failed");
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
    const filename = `research_report_${reportItem.run_id}.${format === "markdown" ? "md" : "json"}`;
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
    content += `Execution Mode: ${
      reportItem.metrics.execution_mode === "offline"
        ? "100% Offline Local AI"
        : reportItem.metrics.execution_mode === "openai_compatible"
        ? "BYO OpenAI-Compatible Endpoint"
        : "Online Cloud AI"
    }`;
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

  const isMultiUser = authState?.auth_mode === "multiuser";
  const currentUser = authState?.user || null;
  const isAdmin = Boolean(authState && (!isMultiUser || currentUser?.role === "admin"));
  const isBackendUnavailable = Boolean(backendOfflineError || isAuthLoading);
  const activeWorkspaceObj = workspaces.find((w) => w.id === selectedWorkspace) || null;
  const isReadOnly = Boolean(
    isMultiUser && (!currentUser || !activeWorkspaceObj || activeWorkspaceObj.read_only)
  );
  const showEmptyUnauthWelcome = Boolean(
    isMultiUser && !currentUser && workspaces.length === 0
  );

  const activeMode: AppMode = (healthInfo?.app_mode as AppMode) || "online";
  const isOnline = activeMode === "online";
  const isUnconfiguredModel =
    activeMode === "openai_compatible" &&
    (!healthInfo?.llm_model || healthInfo?.llm_model === "unconfigured" || healthInfo?.llm_model === "Not configured");
  const activeModeLabel =
    activeMode === "offline"
      ? "100% Offline"
      : activeMode === "openai_compatible"
      ? "Custom Provider"
      : "Online (Gemini)";
  const activeModeColor =
    activeMode === "offline"
      ? "text-emerald-400"
      : activeMode === "openai_compatible"
      ? "text-violet-400"
      : "text-blue-400";
  const activeModelName = isUnconfiguredModel
    ? "Not configured"
    : healthInfo?.llm_model || (isOnline ? "gemini-helium" : "qwen3.5:latest");
  const totalSessionCost = researchThread.reduce((sum, r) => sum + (r.metrics?.estimated_cost_usd || 0), 0);

  return (
    <div className="min-h-screen p-4 md:p-8 space-y-6 max-w-7xl mx-auto">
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
                {!isAdmin ? (
                  <span
                    className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-semibold border whitespace-nowrap ${
                      backendOfflineError
                        ? "bg-red-500/10 border-red-500/30 text-red-300"
                        : "bg-slate-900 border-slate-700 text-slate-300"
                    }`}
                  >
                    {backendOfflineError ? (
                      <>
                        <span className="w-1.5 h-1.5 rounded-full bg-red-400" />
                        <span>Offline</span>
                      </>
                    ) : isAuthLoading ? (
                      <>
                        <RefreshCw className="w-3 h-3 animate-spin text-blue-400" />
                        <span>Connecting...</span>
                      </>
                    ) : (
                      <>
                        <Shield className="w-3 h-3 text-emerald-400" />
                        <span>{isReadOnly ? "Public Showcase" : currentUser?.is_guest ? "Private Sandbox" : "Workspace"}</span>
                      </>
                    )}
                  </span>
                ) : isCheckingProvider || !providerStatus || providerStatus.mode !== activeMode ? (
                  <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-slate-900 border border-slate-700 text-[10px] font-semibold text-slate-300">
                    <RefreshCw className="w-3 h-3 animate-spin text-blue-400" />
                    <span>Checking status...</span>
                  </span>
                ) : (
                  <button
                    type="button"
                    onClick={() => {
                      if (!providerStatus.ready) {
                        openSettings(providerStatus.mode);
                      } else {
                        loadProviderStatus();
                      }
                    }}
                    title={providerStatus.detail}
                    className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-semibold border transition-colors cursor-pointer whitespace-nowrap ${
                      providerStatus.ready
                        ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/20"
                        : providerStatus.status === "missing_key" ||
                          providerStatus.status === "missing_config" ||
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
                            providerStatus.status === "missing_config" ||
                            providerStatus.status === "model_missing" ||
                            providerStatus.status === "model_unavailable"
                          ? "bg-amber-400"
                          : "bg-red-400"
                      }`}
                    />
                    <span>
                      {providerStatus.ready
                        ? providerStatus.mode === "offline"
                          ? "Ollama Ready"
                          : providerStatus.mode === "openai_compatible"
                          ? "Endpoint Ready"
                          : "API Key Valid"
                        : providerStatus.status === "missing_key"
                        ? "Add API Key →"
                        : providerStatus.status === "missing_config"
                        ? "Setup Required →"
                        : providerStatus.status === "invalid_key"
                        ? "Fix API Key →"
                        : providerStatus.status === "model_missing"
                        ? "Download Model →"
                        : providerStatus.status === "model_unavailable"
                        ? "Change Model →"
                        : providerStatus.mode === "offline"
                        ? "Ollama Offline →"
                        : providerStatus.mode === "openai_compatible"
                        ? "Endpoint Unreachable →"
                        : "API Unreachable →"}
                    </span>
                  </button>
                )}
                {isAdmin && (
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
                )}
              </div>
            </div>
            <p className="text-xs text-slate-400 whitespace-nowrap leading-tight mt-1">
              Active Mode: <span className={`font-semibold ${activeModeColor}`}>{activeModeLabel}</span> • Model:{" "}
              <span className={`font-mono font-medium ${isUnconfiguredModel ? "text-amber-300" : "text-slate-300"}`}>
                {activeModelName}
              </span>
            </p>
          </div>
        </div>

        {/* Right: Mode Switcher stacked above Actions & Cost Badge */}
        <div className="flex flex-col items-start lg:items-end gap-2.5">
          {/* Top row: 1-Click 3-Way Mode Switcher Buttons (Admin only) */}
          {isAdmin && (
          <div className="flex flex-wrap items-center gap-1.5 bg-slate-950/80 p-1.5 rounded-2xl border border-slate-800 shrink-0">
            <button
              onClick={() => handleQuickModeToggle("online")}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold transition-all cursor-pointer whitespace-nowrap ${
                activeMode === "online"
                  ? "bg-blue-600 text-white shadow-lg shadow-blue-600/30 border border-blue-400/40"
                  : "text-slate-400 hover:text-slate-200 hover:bg-slate-900"
              }`}
            >
              <Globe className="w-3.5 h-3.5" />
              <span>Online (Gemini)</span>
            </button>
            <button
              onClick={() => handleQuickModeToggle("openai_compatible")}
              title="Use OpenAI, Anthropic (Claude), OpenRouter, Groq, LM Studio, or vLLM"
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold transition-all cursor-pointer whitespace-nowrap ${
                activeMode === "openai_compatible"
                  ? "bg-violet-600 text-white shadow-lg shadow-violet-600/30 border border-violet-400/40"
                  : "text-slate-400 hover:text-slate-200 hover:bg-slate-900"
              }`}
            >
              <Plug className="w-3.5 h-3.5" />
              <span>Custom Provider</span>
            </button>
            <button
              onClick={() => handleQuickModeToggle("offline")}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold transition-all cursor-pointer whitespace-nowrap ${
                activeMode === "offline"
                  ? "bg-emerald-600 text-white shadow-lg shadow-emerald-600/30 border border-emerald-400/40"
                  : "text-slate-400 hover:text-slate-200 hover:bg-slate-900"
              }`}
            >
              <Shield className="w-3.5 h-3.5" />
              <span>100% Offline</span>
            </button>
          </div>
          )}

          {/* Bottom row: Account, Actions & Cost Badge */}
          <div className="flex flex-wrap items-center gap-2">
            {isMultiUser && !currentUser && (
              <>
                <button
                  type="button"
                  onClick={() => openAuthModal("sandbox")}
                  className="flex items-center gap-1.5 px-3 py-2 rounded-2xl bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white transition-all shadow-md shadow-emerald-600/20 cursor-pointer shrink-0"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>Start Private Sandbox</span>
                </button>
                <button
                  type="button"
                  onClick={() => openAuthModal("login")}
                  className="flex items-center gap-1.5 px-3 py-2 rounded-2xl bg-slate-900/90 border border-slate-700 hover:border-slate-500 text-xs font-semibold text-slate-200 hover:text-white transition-all shadow-md cursor-pointer shrink-0"
                >
                  <LogIn className="w-3.5 h-3.5 text-blue-400" />
                  <span>{authState?.has_admin ? "Sign In" : "Setup Admin"}</span>
                </button>
              </>
            )}

            {isMultiUser && currentUser && currentUser.is_guest && (
              <div className="flex items-center gap-1.5 pl-3 pr-1.5 py-1 rounded-2xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-300 shrink-0">
                <Sparkles className="w-3.5 h-3.5" />
                <span className="font-semibold">Guest Sandbox ({authState?.guest_ttl_hours || 12}h)</span>
                <button
                  type="button"
                  onClick={() => handleLogout(true)}
                  className="ml-1 px-2 py-1 rounded-xl bg-emerald-950/60 hover:bg-red-900/60 text-[11px] font-semibold text-emerald-200 hover:text-white transition-colors cursor-pointer"
                  title="Delete this temporary sandbox and exit"
                >
                  End Sandbox
                </button>
              </div>
            )}

            {isMultiUser && currentUser && !currentUser.is_guest && (
              <div className="flex items-center gap-1.5 pl-3 pr-1.5 py-1 rounded-2xl bg-blue-500/10 border border-blue-500/30 text-xs text-blue-200 shrink-0">
                <Shield className="w-3.5 h-3.5 text-blue-400" />
                <span className="font-semibold">
                  {currentUser.username} ({currentUser.role === "admin" ? "Admin" : "User"})
                </span>
                <button
                  type="button"
                  onClick={() => handleLogout(false)}
                  className="ml-1 flex items-center gap-1 px-2 py-1 rounded-xl bg-slate-900/80 hover:bg-slate-800 text-[11px] font-semibold text-slate-200 hover:text-white transition-colors cursor-pointer"
                >
                  <LogOut className="w-3 h-3" />
                  <span>Sign Out</span>
                </button>
              </div>
            )}

            {isAdmin && (
            <button
              onClick={() => openSettings(activeMode)}
              className="flex items-center gap-1.5 px-3 py-2 rounded-2xl bg-slate-900/90 border border-slate-700 hover:border-slate-500 text-xs font-semibold text-slate-200 hover:text-white transition-all shadow-md cursor-pointer shrink-0"
            >
              <Key className="w-3.5 h-3.5 text-blue-400" />
              <span>API Keys & Models</span>
            </button>
            )}

            {isAdmin && (
            <button
              onClick={() => setIsResetOpen(true)}
              className="flex items-center gap-1.5 px-3 py-2 rounded-2xl bg-red-950/30 border border-red-900/40 hover:border-red-500/50 text-xs font-semibold text-red-300 hover:text-white transition-all shadow-md cursor-pointer shrink-0"
            >
              <Trash2 className="w-3.5 h-3.5 text-red-400" />
              <span>Reset / Start Over</span>
            </button>
            )}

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

      {/* Contextual Setup Guidance Banner (Admin only, when active mode isn't ready) */}
      {isAdmin && !isCheckingProvider && providerStatus && providerStatus.mode === activeMode && !providerStatus.ready && (() => {
        const mode = providerStatus.mode;
        const isCompat = mode === "openai_compatible";
        const isOff = mode === "offline";
        const bannerClasses = isCompat
          ? "bg-violet-500/10 border-violet-500/30"
          : isOff
          ? "bg-emerald-500/10 border-emerald-500/30"
          : "bg-blue-500/10 border-blue-500/30";
        const iconWrapClasses = isCompat
          ? "bg-violet-500/20 text-violet-300 border-violet-500/30"
          : isOff
          ? "bg-emerald-500/20 text-emerald-300 border-emerald-500/30"
          : "bg-blue-500/20 text-blue-300 border-blue-500/30";
        const ctaClasses = isCompat
          ? "bg-violet-600 hover:bg-violet-500 shadow-violet-600/20"
          : isOff
          ? "bg-emerald-600 hover:bg-emerald-500 shadow-emerald-600/20"
          : "bg-blue-600 hover:bg-blue-500 shadow-blue-600/20";

        const title = isCompat
          ? providerStatus.status === "missing_config"
            ? "Custom Provider isn't configured yet"
            : "Custom Provider needs attention"
          : isOff
          ? providerStatus.status === "model_missing"
            ? "Local Ollama model not downloaded"
            : "Local Ollama engine isn't running"
          : providerStatus.status === "missing_key"
          ? "Google Gemini API key required"
          : "Gemini connection needs attention";

        const subtitle = isCompat
          ? providerStatus.status === "missing_config"
            ? "Connect OpenAI, Anthropic (Claude), OpenRouter, Groq, LM Studio, or vLLM in 3 quick steps."
            : providerStatus.detail
          : isOff
          ? providerStatus.detail
          : providerStatus.status === "missing_key"
          ? "Add your Gemini API key to run cloud research, or switch to 100% Offline mode."
          : providerStatus.detail;

        const ctaLabel = isCompat
          ? "Configure Provider →"
          : isOff
          ? "Setup Offline Model →"
          : "Add Gemini Key →";

        return (
          <div
            className={`no-print rounded-2xl border px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${bannerClasses}`}
          >
            <div className="flex items-start sm:items-center gap-3 min-w-0">
              <div className={`p-2 rounded-xl border shrink-0 ${iconWrapClasses}`}>
                {isCompat ? (
                  <Plug className="w-4 h-4" />
                ) : isOff ? (
                  <Shield className="w-4 h-4" />
                ) : (
                  <Key className="w-4 h-4" />
                )}
              </div>
              <div className="min-w-0">
                <div className="text-xs font-bold text-white">{title}</div>
                <div className="text-[11px] text-slate-300 mt-0.5 leading-snug">{subtitle}</div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => openSettings(mode)}
              className={`shrink-0 px-4 py-2 rounded-xl text-xs font-semibold text-white shadow-lg transition-colors cursor-pointer whitespace-nowrap ${ctaClasses}`}
            >
              {ctaLabel}
            </button>
          </div>
        );
      })()}

      {/* Backend Server Unavailable Banner */}
      {backendOfflineError && (
        <div className="no-print rounded-2xl border border-red-500/30 bg-red-500/10 px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start sm:items-center gap-3 min-w-0">
            <div className="p-2 rounded-xl border bg-red-500/20 text-red-300 border-red-500/30 shrink-0">
              <AlertTriangle className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <div className="text-xs font-bold text-white">Backend Server Unavailable</div>
              <div className="text-[11px] text-slate-300 mt-0.5 leading-snug">{backendOfflineError}</div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => {
              setIsAuthLoading(true);
              void loadHealthAndWorkspaces();
            }}
            className="shrink-0 px-4 py-2 rounded-xl text-xs font-semibold text-white bg-red-600 hover:bg-red-500 shadow-lg shadow-red-600/20 transition-colors cursor-pointer whitespace-nowrap flex items-center gap-1.5"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Retry Connection</span>
          </button>
        </div>
      )}

      {/* Read-Only Public Demo Banner */}
      {isMultiUser && isReadOnly && activeWorkspaceObj && (
        <div className="no-print rounded-2xl border border-blue-500/30 bg-blue-500/10 px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start sm:items-center gap-3 min-w-0">
            <div className="p-2 rounded-xl border bg-blue-500/20 text-blue-300 border-blue-500/30 shrink-0">
              <Lock className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <div className="text-xs font-bold text-white">Read-Only Public Showcase</div>
              <div className="text-[11px] text-slate-300 mt-0.5 leading-snug">
                Browse verified reports, citations, and source documents freely. Start a private {authState?.guest_ttl_hours || 12}h sandbox to upload your own files and run investigations.
              </div>
            </div>
          </div>
          {!currentUser && (
            <button
              type="button"
              onClick={() => openAuthModal("sandbox")}
              className="shrink-0 px-4 py-2 rounded-xl text-xs font-semibold text-white bg-emerald-600 hover:bg-emerald-500 shadow-lg shadow-emerald-600/20 transition-colors cursor-pointer whitespace-nowrap"
            >
              Start Private Sandbox →
            </button>
          )}
        </div>
      )}

      {/* Unauthenticated Welcome Card when no public showcase exists yet */}
      {showEmptyUnauthWelcome && (
        <div className="glass-panel no-print p-8 rounded-3xl border border-slate-800 text-center space-y-4">
          <div className="mx-auto w-12 h-12 rounded-2xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400">
            <Shield className="w-6 h-6" />
          </div>
          <div className="space-y-1.5 max-w-lg mx-auto">
            <h2 className="text-lg font-bold text-white">Welcome to AI Research Desk</h2>
            <p className="text-xs text-slate-400 leading-relaxed">
              This instance enforces private workspace isolation with zero-PII authentication (no email collected). Launch a temporary private sandbox to try the full multi-agent research pipeline, or sign in as an admin.
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-3 pt-1">
            <button
              type="button"
              onClick={() => openAuthModal("sandbox")}
              className="px-5 py-2.5 rounded-2xl bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white shadow-lg shadow-emerald-600/25 flex items-center gap-2 cursor-pointer"
            >
              <Sparkles className="w-4 h-4" />
              <span>Start Private {authState?.guest_ttl_hours || 12}h Sandbox</span>
            </button>
            <button
              type="button"
              onClick={() => openAuthModal("login")}
              className="px-5 py-2.5 rounded-2xl bg-slate-900 hover:bg-slate-800 border border-slate-700 text-xs font-semibold text-slate-200 flex items-center gap-2 cursor-pointer"
            >
              <LogIn className="w-4 h-4 text-blue-400" />
              <span>{authState?.has_admin ? "Admin / Sign In" : "Create Admin Account"}</span>
            </button>
          </div>
        </div>
      )}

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
                onInspectEvidence={handleInspectEvidence}
                disableEscape={Boolean(viewerTarget)}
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

            {/* Workspace Switcher & Admin Public Demo Toggle */}
            {(workspaces.length > 1 || (isMultiUser && isAdmin && activeWorkspaceObj)) && (
              <div className="space-y-2 pb-2 border-b border-slate-800/80">
                {workspaces.length > 1 && (
                  <select
                    value={selectedWorkspace}
                    onChange={(e) => handleSelectWorkspace(e.target.value)}
                    aria-label="Active workspace"
                    className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-slate-200 focus:outline-none focus:border-blue-500"
                  >
                    {workspaces.map((ws) => (
                      <option key={ws.id} value={ws.id}>
                        {ws.name}
                        {ws.is_demo_public ? " (Public Demo)" : ws.read_only ? " (Read-Only)" : ""}
                      </option>
                    ))}
                  </select>
                )}
                {isMultiUser && isAdmin && activeWorkspaceObj && (
                  <button
                    type="button"
                    onClick={handleTogglePublicDemo}
                    disabled={isTogglingDemo}
                    className={`w-full px-3 py-1.5 rounded-xl text-[11px] font-semibold border flex items-center justify-between transition-colors cursor-pointer disabled:opacity-50 ${
                      activeWorkspaceObj.is_demo_public
                        ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/20"
                        : "bg-slate-900/80 border-slate-700 text-slate-300 hover:border-slate-500"
                    }`}
                  >
                    <span className="flex items-center gap-1.5">
                      <Globe className="w-3.5 h-3.5" />
                      <span>Public Demo Showcase</span>
                    </span>
                    <span className="font-mono text-[10px]">
                      {activeWorkspaceObj.is_demo_public ? "ON" : "OFF"}
                    </span>
                  </button>
                )}
              </div>
            )}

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
                  disabled={isReadOnly || isBackendUnavailable}
                  className="px-2.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-700 text-xs font-semibold text-blue-300 flex items-center gap-1 shrink-0 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                  title={isReadOnly ? "Read-only demo workspace" : "Create new collection"}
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

            {/* Search Index Sync Banner & 1-Click Re-sync */}
            {embeddingStatus && embeddingStatus.total_chunks > 0 && (
              embeddingStatus.needs_reindex ? (
                <div
                  className="p-3 rounded-2xl bg-amber-500/10 border border-amber-500/30 space-y-2 text-[11px]"
                  title={`${embeddingStatus.mismatched_chunks}/${embeddingStatus.total_chunks} passages indexed with ${Object.keys(embeddingStatus.indexed_models).join(", ")}; active mode expects ${embeddingStatus.active_embedding_model}`}
                >
                  <div className="flex items-start gap-2 text-amber-300 font-semibold">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                    <span>Search Index Needs Updating</span>
                  </div>
                  <p className="text-amber-200/80 leading-relaxed">
                    These files were indexed under another mode. Keyword search still works, but re-syncing restores full smart search for{" "}
                    <span className="font-semibold text-amber-100">{formatSyncModeLabel(embeddingStatus.active_mode)}</span> mode.
                  </p>
                  {!isReadOnly && (
                  <button
                    type="button"
                    onClick={handleReindexCollection}
                    disabled={isReindexing}
                    className="w-full flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-xl bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-100 font-semibold transition-colors cursor-pointer disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${isReindexing ? "animate-spin" : ""}`} />
                    <span>
                      {isReindexing ? "Updating search index..." : "Update Search Index"}
                    </span>
                  </button>
                  )}
                </div>
              ) : (
                <div className="px-3 py-2 rounded-2xl bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-between gap-2 text-[11px]">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="w-2 h-2 rounded-full bg-emerald-400 shrink-0" />
                    <span
                      className="text-emerald-200 font-medium truncate"
                      title={`Synced with ${embeddingStatus.active_embedding_model}${
                        embeddingStatus.active_embedding_dim > 0 ? ` (${embeddingStatus.active_embedding_dim}d)` : ""
                      }`}
                    >
                      Search Ready ({formatSyncShortModeLabel(embeddingStatus.active_mode)})
                    </span>
                  </div>
                  {!isReadOnly && (
                  <button
                    type="button"
                    onClick={handleReindexCollection}
                    disabled={isReindexing}
                    className="flex items-center gap-1 px-2 py-1 rounded-lg bg-slate-900/70 hover:bg-slate-800 border border-slate-700 text-[10px] font-semibold text-slate-300 hover:text-white shrink-0 cursor-pointer disabled:opacity-50"
                    title="Refresh search index for all files in this collection"
                  >
                    <RefreshCw className={`w-3 h-3 ${isReindexing ? "animate-spin" : ""}`} />
                    <span>{isReindexing ? "Syncing..." : "Re-sync"}</span>
                  </button>
                  )}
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
                    <button
                      type="button"
                      onClick={() =>
                        setViewerTarget({
                          documentId: doc.id,
                          title: doc.filename || doc.title || "Document",
                        })
                      }
                      className="flex items-center gap-2 overflow-hidden pr-2 flex-1 min-w-0 text-left hover:text-blue-300 transition-colors cursor-pointer"
                      title={`Preview ${doc.filename || doc.title || "Document"}`}
                    >
                      <FileText className="w-4 h-4 text-blue-400 shrink-0" />
                      <span className="truncate text-slate-100 font-semibold group-hover:text-blue-200 transition-colors">
                        {doc.filename || doc.title || "Document"}
                      </span>
                    </button>
                    <div className="flex items-center gap-1 shrink-0">
                      <span className="text-[10px] text-slate-400 font-mono bg-slate-950 px-2 py-0.5 rounded-full shrink-0 border border-slate-800">
                        {doc.chunk_count} chunks
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setViewerTarget({
                            documentId: doc.id,
                            title: doc.filename || doc.title || "Document",
                          })
                        }
                        className="p-1.5 rounded-lg text-slate-500 hover:text-blue-300 hover:bg-blue-950/40 border border-transparent hover:border-blue-900/40 transition-all cursor-pointer"
                        title="Preview document"
                        aria-label={`Preview ${doc.filename || doc.title || "Document"}`}
                      >
                        <Eye className="w-3.5 h-3.5" />
                      </button>
                      {!isReadOnly && (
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
                      )}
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

            {/* Batch Upload Progress Queue */}
            {batchUploadJob && (
              <div className="p-3 rounded-2xl bg-slate-900/80 border border-slate-700/80 space-y-2 text-[11px]">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-slate-200 font-mono">
                    {batchUploadJob.status === "running"
                      ? `Indexing batch (${batchUploadJob.completed_files}/${batchUploadJob.total_files})...`
                      : `Batch done: ${batchUploadJob.succeeded} indexed • ${batchUploadJob.duplicates} dup • ${batchUploadJob.failed} failed`}
                  </span>
                  {batchUploadJob.status === "completed" && (
                    <button
                      type="button"
                      onClick={() => setBatchUploadJob(null)}
                      className="text-slate-400 hover:text-white cursor-pointer font-semibold"
                    >
                      Dismiss
                    </button>
                  )}
                </div>
                <div className="w-full h-1.5 rounded-full bg-slate-950 overflow-hidden border border-slate-800">
                  <div
                    className="h-full bg-blue-500 transition-all duration-300"
                    style={{
                      width: `${Math.round(
                        (batchUploadJob.completed_files / Math.max(1, batchUploadJob.total_files)) * 100
                      )}%`,
                    }}
                  />
                </div>
                <div className="space-y-1 max-h-32 overflow-y-auto pr-1">
                  {batchUploadJob.files.map((f) => (
                    <div key={f.index} className="font-mono space-y-0.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-slate-300">{f.filename}</span>
                        <span
                          className={`shrink-0 px-1.5 py-0.5 rounded text-[10px] ${
                            f.status === "completed"
                              ? "bg-emerald-500/15 text-emerald-300"
                              : f.status === "duplicate"
                              ? "bg-amber-500/15 text-amber-300"
                              : f.status === "failed"
                              ? "bg-red-500/15 text-red-300"
                              : "bg-blue-500/15 text-blue-300"
                          }`}
                          title={f.error || undefined}
                        >
                          {f.status}
                        </span>
                      </div>
                      {(f.status === "failed" || f.status === "duplicate") && f.error && (
                        <p
                          className={`text-[10px] truncate font-sans ${
                            f.status === "failed" ? "text-red-300/80" : "text-amber-300/80"
                          }`}
                          title={f.error}
                        >
                          {f.error}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Drag-and-Drop Upload Box & Ingest Web URL (hidden in read-only demo) */}
            {!isReadOnly && (
            <>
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
                disabled={isReadOnly || isIngestingUrl || !ingestUrlValue.trim() || !selectedCollection}
                className="px-3 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-700 text-xs font-semibold text-blue-300 disabled:opacity-50 shrink-0 cursor-pointer flex items-center gap-1"
              >
                {isIngestingUrl ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <span>+ Add</span>}
              </button>
            </div>
            </>
            )}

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
                      {!isReadOnly && (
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
                      )}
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
                  onClick={() => clearThreadState(true)}
                  className="text-xs text-slate-400 hover:text-slate-200 flex items-center gap-1 transition-all cursor-pointer"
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
              <div className="flex flex-col gap-2">
                <label
                  className={`flex items-center gap-2 text-xs select-none ${
                    currentUser?.is_guest && !authState?.allow_guest_web_search
                      ? "text-slate-500 cursor-not-allowed opacity-70"
                      : "text-slate-300 cursor-pointer"
                  }`}
                  title={
                    currentUser?.is_guest && !authState?.allow_guest_web_search
                      ? "Live web search is disabled in guest sandboxes"
                      : undefined
                  }
                >
                  <input
                    type="checkbox"
                    checked={
                      currentUser?.is_guest && !authState?.allow_guest_web_search
                        ? false
                        : enableWebSearch
                    }
                    disabled={Boolean(currentUser?.is_guest && !authState?.allow_guest_web_search)}
                    onChange={(e) => setEnableWebSearch(e.target.checked)}
                    className="rounded bg-slate-900 border-slate-700 text-blue-600 focus:ring-0 cursor-pointer disabled:cursor-not-allowed"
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
                  disabled={isReadOnly || isBackendUnavailable || isRunning || !question.trim() || !selectedCollection}
                  title={isReadOnly ? "Start a private sandbox to run new investigations" : undefined}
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
                runStatus={runStatus}
                events={timelineEvents}
                isRunning={isRunning}
                plan={tracePlan}
                retrievedEvidence={traceEvidence}
                spans={traceSpans}
                onInspectEvidence={(ev) => handleInspectEvidence(ev)}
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
              <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3 border-b border-slate-800 pb-4">
                <div className="space-y-1 min-w-0 flex-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-blue-400 bg-blue-500/10 px-2.5 py-0.5 rounded-full border border-blue-500/20">
                      {idx === 0 ? "Initial Investigation" : `Follow-Up Turn #${idx + 1}`}
                    </span>
                    <span className="text-xs text-slate-500 font-mono">{turnReport.run_id}</span>
                  </div>
                  <h2 className="text-base font-bold text-white">{turnReport.question}</h2>
                </div>

                <div className="no-print shrink-0 grid grid-cols-2 gap-1.5">
                  <button
                    onClick={() => handleCopyReport(turnReport)}
                    className={`px-3 py-1.5 rounded-xl text-xs font-semibold flex items-center justify-center gap-1.5 transition-all cursor-pointer shadow-sm whitespace-nowrap ${
                      copiedTurnId === turnReport.run_id
                        ? "bg-emerald-600 text-white shadow-emerald-600/30"
                        : "bg-blue-600 hover:bg-blue-500 text-white shadow-blue-600/20"
                    }`}
                    title="Copy formatted executive brief to clipboard for Word, Docs, or Slack"
                  >
                    {copiedTurnId === turnReport.run_id ? (
                      <>
                        <Check className="w-3.5 h-3.5" />
                        <span>Copied!</span>
                      </>
                    ) : (
                      <>
                        <Copy className="w-3.5 h-3.5" />
                        <span>Copy Report</span>
                      </>
                    )}
                  </button>

                  <button
                    onClick={handlePrintReport}
                    className="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium flex items-center justify-center gap-1.5 transition-all cursor-pointer border border-slate-700 hover:border-slate-500 whitespace-nowrap"
                    title="Open browser print dialog to print or save as PDF"
                  >
                    <Printer className="w-3.5 h-3.5 text-blue-400" />
                    <span>Print / Save PDF</span>
                  </button>

                  <button
                    onClick={() => downloadReport(turnReport, "markdown")}
                    className="px-2.5 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-slate-400 hover:text-slate-200 text-xs font-medium flex items-center justify-center gap-1.5 transition-all cursor-pointer border border-slate-800 whitespace-nowrap"
                    title="Export raw markdown file"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>Export MD</span>
                  </button>

                  <button
                    onClick={() => downloadReport(turnReport, "json")}
                    className="px-2.5 py-1.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-slate-400 hover:text-slate-200 text-xs font-medium flex items-center justify-center gap-1.5 transition-all cursor-pointer border border-slate-800 whitespace-nowrap"
                    title="Export raw JSON file"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>Export JSON</span>
                  </button>
                </div>
              </div>

              {/* Execution Metrics Bar */}
              {(() => {
                const fallbackSpans = (turnReport.spans || []).filter(
                  (s) => typeof s.attributes?.fallback_from === "string" && s.attributes.fallback_from.length > 0
                );
                const fallbackInfo =
                  fallbackSpans.length > 0
                    ? {
                        fromModel: String(fallbackSpans[0].attributes?.fallback_from || ""),
                        toModel: fallbackSpans[0].model || turnReport.metrics.model_used || "fallback model",
                        reason:
                          typeof fallbackSpans[0].attributes?.fallback_reason === "string" &&
                          fallbackSpans[0].attributes.fallback_reason.length > 0
                            ? String(fallbackSpans[0].attributes.fallback_reason)
                            : "it was temporarily busy or unresponsive",
                        stages: Array.from(new Set(fallbackSpans.map((s) => s.stage))),
                      }
                    : null;

                return (
                  <div className="space-y-2">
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
                      <div className="flex items-center gap-1.5 text-slate-400 font-mono">
                        <span className="text-slate-500">Model:</span>{" "}
                        <span className="text-slate-300 font-medium">{turnReport.metrics.model_used}</span>
                        {fallbackInfo && (
                          <span
                            className="px-1.5 py-0.5 rounded-md bg-amber-500/15 border border-amber-500/35 text-amber-300 text-[10px] font-sans font-semibold whitespace-nowrap"
                            title={`Switched from ${fallbackInfo.fromModel} because ${fallbackInfo.reason}`}
                          >
                            Backup Model
                          </span>
                        )}
                      </div>
                    </>
                  )}
                </div>

                <div className="flex items-center gap-2 flex-wrap">
                  {turnReport.single_agent_comparison && (
                    <button
                      type="button"
                      onClick={() => setComparisonReport(turnReport)}
                      className="no-print px-2.5 py-1 rounded-lg bg-indigo-500/10 border border-indigo-500/30 text-indigo-300 hover:bg-indigo-500/20 text-xs font-semibold flex items-center gap-1.5 transition-all cursor-pointer whitespace-nowrap"
                    >
                      <Sparkles className="w-3.5 h-3.5" />
                      <span>Compare Baseline</span>
                    </button>
                  )}

                  {/* Prominent ROI / Cost Badge */}
                  {turnReport.cached ? (
                    <div className="flex items-center gap-2 flex-wrap">
                      <div className="flex items-center gap-1.5 px-3 py-1 rounded-lg bg-amber-500/15 border border-amber-500/35 text-amber-200 font-mono text-xs shadow-sm">
                        <Zap className="w-3.5 h-3.5 text-amber-400" />
                        <span className="font-semibold">
                          Cached (v{turnReport.cache_collection_version || 1} • $0.00)
                        </span>
                      </div>
                      {!isReadOnly && (
                      <button
                        type="button"
                        disabled={isRunning}
                        onClick={() => runInvestigation(turnReport.question, false, true)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-[11px] font-semibold text-slate-200 cursor-pointer disabled:opacity-50"
                        title="Bypass cache and run the full 4-stage pipeline fresh"
                      >
                        <RefreshCw className="w-3 h-3" />
                        <span>Re-run Fresh</span>
                      </button>
                      )}
                    </div>
                  ) : turnReport.metrics.execution_mode === "offline" ||
                  (turnReport.metrics.execution_mode === "openai_compatible" &&
                    (turnReport.metrics.estimated_cost_usd ?? 0) === 0 &&
                    (turnReport.metrics.estimated_cost_saved_usd ?? 0) > 0) ? (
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
              </div>

              {fallbackInfo && (
                <div className="px-3.5 py-2.5 rounded-xl bg-amber-500/10 border border-amber-500/25 text-[11px] text-amber-100/90 flex items-start gap-2 leading-relaxed">
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
                  <span>
                    <strong className="text-amber-300">Used Backup Model:</strong>{" "}
                    <code className="font-mono text-amber-100">{fallbackInfo.fromModel}</code> couldn&apos;t complete this run because{" "}
                    <em>{fallbackInfo.reason}</em>, so we automatically switched to{" "}
                    <code className="font-mono text-amber-100">{fallbackInfo.toModel}</code>. Your default setting is still{" "}
                    <code className="font-mono text-amber-100">{fallbackInfo.fromModel}</code> and will be used again automatically once it recovers.
                  </span>
                </div>
              )}
                  </div>
                );
              })()}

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
                      isActive={Boolean(
                        activeInspector &&
                          activeInspector.claim.claim_id.toLowerCase() === claim.claim_id.toLowerCase()
                      )}
                      onClick={() => {
                        setActiveInspector({
                          claim,
                          claims: turnReport.claims,
                          evidenceItems: turnReport.evidence_packets || [],
                        });
                        const normId = claim.claim_id.toLowerCase().replace(/-/g, "_");
                        window.requestAnimationFrame(() => {
                          const container = document.querySelector(
                            `[data-turn-run-id="${CSS.escape(turnReport.run_id)}"]`
                          );
                          const targetBtn = container?.querySelector<HTMLElement>(
                            `[data-claim-id="${CSS.escape(normId)}"]`
                          );
                          targetBtn?.scrollIntoView({ behavior: "smooth", block: "center" });
                        });
                      }}
                    />
                  ))}
                </div>
              </div>

              {/* Markdown Report Body */}
              <div data-turn-run-id={turnReport.run_id} className="border-t border-slate-800 pt-6">
                <ReportViewer
                  markdown={turnReport.answer_markdown}
                  claims={turnReport.claims}
                  activeClaimId={activeInspector?.claim.claim_id ?? null}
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
          {researchThread.length > 0 && !isReadOnly && (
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
              onInspectEvidence={handleInspectEvidence}
              disableEscape={Boolean(viewerTarget)}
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
        initialTab={settingsInitialTab}
        onClose={() => {
          setIsSettingsOpen(false);
          setSettingsInitialTab(undefined);
        }}
        onSettingsSaved={handleSettingsSaved}
      />

      {/* Reset / Start Over Modal */}
      <ResetModal
        isOpen={isResetOpen}
        onClose={() => setIsResetOpen(false)}
        onResetThread={() => clearThreadState(true)}
        onFullResetComplete={() => {
          clearThreadState(true);
          setViewerTarget(null);
          loadHealthAndWorkspaces();
        }}
      />

      {/* In-App Source Document Viewer Modal */}
      {viewerTarget && (
        <DocumentViewerModal
          key={`${viewerTarget.documentId}:${viewerTarget.locator || ""}`}
          target={viewerTarget}
          onClose={() => setViewerTarget(null)}
        />
      )}

      {/* Zero-PII Auth / Private Guest Sandbox Modal */}
      <AuthModal
        key={authModalTab}
        isOpen={isAuthModalOpen}
        initialTab={authModalTab}
        hasAdmin={authState?.has_admin ?? true}
        allowSelfSignup={authState?.allow_self_signup ?? false}
        sandboxCodeRequired={authState?.sandbox_code_required ?? false}
        guestTtlHours={authState?.guest_ttl_hours ?? 12}
        onClose={() => setIsAuthModalOpen(false)}
        onAuthenticated={async () => {
          clearThreadState(true);
          await loadHealthAndWorkspaces();
        }}
      />
    </div>
  );
}

