@echo off
title AI Research Desk - Launcher
echo ========================================================
echo       AI Research Desk - 1-Click Launch Assistant
echo ========================================================
echo.

set "ROOT_DIR=%~dp0"

:: 1. Ensure .env exists in backend
cd /d "%ROOT_DIR%backend"
if not exist .env (
    echo [*] Initializing backend configuration...
    copy .env.example .env >nul
)

:: 2. Ensure data directories exist
if not exist data\uploads (
    mkdir data\uploads >nul 2>&1
)

:: 3. Isolated Virtual Environment for Backend (Prevents global package conflicts)
if not exist venv (
    echo [*] Setting up isolated Python virtual environment...
    python -m venv venv
    echo [*] Installing backend dependencies inside virtual environment...
    venv\Scripts\python -m pip install --upgrade pip >nul 2>&1
    venv\Scripts\pip install -r requirements.txt
) else (
    venv\Scripts\python -c "import fastapi, alembic, ddgs, defusedxml, keyring" >nul 2>&1
    if %errorlevel% neq 0 (
        echo [*] Installing missing backend dependencies...
        venv\Scripts\pip install -r requirements.txt
    )
)

:: 4. Auto-detect and start Ollama if installed on system
where ollama >nul 2>&1
if %errorlevel% equ 0 (
    netstat -aon | findstr ":11434" | findstr "LISTENING" >nul 2>&1
    if %errorlevel% neq 0 (
        echo [*] Starting local Ollama engine on port 11434...
        start /b ollama serve >nul 2>&1
    )
)

:: 5. Check and install frontend Node dependencies if missing
cd /d "%ROOT_DIR%frontend"
if not exist node_modules (
    echo [*] First-time setup detected: Installing frontend Node dependencies...
    call npm install
)

:: 6. Port conflict protection: close stale instances on ports 8000 or 3000 independently
netstat -aon | findstr /R /C:":8000 .*LISTENING" >nul 2>&1
if %errorlevel% equ 0 (
    echo [*] Clearing active port 8000 instance...
    for /f "tokens=5" %%a in ('netstat -aon ^| findstr /R /C:":8000 .*LISTENING"') do taskkill /f /pid %%a >nul 2>&1
)
netstat -aon | findstr /R /C:":3000 .*LISTENING" >nul 2>&1
if %errorlevel% equ 0 (
    echo [*] Clearing active port 3000 instance...
    for /f "tokens=5" %%a in ('netstat -aon ^| findstr /R /C:":3000 .*LISTENING"') do taskkill /f /pid %%a >nul 2>&1
)
ping 127.0.0.1 -n 2 >nul

:: 7. Launch Backend in a dedicated window using the isolated venv
echo [1/2] Starting Backend Engine on port 8000...
start "AI Research Desk - Backend (FastAPI)" /D "%ROOT_DIR%backend" cmd /k venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

:: 8. Launch Frontend in a dedicated window (bound to loopback)
echo [2/2] Starting Frontend Workspace on port 3000...
start "AI Research Desk - Frontend (Next.js)" /D "%ROOT_DIR%frontend" cmd /k npm run dev -- -H 127.0.0.1

:: 9. Smart readiness probe: wait until Next.js compiles and responds before opening browser
echo.
echo [*] Waiting for server compilation and initialization...
set /a attempts=0

:wait_loop
set /a attempts+=1
curl -s -m 2 http://localhost:3000 >nul 2>&1
if %errorlevel% neq 0 (
    if %attempts% lss 30 (
        ping 127.0.0.1 -n 2 >nul
        goto wait_loop
    )
)

echo [*] Services ready! Opening browser at http://localhost:3000 ...
start http://localhost:3000

echo.
echo ========================================================
echo   AI Research Desk is now running!
echo   - Workspace URL: http://localhost:3000
echo   - Backend API:   http://localhost:8000/api/health (set DEBUG=true in backend/.env for /docs)
echo ========================================================
ping 127.0.0.1 -n 4 >nul
exit
