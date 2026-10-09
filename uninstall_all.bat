@echo off
title AI Research Desk - Full Uninstall Utility
echo ========================================================
echo       AI Research Desk - Full Clean Uninstall
echo ========================================================
echo.
echo This tool will completely remove all dependencies and data:
echo  [1] Stop running servers on ports 8000 and 3000
echo  [2] Delete isolated Python environment (backend\venv)
echo  [3] Delete frontend node_modules (frontend\node_modules)
echo  [4] Delete SQLite database and uploaded documents (backend\data)
echo  [5] Delete Next.js build cache (frontend\.next)
echo  [6] Reset backend\.env to factory defaults
echo.
set /p CONFIRM="Are you sure you want to perform a 100%% complete uninstall? (Y/N): "
if /i "%CONFIRM%" neq "Y" (
    echo Uninstall cancelled.
    pause
    exit /b
)

echo.
echo [1/6] Stopping running processes...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8000" ^| findstr "LISTENING"') do taskkill /f /pid %%a >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":3000" ^| findstr "LISTENING"') do taskkill /f /pid %%a >nul 2>&1

echo [2/6] Deleting backend Python virtual environment (backend\venv)...
if exist "%~dp0backend\venv" (
    rd /s /q "%~dp0backend\venv" >nul 2>&1
)

echo [3/6] Deleting frontend\node_modules...
if exist "%~dp0frontend\node_modules" (
    rd /s /q "%~dp0frontend\node_modules" >nul 2>&1
)

echo [4/6] Wiping database and uploaded documents...
if exist "%~dp0backend\data" (
    rd /s /q "%~dp0backend\data" >nul 2>&1
)

echo [5/6] Clearing frontend build cache...
if exist "%~dp0frontend\.next" (
    rd /s /q "%~dp0frontend\.next" >nul 2>&1
)

echo [6/6] Resetting .env configuration...
if exist "%~dp0backend\.env" (
    del /f /q "%~dp0backend\.env" >nul 2>&1
)

echo.
echo ========================================================
echo   Full Uninstall Complete!
echo   All packages, caches, databases, and environments
echo   have been completely removed from your system.
echo ========================================================
pause
