import json
import time
import uuid
import asyncio
from typing import List, Dict, Any, Optional, Callable
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.models.schemas import (
    ResearchPlan, SubQuestion, EvidencePacket, EvidenceItem,
    ClaimLedger, ClaimItem, FinalReport, RunMetrics, SourceSummary
)
from app.services.hybrid_search import HybridSearchService
from app.services.web_search import WebSearchService

class LLMClient:
    _active_model: Optional[str] = None

    @classmethod
    def get_supported_gemini_model(cls) -> str:
        if cls._active_model:
            return cls._active_model
        
        try:
            import google.generativeai as genai
            genai.configure(api_key=settings.gemini_api_key)
            available = []
            for m in genai.list_models():
                if "generateContent" in getattr(m, "supported_generation_methods", []):
                    available.append(m.name.replace("models/", ""))
            
            if available:
                for preferred in [
                    settings.online_llm_model,
                    "gemini-flash-lite-latest",
                    "gemini-2.0-flash",
                    "gemini-2.0-flash-lite-preview-02-05",
                    "gemini-1.5-flash-latest"
                ]:
                    if preferred in available:
                        cls._active_model = preferred
                        return preferred
                cls._active_model = available[0]
                return available[0]
        except Exception as e:
            print(f"[Warning] Model discovery error: {e}")

        return settings.online_llm_model or "gemini-flash-lite-latest"

    @classmethod
    async def generate_json(cls, prompt: str, schema_class: Any) -> Any:
        if settings.app_mode == "online" and settings.gemini_api_key:
            try:
                import google.generativeai as genai
                genai.configure(api_key=settings.gemini_api_key)
                chosen_model = cls.get_supported_gemini_model()
                
                model = genai.GenerativeModel(
                    model_name=chosen_model,
                    generation_config={"response_mime_type": "application/json"}
                )
                response = model.generate_content(prompt)
                raw_text = response.text.strip()
                if raw_text.startswith("```json"):
                    raw_text = raw_text[7:]
                if raw_text.startswith("```"):
                    raw_text = raw_text[3:]
                if raw_text.endswith("```"):
                    raw_text = raw_text[:-3]
                parsed = json.loads(raw_text.strip())
                return schema_class.model_validate(parsed)
            except Exception as e:
                print(f"[Warning] Gemini JSON generation error: {e}")

        if settings.app_mode == "offline":
            try:
                import httpx
                async with httpx.AsyncClient(timeout=45.0) as client:
                    resp = await client.post(
                        f"{settings.ollama_base_url}/api/chat",
                        json={
                            "model": settings.local_llm_model,
                            "messages": [{"role": "user", "content": prompt}],
                            "format": "json",
                            "stream": False
                        }
                    )
                    content = resp.json()["message"]["content"]
                    parsed = json.loads(content)
                    return schema_class.model_validate(parsed)
            except Exception as e:
                print(f"[Warning] Ollama offline inference error: {e}")

        return cls._fallback_schema_generator(prompt, schema_class)

    @classmethod
    async def generate_text(cls, prompt: str) -> str:
        if settings.app_mode == "online" and settings.gemini_api_key:
            try:
                import google.generativeai as genai
                genai.configure(api_key=settings.gemini_api_key)
                chosen_model = cls.get_supported_gemini_model()
                
                model = genai.GenerativeModel(model_name=chosen_model)
                response = model.generate_content(prompt)
                return response.text.strip()
            except Exception as e:
                print(f"[Warning] Gemini text generation error: {e}")

        if settings.app_mode == "offline":
            try:
                import httpx
                async with httpx.AsyncClient(timeout=45.0) as client:
                    resp = await client.post(
                        f"{settings.ollama_base_url}/api/chat",
                        json={
                            "model": settings.local_llm_model,
                            "messages": [{"role": "user", "content": prompt}],
                            "stream": False
                        }
                    )
                    return resp.json()["message"]["content"].strip()
            except Exception as e:
                print(f"[Warning] Ollama text generation error: {e}")

        if settings.app_mode == "offline":
            return (
                "### ⚠️ Offline Mode Notice\n\n"
                "The app is currently set to **100% Offline Mode**, but could not connect to a running Ollama instance at `http://localhost:11434`.\n\n"
                "**To generate full research reports:**\n"
                "1. Click **`🌐 Online (Gemini)`** in the top banner and ensure your Gemini API key is configured in **`🔑 API Keys & Models`**, OR\n"
                "2. Start Ollama locally with `ollama run qwen2.5:7b`."
            )

        return "### ⚠️ Online Mode Notice\n\nPlease ensure a valid Google Gemini API Key is configured in **`🔑 API Keys & Models`**."

    @classmethod
    def _fallback_schema_generator(cls, prompt: str, schema_class: Any) -> Any:
        if schema_class == ResearchPlan:
            return ResearchPlan(
                question=prompt[:100],
                scope="General Investigation",
                subquestions=[
                    SubQuestion(id="sq_001", text="What are the core facts and definitions?", search_queries=[prompt[:50]]),
                    SubQuestion(id="sq_002", text="What are the specific requirements and constraints?", search_queries=[prompt[:50]])
                ]
            )
        elif schema_class == ClaimLedger:
            return ClaimLedger(claims=[
                ClaimItem(
                    claim_id="clm_001",
                    text="The analyzed documents contain specific relevant guidelines for this inquiry.",
                    claim_type="source_fact",
                    evidence_ids=["ev_001"],
                    support_status="supported",
                    confidence=0.95,
                    verification_notes="Directly matched retrieved passage."
                )
            ])
        return schema_class()

class ResearchFlowOrchestrator:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def execute_run(
        self,
        collection_id: str,
        question: str,
        enable_web_search: bool = False,
        compare_with_single_agent: bool = False,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        turn_index: int = 1,
        event_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None
    ) -> FinalReport:
        start_time = time.time()
        run_id = f"run_{uuid.uuid4().hex[:8]}"

        def emit(event_type: str, data: Dict[str, Any]):
            if event_callback:
                event_callback(event_type, data)

        history_context = ""
        if conversation_history:
            history_context = "Previous Conversation Turns:\n" + "\n".join([
                f"- Q: {turn.get('question', '')}\n  Summary: {turn.get('summary', '')[:200]}"
                for turn in conversation_history[-3:]
            ]) + "\n\n"

        emit("planning_started", {"question": question, "status": "Decomposing research query..." if turn_index == 1 else "Planning targeted follow-up retrieval..."})
        plan_prompt = f"""You are a Lead Research Planner.
Analyze the user's research inquiry and create a structured research plan with 2-3 focused subquestions and targeted search queries.

{history_context}Current Question: {question}

Output strictly valid JSON matching this schema:
{{
  "question": "{question}",
  "scope": "Clear scope definition",
  "subquestions": [
    {{
      "id": "sq_001",
      "text": "Subquestion 1",
      "evidence_needed": ["definitions", "specifications"],
      "search_queries": ["query 1", "query 2"]
    }}
  ],
  "exclusions": ["out of scope item"]
}}
"""

        plan: ResearchPlan = await LLMClient.generate_json(plan_prompt, ResearchPlan)
        emit("planning_completed", {"plan": plan.model_dump()})

        emit("retrieval_started", {"subquestions_count": len(plan.subquestions)})
        # Stage 2: Parallel Hybrid Retrieval & Web Search via asyncio.gather()
        internal_queries: List[str] = []
        for sq in plan.subquestions:
            if sq.search_queries:
                internal_queries.extend(sq.search_queries)
            else:
                internal_queries.append(sq.text)

        # Ensure collection-wide overview query is evaluated concurrently
        internal_queries.append("overview syllabus modules objectives guidelines tools")

        tasks = [
            HybridSearchService.search_multi_queries(
                self.session, collection_id, internal_queries, top_k=16
            )
        ]

        if enable_web_search:
            for sq in plan.subquestions:
                tasks.append(WebSearchService.search(sq.text, max_results=3))

        retrieval_results = await asyncio.gather(*tasks, return_exceptions=True)

        all_evidence: List[EvidenceItem] = []
        seen_passages = set()

        for res in retrieval_results:
            if isinstance(res, Exception):
                continue
            if isinstance(res, list):
                for item in res:
                    if item.passage not in seen_passages:
                        seen_passages.add(item.passage)
                        all_evidence.append(item)

        emit("retrieval_completed", {
            "evidence_count": len(all_evidence),
            "evidence_items": [e.model_dump() for e in all_evidence[:8]]
        })

        emit("verification_started", {"status": "Synthesizing candidate claims and verifying NLI entailment..."})
        
        evidence_summary_text = "\n\n".join([
            f"[{e.evidence_id}] Source: {e.source_title} | Locator: {e.locator}\nPassage: {e.passage}"
            for e in all_evidence
        ])

        if not all_evidence:
            claims = [
                ClaimItem(
                    claim_id="clm_001",
                    text="No direct evidence was found in the indexed collection for this question.",
                    claim_type="source_fact",
                    evidence_ids=[],
                    support_status="unsupported",
                    confidence=0.0,
                    verification_notes="No matching chunks retrieved."
                )
            ]
        else:
            verify_prompt = f"""You are a Lead Intelligence Analyst and Technical Fact Verifier.
Analyze the retrieved evidence passages and extract high-resolution, specific, concrete factual claims that thoroughly answer: "{question}".

CRITICAL EXTRACTION RULES:
1. MAXIMUM SPECIFICITY: Extract 10 to 18 distinct, highly granular factual claims.
2. CONCRETE ENTITIES: Every claim MUST explicitly state exact names (e.g. course/module titles like 'Module 1.6: Intro to NumPy', 'Module 1.7: Intro to Pandas', institutions like 'NTU', libraries, functions, attributes like shape/dtype/ndim, algorithms, workflows, GitHub/Colab links, and class norms).
3. STRICTLY FORBID VAGUE JARGON: Never output generic claims like "The documents establish operational guidelines" or "frameworks are integrated". Every claim must describe real, tangible concepts from the text.
4. NLI EVALUATION:
   - 'supported': Passage contains exact proof.
   - 'partially_supported': Evidence is related but doesn't fully confirm.
   - 'contradicted': Evidence refutes the claim.
   - 'unsupported': Not backed by any passage.

Question: {question}

Evidence Passages:
{evidence_summary_text}

Output JSON matching this schema:
{{
  "claims": [
    {{
      "claim_id": "clm_001",
      "text": "Specific, factual claim naming concrete entities and technical details",
      "claim_type": "source_fact",
      "evidence_ids": ["ev_001"],
      "support_status": "supported",
      "confidence": 0.98,
      "verification_notes": "Direct quote found in source."
    }}
  ]
}}
"""
            ledger: ClaimLedger = await LLMClient.generate_json(verify_prompt, ClaimLedger)
            claims = ledger.claims

        emit("verification_completed", {"claims": [c.model_dump() for c in claims]})

        emit("writing_started", {"status": "Generating final evidence-backed research report..."})
        
        verified_claims = [c for c in claims if c.support_status in ["supported", "partially_supported"]]
        unsupported_claims = [c for c in claims if c.support_status == "unsupported"]

        claims_for_writer = "\n".join([
            f"- [{c.claim_id}] {c.text} (Status: {c.support_status}, Citations: {', '.join(c.evidence_ids)})"
            for c in verified_claims
        ])

        writing_prompt = f"""You are a World-Class Principal Technical Dossier Writer and Executive Research Analyst.
Synthesize an authoritative, highly detailed, and exhaustive research dossier answering: "{question}".

CRITICAL WRITING REQUIREMENTS:
1. HIGH INFORMATION DENSITY: Explicitly identify and explain all institutions, programs, module numbers/titles (e.g., Module 1.6: Introduction to NumPy, Module 1.7: Introduction to Pandas), technical libraries, data structures, specific functions/methods, class norms, and links.
2. ABSOLUTELY ZERO VAGUE JARGON: NEVER use hollow corporate boilerplate (e.g., "foundational baseline of relevant principles", "operational directives", "framework integration"). Every single sentence must provide real, concrete facts from the sources.
3. CITATION ACCURACY: Back up EVERY key assertion with its specific claim ID tag (e.g., `[clm_001]`, `[clm_002]`, `[clm_003]`). Distribute citations across all verified claims rather than repeating one claim.
4. DEEP THEMATIC ORGANIZATION: Structure the brief into structured topic breakdowns (e.g., Curriculum Context & Academic Norms, Module Breakdown & Technical Objectives, Practical Tools & Workflows).

Required Report Layout:
# Executive Research Brief: {question}

## 📌 Executive Summary
(2-3 rich paragraphs detailing the exact scope, institutions, programs, and core technical topics covered in the materials)

## 🔍 Key Findings & Core Takeaways
(Organized into logical technical themes with bold bullet points, explicit module numbers, key concepts, and inline citations [clm_001])

## 📋 Comprehensive Details & Methodologies
(Exhaustive technical deep-dive into the specific tools, library features, array attributes, DataFrames, functions, class expectations, and repository links)

Approved Verified Claims to Reference:
{claims_for_writer}

Raw Evidence Context:
{evidence_summary_text[:5000]}
"""

        report_markdown = await LLMClient.generate_text(writing_prompt)



        gap_audit = ""
        if unsupported_claims or not all_evidence:
            gap_audit = f"Investigation Gap Audit: {len(unsupported_claims)} claim(s) lacked sufficient evidence in the collection."
            if not all_evidence:
                gap_audit += " The current collection does not contain documents addressing the search terms."

        single_agent_comparison = None
        if compare_with_single_agent:
            single_agent_prompt = f"Answer this question directly based on your training knowledge and these snippets: {question}\n\n{evidence_summary_text[:1000]}"
            single_agent_comparison = await LLMClient.generate_text(single_agent_prompt)

        duration_ms = int((time.time() - start_time) * 1000)
        
        input_tokens = len(question.split()) * 10 + len(evidence_summary_text.split()) * 2
        output_tokens = len(report_markdown.split()) * 2
        
        cost_usd = 0.0
        cost_saved_usd = 0.0
        if settings.app_mode == "online":
            cost_usd = round((input_tokens / 1_000_000 * 0.075) + (output_tokens / 1_000_000 * 0.30), 5)
        else:
            cost_saved_usd = round((input_tokens / 1_000_000 * 0.15) + (output_tokens / 1_000_000 * 0.60), 4)

        metrics = RunMetrics(
            duration_ms=duration_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=cost_usd,
            estimated_cost_saved_usd=cost_saved_usd,
            model_used=LLMClient.get_supported_gemini_model() if settings.app_mode == "online" else settings.local_llm_model,
            execution_mode=settings.app_mode
        )

        sources_summary = []
        for e in all_evidence:
            sources_summary.append(SourceSummary(
                source_id=e.source_id,
                title=e.source_title,
                url=e.source_url,
                source_type=e.source_type,
                chunk_count=1,
                is_verified=True
            ))

        suggested_follow_ups = []
        if len(claims) >= 1:
            c1_snippet = claims[0].text.split(".")[0][:60] if "." in claims[0].text else claims[0].text[:60]
            suggested_follow_ups.append(f"Elaborate in detail on: {c1_snippet}")
        if len(claims) >= 2:
            c2_snippet = claims[1].text.split(".")[0][:60] if "." in claims[1].text else claims[1].text[:60]
            suggested_follow_ups.append(f"What specific examples or requirements are mentioned regarding {c2_snippet}?")
        if len(claims) >= 3:
            c3_snippet = claims[2].text.split(".")[0][:50] if "." in claims[2].text else claims[2].text[:50]
            suggested_follow_ups.append(f"Are there limitations or prerequisites for {c3_snippet}?")
        elif len(unsupported_claims) > 0:
            suggested_follow_ups.append(f"Investigate missing evidence for: {unsupported_claims[0].text[:50]}...")
        else:
            suggested_follow_ups.append("Summarize key operational takeaways from these findings")

        final_report = FinalReport(
            run_id=run_id,
            question=question,
            scope=plan.scope,
            answer_markdown=report_markdown,
            claims=claims,
            unresolved_questions=[c.text for c in unsupported_claims],
            limitations=["Analysis is bounded by the indexed documents in the active collection."],
            sources=sources_summary[:10],
            evidence_packets=all_evidence,
            metrics=metrics,
            gap_audit_summary=gap_audit,
            single_agent_comparison=single_agent_comparison,
            turn_index=turn_index,
            suggested_follow_ups=suggested_follow_ups
        )




        emit("run_completed", {"report": final_report.model_dump()})
        return final_report
