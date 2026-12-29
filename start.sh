#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_PID=""
FRONTEND_PID=""

cleanup() {
    echo ""
    echo "[*] Shutting down AI Research Desk..."
    if [[ -n "$FRONTEND_PID" ]] && kill -0 "$FRONTEND_PID" 2>/dev/null; then
        kill "$FRONTEND_PID" 2>/dev/null || true
    fi
    if [[ -n "$BACKEND_PID" ]] && kill -0 "$BACKEND_PID" 2>/dev/null; then
        kill "$BACKEND_PID" 2>/dev/null || true
    fi
    wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

echo "========================================================"
echo "      AI Research Desk - 1-Click Launch Assistant"
echo "========================================================"
echo ""

# 1. Ensure .env exists in backend
cd "$ROOT_DIR/backend"
if [[ ! -f .env ]]; then
    echo "[*] Initializing backend configuration..."
    cp .env.example .env
    chmod 600 .env
fi

# 2. Ensure data directories exist
mkdir -p data/uploads

# 3. Isolated Python virtual environment for backend
if [[ ! -d venv ]]; then
    echo "[*] Setting up isolated Python virtual environment..."
    python3 -m venv venv
    echo "[*] Installing backend dependencies inside virtual environment..."
    ./venv/bin/python -m pip install --upgrade pip >/dev/null 2>&1 || true
    ./venv/bin/pip install -r requirements.txt
else
    if ! ./venv/bin/python -c "import fastapi, alembic, ddgs, defusedxml, keyring" >/dev/null 2>&1; then
        echo "[*] Installing missing backend dependencies..."
        ./venv/bin/pip install -r requirements.txt
    fi
fi

# 4. Auto-detect and start Ollama if installed on system
if command -v ollama >/dev/null 2>&1; then
    if ! curl -sf --max-time 1 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
        echo "[*] Starting local Ollama engine on port 11434..."
        nohup ollama serve >/dev/null 2>&1 &
    fi
fi

# 5. Check and install frontend Node dependencies if missing
cd "$ROOT_DIR/frontend"
if [[ ! -d node_modules ]]; then
    echo "[*] First-time setup detected: Installing frontend Node dependencies..."
    if [[ -f package-lock.json ]]; then
        npm ci
    else
        npm install
    fi
fi

# 6. Launch Backend bound to loopback
echo "[1/2] Starting Backend Engine on http://127.0.0.1:8000 ..."
cd "$ROOT_DIR/backend"
./venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload &
BACKEND_PID=$!

# 7. Launch Frontend bound to loopback
echo "[2/2] Starting Frontend Workspace on http://127.0.0.1:3000 ..."
cd "$ROOT_DIR/frontend"
npm run dev -- -H 127.0.0.1 &
FRONTEND_PID=$!

# 8. Wait for readiness probe before opening browser
echo ""
echo "[*] Waiting for server compilation and initialization..."
for _ in $(seq 1 30); do
    if curl -sf --max-time 2 http://127.0.0.1:3000 >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

echo "[*] Services ready! Opening browser at http://localhost:3000 ..."
if command -v open >/dev/null 2>&1; then
    open http://localhost:3000 >/dev/null 2>&1 || true
elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open http://localhost:3000 >/dev/null 2>&1 || true
fi

echo ""
echo "========================================================"
echo "  AI Research Desk is running! Press Ctrl+C to stop."
echo "  - Workspace URL: http://localhost:3000"
echo "  - Backend API:   http://localhost:8000/api/health (set DEBUG=true in backend/.env for /docs)"
echo "========================================================"
wait "$BACKEND_PID" "$FRONTEND_PID"
