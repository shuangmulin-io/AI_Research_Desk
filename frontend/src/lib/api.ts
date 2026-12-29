export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api";

export interface Workspace {
  id: string;
  name: string;
  description: string;
  owner_id?: string | null;
  is_demo_public?: boolean;
  read_only?: boolean;
  created_at?: string;
}

export type AuthMode = "local" | "multiuser";
export type UserRole = "admin" | "user" | "guest";

export interface AuthUser {
  id: string;
  username: string;
  role: UserRole;
  is_guest: boolean;
  expires_at: string | null;
}

export interface AuthMeResponse {
  auth_mode: AuthMode;
  authenticated: boolean;
  user: AuthUser | null;
  has_admin: boolean;
  allow_self_signup: boolean;
  allow_guest_web_search?: boolean;
  sandbox_code_required: boolean;
  guest_ttl_hours: number;
}

export interface GuestSandboxResponse {
  status: string;
  user: AuthUser;
  workspace: Workspace;
  collection: Collection;
}

export interface Collection {
  id: string;
  workspace_id: string;
  name: string;
  description: string;
  version?: number;
}

export type AppMode = "online" | "offline" | "openai_compatible";

export type ResearchMode = "brief" | "detailed" | "comparison" | "answer_only";

export interface ProviderStatus {
  mode: AppMode;
  ready: boolean;
  status:
    | "ready"
    | "missing_key"
    | "missing_config"
    | "invalid_key"
    | "model_unavailable"
    | "unreachable"
    | "model_missing"
    | "offline";
  model: string;
  detail: string;
}

export interface SavedRunSummary {
  id: string;
  collection_id: string;
  question: string;
  status: string;
  created_at: string;
  metrics?: Partial<RunMetrics>;
}

export interface EmbeddingStatus {
  collection_id: string;
  total_chunks: number;
  active_mode: AppMode;
  active_embedding_model: string;
  active_embedding_dim: number;
  indexed_models: Record<string, number>;
  indexed_dims: Record<string, number>;
  compatible_chunks: number;
  mismatched_chunks: number;
  needs_reindex: boolean;
}

export interface ReindexResult {
  status: "success" | "empty";
  collection_id: string;
  reindexed_chunks: number;
  embedding_model: string;
  embedding_dim: number;
  duration_ms: number;
}

export interface DocumentItem {
  id: string;
  filename: string;
  title?: string;
  url?: string;
  word_count: number;
  chunk_count: number;
  created_at: string;
}

export interface DocumentPreviewBlock {
  block_id: string;
  heading: string;
  locator: string;
  content_type: "text" | "table" | "ocr_text";
  ocr: boolean;
  text: string;
  chunk_indices: number[];
}

export interface DocumentPreviewSection {
  index: number;
  label: string;
  page: number | null;
  heading: string;
  blocks: DocumentPreviewBlock[];
}

export interface DocumentTocItem {
  index: number;
  label: string;
  page: number | null;
  heading: string;
  block_count: number;
}

export interface DocumentPreview {
  document_id: string;
  collection_id: string;
  filename: string;
  mime_type: string;
  source_url: string;
  word_count: number;
  chunk_count: number;
  total_sections: number;
  section_offset: number;
  section_limit: number;
  matched_section_index: number | null;
  toc: DocumentTocItem[];
  sections: DocumentPreviewSection[];
}


export interface ClaimItem {
  claim_id: string;
  text: string;
  claim_type: string;
  evidence_ids: string[];
  support_status: "supported" | "partially_supported" | "contradicted" | "unsupported";
  confidence: number;
  verification_notes: string;
  conflicting_evidence_ids?: string[];
}

export interface EvidenceItem {
  evidence_id: string;
  source_id: string;
  source_title: string;
  source_url: string;
  locator: string;
  passage: string;
  retrieval_method: string;
  retrieval_score: number;
  source_type: "internal_upload" | "external_web";
}

export interface RunSpan {
  span_id: string;
  parent_span_id?: string | null;
  run_id: string;
  stage: string;
  name: string;
  start_ms: number;
  end_ms: number;
  duration_ms: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number;
  model: string;
  status: "ok" | "error" | "cancelled";
  error_message?: string;
  attributes?: Record<string, any>;
}

export interface RunMetrics {
  duration_ms: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number;
  estimated_cost_saved_usd: number;
  model_used: string;
  execution_mode: AppMode;
}

export interface SourceSummary {
  source_id: string;
  title: string;
  url: string;
  source_type: "internal_upload" | "external_web";
  chunk_count: number;
  is_verified: boolean;
}

export interface FinalReport {
  run_id: string;
  question: string;
  scope: string;
  answer_markdown: string;
  claims: ClaimItem[];
  unresolved_questions: string[];
  limitations: string[];
  sources: SourceSummary[];
  evidence_packets?: EvidenceItem[];
  metrics: RunMetrics;
  gap_audit_summary?: string;
  single_agent_comparison?: string;
  turn_index?: number;
  suggested_follow_ups?: string[];
  spans?: RunSpan[];
  cached?: boolean;
  cache_collection_version?: number | null;
}

export interface BatchFileStatus {
  index: number;
  filename: string;
  status: "queued" | "parsing" | "embedding" | "completed" | "duplicate" | "failed";
  document_id?: string | null;
  chunk_count?: number;
  word_count?: number;
  error?: string | null;
}

export interface BatchUploadJob {
  batch_id: string;
  collection_id: string;
  status: "running" | "completed";
  total_files: number;
  completed_files: number;
  succeeded: number;
  duplicates: number;
  failed: number;
  collection_version?: number | null;
  files: BatchFileStatus[];
}

export interface CacheStats {
  collection_id: string;
  collection_version: number;
  cached_entries: number;
  total_hits: number;
}



export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  hasMore: boolean;
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, { credentials: "include", ...init });
  if (!res.ok) {
    let message = `Request failed (HTTP ${res.status})`;
    try {
      const err = await res.json();
      message = err.detail || err.message || message;
    } catch {
      // keep default HTTP status message
    }
    throw new Error(message);
  }
  return res.json();
}

async function fetchPaginated<T>(url: string, init?: RequestInit): Promise<PaginatedResponse<T>> {
  const res = await fetch(url, { credentials: "include", ...init });
  if (!res.ok) {
    let message = `Request failed (HTTP ${res.status})`;
    try {
      const err = await res.json();
      message = err.detail || err.message || message;
    } catch {
      // keep default HTTP status message
    }
    throw new Error(message);
  }
  const items: T[] = await res.json();
  const rawTotal = res.headers.get("X-Total-Count");
  const total = rawTotal !== null && !Number.isNaN(Number(rawTotal)) ? Number(rawTotal) : items.length;
  const rawHasMore = res.headers.get("X-Has-More");
  const hasMore = rawHasMore !== null ? rawHasMore === "true" : items.length < total;
  return { items, total, hasMore };
}

export const api = {
  async getAuthMe(): Promise<AuthMeResponse> {
    return fetchJson<AuthMeResponse>(`${API_BASE_URL}/auth/me?_t=${Date.now()}`, {
      cache: "no-store",
    });
  },

  async register(username: string, password: string): Promise<{ status: string; user: AuthUser }> {
    return fetchJson(`${API_BASE_URL}/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
  },

  async login(username: string, password: string): Promise<{ status: string; user: AuthUser }> {
    return fetchJson(`${API_BASE_URL}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
  },

  async startGuestSandbox(accessCode?: string): Promise<GuestSandboxResponse> {
    return fetchJson<GuestSandboxResponse>(`${API_BASE_URL}/auth/guest-sandbox`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ access_code: accessCode || undefined }),
    });
  },

  async logout(deleteSandbox: boolean = false): Promise<{ status: string; deleted_sandbox: boolean }> {
    return fetchJson(`${API_BASE_URL}/auth/logout`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ delete_sandbox: deleteSandbox }),
    });
  },

  async setWorkspaceDemoVisibility(
    workspaceId: string,
    isDemoPublic: boolean
  ): Promise<{ id: string; name: string; is_demo_public: boolean }> {
    return fetchJson(`${API_BASE_URL}/workspaces/${encodeURIComponent(workspaceId)}/demo-visibility`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ is_demo_public: isDemoPublic }),
    });
  },

  async getHealth() {
    return fetchJson<any>(`${API_BASE_URL}/health?_t=${Date.now()}`, { cache: "no-store" });
  },

  async getProviderStatus(): Promise<ProviderStatus> {
    return fetchJson<ProviderStatus>(`${API_BASE_URL}/provider/status?_t=${Date.now()}`, {
      cache: "no-store",
    });
  },

  async getSettings(): Promise<{
    app_mode: AppMode;
    has_gemini_key: boolean;
    has_tavily_key: boolean;
    local_llm_model: string;
    online_llm_model: string;
    openai_compat_base_url: string;
    has_openai_compat_key: boolean;
    openai_compat_model: string;
    openai_compat_embedding_model: string;
  }> {
    return fetchJson(`${API_BASE_URL}/settings?_t=${Date.now()}`, { cache: "no-store" });
  },

  async updateSettings(settings: {
    app_mode?: AppMode;
    gemini_api_key?: string;
    tavily_api_key?: string;
    clear_gemini_key?: boolean;
    clear_tavily_key?: boolean;
    local_llm_model?: string;
    online_llm_model?: string;
    openai_compat_base_url?: string;
    openai_compat_api_key?: string;
    clear_openai_compat_key?: boolean;
    openai_compat_model?: string;
    openai_compat_embedding_model?: string;
  }): Promise<any> {
    return fetchJson(`${API_BASE_URL}/settings`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settings),
    });
  },

  async verifyOpenAICompat(params: {
    base_url?: string;
    api_key?: string;
    model?: string;
  }): Promise<{
    valid: boolean;
    message?: string;
    error?: string;
    available_models?: string[];
    model_found?: boolean | null;
  }> {
    return fetchJson(`${API_BASE_URL}/settings/verify-openai-compat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    });
  },

  async getWorkspaces(): Promise<Workspace[]> {
    return fetchJson(`${API_BASE_URL}/workspaces?_t=${Date.now()}`, { cache: "no-store" });
  },

  async createWorkspace(name: string, description: string = ""): Promise<Workspace> {
    return fetchJson(`${API_BASE_URL}/workspaces`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, description }),
    });
  },

  async getCollections(workspaceId?: string): Promise<Collection[]> {
    const url = workspaceId
      ? `${API_BASE_URL}/collections?workspace_id=${encodeURIComponent(workspaceId)}&_t=${Date.now()}`
      : `${API_BASE_URL}/collections?_t=${Date.now()}`;
    return fetchJson(url, { cache: "no-store" });
  },

  async createCollection(workspaceId: string, name: string, description: string = ""): Promise<Collection> {
    return fetchJson(`${API_BASE_URL}/collections`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ workspace_id: workspaceId, name, description }),
    });
  },

  async uploadDocument(collectionId: string, file: File): Promise<DocumentItem> {
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch(`${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/upload`, {
      method: "POST",
      credentials: "include",
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "Upload failed" }));
      throw new Error(err.detail || "Upload failed");
    }
    return res.json();
  },

  async uploadDocumentsBatch(collectionId: string, files: File[]): Promise<BatchUploadJob> {
    const formData = new FormData();
    files.forEach((f) => formData.append("files", f));
    return fetchJson<BatchUploadJob>(
      `${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/upload-batch`,
      { method: "POST", body: formData }
    );
  },

  async getBatchUploadStatus(batchId: string): Promise<BatchUploadJob> {
    return fetchJson<BatchUploadJob>(
      `${API_BASE_URL}/uploads/batches/${encodeURIComponent(batchId)}?_t=${Date.now()}`,
      { cache: "no-store" }
    );
  },

  async getCollectionCacheStats(collectionId: string): Promise<CacheStats> {
    return fetchJson<CacheStats>(
      `${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/cache/stats?_t=${Date.now()}`,
      { cache: "no-store" }
    );
  },

  async clearCollectionCache(collectionId: string): Promise<{ status: string; deleted_entries: number }> {
    return fetchJson(
      `${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/cache`,
      { method: "DELETE" }
    );
  },

  async getDocuments(collectionId: string): Promise<DocumentItem[]> {
    return fetchJson(`${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/documents?_t=${Date.now()}`, { cache: "no-store" });
  },

  async getDocumentsPage(
    collectionId: string,
    limit: number = 25,
    offset: number = 0
  ): Promise<PaginatedResponse<DocumentItem>> {
    return fetchPaginated(
      `${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/documents?limit=${limit}&offset=${offset}&_t=${Date.now()}`,
      { cache: "no-store" }
    );
  },

  async getCollectionEmbeddingStatus(collectionId: string): Promise<EmbeddingStatus> {
    return fetchJson(
      `${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/embedding-status?_t=${Date.now()}`,
      { cache: "no-store" }
    );
  },

  async reindexCollection(collectionId: string): Promise<ReindexResult> {
    return fetchJson(`${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/reindex`, {
      method: "POST",
    });
  },

  async getDocumentPreview(
    documentId: string,
    opts?: { locator?: string; sectionOffset?: number; sectionLimit?: number }
  ): Promise<DocumentPreview> {
    const params = new URLSearchParams();
    if (opts?.locator) params.set("locator", opts.locator);
    if (typeof opts?.sectionOffset === "number") params.set("section_offset", String(opts.sectionOffset));
    if (typeof opts?.sectionLimit === "number") params.set("section_limit", String(opts.sectionLimit));
    params.set("_t", String(Date.now()));
    return fetchJson<DocumentPreview>(
      `${API_BASE_URL}/documents/${encodeURIComponent(documentId)}/preview?${params.toString()}`,
      { cache: "no-store" }
    );
  },

  async deleteDocument(documentId: string): Promise<{ status: string; deleted_document_id: string }> {
    return fetchJson(`${API_BASE_URL}/documents/${encodeURIComponent(documentId)}`, {
      method: "DELETE",
    });
  },

  async startResearchRun(params: {
    collection_id: string;
    question: string;
    mode?: ResearchMode;
    enable_web_search?: boolean;
    compare_with_single_agent?: boolean;
    follow_up_previous_run_id?: string;
    conversation_history?: Array<{ question: string; summary: string }>;
    bypass_cache?: boolean;
  }): Promise<{ run_id: string; status?: string; cached?: boolean }> {
    return fetchJson(`${API_BASE_URL}/research/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    });
  },

  async cancelRun(runId: string): Promise<{ status: string; run_id: string }> {
    return fetchJson(`${API_BASE_URL}/research/runs/${encodeURIComponent(runId)}/cancel`, {
      method: "POST",
    });
  },

  async getCollectionRuns(collectionId: string): Promise<SavedRunSummary[]> {
    return fetchJson(`${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/runs?_t=${Date.now()}`, {
      cache: "no-store",
    });
  },

  async getCollectionRunsPage(
    collectionId: string,
    limit: number = 15,
    offset: number = 0
  ): Promise<PaginatedResponse<SavedRunSummary>> {
    return fetchPaginated(
      `${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/runs?limit=${limit}&offset=${offset}&_t=${Date.now()}`,
      { cache: "no-store" }
    );
  },

  async deleteRun(runId: string): Promise<{ status: string; deleted_run_id: string }> {
    return fetchJson(`${API_BASE_URL}/research/runs/${encodeURIComponent(runId)}`, {
      method: "DELETE",
    });
  },

  async ingestUrl(collectionId: string, url: string): Promise<DocumentItem> {
    return fetchJson(`${API_BASE_URL}/collections/${encodeURIComponent(collectionId)}/ingest-url`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
  },

  async getRunReport(runId: string): Promise<FinalReport> {
    return fetchJson(`${API_BASE_URL}/research/runs/${encodeURIComponent(runId)}?_t=${Date.now()}`, { cache: "no-store" });
  },

  async getRunSpans(runId: string): Promise<{ run_id: string; status: string; spans: RunSpan[] }> {
    return fetchJson(`${API_BASE_URL}/research/runs/${encodeURIComponent(runId)}/spans?_t=${Date.now()}`, {
      cache: "no-store",
    });
  },

  async getOllamaStatus(): Promise<{
    running: boolean;
    base_url: string;
    installed_models: string[];
    configured_model: string;
    model_installed: boolean;
  }> {
    return fetchJson(`${API_BASE_URL}/ollama/status?_t=${Date.now()}`, { cache: "no-store" });
  },

  async pullOllamaModel(model_name: string): Promise<{
    status: string;
    model_name?: string;
    message?: string;
    detail?: string;
  }> {
    return fetchJson(`${API_BASE_URL}/ollama/pull`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model_name }),
    });
  },

  async resetData(confirm_phrase: string): Promise<{
    status: string;
    message: string;
    workspace_id: string;
    collection_id: string;
  }> {
    return fetchJson(`${API_BASE_URL}/reset-data`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm_phrase }),
    });
  }
};
