export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api";

export interface Workspace {
  id: string;
  name: string;
  description: string;
  created_at: string;
}

export interface Collection {
  id: string;
  workspace_id: string;
  name: string;
  description: string;
}

export interface DocumentItem {
  id: string;
  filename: string;
  title?: string;
  word_count: number;
  chunk_count: number;
  created_at: string;
}


export interface ClaimItem {
  claim_id: string;
  text: string;
  claim_type: string;
  evidence_ids: string[];
  support_status: "supported" | "partially_supported" | "contradicted" | "unsupported";
  confidence: number;
  verification_notes: string;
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

export interface RunMetrics {
  duration_ms: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number;
  estimated_cost_saved_usd: number;
  model_used: string;
  execution_mode: "online" | "offline";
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
}



export const api = {
  async getHealth() {
    const res = await fetch(`${API_BASE_URL}/health?_t=${Date.now()}`, { cache: "no-store" });
    return res.json();
  },

  async getSettings(): Promise<{
    app_mode: "online" | "offline";
    has_gemini_key: boolean;
    has_tavily_key: boolean;
    local_llm_model: string;
    online_llm_model: string;
  }> {
    const res = await fetch(`${API_BASE_URL}/settings?_t=${Date.now()}`, { cache: "no-store" });
    return res.json();
  },

  async updateSettings(settings: {
    app_mode: "online" | "offline";
    gemini_api_key?: string;
    tavily_api_key?: string;
    local_llm_model?: string;
  }): Promise<any> {
    const res = await fetch(`${API_BASE_URL}/settings`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settings),
    });
    return res.json();
  },

  async getWorkspaces(): Promise<Workspace[]> {
    const res = await fetch(`${API_BASE_URL}/workspaces?_t=${Date.now()}`, { cache: "no-store" });
    return res.json();
  },

  async createWorkspace(name: string, description: string = ""): Promise<Workspace> {
    const res = await fetch(`${API_BASE_URL}/workspaces`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, description }),
    });
    return res.json();
  },

  async getCollections(workspaceId?: string): Promise<Collection[]> {
    const url = workspaceId
      ? `${API_BASE_URL}/collections?workspace_id=${workspaceId}&_t=${Date.now()}`
      : `${API_BASE_URL}/collections?_t=${Date.now()}`;
    const res = await fetch(url, { cache: "no-store" });
    return res.json();
  },

  async createCollection(workspaceId: string, name: string, description: string = ""): Promise<Collection> {
    const res = await fetch(`${API_BASE_URL}/collections`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ workspace_id: workspaceId, name, description }),
    });
    return res.json();
  },

  async uploadDocument(collectionId: string, file: File): Promise<DocumentItem> {
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch(`${API_BASE_URL}/collections/${collectionId}/upload`, {
      method: "POST",
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Upload failed");
    }
    return res.json();
  },

  async getDocuments(collectionId: string): Promise<DocumentItem[]> {
    const res = await fetch(`${API_BASE_URL}/collections/${collectionId}/documents?_t=${Date.now()}`, { cache: "no-store" });
    return res.json();
  },

  async deleteDocument(documentId: string): Promise<{ status: string; deleted_document_id: string }> {
    const res = await fetch(`${API_BASE_URL}/documents/${documentId}`, {
      method: "DELETE",
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: "Failed to delete document" }));
      throw new Error(err.detail || "Failed to delete document");
    }
    return res.json();
  },

  async startResearchRun(params: {
    collection_id: string;
    question: string;
    enable_web_search?: boolean;
    compare_with_single_agent?: boolean;
    follow_up_previous_run_id?: string;
    conversation_history?: Array<{ question: string; summary: string }>;
  }): Promise<{ run_id: string }> {
    const res = await fetch(`${API_BASE_URL}/research/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    });
    return res.json();
  },

  async getRunReport(runId: string): Promise<FinalReport> {
    const res = await fetch(`${API_BASE_URL}/research/runs/${runId}?_t=${Date.now()}`, { cache: "no-store" });
    return res.json();
  },

  async getOllamaStatus(): Promise<{
    running: boolean;
    base_url: string;
    installed_models: string[];
    configured_model: string;
    model_installed: boolean;
  }> {
    const res = await fetch(`${API_BASE_URL}/ollama/status?_t=${Date.now()}`, { cache: "no-store" });
    return res.json();
  },

  async pullOllamaModel(model_name: string): Promise<{
    status: string;
    model_name?: string;
    message?: string;
    detail?: string;
  }> {
    const res = await fetch(`${API_BASE_URL}/ollama/pull`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model_name }),
    });
    return res.json();
  }
};
