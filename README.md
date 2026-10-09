# AI Research Desk 🧠🔬

Evidence-first RAG and Multi-Agent Research Workspace with Claim-Level Citations, Inspectable Execution Trails, and Dual-Engine Execution (Gemini Cloud + 100% Offline Local).

---

## 🚀 Quick Start

### 1. Backend Setup (FastAPI + Multi-Crew Engine)

```bash
cd backend
python -m venv venv
# Windows:
.\venv\Scripts\activate
# Linux/Mac:
# source venv/bin/activate

pip install -r requirements.txt
```

#### Configure Environment:
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

- **For Online Mode (Default)**:
  Add your `GEMINI_API_KEY=your_key_here` in `.env`.
- **For 100% Offline Mode**:
  Set `APP_MODE=offline` in `.env`. Ensure Ollama is running (`ollama run qwen2.5:7b`).

#### Launch Backend Server:
```bash
python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload
```

---

### 2. Frontend Setup (Next.js 14 Workspace)

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) in your browser.

---

## 🌟 Key Features

1. **Evidence-First Claim Verification**: Every claim is evaluated with NLI entailment rules and classified as `supported`, `partially_supported`, `contradicted`, or `unsupported`.
2. **Interactive Citation Pills**: Click on any claim badge to slide open the exact source document, page number, and evidence passage.
3. **Hybrid Search with RRF**: Merges PyMuPDF heading breadcrumbs, Vector similarity, and BM25 token matching with Reciprocal Rank Fusion.
4. **Single-Agent vs Multi-Crew Benchmark**: Compare the grounded 5-crew output side-by-side with standard 1-shot RAG.
5. **Cost & Cost-Saved Meter**: Real-time token tracking showing exact API cost or dollar amount saved via local offline hardware.
