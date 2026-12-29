# AI Research Desk (`v1.0`)

An evidence-first, full-stack RAG and multi-stage research workspace built with **Python/FastAPI**, **Next.js 16/TypeScript**, and **SQLite**. Runs in dual mode via **Google Gemini (`google-genai`)** or **100% offline with local Ollama models** — featuring hybrid retrieval, cross-encoder reranking, two-stage claim verification, contradiction detection, live streaming, and hardened security defaults.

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

> **Threat Model Note:** AI Research Desk defaults to **local single-user desktop mode** (`AUTH_MODE=local`, `127.0.0.1`). For LAN, Docker, or public internet portfolio deployments, set **`AUTH_MODE=multiuser`** to enable **Zero-PII Authentication, RBAC workspace isolation, read-only public demo showcases, ephemeral 12-hour guest sandboxes, and sliding-window rate limiting**.

- **Zero-PII Multi-User Auth, RBAC & Ephemeral Guest Sandboxes (`AUTH_MODE=multiuser`)**:
  - **No email collected**: Accounts use username + password only (`hashlib.scrypt` memory-hard hashing, SHA-256-hashed revocable sessions in `user_sessions`, `HttpOnly` `ard_session` cookies, Alembic migration `0007_add_auth_rbac_and_workspace_isolation`).
  - **Portfolio-ready public showcase**: Admins can toggle any workspace **`Public Demo Showcase: ON`** so visitors/employers can inspect reports, citations, and documents read-only with zero login friction while all write and admin endpoints remain blocked (`401`/`403`).
  - **1-Click Private Guest Sandbox**: Visitors can launch an isolated 12-hour temporary workspace (`GUEST_WORKSPACE_TTL_HOURS=12`, optional `SANDBOX_ACCESS_CODE`) with zero signup and automatic expiry/deletion cleanup (`POST /api/auth/logout` with `delete_sandbox: true` deletes immediately).
  - **Per-User & Per-IP Rate Limiting**: Thread-safe sliding-window limits on auth, uploads, and research runs returning `429` with `Retry-After`, `X-RateLimit-Limit`, and `X-RateLimit-Remaining`.

- **Host & Network Protection**: `TrustedHostMiddleware` (`127.0.0.1`, `localhost`, optional `ALLOWED_HOSTS`), explicit CORS method/header allowlists, loopback-bound frontend (`-H 127.0.0.1`), and `X-Content-Type-Options: nosniff` + `Cache-Control: no-store` headers.
- **SSRF & Offline Isolation**: DNS-pinned `httpcore` transport (`PinnedPublicNetworkBackend` / `PinnedPublicHTTPTransport`) closes DNS rebinding (TOCTOU) by validating every A/AAAA record (including `100.64.0.0/10` and `ipv4_mapped`) and dialing the pinned IP literal directly while preserving `Host` and TLS SNI. Restricts ports to `{80, 443}`, disables Unix domain sockets, re-validates every redirect hop manually, enforces HTML `Content-Type` + 2 MB streaming caps, and sets `trust_env=False` on all external fetch and local Ollama HTTP clients.
- **Strict Offline Frontend Privacy**: Zero external font CDN requests on load — self-hosted **Plus Jakarta Sans** & **JetBrains Mono** variable `.woff2` fonts are bundled via `next/font/local`; Service Worker cleanup runs from static `/sw-cleanup.js` (no app-authored inline script in `layout.tsx`); `next.config.js` enforces CSP (`font-src 'self'; img-src 'self' data: blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'`).
- **Gated OpenAPI Docs & OS Keyring Secrets**: FastAPI `/docs`, `/redoc`, and `/openapi.json` are **disabled (`404`) by default** — set `DEBUG=true` in `backend/.env` whenever you want interactive docs. On desktop, API keys (`GEMINI_API_KEY`, `TAVILY_API_KEY`, `OPENAI_COMPAT_API_KEY`) are stored in the OS credential vault via `keyring` (Windows Credential Manager / macOS Keychain / Linux Secret Service) and scrubbed from `backend/.env` on save; headless Docker/CI environments (`USE_OS_KEYRING=false`) and missing keyring daemons fall back cleanly to `.env`.
- **Parser & Upload Guards**: Magic-byte / UTF-8 validation with canonical MIME types, DOCX zip-bomb/entry/ratio/DTD/ENTITY guards, 500-page PDF cap with context-managed file handles, single-token chunk splitting, async `asyncio.to_thread()` parsing, and linear-time `HTMLParser` fallback (no ReDoS).
- **Prompt-Injection Isolation**: HTML-escaped XML `<untrusted_evidence>`, `<untrusted_candidate_claims>`, `<untrusted_verified_claims>`, and `<untrusted_conversation_history>` delimiters with whole-item truncation and deterministic `clm_001..clm_N` IDs.
- **Operational Safety**: Bounded SSE queues (`maxsize=512`), `404` on unknown streams, keepalive pings, `MAX_CONCURRENT_RUNS = 3` (`429`), Pydantic input length limits, sanitized error responses, allowlisted `.env` loading (`setdefault`), atomic locked `.env` writes, API key clearing support, 64-bit `run_id`s, and `encodeURIComponent` on dynamic frontend IDs.

---

## Quick Start

### Option 1: 1-Click Launchers (Windows / macOS / Linux)

- **Windows**: Double-click **`start.bat`** (automatically creates `backend/venv`, installs dependencies, starts Ollama if installed, binds backend to `127.0.0.1:8000` and frontend to `127.0.0.1:3000`, and opens your browser).
- **macOS / Linux**: Run `./start.sh` (`chmod +x start.sh` once if needed) — mirrors `start.bat` with loopback binding and clean `Ctrl+C` shutdown.

### Option 2: Docker Compose

```bash
docker compose up --build
```

Publishes `127.0.0.1:8000` (backend) and `127.0.0.1:3000` (frontend), persists SQLite/uploads in the `ai_research_desk_data` named volume, and uses `host.docker.internal:11434` by default for optional host Ollama access. Pass `APP_MODE`, `GEMINI_API_KEY`, or `TAVILY_API_KEY` via your shell or a root `.env` file.

### Option 3: Manual Setup

**Backend (FastAPI)**
```bash
cd backend
python -m venv venv
# Windows: .\venv\Scripts\activate
# Linux/macOS: source venv/bin/activate

pip install -r requirements.txt
# For development, testing, and security audits:
# pip install -r requirements-dev.txt
cp .env.example .env
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Hash-pinned lockfiles are maintained in `backend/requirements.lock`, `backend/requirements-dev.lock`, and `backend/requirements-linux-cpu.lock` (used by Docker & CI to avoid multi-GB CUDA wheels).

**Frontend (Next.js 16)**
```bash
cd frontend
npm ci
npm run dev -- -H 127.0.0.1
```

Open [http://localhost:3000](http://localhost:3000).

---

## Environment Variables (`backend/.env`)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `APP_MODE` | `online` | `online` (Gemini), `offline` (local Ollama), or `openai_compatible` (BYO Endpoint) |
| `OPENAI_COMPAT_BASE_URL` | *(empty)* | BYO OpenAI-compatible base URL including `/v1` |
| `OPENAI_COMPAT_API_KEY` | *(empty)* | Optional Bearer key (blank allowed for local LM Studio / vLLM) |
| `OPENAI_COMPAT_MODEL` | *(empty)* | Model ID for BYO mode (e.g. `claude-sonnet-5-6`, `gpt-4.1-mini`) |
| `OPENAI_COMPAT_EMBEDDING_MODEL` | *(empty)* | Optional `/embeddings` model (defaults to local `all-MiniLM-L6-v2`) |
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
| `DEBUG` | `false` | Set `true` to enable `/docs`, `/redoc`, `/openapi.json`, and Uvicorn reload |
| `USE_OS_KEYRING` | `true` | Store API keys in OS Credential Manager / Keychain (auto-falls back to `.env` in headless/Docker) |
| `AUTH_MODE` | `local` | `local` (single-user desktop) or `multiuser` (Zero-PII auth, RBAC, guest sandboxes, rate limits) |
| `SESSION_TTL_HOURS` | `168` | Session cookie expiry for admin/user accounts (hours) |
| `GUEST_WORKSPACE_TTL_HOURS` | `12` | Auto-purge TTL for ephemeral guest sandboxes (hours) |
| `COOKIE_SECURE` | `false` | Set `true` behind HTTPS in production |
| `COOKIE_SAMESITE` | `lax` | Cookie `SameSite` attribute (`lax`, `strict`, `none`) |
| `ALLOW_SELF_SIGNUP` | `false` | Allow non-admin self-registration after initial admin setup |
| `SANDBOX_ACCESS_CODE` | *(empty)* | Optional shared code required to start a private guest sandbox |
| `BOOTSTRAP_ADMIN_USERNAME` | *(empty)* | Optional startup admin username (used if no admin exists yet) |
| `BOOTSTRAP_ADMIN_PASSWORD` | *(empty)* | Optional startup admin password (min 8 chars) |
| `RATE_LIMIT_ENABLED` | `true` | Enables sliding-window rate limits in `multiuser` mode |
| `RATE_LIMIT_RUNS_PER_HOUR` | `15` | Max research runs per hour per user/IP |
| `RATE_LIMIT_UPLOADS_PER_HOUR` | `20` | Max uploads/URL ingests per hour per user/IP |
| `RATE_LIMIT_AUTH_PER_5MIN` | `10` | Max login/register/sandbox requests per 5 min per IP |

---

## Running Tests

```bash
# Backend (128 pytest tests)
cd backend
.\venv\Scripts\python.exe -m pytest -v

# Python dependency vulnerability audit
.\venv\Scripts\python.exe -m pip_audit -r requirements.txt

# Frontend TypeScript, ESLint, and build checks
cd frontend
npx tsc --noEmit
npm run lint
npm run build
```

GitHub Actions CI (`.github/workflows/ci.yml`) runs `pytest`, the deterministic retrieval eval smoke check (`--fallback-embeddings`), `pip-audit`, `tsc --noEmit`, `eslint`, `next build`, `npm audit --audit-level=high`, and `docker compose config --quiet` on pushes and pull requests.

*(Note: `test_allow_valid_public_domain` requires DNS access and is expected to fail only inside air-gapped sandboxes.)*

### Running Evaluations

Benchmark retrieval strategies (`bm25`, `vector`, `hybrid`, `hybrid_rerank`) or end-to-end pipeline quality against the committed golden dataset (`backend/evals/dataset/`):

```bash
cd backend

# Fast retrieval ablation (Recall@K, Precision@K, MRR, Hit Rate) — $0.00 cost
.\venv\Scripts\python.exe -m evals.run_eval --mode retrieval --top-k 5

# Offline CI smoke mode (deterministic SHA-256 embeddings, zero network)
.\venv\Scripts\python.exe -m evals.run_eval --mode retrieval --top-k 5 --fallback-embeddings

# End-to-end eval (fact coverage, citation validity, contradiction F1, refusal accuracy)
.\venv\Scripts\python.exe -m evals.run_eval --mode full --provider offline --model qwen3.5:latest
.\venv\Scripts\python.exe -m evals.run_eval --mode full --provider online --baseline evals/results/<prev>.json
```

Scorecards (`.json` and `.md`) are written to `backend/evals/results/` (gitignored).

### Tracing & OpenTelemetry Export

Every research run records per-stage structured spans (`planning`, `retrieval`, `extract`, `verify`, `writing`, plus optional `single_agent` and `url_verify`) with timing offsets, duration, token/cost deltas, model, status, and stage attributes:

- **UI**: View live or historical run traces in the **`Span Waterfall`** tab inside `ExecutionTimeline`.
- **API**: Fetch persisted spans for any completed, failed, or cancelled run via `GET /api/research/runs/{run_id}/spans`.
- **Optional OTLP Export**: Set `OTEL_EXPORTER_OTLP_ENDPOINT` (and optional `OTEL_EXPORTER_OTLP_HEADERS`) in `backend/.env` to export OTLP/HTTP JSON traces to Jaeger, Arize Phoenix, Langfuse, or Grafana Tempo (silent no-op when unset).

### Database Migrations (Alembic)

Schema changes are versioned with **Alembic** (`backend/alembic/`). On startup, `init_db()` automatically upgrades the SQLite database to `head` and safely auto-stamps pre-Alembic databases (`0001_initial_v1_schema` / `0002_add_run_spans`) with zero data loss:

```bash
cd backend
.\venv\Scripts\python.exe -m alembic current
.\venv\Scripts\python.exe -m alembic history
.\venv\Scripts\python.exe -m alembic upgrade head
.\venv\Scripts\python.exe -m alembic revision --autogenerate -m "describe_change"
```

### Resilience, Retries & Model Fallback

`LLMClient` wraps every Gemini and Ollama call with exponential backoff + jitter retries on transient errors (`429`, `500`/`502`/`503`/`504`, `RESOURCE_EXHAUSTED`, `UNAVAILABLE`, connect/pool timeouts), per-model circuit breakers (`CLOSED → OPEN → HALF_OPEN`), and configurable fallback models (fail-fast on auth/key/`400`/`ReadTimeout` and never duplicates partial streams):

- Configure via optional env vars in `backend/.env`: `LLM_MAX_RETRIES`, `LLM_RETRY_BASE_DELAY_SECONDS`, `LLM_CIRCUIT_FAILURE_THRESHOLD`, `LLM_CIRCUIT_COOLDOWN_SECONDS`, `ONLINE_FALLBACK_MODELS`, and `ALLOW_OFFLINE_FALLBACK`.
- Offline mode never falls back to cloud Gemini models.
- Current breaker states are exposed on `GET /api/health` (`circuit_breakers`), and active fallback details appear in the **Span Waterfall** and **Activity Log**.

### Embedding-Mode Sync & 1-Click Re-index

Switching between **Online (`gemini-embedding-001`, 3072-d)** and **Offline (`all-MiniLM-L6-v2`, 384-d)** detects vector mismatches per collection:

- **UI**: The `Collection Sources` panel displays live vector sync status and a 1-click **`Re-index Collection`** button whenever chunks were indexed with a different embedding model.
- **API**: `GET /api/collections/{collection_id}/embedding-status` and `POST /api/collections/{collection_id}/reindex` (re-embeds from stored chunks in batches of 64 while preserving page/heading/URL metadata).

### Persistent Verified Fact Store (Shared Memory)

Completed runs automatically persist high-confidence (`supported`, `confidence >= 0.75`), internal-document-backed claims in `collection_memories` (Alembic migration `0003_add_collection_memories`):

- **Safe Reuse**: Relevant prior facts are injected into Stage 1 query planning (`prior_memories_loaded` in **Span Waterfall**), while Stage 3b NLI verification remains strictly anchored to freshly retrieved chunks.
- **Automatic Invalidation**: Deleting a document immediately purges every memory entry referencing that `document_id`.
- **API**: `GET /api/collections/{collection_id}/memories`, `DELETE /api/collections/{collection_id}/memories/{memory_id}`, and `DELETE /api/collections/{collection_id}/memories`.

### Lightweight Entity-Relation Graph Overlay (Ontology-Lite)

- **Zero-LLM Triple Extraction (`memory_edges`, Alembic `0006`):** Verified `collection_memories` deterministically emit `(subject, relation, object, document_id, memory_id)` triples (no OWL/RDF/Neo4j).
- **1–2 Hop Cross-Document Traversal:** Stage 1 query planning runs cycle-safe BFS over `memory_edges` to surface bridging entities across documents inside `<untrusted_entity_graph_paths>` (`graph_paths_loaded` in **Span Waterfall**).
- **API & Invalidation:** Deleting a document or memory automatically purges linked edges. Inspect or traverse via `GET /api/collections/{collection_id}/graph` (optional `?q=...`) and clear via `DELETE /api/collections/{collection_id}/graph`.

### Binary Vector Storage & Paginated APIs

- **Compact `float32` BLOBs**: Embeddings are stored as little-endian `float32` binary blobs (`embedding_blob`, `embedding_model`, `embedding_dim` via Alembic `0004_add_binary_chunk_embeddings`) with vectorized NumPy cosine similarity in `HybridSearchService` and transparent read fallback for legacy JSON-embedded chunks.
- **Paginated List Endpoints**: `GET /api/workspaces`, `/collections`, `/collections/{id}/documents`, and `/collections/{id}/runs` support bounded `limit`/`offset` params and expose `X-Total-Count`, `X-Has-More`, `X-Limit`, and `X-Offset` headers (CORS-exposed), powering on-demand **"Load more"** buttons in the UI.

### Richer Document Parsing & Parent-Child Chunking

- **Table Extraction**: PDF tables (via PyMuPDF `find_tables()` with bbox prose deduplication) and DOCX `<w:tbl>` tables are extracted into clean GitHub-Flavored Markdown tables with `[Table N]` locators.
- **OCR Fallback**: Scanned / image-only PDF pages automatically trigger PyMuPDF OCR when `ENABLE_PDF_OCR=true` (degrading gracefully if Tesseract `tessdata` is not installed).
- **Parent-Child Retrieval**: Documents are indexed as crisp `~180`-word child chunks and expanded at query time to deduplicated `~550`-word parent passages (`<= 2400` chars) for fuller NLI verification context.

### In-App Source Document Viewer

- **Read-Only Preview API**: `GET /api/documents/{document_id}/preview` (`locator`, `section_offset`, `section_limit`) reconstructs overlap-free pages (PDF) or sections (DOCX, Markdown, TXT, URL-ingested HTML) directly from stored chunks with zero disk reads.
- **Passage Highlighting**: Clicking a citation locator or **"View in Source"** in `ClaimInspectorCard`, **"View"** in `Plan & Retrieval Trace`, or any document in **Collection Sources** opens `DocumentViewerModal` with a Table of Contents, styled tables, in-document search, amber passage highlighting, auto-scroll, and graceful fallback when a document was deleted after a saved run.

### Connecting Local & BYO LLMs (OpenAI-Compatible Adapter)

Switch modes anytime from the 3-way top bar (**Online (Gemini)** · **BYO Endpoint** · **100% Offline**), or click **API Keys & Models** to use 1-click presets (**OpenAI**, **Anthropic (Claude)**, **OpenRouter**, **Groq**, **LM Studio**, **vLLM**) and **Test Endpoint** (`GET /v1/models`, zero token cost):

1. **Ollama (`100% Offline` mode — easiest):** Install Ollama, run `start.bat`/`start.sh` (auto-starts Ollama), and pull a model (e.g. `qwen3.5:latest`) via CLI or the 1-Click Download button in Settings. Keep `OLLAMA_NUM_CTX=8192` so models stay on GPU.
2. **LM Studio (`BYO Endpoint` — GUI):** Load a model → open **Developer / Local Server** → click **Start Server** (`http://localhost:1234/v1`) → choose the **LM Studio** preset (leave API key blank) → click **Test Endpoint** → **Save Configuration**.
3. **vLLM (`BYO Endpoint` — GPU server):** Start `vllm serve Qwen/Qwen2.5-7B-Instruct --port 8001` → choose the **vLLM** preset (`http://localhost:8001/v1`, API key optional) → click **Test Endpoint**.
4. **Anthropic (Claude) (`BYO Endpoint`):** Choose **Anthropic (Claude)** (`https://api.anthropic.com/v1`), paste your `sk-ant-...` key, and select `claude-sonnet-5-6`, `claude-haiku-5-5`, `claude-opus-5-6`, or `claude-fable-5-2`. *(For one key across Claude, GPT, and Gemini, use the **OpenRouter** preset.)*
5. **Docker & Live Web Search Notes:**
   - Inside Docker Compose, replace `localhost` with `host.docker.internal` (e.g. `http://host.docker.internal:1234/v1`).
   - Local BYO endpoints automatically use tighter context budgets (`top_k=8`, `max_claims=10`), a `300s` read timeout, and `$0.00` cost tracking. Enabling **Live Web Search** still sends search queries to DuckDuckGo/Tavily while keeping uploaded files local.
   - Never expose raw Ollama/LM Studio ports to the public internet; for remote hosting, use a private authenticated tunnel (e.g. Tailscale or Cloudflare Tunnel) and complete Rank #1 auth first.

### Collection-Versioned Query Cache & Async Batch Upload Queue

- **Query Cache (Alembic `0005`):** Completed non-web, single-turn research reports are cached per `(collection_id, collection_version, normalized_question, mode, execution_mode, model, compare_flag)`. Repeated queries return immediately at `$0.00` with a **`Cached (vN • $0.00)`** pill and 1-click **`Re-run Fresh`** button (`bypass_cache: true`). Any upload, URL ingest, document delete, or re-index atomically bumps `collection.version` and invalidates stale entries. Manage via `GET /api/collections/{id}/cache/stats` and `DELETE /api/collections/{id}/cache`.
- **Async Batch Upload Queue:** Dropping or selecting multiple files routes through `POST /api/collections/{id}/upload-batch` (`202 Accepted`, up to 20 files) with real-time per-file SSE progress (`GET /api/uploads/batches/{batch_id}/stream` and status snapshot `GET /api/uploads/batches/{batch_id}`). Duplicates and invalid files fail individually without aborting valid files in the batch.

---

## Project Structure

```text
AI_Research_Desk/
├── backend/
│   ├── alembic/            # Versioned Alembic database migrations (SQLite batch mode)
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
