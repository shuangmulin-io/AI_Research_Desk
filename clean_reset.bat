@echo off
title AI Research Desk - Clean Reset Tool
echo ========================================================
echo       AI Research Desk - Clean & Reset Utility
echo ========================================================
echo.
echo This tool will reset the application to a clean state:
echo  - Stop any running backend and frontend processes
echo  - Clear SQLite database and uploaded documents (backend\data)
echo  - Reset backend .env configuration
echo  - Clear Next.js build cache (frontend\.next)
echo.
set /p CONFIRM="Are you sure you want to reset everything? (Y/N): "
if /i "%CONFIRM%" neq "Y" (
    echo Reset cancelled.
    pause
    exit /b
)

echo.
echo [1/4] Terminating running servers on ports 8000 and 3000...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8000" ^| findstr "LISTENING"') do taskkill /f /pid %%a >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":3000" ^| findstr "LISTENING"') do taskkill /f /pid %%a >nul 2>&1

echo [2/4] Wiping database and uploaded files...
if exist "%~dp0backend\data" (
    rd /s /q "%~dp0backend\data" >nul 2>&1
)
mkdir "%~dp0backend\data\uploads" >nul 2>&1

echo [3/4] Resetting environment configuration...
if exist "%~dp0backend\.env" (
    del /f /q "%~dp0backend\.env" >nul 2>&1
)
copy "%~dp0backend\.env.example" "%~dp0backend\.env" >nul 2>&1

echo [4/4] Clearing Next.js build cache...
if exist "%~dp0frontend\.next" (
    rd /s /q "%~dp0frontend\.next" >nul 2>&1
)

echo.
echo ========================================================
echo   Reset Complete! The app is now in a 100%% fresh state.
echo   You can now double-click 'start.bat' to test first launch.
echo ========================================================
pause
