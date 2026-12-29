from pydantic import BaseModel, Field
from typing import List, Optional, Literal, Dict, Any

# 1. Planning Schemas (PRD §11)
class SubQuestion(BaseModel):
    id: str = Field(..., description="Unique subquestion identifier e.g. sq_001")
    text: str = Field(..., description="Focused subquestion text")
    evidence_needed: List[str] = Field(default_factory=list, description="Types of evidence needed")
    search_queries: List[str] = Field(default_factory=list, description="Targeted search query strings")

class ResearchPlan(BaseModel):
    question: str
    scope: str = Field(default="", description="Defined investigation boundaries")
    subquestions: List[SubQuestion] = Field(default_factory=list)
    exclusions: List[str] = Field(default_factory=list, description="Out of scope topics")
    status: str = "planned"

# 2. Evidence Schemas (PRD §11 & §8.4)
class EvidenceItem(BaseModel):
    evidence_id: str
    source_id: str
    source_title: str
    source_url: str = ""
    locator: str = Field(..., description="Page, section, or line locator e.g. 'Page 4, Section 2'")
    passage: str
    retrieval_method: str = "hybrid"  # vector, bm25, hybrid, web
    retrieval_score: float = 0.0
    source_type: Literal["internal_upload", "external_web"] = "internal_upload"

class EvidencePacket(BaseModel):
    subquestion_id: str
    items: List[EvidenceItem] = Field(default_factory=list)

# 3. Claim Ledger Schemas (PRD §11 & §8.4)
SupportStatus = Literal["supported", "partially_supported", "contradicted", "unsupported"]

class CandidateClaim(BaseModel):
    claim_id: str = Field(..., description="Sequential ID e.g. clm_001, clm_002, clm_003")
    text: str = Field(..., description="One atomic, specific factual claim naming concrete entities, numbers, or rules")
    claim_type: str = Field(default="source_fact", description="source_fact, synthesis_inference, or comparison")
    evidence_ids: List[str] = Field(default_factory=list, description="Exact evidence_passage id(s) supporting this claim")

class CandidateClaimList(BaseModel):
    claims: List[CandidateClaim] = Field(
        default_factory=list,
        description="List of 6 to 15 atomic, distinct candidate factual claims covering every key fact, number, policy, SLA, date, limit, and conflict in the evidence.",
    )

class ClaimItem(BaseModel):
    claim_id: str = Field(..., description="Exact claim_id from the candidate claim being audited")
    text: str = Field(..., description="Claim statement text")
    claim_type: str = "source_fact"  # source_fact, synthesis_inference, comparison
    evidence_ids: List[str] = Field(default_factory=list, description="Valid supporting evidence_passage id(s)")
    support_status: SupportStatus = "supported"
    confidence: float = Field(default=1.0, description="Confidence score between 0.0 and 1.0")
    verification_notes: str = Field(
        default="",
        description="Required concise 1-sentence audit justification explaining how the evidence supports, partially supports, contradicts, or fails to support this claim.",
    )
    conflicting_evidence_ids: List[str] = Field(
        default_factory=list,
        description="Evidence IDs that directly contradict or supersede this claim, if any.",
    )

class ClaimLedger(BaseModel):
    claims: List[ClaimItem] = Field(
        default_factory=list,
        description="Complete audited list containing one verified ClaimItem for every input candidate claim (never drop or collapse claims).",
    )

# 4. Metrics, Tracing & Source Provenance
SpanStatus = Literal["ok", "error", "cancelled"]

class RunSpan(BaseModel):
    span_id: str
    parent_span_id: Optional[str] = None
    run_id: str
    stage: str
    name: str
    start_ms: int = 0
    end_ms: int = 0
    duration_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    model: str = ""
    status: SpanStatus = "ok"
    error_message: str = ""
    attributes: Dict[str, Any] = Field(default_factory=dict)

class RunMetrics(BaseModel):
    duration_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    estimated_cost_saved_usd: float = 0.0
    model_used: str = "gemini-helium"
    execution_mode: Literal["online", "offline", "openai_compatible"] = "online"

class SourceSummary(BaseModel):
    source_id: str
    title: str
    url: str = ""
    source_type: Literal["internal_upload", "external_web"] = "internal_upload"
    chunk_count: int = 0
    is_verified: bool = True

class CollectionMemoryItem(BaseModel):
    id: str
    collection_id: str
    source_run_id: Optional[str] = None
    fact_text: str
    claim_type: str = "source_fact"
    confidence: float = 1.0
    verification_notes: str = ""
    source_document_ids: List[str] = Field(default_factory=list)
    source_locators: List[str] = Field(default_factory=list)
    hit_count: int = 1
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

# 5. Final Report Schema (PRD §11 & §8.5)
class FinalReport(BaseModel):
    run_id: str
    question: str
    scope: str = ""
    answer_markdown: str
    claims: List[ClaimItem] = Field(default_factory=list)
    unresolved_questions: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    sources: List[SourceSummary] = Field(default_factory=list)
    evidence_packets: List[EvidenceItem] = Field(default_factory=list)
    metrics: RunMetrics = Field(default_factory=RunMetrics)
    gap_audit_summary: Optional[str] = Field(default="", description="Explanations for why sources lack answers")
    single_agent_comparison: Optional[str] = Field(default=None, description="Baseline single-agent RAG answer for comparison")
    turn_index: int = Field(default=1, description="Conversation turn index in multi-turn thread")
    suggested_follow_ups: List[str] = Field(default_factory=list)
    spans: List[RunSpan] = Field(default_factory=list)
    cached: bool = False
    cache_collection_version: Optional[int] = None



# 6. API Request / Response DTOs
class CreateWorkspaceRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)

class CreateCollectionRequest(BaseModel):
    workspace_id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)

class ConversationTurn(BaseModel):
    question: str = Field(default="", max_length=4000)
    summary: str = Field(default="", max_length=2000)

class ResearchRunRequest(BaseModel):
    collection_id: str = Field(..., min_length=1, max_length=64)
    question: str = Field(..., min_length=1, max_length=4000)
    mode: Literal["brief", "detailed", "comparison", "answer_only"] = "detailed"
    enable_web_search: bool = False
    compare_with_single_agent: bool = False
    follow_up_previous_run_id: Optional[str] = Field(default=None, max_length=64)
    conversation_history: Optional[List[ConversationTurn]] = Field(default=None, max_length=10)
    bypass_cache: bool = False
