# Release Notes — JARVIS 3.0 (`v3.0.0`)

**Release Date:** 2026-12-18  
**Core Engine:** Built on `freefall==0.2.0` (`src/freefall/`) with custom Windows 10/11 Operator (`scripts/`) and MCP integration.

## Highlights

### 1. Windows 10/11 AI Desktop Operator (`scripts/jarvis_hub.py`)
- Single-process asyncio operator serving a local web dashboard at `http://127.0.0.1:8780`.
- Sub-second deterministic execution (`scripts/fast_commands.py`) supporting single-step and multi-step chains across apps, browser tabs, drives/folders, UI Automation elements, and system controls.
- Background `mss` screen observation + `uiautomation` live control tree (`scripts/win_vision.py`) with sensitive-label PII redaction, Start Menu + UWP Store app discovery (`shell:AppsFolder`), off-center target snapping (`aim_ui_snap`), and smooth minimum-jerk cursor trajectories (`build_human_path`).
- Autonomous web research & OOXML Microsoft Word (`.docx`) report generation (`scripts/research_agent.py`).

### 2. Bilingual English / Hindi / Hinglish Voice Engine
- Always-on 16 kHz `sounddevice` capture with adaptive `EnergyVAD`, `_has_real_speech` silence-stall prevention, `EarlyTranscriber`, and local CPU `whisper:small` (`onnx-asr`).
- Devanagari-to-Hinglish syllabifier & command matcher (`scripts/hinglish_brain.py`), optional `"Hey Jarvis"` wake gating, and `#N` numbered control commands.

### 3. Official Claude Desktop MCP Integration (`scripts/jarvis_mcp_server.py`)
- Official `mcp==1.30.0` `FastMCP` server using local Windows `stdio` transport.
- Automatically bridges to a running JARVIS Hub over authenticated loopback (`X-Jarvis-Token` + `~/.freefall/jarvis-hub.json`), or runs standalone headless without duplicating controllers.
- Exposes 13 verified tools (`jarvis_status`, `get_screen`, `find_ui_targets`, `click`, `type_text`, `press_key`, `scroll`, `run_task`, `pause_task`, `resume_task`, `stop_task`, `get_task_status`, `confirm_action`) with `SafetyGate` enforcement, human takeover pause (`UserInputMonitor`), and `Esc x2` emergency stop.
