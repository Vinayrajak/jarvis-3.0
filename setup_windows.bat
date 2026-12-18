@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo   JARVIS 3.0 - Safe Windows 10/11 Setup
echo ============================================================

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.12+ is required. Install Python 3.12 and re-run.
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating local virtual environment (.venv)...
    python -m venv .venv
    if errorlevel 1 exit /b 1
) else (
    echo [1/4] Existing .venv found.
)

echo [2/4] Installing verified Python dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m pip install -e . --no-deps
if errorlevel 1 exit /b 1

echo [3/4] Checking user configuration (%USERPROFILE%\.config\freefall\config.toml)...
if not exist "%USERPROFILE%\.config\freefall" mkdir "%USERPROFILE%\.config\freefall"
if not exist "%USERPROFILE%\.config\freefall\config.toml" (
    copy /Y "config.example.toml" "%USERPROFILE%\.config\freefall\config.toml" >nul
    echo       Created default config.toml (local Ollama + whisper:small).
) else (
    echo       Preserved existing config.toml.
)

echo [4/4] Verifying imports...
".venv\Scripts\python.exe" -m py_compile scripts\jarvis_hub.py scripts\jarvis_mcp_server.py scripts\fast_commands.py scripts\win_vision.py scripts\hinglish_brain.py scripts\research_agent.py
if errorlevel 1 exit /b 1

echo.
echo Setup complete! Next steps:
echo   1. Ensure Ollama is installed and pull a vision model, e.g.:
echo        ollama pull qwen3-vl:4b
echo   2. Launch JARVIS Voice + Web Dashboard:
echo        activate.bat
echo   3. Optional: Configure Claude Desktop using claude_desktop_config.example.json
echo ============================================================
