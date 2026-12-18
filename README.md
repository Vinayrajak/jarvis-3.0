# JARVIS 3.0 — Windows AI Desktop Operator & Claude Desktop MCP Server

**JARVIS 3.0** (`v3.0.0`) is a local-first Windows 10/11 AI desktop operator combining instant English, Hindi, and Hinglish voice control, Windows UI Automation, smooth mouse/keyboard execution, local Ollama vision fallback, and official **Model Context Protocol (MCP)** integration for **Claude Desktop**.

Built cleanly on top of the MIT-licensed [`walidboulanouar/freefall`](https://github.com/walidboulanouar/freefall) core engine (`src/freefall/`, `v0.2.0`) with selected Windows interaction patterns adapted from [`AryaBandhu/jiwa`](https://github.com/AryaBandhu/jiwa) (MIT). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for full license attributions.

> **New here?** Read the complete step-by-step **[Operator & Architecture Manual](docs/USER_MANUAL.md)** for dashboard walkthroughs, English/Hindi/Hinglish voice workflows, research `.docx` generation, safety controls, and Claude Desktop examples. See [RELEASE_NOTES.md](RELEASE_NOTES.md) for `v3.0.0` details.

---

## Key Capabilities

- **Claude Desktop MCP Server (`scripts/jarvis_mcp_server.py`):** Exposes 13 structured tools over local Windows `stdio`, bridging seamlessly to a live JARVIS Hub (sharing one controller and safety gate) or running standalone headless.
- **English, Hindi & Hinglish Voice Control (`scripts/hinglish_brain.py`, `scripts/fast_commands.py`):** Local CPU `whisper:small` (`onnx-asr`) + Devanagari-to-Hinglish transliteration, optional `"Hey Jarvis"` wake-word mode, and instant multi-step command chaining.
- **Windows Screen & UI Automation (`scripts/win_vision.py`):** Captures 720p screenshots (`mss`) and live `uiautomation` element trees (`#1`, `#2`, ...) with PII/credential redaction (`is_sensitive_ui_name`), off-center click snapping (`aim_ui_snap`), smooth minimum-jerk cursor curves (`build_human_path`), Start Menu shortcuts, and UWP Store apps (`shell:AppsFolder`).
- **Local Vision Fallback (`Ollama`):** Streams multi-turn actions from local Ollama vision models (`qwen3-vl:4b`, `gemma4:12b`, or any local model) with automatic 90s unload and an unchanged-screen anti-loop guard.
- **Web Research -> `.docx` Reports (`scripts/research_agent.py`):** Gathers Wikipedia/DuckDuckGo findings and writes formatted `.docx` documents directly to `Downloads`.
- **Shared Safety & Human Control (`Freefall SafetyGate` + `UserInputMonitor`):** Enforces shell-command deny rules, destructive chord/target confirmations (`Alt+F4`, `Delete`, `Send`, `Pay`), instant pause on human mouse/keyboard takeover, and hardware **`Esc` twice** emergency kill switch.

---

## Repository Structure

```text
Jarvis3.0/
├── activate.bat                       # Launch JARVIS Voice + Web Dashboard (http://127.0.0.1:8780)
├── setup_windows.bat                  # Idempotent Windows .venv setup & config initializer
├── requirements.txt                   # Verified Windows Python dependencies
├── pyproject.toml                     # Freefall 0.2.0 package metadata & dependency pins
├── config.example.toml                # Sanitized runtime config template
├── claude_desktop_config.example.json # Claude Desktop stdio MCP config template
├── .env.example                       # Optional API key env var template (local Ollama needs no keys)
├── RELEASE_NOTES.md                   # v3.0.0 release summary
├── THIRD_PARTY_NOTICES.md             # Freefall & Jiwa MIT attributions
├── SECURITY.md                        # Security & disclosure guarantees
├── scripts/
│   ├── jarvis_hub.py                  # Main Windows operator hub, voice loop, SafetyGate & dashboard
│   ├── jarvis_mcp_server.py           # Official FastMCP stdio server for Claude Desktop
│   ├── fast_commands.py               # Instant EN/HI/Hinglish single & multi-step command router
│   ├── hinglish_brain.py              # Devanagari->Hinglish syllabifier, wake filter & #N parser
│   ├── win_vision.py                  # UIA capture, PII guard, UWP apps, aim_ui_snap, smooth cursor
│   └── research_agent.py              # Autonomous web research & stdlib .docx generator
├── src/freefall/                      # Core Freefall 0.2.0 engine (act, audio, safety, mcp, providers)
├── tests/                             # Core pytest suite
└── docs/
    └── USER_MANUAL.md                 # Complete operator & architecture manual
```

---

## Hardware & Software Requirements

- **OS:** Windows 10 or Windows 11 (64-bit)
- **Python:** Python 3.12 (recommended for `onnx-asr` + `onnxruntime` wheels)
- **RAM / GPU:**
  - Instant commands + voice + MCP require ~1–2 GB RAM (`whisper:small` runs on CPU).
  - Local Ollama vision models: `4–6 GB VRAM` recommended (e.g., `qwen3-vl:2b-instruct` or `qwen3-vl:4b`; larger `12B` models require >8 GB VRAM or spill to system RAM).
- **Optional:** [Ollama](https://ollama.com/) for local vision reasoning; [Claude Desktop](https://claude.ai/download) for MCP control.

---

## Installation (Windows 10/11)

### Option A — Automated Setup
1. Clone this repository:
   ```cmd
   git clone https://github.com/Vinayrajak/jarvis-3.0.git Jarvis3.0
   cd Jarvis3.0
   ```
2. Run the safe setup script (creates `.venv`, installs `requirements.txt`, installs editable package, and copies `config.example.toml` if no config exists):
   ```cmd
   setup_windows.bat
   ```

### Option B — Manual Python Virtual Environment Setup
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
```
Copy `config.example.toml` to `%USERPROFILE%\.config\freefall\config.toml` (never place keys inside `config.toml`; use environment variables listed in `.env.example` if enabling optional cloud providers).

---

## Ollama Installation & Model Configuration

1. Install Ollama for Windows from https://ollama.com/download.
2. Pull a local vision model that fits your GPU VRAM:
   ```cmd
   ollama pull qwen3-vl:4b
   ```
   *(For tighter 4–6 GB VRAM budgets or faster non-thinking turns, a compact instruct VLM such as `qwen3-vl:2b-instruct` is recommended if available in your Ollama registry.)*
3. Update `%USERPROFILE%\.config\freefall\config.toml`:
   ```toml
   provider = "ollama:qwen3-vl:4b"
   decider = "local"
   stt = "whisper:small"
   stt_language = "auto"
   ```
4. Verify Ollama is running on `http://localhost:11434`.

---

## Running JARVIS Standalone

Start the voice operator + web dashboard:
```cmd
cd /d C:\path\to\Jarvis3.0
activate.bat
```
- **Web Dashboard:** Opens automatically at `http://127.0.0.1:8780` (live screen preview, command input, model selector, `Smooth Cursor` & `Wake Word` toggles, confirmation modal, and `STOP`).
- **Safe Preview (`dry-run`):** `activate.bat --dry-run` simulates actions without moving the mouse or typing.
- **Emergency Stop:** Press **`Esc` twice** within 1 second anywhere on the desktop, click **`STOP`** in the dashboard, or say `"stop"`.

---

## Claude Desktop MCP Setup

1. Open `%APPDATA%\Claude\claude_desktop_config.json` (create it if it does not exist).
2. Add the configuration from `claude_desktop_config.example.json`, replacing `C:\\path\\to\\Jarvis3.0` with your actual absolute folder path:
   ```json
   {
     "mcpServers": {
       "jarvis-3-0": {
         "command": "C:\\path\\to\\Jarvis3.0\\.venv\\Scripts\\python.exe",
         "args": [
           "C:\\path\\to\\Jarvis3.0\\scripts\\jarvis_mcp_server.py"
         ],
         "env": {
           "PYTHONUNBUFFERED": "1"
         }
       }
     }
   }
   ```
3. *(Optional)* Start `activate.bat` first if you want Claude Desktop and the JARVIS voice/web dashboard to share the live Hub; otherwise `jarvis_mcp_server.py` runs standalone headless on demand.
4. Restart **Claude Desktop** completely from the system tray.

---

## Complete MCP Tool Reference

| Tool | Key Arguments | Description |
|---|---|---|
| `jarvis_status` | *(none)* | Returns backend mode (`live-hub` / `standalone-operator`), `drive`/`dry-run` mode, busy/paused state, active window, UI count, Ollama model, SafetyGate flag, and pending confirmations. |
| `get_screen` | `include_ui: bool = False` | Captures current Windows screenshot (`ImageContent` JPEG) + frame dimensions and optional UIA target list. |
| `find_ui_targets` | `query`, `region` (`left`/`right`/`top`/`bottom`), `limit` | Walks active window UI Automation elements (PII-redacted) returning `#id`, role, name, and frame coordinates. |
| `click` | `x`, `y`, `target`, `element_id`, `button`, `double`, `confirm_approved` | Snaps to UI target (`aim_ui_snap`), runs `SafetyGate`, and clicks smoothly via `WindowsBackend`. |
| `type_text` | `text`, `target`, `element_id`, `press_enter`, `confirm_approved` | Optionally focuses target and injects Unicode text after `SafetyGate` shell/focus/newline validation. |
| `press_key` | `keys`, `confirm_approved` | Sends key or chord (`control+l`, `alt+f4`, `return`); close/delete/send chords require confirmation. |
| `scroll` | `dy`, `dx`, `x`, `y` | Scrolls vertically/horizontally (`dy > 0` scrolls down). |
| `run_task` | `instruction`, `wait_for_completion`, `timeout_s` | Dispatches an English/Hindi/Hinglish task via fast router + vision agent; returns `task_id` and streams progress if waiting. |
| `pause_task` | `reason` | Pauses active execution cleanly without cancelling task state. |
| `resume_task` | *(none)* | Resumes a paused task (manual pause or human mouse/keyboard takeover). |
| `stop_task` | *(none)* | Triggers `KillSwitch`, releases held inputs, and cancels the active task. |
| `get_task_status` | `task_id` | Inspects task status (`running`, `paused`, `completed`, `stopped`, `error`, `denied`), steps, and latency. |
| `confirm_action` | `approved: bool` | Approves or denies a pending `SafetyGate` confirmation prompt. |

---

## Voice, Computer-Use & Safety Guide

- **Supported Commands (Instant Router):**
  - **Apps & Store Apps:** `"open chrome"`, `"notepad kholo"`, `"open whatsapp"`, `"open downloads"`
  - **Browser & Tabs:** `"new tab"`, `"close tab"` / `"ye tab band karo"`, `"next tab"`, `"first link click karo"`, `"search <topic> on youtube"`
  - **UI Elements & Numbers:** `"numbers dikhao"`, `"click #4"`, `"left side mein Settings par click karo"`, `"type hello in Notepad"`
  - **System & Research:** `"volume up"`, `"mute"`, `"brightness down"`, `"screenshot"`, `"AI trends par research karke doc file banao"`
- **Human Takeover & Safety:**
  - Any physical human mouse movement or keypress (except `Esc` reserved for `Esc x2` stop) automatically triggers `pause_task` during an active task.
  - All MCP and native actions pass through `freefall.safety.gate.SafetyGate`.
  - Loopback MCP bridge endpoints (`/api/mcp/*`) require a per-launch random `X-Jarvis-Token` written to `%USERPROFILE%\.freefall\jarvis-hub.json`.

---

## Troubleshooting

- **First voice utterance downloads Whisper model:** On first use of `whisper:small`, `freefall` downloads the quantized ONNX speech files (~250 MB) into `%USERPROFILE%\.freefall\models\`.
- **`Missing local model` or empty Ollama response:** Ensure Ollama is running (`ollama serve`) and the configured model is pulled. Note that thinking-enabled `qwen3-vl:4b` GGUF variants can spend `num_predict` tokens in internal reasoning; choose a non-thinking instruct variant if available.
- **Claude Desktop does not see tools:** Check both paths in `%APPDATA%\Claude\claude_desktop_config.json` point to your existing `.venv\Scripts\python.exe` and `scripts\jarvis_mcp_server.py`, and restart Claude Desktop from the system tray.
- **Action blocked on Task Manager / Admin windows:** Windows UIPI prevents non-elevated `SendInput` and global hooks from injecting into Administrator-elevated windows. Focus a standard user window first.

---

## Known Limitations

- `whisper:small` runs on CPU (~1.2–1.7s post-speech latency for freeform English/Hindi dictation).
- Headless/Windows Session 0 terminals cannot capture desktop pixels (`mss` `BitBlt`) or live foreground UIA trees; run from an interactive logged-in Windows desktop session.
- Browser control currently relies on OS app launching, shortcuts, and UI Automation (no Playwright DOM driver bundled by default).
- Cross-run dashboard logs are in-memory unless extended via `freefall.tasks.TaskStore`.
