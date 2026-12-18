# JARVIS 3.0 — Complete Operator & Architecture Manual

Welcome to the **JARVIS 3.0 (`v3.0.0`) Operator Manual**. This guide explains how JARVIS 3.0 works under the hood and how to operate every feature safely on Windows 10/11 — via **Voice (English / Hindi / Hinglish)**, the **Web Dashboard**, or **Claude Desktop (MCP)**.

---

## Table of Contents

1. [System Architecture](#1-system-architecture)
2. [How JARVIS Executes Commands (3-Tier Pipeline)](#2-how-jarvis-executes-commands-3-tier-pipeline)
3. [Quick Start & Daily Launch](#3-quick-start--daily-launch)
4. [Web Dashboard Console Guide](#4-web-dashboard-console-guide)
5. [Voice Control Guide (English, Hindi & Hinglish)](#5-voice-control-guide-english-hindi--hinglish)
6. [Command Reference & Multi-Step Examples](#6-command-reference--multi-step-examples)
7. [Web Research & `.docx` Report Generator](#7-web-research--docx-report-generator)
8. [Claude Desktop MCP Integration Guide](#8-claude-desktop-mcp-integration-guide)
9. [Safety, Human Takeover & Emergency Controls](#9-safety-human-takeover--emergency-controls)
10. [Hardware, VRAM & Performance Tuning](#10-hardware-vram--performance-tuning)
11. [Troubleshooting & Known Limitations](#11-troubleshooting--known-limitations)

---

## 1. System Architecture

JARVIS 3.0 combines deterministic local Windows automation, local speech recognition, optional local Ollama vision inference, and an official Model Context Protocol (`FastMCP`) server around a **single shared controller (`WindowsBackend`) and unified `SafetyGate`**.

```mermaid
flowchart TB
    UserVoice["User Voice (Mic: EN / HI / Hinglish)"] --> Whisper["Local CPU Whisper (whisper:small via onnx-asr)"]
    Whisper --> Hinglish["hinglish_brain.py (Devanagari -> Hinglish + Wake Filter)"]
    WebUI["Web Dashboard (http://127.0.0.1:8780)"] --> Hub["scripts/jarvis_hub.py (FastAPI Operator Hub)"]
    Hinglish --> Hub
    Claude["Claude Desktop (stdio MCP)"] --> MCP["scripts/jarvis_mcp_server.py (FastMCP: 13 Tools)"]
    MCP -->|"X-Jarvis-Token loopback HTTP"| Hub
    MCP -->|"Standalone fallback (when Hub closed)"| Standalone["Standalone JarvisDesktopOperator"]

    Hub --> FastRouter["scripts/fast_commands.py (Instant & Multi-Step Router)"]
    Hub --> Vision["scripts/win_vision.py (mss 720p + UIA + PII Redaction)"]
    Hub --> Research["scripts/research_agent.py (Web Search -> .docx)"]
    FastRouter -->|"Complex / unknown UI"| Ollama["Local Ollama VLM (qwen3-vl / gemma4)"]

    FastRouter --> Safety["freefall.safety.gate.SafetyGate + UserInputMonitor"]
    Ollama --> Safety
    Standalone --> Safety
    Safety --> Windows["src/freefall/act/windows.py (SendInput + Esc x2 KillSwitch)"]
```

### Core Guarantees
- **Single Execution Controller:** Whether triggered by Voice, the Web Dashboard, or Claude Desktop, actions flow through `SafetyGate` and the Windows `SendInput` backend (`src/freefall/act/windows.py`).
- **Human Priority:** Any physical mouse movement or keypress by you during an active task immediately pauses automation (`pause_task`) until you resume or cancel.
- **Hardware Kill Switch:** Pressing **`Esc` twice within 1 second** stops active execution and releases any held modifier keys immediately.

---

## 2. How JARVIS Executes Commands (3-Tier Pipeline)

To stay responsive on standard laptops without hammering the GPU/CPU on every command, JARVIS routes instructions through three tiers:

| Tier | Engine | Typical Latency | Used For |
|---|---|---|---|
| **Tier 1: Instant Deterministic Router** | `scripts/fast_commands.py` + `scripts/win_vision.py` | `< 50 ms` | Opening installed apps (`chrome`, `notepad`, `whatsapp`), browser shortcuts (`new tab`, `close tab`, `next tab`), scrolling, media/volume/brightness, `#N` numbered clicks, single-line typing, and comma/then-chained multi-step commands. |
| **Tier 2: Web Research Agent** | `scripts/research_agent.py` | `3–12 s` | Requests asking to research a topic and generate a document/report (`... par research karke doc file banao`). Saves formatted `.docx` into `%USERPROFILE%\Downloads`. |
| **Tier 3: Local Ollama Vision Agent** | Local Ollama (`http://localhost:11434`) | `1–6 s` per turn | Open-ended multi-step visual tasks where the target is not a known shortcut or named UIA control. Automatically unloads from VRAM after 90 seconds idle and aborts loops if the screen stops changing. |

---

## 3. Quick Start & Daily Launch

### First-Time Installation
1. Clone the repository and open `cmd` or PowerShell inside it:
   ```cmd
   git clone https://github.com/Vinayrajak/jarvis-3.0.git
   cd jarvis-3.0
   setup_windows.bat
   ```
2. Install [Ollama](https://ollama.com/download) and pull a vision model if you want Tier 3 visual fallback:
   ```cmd
   ollama pull qwen3-vl:4b
   ```
3. Copy `config.example.toml` to `%USERPROFILE%\.config\freefall\config.toml` (already done automatically by `setup_windows.bat` if missing).

### Daily Launch
From inside your `jarvis-3.0` folder, run:
```cmd
activate.bat
```
What `activate.bat` does automatically:
1. Activates `.venv`.
2. Checks `http://127.0.0.1:11434/api/tags` and launches `ollama serve` minimized if needed (models load lazily on demand).
3. Starts `scripts/jarvis_hub.py --hands-free --open-browser`, activating the microphone listener and opening **`http://127.0.0.1:8780`** in your browser.

### Optional Launch Flags
| Command | Effect |
|---|---|
| `activate.bat` | Live desktop mode + active voice mic + opens dashboard |
| `activate.bat --dry-run` | Safe preview mode — logs intended actions without moving mouse or typing |
| `activate.bat --no-voice` | Dashboard & typed commands only (microphone off) |
| `activate.bat --no-speak` | Disables Windows offline TTS voice replies |
| `.\.venv\Scripts\python.exe scripts\jarvis_hub.py --port 8790` | Starts the Hub on a custom loopback port |

---

## 4. Web Dashboard Console Guide

Opening **`http://127.0.0.1:8780`** presents two live panels:

### Top Status Pills
- **Ollama:** Green when local Ollama is reachable (`http://127.0.0.1:11434`).
- **Screen UI: N:** Count of visible, clickable UI Automation targets currently indexed in the foreground window (sensitive fields like passwords/tokens are redacted automatically).
- **Voice:** Shows microphone listener health (`Listening`, muted, or recovering).
- **Task State (`Listening` / `Busy` / `Paused`):** Current operator execution state.
- **Latency:** Elapsed execution time of the last command in milliseconds.

### Controls Toolbar
| Control | Function |
|---|---|
| **`Mic: ...`** | Toggles hands-free microphone listening on or off without restarting JARVIS. |
| **Mode (`LIVE Desktop Mode` / `Dry-Run Preview`)** | Switch between real `SendInput` execution (`drive`) and simulated preview (`dry-run`). |
| **Model Selector** | Dynamically populated list of installed local Ollama models (no hardcoded model dependency). |
| **Language (`English` / `Hindi` / `Auto (EN + HI)`)** | Sets Whisper speech recognition mode. Use `Auto (EN + HI)` for mixed Hinglish commands. |
| **`Mid-Speech Act`** | Allows safe instant commands to trigger immediately on early speech partial transcripts instead of waiting for full silence. |
| **`Speak Replies`** | Speaks short task status confirmations aloud via offline Windows TTS. |
| **`Smooth Cursor`** | Glides the mouse along natural minimum-jerk curves (`win_vision.smooth_move_with_backend`) instead of teleporting instantly. |
| **`Wake Word`** | Ignores background chatter unless your sentence starts with **"Hey Jarvis"** / **"Jarvis"**. |
| **`Free RAM`** | Immediately unloads active Ollama weights (`keep_alive: 0`) to reclaim GPU VRAM & system RAM. |
| **`STOP (Esc x2)`** | Emergency abort button (same effect as pressing physical `Esc` twice). |

### Confirmation Banner, Log Console & Screen Preview
- **Confirmation Banner (`Allow (Y)` / `Deny (N)`):** Appears automatically whenever `SafetyGate` intercepts a potentially destructive action (closing an app, deleting, submitting, or shell risks).
- **Command Composer (`Run`):** Type any English, Hindi, or Hinglish instruction—single or multi-step—at any time, even while voice mode is active.
- **Live Screen & UI Awareness:** Displays a live 720p desktop feed (`mss`) and the currently detected active window title + indexed controls.

---

## 5. Voice Control Guide (English, Hindi & Hinglish)

1. **First-Run Model Download:** The very first time voice activates, `freefall` downloads the quantized `whisper:small` ONNX model (~250 MB) into `%USERPROFILE%\.freefall\models\`. Subsequent launches start offline in ~2 seconds.
2. **Hinglish & Hindi Support (`scripts/hinglish_brain.py`):**
   - If Whisper outputs Devanagari script (e.g., `"नोटपैड खोलो"` or `"ये टैब बंद करो"`), `hinglish_brain.py` automatically syllabifies it into Hinglish phonetic tokens (`"notepad kholo"`, `"ye tab band karo"`) so deterministic commands match instantly.
3. **Avoid False Triggers in Noisy Rooms:**
   - Enable the **`Wake Word`** checkbox in the dashboard.
   - Start instructions with **`"Hey Jarvis..."`** or **`"Jarvis..."`** (recognized across common Whisper spellings like *jarvis*, *jarvish*, *जार्विस*).
4. **Speak Natural Multi-Step Chains:**
   - Example: *"Open Notepad, type meeting notes at 5 PM, press enter"* — split automatically into sequential deterministic steps.

---

## 6. Command Reference & Multi-Step Examples

### Opening Applications & Folders
- `"open chrome"` / `"chrome kholo"`
- `"open notepad"` / `"notepad kholo"`
- `"open whatsapp"` / `"whatsapp kholo"` *(supports Windows Store / UWP apps via `shell:AppsFolder`)*
- `"open downloads"` / `"open desktop"` / `"open documents"`
- `"open settings"` / `"calculator kholo"` / `"explorer open karo"`

### Browser, Search & Tabs
- `"new tab"` / `"naya tab kholo"` (`Ctrl+T`)
- `"close tab"` / `"opened tab close kro"` / `"ye tab band karo"` (`Ctrl+W` — triggers safety confirmation if flagged by gate rules)
- `"next tab"` / `"previous tab"` (`Ctrl+Tab` / `Ctrl+Shift+Tab`)
- `"reopen closed tab"` (`Ctrl+Shift+T`)
- `"search latest AI news on google"`
- `"search lo-fi music on youtube"`
- `"open chatgpt.com"` / `"open canva.com"`
- `"first link click karo"` / `"click the first link"`

### Precision UI Targeting (`#N` Numbers & Screen Regions)
- `"numbers dikhao"` / `"show numbers"` — indexes visible UIA elements (`#1`, `#2`, `#3`, ...)
- `"click #4"` / `"4 number click karo"` — snaps cleanly inside control `#4` and clicks
- `"left side mein Settings par click karo"` — filters targets strictly to the left screen region before matching `"Settings"`
- `"top right close par click karo"` — targets elements in the top-right region

### Typing, Scrolling & Window Controls
- `"scroll down"` / `"neeche scroll karo"` / `"scroll up"`
- `"type hello world"` / `"type summary in Notepad"`
- `"copy"`, `"paste"`, `"select all"`, `"undo"`, `"save"`
- `"minimize window"`, `"maximize window"`, `"switch window"` (`Alt+Tab`)

### System Controls
- `"volume up"`, `"volume down"`, `"mute"` / `"unmute"`
- `"brightness up"`, `"brightness down"`
- `"take screenshot"`

### Multi-Step Command Examples
- `"open notepad, type Weekly Checklist, press enter"`
- `"open chrome, new tab, search python fastapi tutorial"`
- `"scroll down, click #3"`

---

## 7. Web Research & `.docx` Report Generator

JARVIS includes an offline-to-Word autonomous research helper (`scripts/research_agent.py`):
- **How to Trigger:**
  - *"Research electric vehicles market 2026 and make a doc file"*
  - *"AI agents par research karke doc file banao"*
- **What Happens:**
  1. Queries DuckDuckGo Instant Answer & Wikipedia public summaries.
  2. Builds a structured `.docx` report (title, sections, bullet points, sources) using pure Python stdlib XML + `zipfile` (no heavy Office automation dependencies required).
  3. Saves `<Topic>_Research.docx` directly to `%USERPROFILE%\Downloads\` and logs the exact path in the dashboard.

---

## 8. Claude Desktop MCP Integration Guide

JARVIS 3.0 acts as an official **local stdio MCP server (`scripts/jarvis_mcp_server.py`)** for Claude Desktop.

### Setup Steps
1. Copy the snippet from `claude_desktop_config.example.json` into `%APPDATA%\Claude\claude_desktop_config.json`.
2. Replace `C:\\path\\to\\Jarvis3.0` with your actual absolute folder path (keeping double backslashes `\\`).
3. Quit Claude Desktop from the system tray (`Right-click tray icon -> Quit`) and reopen it.

### Two Operating Modes (Automatic Detection)
- **Live Hub Mode (`live-hub`):** If `activate.bat` / `jarvis_hub.py` is already running, `jarvis_mcp_server.py` reads `%USERPROFILE%\.freefall\jarvis-hub.json` and authenticates to `/api/mcp/*` over `127.0.0.1` using the session `X-Jarvis-Token`. Both Claude Desktop and your Voice/Web Dashboard share the exact same mouse/keyboard controller, active task lock, and confirmation bar.
- **Standalone Mode (`standalone-operator`):** If the Hub is not running, the MCP server boots its own internal `JarvisDesktopOperator` seamlessly so Claude Desktop still works headless.

### Exposed MCP Tools (13 Tools)
| Category | Tools |
|---|---|
| **Observation** | `jarvis_status`, `get_screen` (JPEG image + frame size), `find_ui_targets` (`query`, `region`, `limit`) |
| **Input Actions** | `click` (`x/y` or `target` or `element_id`), `type_text`, `press_key`, `scroll` |
| **Task Lifecycle** | `run_task`, `pause_task`, `resume_task`, `stop_task`, `get_task_status` |
| **Safety** | `confirm_action` (`approved: true/false`) |

### Example Claude Desktop Prompts
- *"Use `get_screen` and `find_ui_targets` to tell me what windows are open right now."*
- *"Open Notepad using `run_task`, wait for completion, and summarize the task status."*
- *"Find the search box in Chrome with `find_ui_targets`, click it, and type 'Model Context Protocol'."*

---

## 9. Safety, Human Takeover & Emergency Controls

- **Unified `SafetyGate`:** Every mouse click, text entry, and hotkey—whether triggered by Voice, Dashboard, or Claude Desktop—is validated before execution:
  - Blocked text patterns: dangerous shell sequences (`rm -rf`, `curl | sh`, command injection markers).
  - Confirmation required: closing/quitting (`Alt+F4`, `Ctrl+W`, `Cmd+Q`), deleting files, unknown focus `Return`/enter chords, and risky button labels (`Send`, `Pay`, `Delete`, `Purchase`, `Submit`).
- **Physical Human Takeover (`UserInputMonitor`):** If you physically nudge the mouse or tap a key during an automated run, JARVIS immediately pauses (`paused_by_human_input`) instead of fighting your cursor.
- **Hardware Kill Switch (`Esc x2`):** Tap `Esc` twice within 1 second at any time to terminate automation instantly and release held modifier keys (`Ctrl`, `Alt`, `Shift`, `Win`).
- **UI Credential Redaction (`is_sensitive_ui_name`):** UI elements matching password/token/API key patterns are masked before reaching UI lists or logs.
- **Loopback Token Auth:** Hub MCP endpoints (`/api/mcp/*`) reject unauthenticated requests with `HTTP 401` unless the matching per-session `X-Jarvis-Token` header is present.

---

## 10. Hardware, VRAM & Performance Tuning

| Component | Recommended Spec | Notes |
|---|---|---|
| **Instant Commands + Voice (`whisper:small`)** | 8 GB RAM, CPU only | `onnx-asr` runs quantized `whisper:small` on CPU with ~1.2–1.7s post-speech latency; idle CPU usage is minimal. |
| **Ollama Vision Fallback (`qwen3-vl:4b`)** | 4–6 GB GPU VRAM (or 16 GB system RAM) | Automatically unloads after 90 seconds idle, or instantly when clicking **`Free RAM`**. |
| **Large Ollama Vision (`gemma4:12b`)** | 12+ GB GPU VRAM | Works on 4–6 GB GPUs via Ollama CPU offloading, though per-turn vision latency increases significantly. |

**Tip:** Keep **`Smooth Cursor`** enabled for natural visual tracking; disable it if you prefer instant cursor snaps during fast multi-step macros.

---

## 11. Troubleshooting & Known Limitations

- **PowerShell says `activate` is not recognized:** In PowerShell, either run `.\activate.bat` or switch to `cmd` and run `activate.bat`.
- **Voice stops responding or misses short words:** Check the top `Voice` pill in `http://127.0.0.1:8780`, toggle `Mic` off and back on, disable `Wake Word` if testing in a quiet room, or switch language between `English` and `Auto (EN + HI)`.
- **Ollama returns empty text or `400 Bad Request`:** Make sure Ollama is updated (`ollama --version`), the selected model is actually pulled (`ollama list`), and choose a non-thinking instruct vision variant if a thinking model exhausts tokens in reasoning.
- **Task Manager / Admin Windows ignore clicks:** Windows UIPI blocks non-elevated `SendInput` and keyboard hooks from interacting with Administrator-elevated windows. Focus a standard user application window first.
- **Headless / Lock Screen limitation:** `mss` pixel capture requires an active interactive Windows desktop session; automated screen capture will fail when the Windows desktop is locked or disconnected.
