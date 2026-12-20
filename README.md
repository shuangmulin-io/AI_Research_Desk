# AI Research Desk (`v1.0`)

An evidence-first, full-stack RAG and multi-stage research workspace built with **Python/FastAPI**, **Next.js 14/TypeScript**, and **SQLite**. Runs in dual mode via **Google Gemini (`google-genai`)** or **100% offline with local Ollama models** — featuring hybrid retrieval, cross-encoder reranking, two-stage claim verification, contradiction detection, live streaming, and hardened security defaults.

---

## Architecture

```text
Query → [1] Query Strategy (sub-questions & search queries)
      → [2] Parallel Hybrid Retrieval (BM25 + dense embeddings + RRF + FlashRank reranking + optional web search)
      → [3] Two-Stage Verification (atomic claim extraction → independent adversarial NLI audit + conflict detection)
      → [4] Grounded Streaming Synthesis (mode-aware layout + deterministic citation quality gate + gap audit)
```

---

## Key Features

- **Dual-Mode Execution (Online & 100% Offline)**
  - **Online**: Google Gemini via `google-genai` async SDK (default: `gemini-helium`, embeddings: `gemini-embedding-001`).
  - **100% Offline**: Local Ollama models (default: `qwen3.5:latest` with `think: false` and `num_ctx: 8192` for GPU offload) + `SentenceTransformers` (`all-MiniLM-L6-v2`).
  - **Live Provider Status Pill**: Checks Ollama + model installation locally, or validates your Gemini API key via `models.list()` (zero generation quota used).
- **Multi-Format, Structure-Aware Ingestion**
  - Upload **PDF** (PyMuPDF font-size heading detection), **DOCX**, **Markdown**, **TXT**, or ingest public **Web URLs** (`trafilatura` + linear-time HTML parser fallback).
  - Drag-and-drop upload with duplicate SHA-256 detection and automatic orphan cleanup on parse errors.
- **Hybrid Retrieval & Reranking**
  - Multi-query **BM25** + dense vector search merged with **Reciprocal Rank Fusion (RRF)** and **FlashRank** (`ms-marco-TinyBERT-L-2-v2`) cross-encoder reranking (per-query max score with section locator context).
  - Automatically falls back to BM25-only ranking on embedding dimension mismatch instead of corrupting scores.
- **Two-Stage Anti-Hallucination Verification**
  - Splits claim extraction from independent **adversarial NLI verification**, classifying claims as `supported`, `partially_supported`, `contradicted`, or `unsupported`.
  - Deterministic citation gates verify every claim's evidence IDs, downgrade unbacked claims, strip fabricated `[clm_xxx]` and raw `[ev_xxx]`/`[web_ev_xxx]` tags from reports, and surface an **Investigation Gap Audit** when evidence is missing.
- **Interactive Workspace & Streaming UX**
  - **Sticky Left Claim Inspector**: Glides beside the report as you scroll with **← / → Prev & Next** claim stepping, `Esc` to close, exact matched excerpts, section locators, and highlighted conflicting evidence.
  - **4 Report Modes**: `Brief`, `Detailed`, `Comparison` (Markdown side-by-side table), and `Answer Only`.
  - **Live SSE Streaming & Cancellation**: Real-time draft preview, `Plan & Retrieval Trace` tab, and mid-flight **Cancel Run**.
  - **Multi-Turn Threads & Collections**: Follow-up context preservation, collection switcher, **Saved Runs** history, **Single-Agent vs Multi-Crew** benchmark modal, token/cost telemetry, and Copy / Print PDF / Export MD & JSON.

---

## Security & Privacy Hardening

> **Threat Model Note:** AI Research Desk v1.0 is designed for **local single-user desktop use** (`127.0.0.1`). If you ever expose it to a LAN or public internet, add authentication/RBAC, rate limiting, and TLS before exposing endpoints.

- **Host & Network Protection**: `TrustedHostMiddleware` (`127.0.0.1`, `localhost`, optional `ALLOWED_HOSTS`), explicit CORS method/header allowlists, loopback-bound frontend (`-H 127.0.0.1`), and `X-Content-Type-Options: nosniff` + `Cache-Control: no-store` headers.
- **SSRF & Offline Isolation**: Blocks non-global IPs (including `100.64.0.0/10` and `ipv4_mapped`), restricts ports to `{80, 443}`, re-validates every redirect hop manually, enforces HTML `Content-Type` + 2 MB streaming caps, and sets `trust_env=False` on all external fetch and local Ollama HTTP clients.
- **Strict Offline Frontend Privacy**: Zero external font CDN requests on load; `next.config.js` enforces CSP (`img-src 'self' data: blob:; frame-ancestors 'none'`).
- **Parser & Upload Guards**: Magic-byte / UTF-8 validation with canonical MIME types, DOCX zip-bomb/entry/ratio/DTD/ENTITY guards, 500-page PDF cap with context-managed file handles, single-token chunk splitting, async `asyncio.to_thread()` parsing, and linear-time `HTMLParser` fallback (no ReDoS).
- **Prompt-Injection Isolation**: HTML-escaped XML `<untrusted_evidence>`, `<untrusted_candidate_claims>`, `<untrusted_verified_claims>`, and `<untrusted_conversation_history>` delimiters with whole-item truncation and deterministic `clm_001..clm_N` IDs.
- **Operational Safety**: Bounded SSE queues (`maxsize=512`), `404` on unknown streams, keepalive pings, `MAX_CONCURRENT_RUNS = 3` (`429`), Pydantic input length limits, sanitized error responses, allowlisted `.env` loading (`setdefault`), atomic locked `.env` writes, API key clearing support, 64-bit `run_id`s, and `encodeURIComponent` on dynamic frontend IDs.

---

## Quick Start

### Option 1: Windows 1-Click Launcher

Double-click **`start.bat`** (automatically creates `backend/venv`, installs dependencies, starts Ollama if installed, binds backend to `127.0.0.1:8000` and frontend to `127.0.0.1:3000`, and opens your browser).

Utility scripts:
- `clean_reset.bat` — stops servers, wipes local DB/uploads/cache, resets `.env`.
- `uninstall_all.bat` — removes `backend/venv`, `frontend/node_modules`, local data, and caches.

### Option 2: Manual Setup

**Backend (FastAPI)**
```bash
cd backend
python -m venv venv
# Windows: .\venv\Scripts\activate
# Linux/macOS: source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

**Frontend (Next.js 14)**
```bash
cd frontend
npm install
npm run dev -- -H 127.0.0.1
```

Open [http://localhost:3000](http://localhost:3000).

---

## Environment Variables (`backend/.env`)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `APP_MODE` | `online` | `online` (Gemini) or `offline` (local Ollama) |
| `GEMINI_API_KEY` | *(empty)* | Required for Online mode |
| `ONLINE_LLM_MODEL` | `gemini-helium` | Active Gemini generation model |
| `ONLINE_EMBEDDING_MODEL` | `gemini-embedding-001` | Active Gemini embedding model |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local Ollama endpoint (`http`/`https` validated) |
| `LOCAL_LLM_MODEL` | `qwen3.5:latest` | Installed Ollama model for Offline mode |
| `OLLAMA_NUM_CTX` | `8192` | Context window cap to keep local models on GPU |
| `LOCAL_EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | Local `SentenceTransformers` model |
| `TAVILY_API_KEY` | *(empty)* | Optional web search key (falls back to DuckDuckGo) |
| `ALLOWED_ORIGINS` | *(empty)* | Extra comma-separated CORS origins |
| `ALLOWED_HOSTS` | *(empty)* | Extra comma-separated `TrustedHost` values |

---

## Running Tests

```bash
# Backend (72 pytest tests)
cd backend
.\venv\Scripts\python.exe -m pytest -v

# Frontend TypeScript check
cd frontend
npx tsc --noEmit
```

*(Note: `test_allow_valid_public_domain` requires DNS access and is expected to fail only inside air-gapped sandboxes.)*

---

## Project Structure

```text
AI_Research_Desk/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routes (router.py) & bounded SSE manager (sse.py)
│   │   ├── core/           # Allowlisted config (.env) & async SQLite setup
│   │   ├── crews/          # Multi-stage RAG orchestrator, NLI gates, LLM client
│   │   ├── models/         # SQLAlchemy entities & Pydantic schemas
│   │   └── services/       # Ingestion, embeddings, hybrid RRF/FlashRank, SSRF-hardened web search
│   ├── tests/              # 72 automated unit, integration, and security regression tests
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── public/sw.js        # Self-unregistering SW cleanup helper
│   ├── src/
│   │   ├── app/            # Next.js App Router layout, styles, main workspace page
│   │   ├── components/     # ClaimInspectorCard, ReportViewer, ExecutionTimeline, Modals
│   │   └── lib/            # Typed API client with URL encoding
│   ├── next.config.js      # CSP & security headers
│   └── package.json
├── start.bat               # Windows 1-click launcher
├── clean_reset.bat         # Reset local DB, uploads, .env, and caches
└── uninstall_all.bat       # Full local uninstall utility
```
