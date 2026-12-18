@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo   JARVIS 3.0 / FREEFALL - Lightweight Voice ^& Desktop Hub
echo ============================================================

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found in %cd%.
    exit /b 1
)

call ".venv\Scripts\activate.bat"

REM 1. Ensure Ollama is reachable (loaded lazily on demand to keep RAM/VRAM free)
curl -s --max-time 2 http://127.0.0.1:11434/api/tags >nul 2>&1
if errorlevel 1 (
    echo [1/2] Starting lightweight Ollama background service...
    where ollama >nul 2>&1
    if not errorlevel 1 start /min "Ollama" ollama serve
    timeout /t 2 /nobreak >nul
) else (
    echo [1/2] Ollama service ready - on-demand load.
)

REM 2. Start Single-Process Voice + Web Dashboard Hub (no extra background brain process)
echo [2/2] Starting Voice Assistant ^& Web Dashboard at http://127.0.0.1:8780 ...
echo.
echo   - Voice Assistant : ACTIVE (English + Hindi Whisper auto)
echo   - Typed Dashboard : http://127.0.0.1:8780
echo   - Emergency Stop  : Press ESC twice, click STOP in dashboard, or Ctrl+C here
echo ============================================================
echo.

"%cd%\.venv\Scripts\python.exe" "%cd%\scripts\jarvis_hub.py" --hands-free --open-browser %*
