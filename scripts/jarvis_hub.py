"""Always-on Windows 11 Desktop Operator (Single-Shot Vision + Live UI Elements + Zero-Backlog Voice).

Features:
- Continuous background screen capture (mss) + Windows UI Automation element indexing
- Always knows the active window, open windows, and clickable/editable UI controls
- Instant sub-second execution for app launches, window switching, UI clicks, typing,
  shortcuts, scrolling, and browser navigation
- Single-shot structured JSON vision planner via local Ollama (never loops 5-10x on a task)
- Zero-backlog sounddevice microphone loop with callback-level mute during transcription
  and execution, plus 5s duplicate-command protection
- Local browser dashboard at http://127.0.0.1:8780
"""

from __future__ import annotations

import argparse
import asyncio
import base64
from collections import deque
from contextlib import asynccontextmanager
import ctypes
from ctypes import wintypes
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import subprocess
import sys
import time
import uuid
import webbrowser
import winsound
from typing import Any

import httpx
import mss
from PIL import Image
import sounddevice as sd
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route
import uvicorn
import websockets

from freefall.act.backend import make_input_backend
from freefall.act.executor import Executor
from freefall.act.interrupt import UserInputMonitor
from freefall.audio import make_stt
from freefall.audio.early import EarlyTranscriber
from freefall.audio.utterance import clean_transcript, heard_speech
from freefall.audio.vad import EnergyVAD, rms_dbfs
from freefall.clock import SessionClock
from freefall.commands import Command, LineParser, parse_line
from freefall.config import load_config
from freefall.decide.local import LocalDecider
from freefall.safety import KillSwitch, SafetyGate
from freefall.types import Frame

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fast_commands import (  # noqa: E402
    FastPlan,
    match_fast_plan,
    match_multi_step_fast_plan,
    strip_executed_prefix,
)
from hinglish_brain import (  # noqa: E402
    strip_wake_prefix,
    transliterate_devanagari_to_hinglish,
)
from research_agent import create_research_doc  # noqa: E402
from win_vision import (  # noqa: E402
    COMMON_APP_ALIASES,
    USER_FOLDERS,
    WEB_APP_FALLBACKS,
    ScreenContext,
    aim_ui_snap,
    capture_foreground_ui,
    find_best_ui_element,
    find_local_file,
    focus_window_matching,
    index_start_menu_apps,
    index_uwp_apps,
    list_open_windows,
    lookup_app_path,
    run_system_action,
    smooth_move_with_backend,
)


ROOT_DIR = Path(__file__).resolve().parent.parent
MEDIA_HEADER = struct.Struct(">BdI")

_SENSITIVE_KEYWORDS = (
    "delete file",
    "remove file",
    "format ",
    "send email",
    "send message",
    "pay ",
    "purchase",
    "checkout",
    "transfer money",
    "uninstall",
    "regedit",
    "diskpart",
)


DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Freefall / JARVIS Live Operator</title>
  <style>
    :root {
      --bg: #06090f;
      --panel: #0c121d;
      --elev: #121b2b;
      --border: rgba(0, 229, 255, 0.22);
      --cyan: #00e5ff;
      --text: #eaf4ff;
      --muted: #8ea3bd;
      --ok: #16e08b;
      --warn: #ffb020;
      --danger: #ff4757;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: radial-gradient(circle at 20% 0%, #0d1a2e, var(--bg) 60%);
      color: var(--text);
      font-family: "Segoe UI", system-ui, sans-serif;
      height: 100vh;
      display: grid;
      grid-template-rows: 60px 1fr;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 20px;
      border-bottom: 1px solid var(--border);
      background: rgba(10, 15, 24, 0.94);
    }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; letter-spacing: 0.08em; }
    .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--muted); display: inline-block; }
    .dot.ok { background: var(--ok); box-shadow: 0 0 8px var(--ok); }
    .dot.warn { background: var(--warn); box-shadow: 0 0 8px var(--warn); }
    .dot.err { background: var(--danger); box-shadow: 0 0 8px var(--danger); }
    .pills { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; font-size: 12px; }
    .pill {
      display: inline-flex; align-items: center; gap: 6px;
      padding: 5px 10px; border-radius: 999px;
      background: var(--elev); border: 1px solid var(--border);
    }
    main {
      display: grid;
      grid-template-columns: 1.25fr 0.95fr;
      gap: 14px;
      padding: 14px;
      min-height: 0;
    }
    @media (max-width: 980px) { main { grid-template-columns: 1fr; } }
    .panel {
      background: rgba(12, 18, 29, 0.92);
      border: 1px solid var(--border);
      border-radius: 12px;
      display: flex;
      flex-direction: column;
      min-height: 0;
      overflow: hidden;
    }
    .panel-head {
      padding: 10px 14px;
      border-bottom: 1px solid var(--border);
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--cyan);
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
    }
    .controls {
      padding: 10px 14px;
      border-bottom: 1px solid var(--border);
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      background: rgba(18, 27, 43, 0.55);
    }
    .btn {
      border: 1px solid var(--border);
      background: var(--elev);
      color: var(--text);
      padding: 6px 11px;
      border-radius: 8px;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
    }
    .btn:hover:not(:disabled) { border-color: var(--cyan); background: rgba(0, 229, 255, 0.14); }
    .btn:disabled { opacity: 0.45; cursor: not-allowed; }
    .btn-primary { background: linear-gradient(135deg, rgba(0,229,255,0.24), rgba(45,125,255,0.3)); border-color: var(--cyan); }
    .btn-danger { background: rgba(255,71,87,0.18); border-color: var(--danger); color: #ff9ba3; }
    .btn-ok { background: rgba(22,224,139,0.18); border-color: var(--ok); color: #8ff5c6; }
    .composer {
      padding: 12px 14px;
      border-top: 1px solid var(--border);
      display: flex;
      gap: 8px;
      background: #080d16;
    }
    input[type="text"], select {
      background: #070b12;
      border: 1px solid var(--border);
      color: var(--text);
      border-radius: 8px;
      padding: 8px 11px;
      font-size: 13px;
      outline: none;
    }
    input[type="text"] { flex: 1; }
    input[type="text"]:focus { border-color: var(--cyan); }
    .log-box {
      flex: 1;
      overflow-y: auto;
      padding: 12px 14px;
      font-family: Consolas, "Cascadia Code", monospace;
      font-size: 12.5px;
      line-height: 1.5;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .confirm-bar {
      margin: 10px 14px 0;
      padding: 10px 12px;
      border: 1px solid var(--warn);
      background: rgba(255, 176, 32, 0.12);
      border-radius: 8px;
      display: none;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      font-size: 13px;
    }
    .confirm-bar.visible { display: flex; }
    .preview-wrap {
      flex: 1;
      padding: 12px;
      display: flex;
      flex-direction: column;
      gap: 8px;
      align-items: center;
      justify-content: center;
      background: #05080d;
      min-height: 0;
    }
    .preview-wrap img {
      max-width: 100%;
      max-height: 82%;
      border-radius: 8px;
      border: 1px solid var(--border);
      object-fit: contain;
    }
    .ui-meta { font-size: 12px; color: var(--muted); width: 100%; text-align: left; }
    label.chk { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; color: var(--muted); cursor: pointer; }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span class="dot ok" id="hubDot"></span>
      <span>JARVIS / FREEFALL LIVE OPERATOR</span>
    </div>
    <div class="pills">
      <span class="pill"><span class="dot" id="ollamaDot"></span><span id="ollamaLabel">Ollama</span></span>
      <span class="pill"><span class="dot" id="uiDot"></span><span id="uiLabel">Screen UI: 0</span></span>
      <span class="pill"><span class="dot" id="voiceDot"></span><span id="voiceLabel">Voice</span></span>
      <span class="pill"><span class="dot" id="taskDot"></span><span id="taskLabel">Listening</span></span>
      <span class="pill" id="speedPill">Latency: --</span>
    </div>
  </header>

  <main>
    <section class="panel">
      <div class="panel-head">
        <span>Skydive-Style Voice &amp; Line-Streaming Console</span>
        <button class="btn" onclick="clearLogs()">Clear Log</button>
      </div>
      <div class="controls">
        <button class="btn" id="voiceBtn" onclick="toggleVoice()">Mic: ...</button>
        <select id="modeSel" onchange="savePrefs()">
          <option value="drive">LIVE Desktop Mode</option>
          <option value="dry-run">Dry-Run Preview</option>
        </select>
        <select id="modelSel" onchange="savePrefs()" title="Local vision model"></select>
        <select id="langSel" onchange="savePrefs()">
          <option value="en">Lang: English (Whisper)</option>
          <option value="hi">Lang: Hindi (Whisper)</option>
          <option value="auto">Lang: Auto (EN + HI)</option>
        </select>
        <label class="chk" title="Act mid-speech as soon as a clear command is heard">
          <input type="checkbox" id="partialChk" onchange="savePrefs()" />
          Mid-Speech Act
        </label>
        <label class="chk" title="Speak assistant replies aloud using Windows offline TTS">
          <input type="checkbox" id="speakChk" onchange="savePrefs()" />
          Speak Replies
        </label>
        <label class="chk" title="Glide pointer smoothly before clicking (Jiwa motion style)">
          <input type="checkbox" id="smoothChk" onchange="savePrefs()" />
          Smooth Cursor
        </label>
        <label class="chk" title="Only listen after 'Hey Jarvis' wake phrase">
          <input type="checkbox" id="wakeChk" onchange="savePrefs()" />
          Wake Word
        </label>
        <button class="btn" onclick="unloadVram()" title="Free Ollama RAM & VRAM immediately">Free RAM</button>
        <button class="btn btn-danger" id="stopBtn" onclick="stopTask()" disabled>STOP (Esc x2)</button>
      </div>

      <div class="confirm-bar" id="confirmBar">
        <span id="confirmMsg">Confirmation required</span>
        <div style="display:flex;gap:8px;">
          <button class="btn btn-ok" onclick="sendConfirm(true)">Allow (Y)</button>
          <button class="btn btn-danger" onclick="sendConfirm(false)">Deny (N)</button>
        </div>
      </div>

      <div class="log-box" id="logBox">Initializing JARVIS...</div>

      <form class="composer" onsubmit="submitText(event)">
        <input type="text" id="cmdInput" placeholder="Speak or type multi-step Windows tasks (e.g. 'open Notepad, type hello, save', 'opened tab close kro', 'volume up')..." />
        <button type="submit" class="btn btn-primary" id="runBtn">Run</button>
      </form>
    </section>

    <section class="panel">
      <div class="panel-head">
        <span>Live Screen &amp; UI Awareness</span>
        <button class="btn" onclick="refreshScreen()">Refresh</button>
      </div>
      <div class="preview-wrap">
        <img id="screenImg" src="/api/screen.jpg" alt="Desktop preview" />
        <div class="ui-meta" id="uiMeta">Active window: detecting...</div>
      </div>
    </section>
  </main>

  <script>
    async function api(path, method = "GET", body = null) {
      const opts = { method, headers: { "Content-Type": "application/json" } };
      if (body !== null) opts.body = JSON.stringify(body);
      const r = await fetch(path, opts);
      return await r.json();
    }

    async function poll() {
      try {
        const s = await api("/api/status");
        document.getElementById("ollamaDot").className = "dot " + (s.ollama_ok ? "ok" : "err");
        document.getElementById("ollamaLabel").textContent = s.ollama_ok ? s.model : "Ollama Offline";

        document.getElementById("uiDot").className = "dot " + (s.ui_elements > 0 ? "ok" : "warn");
        document.getElementById("uiLabel").textContent = `UI Elements: ${s.ui_elements}`;

        document.getElementById("voiceDot").className = "dot " + (s.voice_enabled ? "ok" : "warn");
        document.getElementById("voiceLabel").textContent = s.voice_enabled
          ? (s.busy ? "Mic Muted (Acting)" : "Mic Listening")
          : "Mic Paused";

        document.getElementById("taskDot").className = "dot " + (s.busy ? "warn" : "ok");
        document.getElementById("taskLabel").textContent = s.brain_label || (s.busy ? "Working" : "Listening");
        document.getElementById("speedPill").textContent = s.last_latency_ms ? `Last: ${s.last_latency_ms} ms` : "Ready (ms)";
        document.getElementById("uiMeta").textContent =
          `Window: ${s.window_title || "(none)"} | Indexed UI controls: ${s.ui_elements} | Start Menu apps: ${s.apps_count}`;

        const vBtn = document.getElementById("voiceBtn");
        vBtn.textContent = s.voice_enabled ? "Mic: ON" : "Mic: OFF";
        vBtn.className = "btn " + (s.voice_enabled ? "btn-ok" : "");

        document.getElementById("stopBtn").disabled = !s.busy;
        document.getElementById("runBtn").disabled = s.busy;

        const mSel = document.getElementById("modelSel");
        const models = s.available_models || [];
        if (models.length && mSel.options.length !== models.length) {
          mSel.innerHTML = models.map(m => `<option value="${m}">${m}</option>`).join("");
        }
        if (document.activeElement !== mSel && s.model) {
          mSel.value = s.model;
        }
        if (document.activeElement !== document.getElementById("modeSel")) {
          document.getElementById("modeSel").value = s.mode;
        }
        if (document.activeElement !== document.getElementById("langSel")) {
          document.getElementById("langSel").value = s.stt_language || "en";
        }
        document.getElementById("partialChk").checked = !!s.partial_voice;
        document.getElementById("speakChk").checked = !!s.speak_replies;
        document.getElementById("smoothChk").checked = !!s.smooth_cursor;
        document.getElementById("wakeChk").checked = !!s.wake_word_only;

        const cBar = document.getElementById("confirmBar");
        if (s.pending_confirm) {
          document.getElementById("confirmMsg").textContent = s.pending_confirm;
          cBar.className = "confirm-bar visible";
        } else {
          cBar.className = "confirm-bar";
        }

        const logBox = document.getElementById("logBox");
        const atBottom = logBox.scrollHeight - logBox.scrollTop - logBox.clientHeight < 40;
        logBox.textContent = (s.logs || []).join("\\n");
        if (atBottom) logBox.scrollTop = logBox.scrollHeight;
      } catch (e) {
        document.getElementById("hubDot").className = "dot err";
      }
    }

    async function submitText(e) {
      e.preventDefault();
      const inp = document.getElementById("cmdInput");
      const text = inp.value.trim();
      if (!text) return;
      inp.value = "";
      await api("/api/run", "POST", { text });
      await poll();
    }

    async function toggleVoice() {
      await api("/api/voice/toggle", "POST", {});
      await poll();
    }

    async function savePrefs() {
      await api("/api/prefs", "POST", {
        mode: document.getElementById("modeSel").value,
        model: document.getElementById("modelSel").value,
        stt_language: document.getElementById("langSel").value,
        partial_voice: document.getElementById("partialChk").checked,
        speak_replies: document.getElementById("speakChk").checked,
        smooth_cursor: document.getElementById("smoothChk").checked,
        wake_word_only: document.getElementById("wakeChk").checked,
      });
      await poll();
    }

    async function stopTask() {
      await api("/api/stop", "POST", {});
      await poll();
    }

    async function unloadVram() {
      await api("/api/unload", "POST", {});
      await poll();
    }

    async function sendConfirm(approved) {
      await api("/api/confirm", "POST", { approved });
      await poll();
    }

    async function clearLogs() {
      await api("/api/logs/clear", "POST", {});
      await poll();
    }

    function refreshScreen() {
      document.getElementById("screenImg").src = "/api/screen.jpg?t=" + Date.now();
    }

    setInterval(poll, 550);
    setInterval(refreshScreen, 2500);
    poll();
  </script>
</body>
</html>
"""


def _cursor_xy() -> tuple[int, int]:
    try:
        pt = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    except Exception:
        pass
    return 960, 540


def _open_windows_target(
    target: str,
    installed_apps: dict[str, Path] | None = None,
    uwp_apps: dict[str, str] | None = None,
) -> str | None:
    """Safely open a URL, Windows user folder, Start Menu shortcut, UWP Store app, or executable."""
    raw = target.strip()
    if not raw:
        return "open_not_found"
    low = raw.lower()

    if low.startswith(("http://", "https://", "mailto:")):
        os.startfile(raw)  # noqa: S606
        return None

    # Direct Windows path or drive (e.g. "D:\\", "C:\\Users\\...", etc.)
    p_direct = Path(raw).expanduser()
    if p_direct.exists():
        os.startfile(str(p_direct))  # noqa: S606
        return None

    # Bare domain name (e.g. "canva.com", "github.com/user")
    if re.match(r"^(?:[a-z0-9-]+\.)+(?:com|org|net|io|ai|in|co|dev|app|edu|gov|tv|me)(?:/[^\s]*)?$", low):
        os.startfile(f"https://{raw}")  # noqa: S606
        return None

    if low in USER_FOLDERS:
        folder = USER_FOLDERS[low]
        if folder.exists():
            os.startfile(str(folder))  # noqa: S606
            return None
        return "open_not_found"

    mapped = COMMON_APP_ALIASES.get(low)
    if mapped:
        if mapped.startswith(("ms-settings:", "shell:", "whatsapp:")) or mapped.endswith(":"):
            os.startfile(mapped)  # noqa: S606
            return None
        path = lookup_app_path(mapped)
        if path:
            subprocess.Popen([path], close_fds=True)
            return None
        try:
            os.startfile(mapped)  # noqa: S606
            return None
        except OSError:
            pass

    if installed_apps:
        if low in installed_apps:
            os.startfile(str(installed_apps[low]))  # noqa: S606
            return None
        for app_name, lnk_path in installed_apps.items():
            if low in app_name:
                os.startfile(str(lnk_path))  # noqa: S606
                return None

    if uwp_apps:
        app_uri = uwp_apps.get(low) or next((v for k, v in uwp_apps.items() if low in k), None)
        if app_uri:
            subprocess.Popen(["explorer.exe", app_uri], close_fds=True)
            return None

    exe_candidate = raw if low.endswith(".exe") else f"{raw}.exe"
    path = lookup_app_path(exe_candidate)
    if path:
        subprocess.Popen([path], close_fds=True)
        return None
    if low in WEB_APP_FALLBACKS:
        os.startfile(WEB_APP_FALLBACKS[low])  # noqa: S606
        return None
    local_hit = find_local_file(raw)
    if local_hit is not None:
        os.startfile(str(local_hit))  # noqa: S606
        return None
    return f"open_not_found: {raw}"


class JarvisDesktopOperator:
    """Single-shot screen-aware Windows operator with zero-backlog voice input."""

    def __init__(
        self,
        *,
        brain_url: str = "ws://127.0.0.1:8765/v1/session",
        voice_enabled: bool = True,
        mode: str = "drive",
        speak_replies: bool = True,
        log_to_stdout: bool = True,
    ) -> None:
        self.brain_url = brain_url
        self.cfg = load_config()
        self.voice_enabled = voice_enabled
        self.mode = mode  # "drive" | "dry-run"
        self.speak_replies = speak_replies
        self.log_to_stdout = log_to_stdout
        self.stt_language = self.cfg.stt_language or "auto"
        self.logs: deque[str] = deque(maxlen=400)

        self.installed_apps: dict[str, Path] = index_start_menu_apps()
        self.uwp_apps: dict[str, str] = {}
        self.latest_ui: ScreenContext = ScreenContext()
        self.latest_frame: Frame | None = None
        self.latest_jpeg: bytes = b""
        self.screen_size: tuple[int, int] = (1920, 1080)
        self.frame_size: tuple[int, int] = (1280, 720)

        self.busy = False
        self.paused = False
        self.pause_reason: str | None = None
        self._pause_event = asyncio.Event()
        self._pause_event.set()
        self.mic_muted = False
        self.speaking_tts = False
        self.partial_voice = True
        self.smooth_cursor = True
        self.wake_word_only = False
        self.brain_label = "Listening"
        self.pending_confirm: str | None = None
        self._confirm_event: asyncio.Event | None = None
        self._confirm_answer: bool = False
        self.last_task_ended_at: float = 0.0
        self.last_scroll: tuple[float, int, int] | None = None
        self.last_latency_ms: int = 0
        self.last_stt_ms: float = 0.0
        self.available_models: list[str] = []
        self._last_cmd_text: str = ""
        self._last_cmd_at: float = 0.0
        self._active_task: asyncio.Task | None = None
        self._current_goal: str = ""
        self._current_task_id: str | None = None
        self._task_counter: int = 0
        self.tasks_by_id: dict[str, dict[str, Any]] = {}

        self.clock = SessionClock()
        self.killswitch = KillSwitch()
        self.executor = self._make_executor()
        self.safety_gate = self._make_safety_gate()
        self.monitor: UserInputMonitor | None = None

    def _make_safety_gate(self) -> SafetyGate:
        return SafetyGate(
            decider=LocalDecider(),
            live=(self.mode == "drive"),
            confirm=self._confirm_for_gate,
            platform="windows",
        )

    async def _confirm_for_gate(self, cmd: Command, verdict: Any) -> bool:
        return await self._ask_user_confirmation(f"{cmd.raw} ({verdict.reason})")

    def _make_executor(self) -> Executor:
        live = self.mode == "drive"
        self.killswitch = KillSwitch()
        return Executor(
            backend=make_input_backend(live=live),
            clock=self.clock,
            killswitch=self.killswitch,
            live=live,
        )

    def log(self, msg: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        line = f"[{stamp}] {msg}"
        self.logs.append(line)
        stream = sys.stdout if self.log_to_stdout else sys.stderr
        print(line, file=stream, flush=True)

    def start_input_monitor(self, loop: asyncio.AbstractEventLoop) -> None:
        if self.monitor is not None:
            return

        def on_kill() -> None:
            self.log("KILL SWITCH: Esc x2 pressed — stopping task.")
            loop.call_soon_threadsafe(asyncio.create_task, self.stop_task())

        def on_user_input(kind: str, keycode: int | None, _at: float) -> None:
            # Esc is reserved for double-Esc KillSwitch; other physical inputs trigger human takeover pause
            if kind == "key_down" and keycode == 0x1B:
                return
            if self.busy and not self.paused and kind in ("key_down", "mouse_down", "mouse_move", "mouse_drag", "scroll"):
                loop.call_soon_threadsafe(self.pause_task, f"Human {kind} takeover")

        mon = UserInputMonitor(self.killswitch, on_user_input=on_user_input, on_kill=on_kill).start()
        if mon.error:
            self.log(f"Input monitor note: {mon.error}")
        else:
            self.monitor = mon

    def pause_task(self, reason: str = "Paused by user") -> dict[str, Any]:
        if not self.busy:
            return {"ok": False, "paused": False, "status": "idle", "reason": "No active task running"}
        if not self.paused:
            self.paused = True
            self.pause_reason = reason
            self._pause_event.clear()
            self.executor.release_all()
            self.brain_label = "Paused"
            if self._current_task_id and self._current_task_id in self.tasks_by_id:
                t = self.tasks_by_id[self._current_task_id]
                t["status"] = "paused"
                t["pause_reason"] = reason
                t["updated_at"] = time.time()
            self.log(f"PAUSED: {reason}")
        return {
            "ok": True,
            "paused": True,
            "task_id": self._current_task_id,
            "status": "paused",
            "reason": self.pause_reason,
        }

    def resume_task(self) -> dict[str, Any]:
        if not self.paused:
            return {
                "ok": False,
                "paused": False,
                "task_id": self._current_task_id,
                "status": "running" if self.busy else "idle",
                "reason": "Task is not paused",
            }
        self.paused = False
        self.pause_reason = None
        self._pause_event.set()
        self.brain_label = "Working" if self.busy else "Listening"
        if self._current_task_id and self._current_task_id in self.tasks_by_id:
            t = self.tasks_by_id[self._current_task_id]
            t["status"] = "running" if self.busy else t.get("status", "idle")
            t["pause_reason"] = None
            t["updated_at"] = time.time()
        self.log("RESUMED task execution.")
        return {"ok": True, "paused": False, "task_id": self._current_task_id, "status": "running"}

    async def wait_if_paused(self) -> None:
        while self.paused and not self.killswitch.stopped:
            await self._pause_event.wait()

    async def stop_task(self) -> bool:
        self.killswitch.trigger("user stopped")
        self.paused = False
        self.pause_reason = None
        self._pause_event.set()
        self.executor.release_all()
        if self._confirm_event and not self._confirm_event.is_set():
            self._confirm_answer = False
            self._confirm_event.set()
        if self._current_task_id and self._current_task_id in self.tasks_by_id:
            t = self.tasks_by_id[self._current_task_id]
            if t.get("status") in ("running", "paused", "queued"):
                t["status"] = "stopped"
                t["updated_at"] = time.time()
        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
            self.log("Stopped active task.")
            return True
        return False

    async def send_confirm(self, approved: bool) -> bool:
        if self._confirm_event and not self._confirm_event.is_set():
            self._confirm_answer = bool(approved)
            self._confirm_event.set()
            return True
        return False

    async def speak_text(self, text: str) -> None:
        if not self.speak_replies or not text.strip():
            return
        clean = text.replace('"', " ").replace("'", " ").strip()[:240]
        if not clean:
            return
        self.speaking_tts = True
        self.mic_muted = True
        try:
            ps_cmd = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Speak('{clean}')"
            )
            proc = await asyncio.create_subprocess_exec(
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                ps_cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()
        except Exception:
            pass
        finally:
            self.speaking_tts = False
            if not self.busy:
                self.mic_muted = False

    def _merged_apps_index(self) -> dict[str, Any]:
        if not self.uwp_apps:
            return self.installed_apps
        merged: dict[str, Any] = dict(self.uwp_apps)
        merged.update(self.installed_apps)
        return merged

    async def _prepare_pointer_command(
        self,
        cmd: Command,
        *,
        target_hint: str | None = None,
        enable_aim_snap: bool = True,
    ) -> Command:
        """Apply Jiwa-style accessible target snapping (`aim_ui_snap`) and smooth human motion."""
        if cmd.verb not in ("click", "double", "move") or "x" not in cmd.args or "y" not in cmd.args:
            return cmd
        fx = int(cmd.args["x"])
        fy = int(cmd.args["y"])
        snapped_el = None
        if enable_aim_snap and self.latest_ui.elements:
            sx_f, sy_f, snapped_el = aim_ui_snap(
                self.latest_ui,
                fx,
                fy,
                target_hint=target_hint,
                screen_size=self.screen_size,
                frame_size=self.frame_size,
            )
            if (sx_f, sy_f) != (fx, fy):
                fx, fy = sx_f, sy_f
                new_args = dict(cmd.args)
                new_args["x"] = fx
                new_args["y"] = fy
                btn = new_args.get("button", "left")
                new_raw = f"double {fx} {fy}" if cmd.verb == "double" else (f"move {fx} {fy}" if cmd.verb == "move" else f"click {fx} {fy} {btn}")
                cmd = Command(verb=cmd.verb, args=new_args, raw=new_raw)
                if snapped_el is not None:
                    self.log(f'  [aim snap] -> "{snapped_el.name}" ({fx},{fy})')

        if self.mode == "drive" and self.smooth_cursor:
            sw, sh = self.screen_size
            fw, fh = self.frame_size
            tx = max(0, min(sw - 1, round(fx * sw / max(fw, 1))))
            ty = max(0, min(sh - 1, round(fy * sh / max(fh, 1))))
            cx0, cy0 = _cursor_xy()
            await asyncio.to_thread(smooth_move_with_backend, self.executor.backend, cx0, cy0, tx, ty)
        return cmd

    async def _assess_safety(
        self,
        cmd: Command,
        *,
        target_name: str = "",
        interactive_confirm: bool = True,
        confirm_approved: bool = False,
    ) -> tuple[bool, dict[str, Any]]:
        """Evaluate every mutating action through Freefall's shared SafetyGate."""
        v = await self.safety_gate.assess(cmd, self.latest_frame, context=self._current_goal, under=target_name)
        if v.action == "deny":
            self.log(f"  [safety deny] {cmd.raw} -> {v.reason}")
            return False, {"action": "deny", "reason": v.reason, "risk": v.risk, "backend": v.backend}
        if v.action == "confirm":
            if confirm_approved:
                return True, {"action": "allow", "reason": f"{v.reason} (confirmed)", "risk": v.risk, "backend": v.backend}
            if interactive_confirm and self.mode == "drive":
                v = await self.safety_gate.finalize(cmd, v)
                ok = v.action == "allow"
                if not ok:
                    self.log(f"  [safety denied] {cmd.raw} -> {v.reason}")
                return ok, {"action": v.action, "reason": v.reason, "risk": v.risk, "backend": v.backend}
            return False, {
                "action": "confirm",
                "reason": v.reason,
                "risk": v.risk,
                "backend": v.backend,
                "requires_confirmation": True,
            }
        return True, {"action": v.action, "reason": v.reason, "risk": v.risk, "backend": v.backend}

    async def _exec_line(self, line: str, *, snap_aim: bool = False, confirm_approved: bool = False) -> dict[str, Any]:
        parsed = parse_line(line)
        if not hasattr(parsed, "verb"):
            self.log(f"  [skip invalid] {line}")
            return {"ok": False, "error": f"invalid command line: {line}"}
        allowed, safety_info = await self._assess_safety(
            parsed,
            interactive_confirm=(self.mode == "drive"),
            confirm_approved=confirm_approved,
        )
        if safety_info.get("action") == "deny":
            return {"ok": False, "error": f"Denied by SafetyGate: {safety_info.get('reason')}", "safety": safety_info}
        if self.mode == "dry-run":
            note = f" (safety={safety_info['action']}: {safety_info.get('reason')})" if safety_info.get("action") != "allow" else ""
            self.log(f"  [dry-run] {parsed.raw}{note}")
            return {"ok": True, "dry_run": True, "command": parsed.raw, "safety": safety_info}
        if not allowed:
            return {"ok": False, "error": f"Confirmation denied/required: {safety_info.get('reason')}", "safety": safety_info}
        if parsed.verb == "scroll":
            self.last_scroll = (time.monotonic(), int(parsed.args.get("dx", 0)), int(parsed.args.get("dy", 0)))
        elif parsed.verb in ("click", "double", "move"):
            parsed = await self._prepare_pointer_command(parsed, enable_aim_snap=snap_aim)
        res = await self.executor.execute(parsed, self.latest_frame)
        if res.error:
            self.log(f"  [exec err] {parsed.raw} -> {res.error}")
            return {"ok": False, "error": res.error, "command": parsed.raw, "safety": safety_info}
        self.log(f"  [exec] {parsed.raw}")
        return {"ok": True, "command": parsed.raw, "safety": safety_info}

    async def _ask_user_confirmation(self, summary: str) -> bool:
        self.pending_confirm = summary
        self._confirm_answer = False
        self._confirm_event = asyncio.Event()
        self.log(f"CONFIRMATION REQUIRED: {summary}")
        try:
            await asyncio.wait_for(self._confirm_event.wait(), timeout=45.0)
            return self._confirm_answer
        except asyncio.TimeoutError:
            self.log("Confirmation timed out (denied).")
            return False
        finally:
            self.pending_confirm = None
            self._confirm_event = None

    async def dispatch_command(self, text: str, source: str) -> bool:
        res = await self.start_task_tracked(text, source)
        return bool(res.get("started"))

    async def start_task_tracked(self, text: str, source: str) -> dict[str, Any]:
        clean = " ".join(text.strip().split())
        clean = transliterate_devanagari_to_hinglish(clean)
        _, after_wake = strip_wake_prefix(clean, require_wake=False)
        if after_wake:
            clean = after_wake
        if not clean:
            return {"started": False, "task_id": None, "status": "empty", "error": "Empty instruction"}
        now = time.monotonic()
        norm = clean.lower().strip(" .,!?")
        if self.busy:
            self.log(f"Busy — ignored ({source}): {clean!r}")
            return {
                "started": False,
                "task_id": self._current_task_id,
                "status": "busy",
                "error": "Another task is already active; pause or stop it first.",
            }

        # Refresh UI cache quickly when command targets a visible UI element/selection/link
        if (time.monotonic() - self.latest_ui.captured_at) > 0.8 and any(
            w in norm
            for w in (
                "click",
                "select",
                "choose",
                "pick",
                "link",
                "result",
                "first",
                "second",
                "third",
                "pehla",
                "dusra",
                "number",
                "#",
                "type",
                "par",
                "pe",
                "button",
                "side",
                "size",
            )
        ):
            try:
                self.latest_ui = await asyncio.to_thread(capture_foreground_ui)
            except Exception:
                pass

        sw, sh = self.screen_size
        fw, fh = self.frame_size
        cx, cy = _cursor_xy()
        pointer_frame = (max(0, min(fw - 1, round(cx * fw / max(sw, 1)))), max(0, min(fh - 1, round(cy * fh / max(sh, 1)))))

        plans = match_multi_step_fast_plan(
            clean,
            ui_ctx=self.latest_ui,
            screen_size=self.screen_size,
            frame_size=self.frame_size,
            installed_apps=self._merged_apps_index(),
            last_scroll=self.last_scroll,
            now=now,
            pointer=pointer_frame,
        )
        is_repeatable = bool(plans and len(plans) == 1 and plans[0].repeatable)
        if (
            source.startswith("voice")
            and not is_repeatable
            and norm == self._last_cmd_text
            and (now - self._last_cmd_at) < 1.5
        ):
            self.log(f"Ignored duplicate echo: {clean!r}")
            return {"started": False, "task_id": None, "status": "ignored", "error": "Duplicate voice echo"}

        self._task_counter += 1
        task_id = f"task-{self._task_counter}"
        task_rec: dict[str, Any] = {
            "task_id": task_id,
            "instruction": clean,
            "source": source,
            "status": "running",
            "pause_reason": None,
            "steps": [],
            "result": None,
            "error": None,
            "created_at": time.time(),
            "updated_at": time.time(),
            "latency_ms": 0,
        }
        self.tasks_by_id[task_id] = task_rec
        if len(self.tasks_by_id) > 100:
            oldest = next(iter(self.tasks_by_id))
            if oldest != task_id:
                self.tasks_by_id.pop(oldest, None)

        t_dispatch = time.perf_counter()
        self._last_cmd_text = norm
        self._last_cmd_at = now
        self._current_goal = clean
        self._current_task_id = task_id
        self.busy = True
        self.paused = False
        self.pause_reason = None
        self._pause_event.set()
        self.mic_muted = True
        self.brain_label = "Working"
        self.executor = self._make_executor()

        async def _runner() -> None:
            try:
                await self._execute_single_shot(clean, source, pre_plans=plans, task_rec=task_rec)
                if task_rec["status"] == "running":
                    task_rec["status"] = "stopped" if self.killswitch.stopped else "completed"
            except asyncio.CancelledError:
                self.log("Task cancelled.")
                task_rec["status"] = "stopped"
            except Exception as exc:
                self.log(f"Task error: {type(exc).__name__}: {exc}")
                task_rec["status"] = "error"
                task_rec["error"] = f"{type(exc).__name__}: {exc}"
            finally:
                elapsed_ms = int((time.perf_counter() - t_dispatch) * 1000)
                self.last_latency_ms = elapsed_ms
                task_rec["latency_ms"] = elapsed_ms
                task_rec["updated_at"] = time.time()
                self.executor.release_all()
                self.paused = False
                self.pause_reason = None
                self._pause_event.set()
                self.busy = False
                self._current_goal = ""
                self.brain_label = "Listening"
                self.last_task_ended_at = time.monotonic()
                await asyncio.sleep(0.08)
                if not self.speaking_tts:
                    self.mic_muted = False

        self._active_task = asyncio.create_task(_runner())
        return {"started": True, "task_id": task_id, "status": "running", "error": None}

    async def _refresh_ui_only(self) -> None:
        """Lightweight UI-only capture triggered right as the user starts speaking."""
        try:
            ctx = await asyncio.to_thread(capture_foreground_ui)
            if isinstance(ctx, ScreenContext) and ctx.elements:
                self.latest_ui = ctx
        except Exception:
            pass

    async def _refresh_observation(self) -> None:
        """Grab a fresh screenshot + UI Automation tree right before planning."""
        def _grab_jpeg() -> tuple[bytes, int, int, int, int] | None:
            try:
                with mss.MSS() as sct:
                    mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                    shot = sct.grab(mon)
                    img = Image.frombytes("RGB", shot.size, shot.rgb)
                    img.thumbnail((1280, 720))
                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=75)
                    return buf.getvalue(), img.width, img.height, int(mon["width"]), int(mon["height"])
            except Exception:
                return None

        grabbed, ui_ctx = await asyncio.gather(
            asyncio.to_thread(_grab_jpeg),
            asyncio.to_thread(capture_foreground_ui),
            return_exceptions=True,
        )
        if isinstance(grabbed, tuple):
            jpeg, fw, fh, sw, sh = grabbed
            self.latest_jpeg = jpeg
            self.frame_size = (fw, fh)
            self.screen_size = (sw, sh)
            self.latest_frame = Frame(
                jpeg=jpeg,
                width=fw,
                height=fh,
                t=self.clock.now(),
                seq=(self.latest_frame.seq + 1) if self.latest_frame else 1,
                changed=True,
                meta={"display": 1},
            )
        if isinstance(ui_ctx, ScreenContext):
            self.latest_ui = ui_ctx

    async def _run_fast_plan(self, plan: FastPlan, *, pause_after_open: bool = False) -> None:
        if plan.focus_window:
            if self.mode == "dry-run":
                self.log(f"  [dry-run] focus window matching {plan.focus_window!r}")
            else:
                matched = await asyncio.to_thread(focus_window_matching, plan.focus_window)
                if not matched and "chrome" in plan.focus_window.lower():
                    await asyncio.to_thread(_open_windows_target, "chrome", self.installed_apps, self.uwp_apps)
                    await asyncio.sleep(0.8)
                elif matched:
                    await asyncio.sleep(0.12)
                else:
                    self.log(f"  No open window matched {plan.focus_window!r}")
        if plan.open_target:
            if self.mode == "dry-run":
                self.log(f"  [dry-run] open {plan.open_target!r}")
            else:
                err = await asyncio.to_thread(_open_windows_target, plan.open_target, self.installed_apps, self.uwp_apps)
                if err:
                    self.log(f"  [open err] {err}")
                else:
                    self.log(f"  [open] {plan.open_target}")
                if pause_after_open:
                    await asyncio.sleep(0.75)
        if plan.sys_action:
            if plan.sys_action == "list_ui_numbers":
                await self._refresh_ui_only()
                top_rows = [
                    f"#{el.id} [{el.role}] {el.name}"
                    for el in self.latest_ui.elements[:20]
                    if el.name and not el.name.startswith("(")
                ]
                summary = " | ".join(top_rows[:12]) if top_rows else "No numbered controls detected on active window."
                self.log(f"  [numbers] {summary}")
            elif self.mode == "dry-run":
                self.log(f"  [dry-run] sys {plan.sys_action}")
            else:
                res = await asyncio.to_thread(run_system_action, plan.sys_action)
                self.log(f"  [sys] {res}")
        if plan.research_topic:
            if self.mode == "dry-run":
                self.log(f"  [dry-run] research_doc {plan.research_topic!r} -> Downloads")
            else:
                model = self.cfg.provider.split(":", 1)[1] if ":" in self.cfg.provider else None
                base_url = self.cfg.base_url_unchecked("ollama").removesuffix("/v1")
                self.log(f"  [research] Gathering web findings & generating .docx for {plan.research_topic!r}...")
                try:
                    doc_path, count = await create_research_doc(
                        plan.research_topic,
                        ollama_base_url=base_url,
                        ollama_model=model,
                    )
                    self.log(f"  [doc saved] {doc_path} ({count} findings)")
                    os.startfile(str(doc_path))  # noqa: S606
                except Exception as exc:
                    self.log(f"  [research err] {exc}")
        for line in plan.lines:
            await self.wait_if_paused()
            if self.killswitch.stopped:
                break
            await self._exec_line(line)

    async def _execute_single_shot(
        self,
        clean: str,
        source: str,
        pre_plans: list[FastPlan] | None = None,
        task_rec: dict[str, Any] | None = None,
    ) -> None:
        low = clean.lower()
        if any(k in low for k in _SENSITIVE_KEYWORDS):
            ok = await self._ask_user_confirmation(f"Sensitive command: {clean}")
            if not ok:
                self.log("Denied by user.")
                if task_rec is not None:
                    task_rec["status"] = "denied"
                    task_rec["error"] = "Denied by user confirmation gate"
                return

        if pre_plans:
            summary = " -> ".join(p.description for p in pre_plans)
            tag = "INSTANT MULTI" if len(pre_plans) > 1 else "INSTANT"
            self.log(f">>> [{source}] [{tag}] {clean} -> {summary}")
            for idx, plan in enumerate(pre_plans):
                await self.wait_if_paused()
                if self.killswitch.stopped:
                    break
                if task_rec is not None:
                    task_rec["steps"].append(plan.description)
                    task_rec["updated_at"] = time.time()
                has_more = idx + 1 < len(pre_plans)
                await self._run_fast_plan(plan, pause_after_open=has_more)
                if has_more and not plan.open_target:
                    await asyncio.sleep(0.15)
            if task_rec is not None and not self.killswitch.stopped:
                task_rec["result"] = summary
            self.log(f"<<< Done (once): {summary}")
            return

        await self._execute_vision_agent(clean, source, task_rec=task_rec)

    def _resolve_hash_element_line(self, raw_line: str, by_id: dict[int, Any]) -> str:
        """Convert Freefall element-ref lines (`click #4`, `press #4`, `type #4 \"hi\"`) to pixel lines."""
        s = raw_line.strip()
        sw, sh = self.screen_size
        fw, fh = self.frame_size
        if m := re.match(r"^(click|double|press)\s+#(\d+)(?:\s+(left|right|middle))?$", s, re.I):
            verb, eid, btn = m.group(1).lower(), int(m.group(2)), (m.group(3) or "left").lower()
            el = by_id.get(eid)
            if el is not None:
                fx = max(0, min(fw - 1, round(el.cx * fw / max(sw, 1))))
                fy = max(0, min(fh - 1, round(el.cy * fh / max(sh, 1))))
                return f"double {fx} {fy}" if verb == "double" else f"click {fx} {fy} {btn}"
        if m := re.match(r'^type\s+#(\d+)\s+(".*")$', s, re.I):
            eid, quoted = int(m.group(1)), m.group(2)
            el = by_id.get(eid)
            if el is not None:
                fx = max(0, min(fw - 1, round(el.cx * fw / max(sw, 1))))
                fy = max(0, min(fh - 1, round(el.cy * fh / max(sh, 1))))
                return f"click {fx} {fy} left\nwait 100\ntype {quoted}"
        return raw_line

    async def _exec_streamed_cmd(self, cmd: Command, say_out: list[str], done_out: list[str]) -> bool:
        """Execute one parsed Freefall Command immediately as it streams. Returns True when done."""
        v, a = cmd.verb, cmd.args
        if v == "say":
            txt = str(a.get("text") or "").strip()
            if txt:
                say_out.append(txt)
                self.log(f"JARVIS: {txt}")
            return False
        if v == "done":
            done_out.append(str(a.get("summary") or "done").strip())
            return True
        if v == "wait":
            ms = max(50, min(3000, int(a.get("ms") or 300)))
            if self.mode == "dry-run":
                self.log(f"  [dry-run] wait {ms}")
            else:
                await asyncio.sleep(ms / 1000.0)
            return False
        if v == "open":
            target = str(a.get("text") or "")
            if self.mode == "dry-run":
                self.log(f"  [dry-run] open {target!r}")
            else:
                err = await asyncio.to_thread(_open_windows_target, target, self.installed_apps, self.uwp_apps)
                self.log(f"  [open] {target!r} -> {'ok' if err is None else err}")
                if err is None:
                    await asyncio.sleep(0.65)
            return False
        if v == "focus":
            win = str(a.get("text") or "")
            if self.mode == "dry-run":
                self.log(f"  [dry-run] focus {win!r}")
            else:
                matched = await asyncio.to_thread(focus_window_matching, win)
                self.log(f"  [focus] {win!r} -> {matched or 'not found'}")
                if matched:
                    await asyncio.sleep(0.15)
            return False
        if v == "scroll":
            self.last_scroll = (time.monotonic(), int(a.get("dx", 0)), int(a.get("dy", 0)))
        allowed, safety_info = await self._assess_safety(cmd, interactive_confirm=(self.mode == "drive"))
        if safety_info.get("action") == "deny":
            self.log(f"  [safety deny] {cmd.raw} -> {safety_info.get('reason')}")
            return False
        if self.mode == "dry-run":
            note = f" (safety={safety_info['action']}: {safety_info.get('reason')})" if safety_info.get("action") != "allow" else ""
            self.log(f"  [dry-run] {cmd.raw}{note}")
            return False
        if not allowed:
            self.log(f"  [safety denied] {cmd.raw} -> {safety_info.get('reason')}")
            return False
        if v in ("click", "double", "move"):
            cmd = await self._prepare_pointer_command(cmd, enable_aim_snap=True)
        res = await self.executor.execute(cmd, self.latest_frame)
        if res.error:
            self.log(f"  [exec err] {cmd.raw} -> {res.error}")
        else:
            self.log(f"  [exec] {cmd.raw}")
        return False

    async def _execute_vision_agent(
        self, clean: str, source: str, max_turns: int = 5, task_rec: dict[str, Any] | None = None
    ) -> None:
        """Freefall-native streaming line-by-line laptop operator (executes each command as it streams)."""
        model = self.cfg.provider.split(":", 1)[1] if ":" in self.cfg.provider else "gemma4:12b"
        base_url = self.cfg.base_url_unchecked("ollama").removesuffix("/v1")
        self.log(f">>> [{source}] [STREAM AGENT:{model}] {clean}")

        all_apps = self._merged_apps_index()
        q_words = {w for w in re.findall(r"[a-z0-9]+", clean.lower()) if len(w) >= 3}
        matched_apps = [
            name for name in sorted(all_apps) if any(w in name for w in q_words)
        ][:16]
        known_apps_hint = ", ".join(matched_apps) if matched_apps else ", ".join(sorted(all_apps)[:15])

        completed_steps: list[str] = []
        seen_fps: set[str] = set()
        say_out: list[str] = []
        prev_digest: str | None = None
        prev_win: str | None = None
        unchanged_note = ""
        effective_max_turns = 1 if self.mode == "dry-run" else max_turns

        for turn in range(1, effective_max_turns + 1):
            await self.wait_if_paused()
            if self.killswitch.stopped:
                break

            await self._refresh_observation()
            cur_digest = hashlib.blake2b(self.latest_jpeg, digest_size=8).hexdigest() if self.latest_jpeg else None
            cur_win = self.latest_ui.window_title
            if turn > 1 and prev_digest and cur_digest == prev_digest and cur_win == prev_win:
                unchanged_note = (
                    "\nIMPORTANT: The previous turn's action did NOT change the screen or active window. "
                    "Choose a DIFFERENT #id, button, scroll, or `open` target — do NOT repeat the exact same point.\n"
                )
            else:
                unchanged_note = ""
            prev_digest = cur_digest
            prev_win = cur_win

            open_wins = [t for _, t in list_open_windows()[:12]]
            sw, sh = self.screen_size
            fw, fh = self.frame_size
            by_id = {el.id: el for el in self.latest_ui.elements}
            ui_table = self.latest_ui.format_table(max_items=55, screen_size=(sw, sh), frame_size=(fw, fh))
            history_txt = "\n".join(f"- {s}" for s in completed_steps) or "(none yet)"

            prompt = (
                "You are JARVIS (powered by Freefall), a fast Windows 11 laptop operator (English, Hindi & Hinglish).\n"
                "Write ONLY one Freefall command per line — ZERO prose, ZERO markdown, ZERO JSON.\n"
                "Each line runs immediately as you stream it.\n"
                f"Turn {turn}/{max_turns}. Goal: {clean!r}{unchanged_note}\n"
                f"Completed steps (DO NOT repeat):\n{history_txt}\n\n"
                f"Frame: {fw}x{fh} px. Active window: {self.latest_ui.window_title!r}\n"
                f"Open windows: {open_wins}\n"
                f"Known apps for `open`: [{known_apps_hint}]\n"
                f"Visible UI elements (in {fw}x{fh} px):\n{ui_table}\n\n"
                "Allowed command lines (one per line):\n"
                'open "AppName or https://url"\n'
                'focus "Window title"\n'
                "click #12   |   double #12   |   click X Y   |   drag X1 Y1 X2 Y2\n"
                'type #12 "text"   |   type "text"   |   press control+a   |   press control+w\n'
                "scroll X Y 0 450   |   wait 700\n"
                'say "short confirmation"\n'
                'done "summary"   (write `done "..."` when finished; omit `done` ONLY if opening a new screen and more steps follow)\n'
                "Rules:\n"
                "- Prefer #id from UI elements when visible (`click #5`, `type #2 \"hello\"`).\n"
                "- If asked to click the first/second/Nth link or search result, click that link's #id or exact (x, y) in the page content.\n"
                "- NEVER click a TabItem #id to close a tab — always use `press control+w`.\n"
                "- To select all text, use `press control+a`.\n"
                "- If left/right/top/bottom side is mentioned, act strictly in that screen region.\n"
            )

            msg: dict[str, Any] = {"role": "user", "content": prompt}
            if self.latest_jpeg:
                msg["images"] = [base64.b64encode(self.latest_jpeg).decode("ascii")]

            payload = {
                "model": model,
                "messages": [msg],
                "stream": True,
                "think": False,
                "keep_alive": "90s",
                "options": {"temperature": 0.1, "num_ctx": 4096, "num_predict": 160},
            }

            t0 = time.perf_counter()
            first_action_ms: int | None = None
            parser = LineParser(width=fw, height=fh, space="pixels")
            line_buf = ""
            executed_lines: list[str] = []
            done_out: list[str] = []

            async def _dispatch_raw_line(raw_l: str) -> None:
                nonlocal first_action_ms
                resolved = self._resolve_hash_element_line(raw_l, by_id)
                for parsed in parser.feed(resolved + "\n"):
                    if self.killswitch.stopped:
                        return
                    if isinstance(parsed, Command):
                        if first_action_ms is None:
                            first_action_ms = int((time.perf_counter() - t0) * 1000)
                        executed_lines.append(parsed.raw)
                        await self._exec_streamed_cmd(parsed, say_out, done_out)

            async with httpx.AsyncClient(
                timeout=httpx.Timeout(connect=5.0, read=120.0, write=15.0, pool=5.0)
            ) as http:
                async with http.stream("POST", f"{base_url}/api/chat", json=payload) as resp:
                    if resp.status_code >= 400:
                        err_body = (await resp.aread()).decode("utf-8", errors="replace")[:300]
                        self.log(f"  Ollama HTTP {resp.status_code}: {err_body}")
                        return
                    async for raw_chunk in resp.aiter_lines():
                        if self.killswitch.stopped:
                            break
                        if not raw_chunk.strip():
                            continue
                        obj = json.loads(raw_chunk)
                        tok = (obj.get("message") or {}).get("content") or ""
                        if tok:
                            line_buf += tok
                            while "\n" in line_buf:
                                one_line, line_buf = line_buf.split("\n", 1)
                                await _dispatch_raw_line(one_line)
                        if obj.get("done"):
                            break

            if line_buf.strip() and not self.killswitch.stopped:
                await _dispatch_raw_line(line_buf)

            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            self.log(
                f"  Turn {turn}: first_action={first_action_ms or elapsed_ms}ms total={elapsed_ms}ms ({len(executed_lines)} line(s))"
            )

            fp = "\n".join(l for l in executed_lines if not l.startswith("say "))
            if turn > 1 and fp and fp in seen_fps:
                self.log("  Anti-repeat guard: repeated turn suppressed.")
                break
            if fp:
                seen_fps.add(fp)

            step_summary = f"Turn {turn}: {done_out[0] if done_out else ', '.join(executed_lines) or 'observed'}"
            completed_steps.append(step_summary)
            if task_rec is not None:
                task_rec["steps"].append(step_summary)
                task_rec["updated_at"] = time.time()
                if done_out:
                    task_rec["result"] = done_out[0]
            if done_out or not executed_lines:
                break
            await asyncio.sleep(0.55)

        if say_out and self.speak_replies:
            self.speaking_tts = True
            asyncio.create_task(self.speak_text(say_out[-1]))
        self.log("<<< Done (once).")

    # ------------------------------------------------------------------ MCP bridge methods (shared executor + SafetyGate)
    def get_task_status_dict(self, task_id: str | None = None) -> dict[str, Any]:
        tid = task_id or self._current_task_id
        if not tid or tid not in self.tasks_by_id:
            return {
                "ok": False,
                "task_id": tid,
                "status": "not_found" if tid else "idle",
                "busy": self.busy,
                "paused": self.paused,
                "pause_reason": self.pause_reason,
                "pending_confirm": self.pending_confirm,
            }
        rec = dict(self.tasks_by_id[tid])
        rec["ok"] = True
        rec["busy"] = self.busy
        rec["paused"] = self.paused
        rec["pending_confirm"] = self.pending_confirm
        return rec

    async def mcp_status_dict(self) -> dict[str, Any]:
        ollama_ok, models = await _ollama_status(self.cfg.base_url_unchecked("ollama"))
        if models:
            self.available_models = models
        return {
            "ok": True,
            "mode": self.mode,
            "voice_enabled": self.voice_enabled,
            "busy": self.busy,
            "paused": self.paused,
            "pause_reason": self.pause_reason,
            "brain_label": self.brain_label,
            "active_task_id": self._current_task_id,
            "window_title": self.latest_ui.window_title,
            "ui_elements_count": len(self.latest_ui.elements),
            "apps_count": len(self.installed_apps) + len(self.uwp_apps),
            "screen_size": list(self.screen_size),
            "frame_size": list(self.frame_size),
            "model": self.cfg.provider,
            "ollama_ok": ollama_ok,
            "safety_gate_active": True,
            "pending_confirm": self.pending_confirm,
            "recent_logs": list(self.logs)[-25:],
        }

    async def mcp_get_screen(self, include_ui: bool = False) -> dict[str, Any]:
        await self._refresh_observation()
        fw, fh = self.frame_size
        out: dict[str, Any] = {
            "ok": bool(self.latest_jpeg),
            "window_title": self.latest_ui.window_title,
            "width": fw,
            "height": fh,
            "screen_size": list(self.screen_size),
            "jpeg_b64": base64.b64encode(self.latest_jpeg).decode("ascii") if self.latest_jpeg else None,
        }
        if not self.latest_jpeg:
            out["error"] = "Screen capture unavailable in current session (no desktop surface / Session 0)."
        if include_ui:
            out["ui_targets"] = (await self.mcp_find_ui_targets(limit=45)).get("targets", [])
        return out

    async def mcp_find_ui_targets(
        self, query: str | None = None, region: str | None = None, limit: int = 40
    ) -> dict[str, Any]:
        try:
            ctx = await asyncio.to_thread(capture_foreground_ui)
            if isinstance(ctx, ScreenContext) and (ctx.elements or ctx.window_title):
                self.latest_ui = ctx
        except Exception:
            pass
        sw, sh = self.screen_size
        fw, fh = self.frame_size
        q_l = (query or "").strip().lower()
        rows: list[dict[str, Any]] = []
        matched = None
        if q_l and self.latest_ui.elements:
            matched = find_best_ui_element(self.latest_ui, q_l, region_hint=region, screen_size=(sw, sh))
        for el in self.latest_ui.elements:
            if q_l and q_l not in el.name.lower() and (matched is None or el.id != matched.id):
                continue
            fx = max(0, min(fw - 1, round(el.cx * fw / max(sw, 1))))
            fy = max(0, min(fh - 1, round(el.cy * fh / max(sh, 1))))
            rows.append(
                {
                    "id": el.id,
                    "role": el.role,
                    "name": el.name,
                    "x": fx,
                    "y": fy,
                    "w": el.w,
                    "h": el.h,
                    "best_match": bool(matched is not None and el.id == matched.id),
                }
            )
            if len(rows) >= max(1, min(limit, 120)):
                break
        return {
            "ok": True,
            "window_title": self.latest_ui.window_title,
            "count": len(rows),
            "targets": rows,
        }

    async def _mcp_checked_exec(
        self, raw_line: str, *, target_name: str = "", snap_aim: bool = False, confirm_approved: bool = False
    ) -> dict[str, Any]:
        parsed = parse_line(raw_line)
        if not hasattr(parsed, "verb"):
            return {"ok": False, "error": f"Invalid command syntax: {raw_line}"}
        # Use interactive_confirm=False so MCP callers get immediate structured confirmation state instead of blocking 45s
        allowed, safety_info = await self._assess_safety(
            parsed,
            target_name=target_name,
            interactive_confirm=False,
            confirm_approved=confirm_approved,
        )
        if not allowed:
            if safety_info.get("requires_confirmation"):
                self.pending_confirm = f"MCP {parsed.raw} ({safety_info.get('reason')})"
            return {
                "ok": False,
                "command": parsed.raw,
                "requires_confirmation": bool(safety_info.get("requires_confirmation")),
                "error": f"Blocked by SafetyGate ({safety_info.get('action')}): {safety_info.get('reason')}",
                "safety": safety_info,
            }
        self.pending_confirm = None
        if self.mode == "dry-run":
            self.log(f"  [mcp dry-run] {parsed.raw}")
            return {"ok": True, "dry_run": True, "command": parsed.raw, "safety": safety_info}
        if parsed.verb == "scroll":
            self.last_scroll = (time.monotonic(), int(parsed.args.get("dx", 0)), int(parsed.args.get("dy", 0)))
        elif parsed.verb in ("click", "double", "move"):
            parsed = await self._prepare_pointer_command(parsed, target_hint=target_name or None, enable_aim_snap=snap_aim)
        res = await self.executor.execute(parsed, self.latest_frame)
        if res.error:
            self.log(f"  [mcp exec err] {parsed.raw} -> {res.error}")
            return {"ok": False, "error": res.error, "command": parsed.raw, "safety": safety_info}
        self.log(f"  [mcp exec] {parsed.raw}")
        return {"ok": True, "command": parsed.raw, "safety": safety_info}

    async def mcp_click(
        self,
        *,
        x: int | None = None,
        y: int | None = None,
        target: str | None = None,
        element_id: int | None = None,
        button: str = "left",
        double: bool = False,
        confirm_approved: bool = False,
    ) -> dict[str, Any]:
        if self.paused:
            return {"ok": False, "paused": True, "error": f"JARVIS is paused ({self.pause_reason}). Resume first."}
        sw, sh = self.screen_size
        fw, fh = self.frame_size
        target_name = (target or "").strip()
        fx, fy = x, y
        if element_id is not None:
            el = next((e for e in self.latest_ui.elements if e.id == element_id), None)
            if el is None:
                await self._refresh_ui_only()
                el = next((e for e in self.latest_ui.elements if e.id == element_id), None)
            if el is None:
                return {"ok": False, "error": f"UI element #{element_id} not found on current window."}
            fx = max(0, min(fw - 1, round(el.cx * fw / max(sw, 1))))
            fy = max(0, min(fh - 1, round(el.cy * fh / max(sh, 1))))
            target_name = target_name or el.name
        elif (fx is None or fy is None) and target_name:
            await self._refresh_ui_only()
            el = find_best_ui_element(self.latest_ui, target_name, screen_size=(sw, sh))
            if el is None:
                return {"ok": False, "error": f"UI target {target_name!r} not found on screen."}
            fx = max(0, min(fw - 1, round(el.cx * fw / max(sw, 1))))
            fy = max(0, min(fh - 1, round(el.cy * fh / max(sh, 1))))
            target_name = el.name
        if fx is None or fy is None:
            return {"ok": False, "error": "Provide (x, y), element_id, or target name."}
        fx_c = max(0, min(fw - 1, int(fx)))
        fy_c = max(0, min(fh - 1, int(fy)))
        if self.latest_ui.elements and not target_name:
            fx_c, fy_c, snapped = aim_ui_snap(self.latest_ui, fx_c, fy_c, screen_size=(sw, sh), frame_size=(fw, fh))
            if snapped is not None:
                target_name = snapped.name
        btn = button if button in ("left", "right", "middle") else "left"
        raw = f"double {fx_c} {fy_c}" if double else f"click {fx_c} {fy_c} {btn}"
        return await self._mcp_checked_exec(raw, target_name=target_name, snap_aim=True, confirm_approved=confirm_approved)

    async def mcp_type_text(
        self,
        text: str,
        *,
        target: str | None = None,
        element_id: int | None = None,
        press_enter: bool = False,
        confirm_approved: bool = False,
    ) -> dict[str, Any]:
        if self.paused:
            return {"ok": False, "paused": True, "error": f"JARVIS is paused ({self.pause_reason}). Resume first."}
        if target or element_id is not None:
            click_res = await self.mcp_click(target=target, element_id=element_id, confirm_approved=confirm_approved)
            if not click_res.get("ok"):
                return click_res
            await asyncio.sleep(0.08)
        escaped = text.replace("\\", "\\\\").replace('"', '\\"')
        res = await self._mcp_checked_exec(f'type "{escaped}"', target_name=target or "", confirm_approved=confirm_approved)
        if not res.get("ok"):
            return res
        if press_enter:
            enter_res = await self._mcp_checked_exec("press return", target_name=target or "", confirm_approved=confirm_approved)
            return {"ok": enter_res.get("ok", False), "typed": res, "enter": enter_res}
        return res

    async def mcp_press_key(self, keys: str, *, confirm_approved: bool = False) -> dict[str, Any]:
        if self.paused:
            return {"ok": False, "paused": True, "error": f"JARVIS is paused ({self.pause_reason}). Resume first."}
        clean_keys = "+".join(p.strip().lower() for p in keys.split("+") if p.strip())
        if not clean_keys:
            return {"ok": False, "error": "Empty key combination."}
        return await self._mcp_checked_exec(f"press {clean_keys}", confirm_approved=confirm_approved)

    async def mcp_scroll(self, dy: int = 450, dx: int = 0, x: int | None = None, y: int | None = None) -> dict[str, Any]:
        if self.paused:
            return {"ok": False, "paused": True, "error": f"JARVIS is paused ({self.pause_reason}). Resume first."}
        fw, fh = self.frame_size
        sx = max(0, min(fw - 1, int(x if x is not None else fw // 2)))
        sy = max(0, min(fh - 1, int(y if y is not None else fh // 2)))
        return await self._mcp_checked_exec(f"scroll {sx} {sy} {int(dx)} {int(dy)}")

    async def screen_and_ui_loop(self) -> None:
        """Continuously capture live screen + foreground UI Automation elements."""
        last_jpeg = b""
        capture_warned = False
        seq = 0
        last_ui_at = 0.0
        with mss.MSS() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            self.screen_size = (int(mon["width"]), int(mon["height"]))
            while True:
                try:
                    t_cap = self.clock.now()
                    shot = sct.grab(mon)
                    img = Image.frombytes("RGB", shot.size, shot.rgb)
                    img.thumbnail((1280, 720))
                    self.frame_size = (img.width, img.height)
                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=75)
                    jpeg = buf.getvalue()
                    changed = jpeg != last_jpeg
                    seq += 1
                    self.latest_jpeg = jpeg
                    self.latest_frame = Frame(
                        jpeg=jpeg,
                        width=img.width,
                        height=img.height,
                        t=t_cap,
                        seq=seq,
                        changed=changed,
                        meta={"display": 1},
                    )
                    last_jpeg = jpeg
                    capture_warned = False

                    now = time.monotonic()
                    if not self.busy and (changed or now - last_ui_at >= 3.0):
                        try:
                            self.latest_ui = await asyncio.to_thread(capture_foreground_ui)
                        except Exception:
                            pass
                        last_ui_at = now
                except asyncio.CancelledError:
                    return
                except Exception as exc:
                    if not capture_warned:
                        self.log(f"Screen capture note: {exc}")
                        capture_warned = True
                await asyncio.sleep(1.0 if self.voice_enabled else 2.2)


_VALID_TEXT_RE = re.compile(r"^[\u0020-\u007E\u0900-\u097F\s]+$")
_NOISE_HALLUCINATIONS = {
    "hello",
    "hi",
    "hey",
    "bye",
    "thanks",
    "thank you",
    "you",
    "okay",
    "ok",
    "yes",
    "no",
    "hmm",
    "uh",
    "um",
    "the",
    "a",
}
_VALID_ONE_WORD_COMMANDS = {
    "stop",
    "cancel",
    "click",
    "undo",
    "redo",
    "copy",
    "paste",
    "cut",
    "save",
    "back",
    "forward",
    "reload",
    "refresh",
    "minimize",
    "maximize",
    "again",
    "enter",
    "escape",
    "backspace",
    "mute",
    "unmute",
    "screenshot",
    "find",
    "print",
}


def _is_valid_voice_command(text: str) -> bool:
    stripped = text.strip()
    if len(stripped) < 3 or not _VALID_TEXT_RE.match(stripped):
        return False
    lowered = stripped.lower().strip(" .,!?")
    if lowered in _NOISE_HALLUCINATIONS:
        return False
    words = lowered.split()
    if len(words) == 1 and words[0] not in _VALID_ONE_WORD_COMMANDS:
        return False
    return True


def _has_real_speech(pcm: bytes, rate: int, *, noise_db: float = -55.0, min_db: float = -41.0) -> bool:
    """Require at least 3 voiced 30 ms frames above room floor so noise/clicks never stall Whisper."""
    step = max(2, int(rate * 0.03) * 2)
    thresh = max(min_db, min(-30.0, noise_db + 9.0))
    voiced_frames = 0
    for off in range(0, len(pcm), step):
        chunk = pcm[off : off + step]
        if len(chunk) < step // 2:
            break
        if rms_dbfs(chunk) > thresh:
            voiced_frames += 1
            if voiced_frames >= 3:
                return True
    return False


def _reset_vad_utterance(vad: EnergyVAD) -> None:
    """Reset active speech buffers while preserving the calibrated room noise floor."""
    vad.noise_db = max(-60.0, min(-35.0, vad.noise_db))
    vad._active = False
    vad._voiced_samples = 0
    vad._silent_samples = 0
    vad._steady_samples = 0
    vad._peak_db = -120.0
    vad._buf.clear()
    vad._pre.clear()


async def voice_loop(op: JarvisDesktopOperator) -> None:
    """Zero-backlog voice loop: persistent VAD noise floor, single-queue EarlyTranscriber & auto-recovery."""
    try:
        stt = await asyncio.to_thread(make_stt, op.cfg.stt, op.cfg)
        if hasattr(stt, "warm"):
            op.log(f"Warming up {stt.name}...")
            await stt.warm()
        op.log(f"Voice engine ready ({stt.name}, lang={op.stt_language}, early=on). Speak any command.")
    except Exception as exc:
        op.log(f"Voice listener unavailable: {exc}")
        return

    loop = asyncio.get_running_loop()
    q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=160)
    rate = 16000
    blocksize = rate * 30 // 1000

    def _safe_put(data: bytes) -> None:
        try:
            q.put_nowait(data)
        except asyncio.QueueFull:
            try:
                q.get_nowait()
                q.put_nowait(data)
            except Exception:
                pass

    def audio_cb(indata, _frames, _t, _status) -> None:
        if op.mic_muted or not op.voice_enabled or op.busy or op.speaking_tts:
            return
        try:
            loop.call_soon_threadsafe(_safe_put, bytes(indata))
        except RuntimeError:
            pass

    def drain_queue() -> None:
        while not q.empty():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                break

    def _sync_stt_lang() -> None:
        lang = "" if op.stt_language == "auto" else op.stt_language
        if hasattr(stt, "language_hint"):
            stt.language_hint = lang
        elif hasattr(stt, "language"):
            stt.language = lang

    vad = EnergyVAD(
        rate=rate,
        margin_db=10.5,
        min_db=-41.0,
        start_ms=90,
        hangover_ms=360,
        noise_escape_ms=650,
    )
    early: EarlyTranscriber | None = None

    while True:
        try:
            with sd.RawInputStream(samplerate=rate, channels=1, dtype="int16", blocksize=blocksize, callback=audio_cb):
                while True:
                    pcm = await q.get()
                    if op.mic_muted or not op.voice_enabled or op.speaking_tts:
                        if not op.busy:
                            if early:
                                early.cancel()
                                early = None
                            _reset_vad_utterance(vad)
                            drain_queue()
                        continue

                    if vad._active and early is not None:
                        _sync_stt_lang()
                        early.feed(pcm, vad.utterance)

                    for ev in vad.feed(pcm, emit_speech=False):
                        if ev.kind == "start":
                            op.brain_label = "Hearing..."
                            early = EarlyTranscriber(
                                stt=stt,
                                rate=rate,
                                pause_ms=200,
                                margin_db=10.5,
                                min_db=-41.0,
                                noise_db=vad.noise_db,
                            )
                            asyncio.create_task(op._refresh_ui_only())
                        elif ev.kind == "end":
                            _reset_vad_utterance(vad)
                            drain_queue()
                            duration_s = len(ev.pcm) / (2 * rate)
                            if (
                                duration_s < 0.25
                                or not heard_speech(ev.pcm, rate)
                                or not _has_real_speech(ev.pcm, rate, noise_db=vad.noise_db)
                            ):
                                if early:
                                    early.cancel()
                                    early = None
                                op.brain_label = "Listening"
                                op.mic_muted = False
                                continue

                            op.mic_muted = True
                            op.brain_label = "Transcribing..."
                            t_stt = time.perf_counter()
                            used_early = False
                            text = ""
                            dispatched = False
                            try:
                                _sync_stt_lang()
                                if early is not None:
                                    early_res = await asyncio.wait_for(early.take(), timeout=6.5)
                                    early = None
                                    if early_res:
                                        text = clean_transcript(early_res)
                                        used_early = True
                                if not text:
                                    raw = await asyncio.wait_for(stt.transcribe(ev.pcm, rate), timeout=6.5)
                                    text = clean_transcript(raw)
                            except asyncio.TimeoutError:
                                if early:
                                    early.cancel()
                                    early = None
                                op.log("Voice STT timeout (>6.5s) — skipped stale audio chunk.")
                                text = ""
                            except Exception as exc:
                                if early:
                                    early.cancel()
                                    early = None
                                op.log(f"Voice STT error: {exc}")
                                text = ""
                            finally:
                                drain_queue()

                            stt_ms = int((time.perf_counter() - t_stt) * 1000)
                            op.last_stt_ms = stt_ms
                            text = transliterate_devanagari_to_hinglish(text)

                            if not text or not _is_valid_voice_command(text):
                                if text:
                                    op.log(f"Ignored short/noise audio: {text!r}")
                                op.brain_label = "Listening"
                                op.mic_muted = False
                                continue

                            woke, wake_clean = strip_wake_prefix(text, require_wake=op.wake_word_only)
                            if not woke:
                                op.log(f"Ignored (waiting for 'Hey Jarvis'): {text!r}")
                                op.brain_label = "Listening"
                                op.mic_muted = False
                                continue
                            if wake_clean:
                                text = wake_clean

                            lowered = text.lower().strip(" .!?")
                            tag = "EARLY " if used_early else ""
                            op.log(f"Heard ({tag}{stt_ms} ms): {text!r}")
                            if lowered in {"stop listening", "pause voice", "jarvis sleep"}:
                                op.voice_enabled = False
                                op.brain_label = "Listening"
                                op.mic_muted = False
                                op.log("Voice listening paused.")
                                break
                            if lowered in {"stop", "cancel", "jarvis stop"}:
                                await op.stop_task()
                                op.brain_label = "Listening"
                                op.mic_muted = False
                                break

                            dispatched = await op.dispatch_command(text, source="voice")
                            if not dispatched:
                                op.brain_label = "Listening"
                                op.mic_muted = False
                            break
        except asyncio.CancelledError:
            return
        except Exception as exc:
            op.log(f"Microphone stream note ({exc}) — reconnecting in 1.5s...")
            if early:
                early.cancel()
                early = None
            _reset_vad_utterance(vad)
            op.mic_muted = False
            await asyncio.sleep(1.5)


async def _ollama_status(url: str) -> tuple[bool, list[str]]:
    try:
        async with httpx.AsyncClient(timeout=1.5) as http:
            r = await http.get(f"{url.rstrip('/')}/models")
            if r.status_code != 200:
                return False, []
            data = r.json().get("data") or []
            names = [f"ollama:{item['id']}" for item in data if item.get("id")]
            return True, names
    except Exception:
        return False, []


async def _warm_ollama_bg(op: JarvisDesktopOperator) -> None:
    """Lightweight discovery only — never pin 8 GB in VRAM until a vision fallback actually runs."""
    try:
        ok, models = await _ollama_status(op.cfg.base_url_unchecked("ollama"))
        if ok and models:
            op.available_models = models
    except Exception:
        pass


def _hub_endpoint_path() -> Path:
    return Path.home() / ".freefall" / "jarvis-hub.json"


def build_app(op: JarvisDesktopOperator, *, port: int = 8780, mcp_token: str | None = None) -> Starlette:
    ollama_cache = {"ok": False, "ts": 0.0}
    hub_token = mcp_token or secrets.token_hex(24)

    def _is_same_origin(req: Request) -> bool:
        origin = req.headers.get("origin") or ""
        if not origin:
            return True
        return origin.rstrip("/") in {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    def _has_token(req: Request) -> bool:
        presented = req.headers.get("x-jarvis-token") or ""
        return bool(presented) and hmac.compare_digest(presented, hub_token)

    def _require_dashboard_auth(req: Request) -> JSONResponse | None:
        if _has_token(req):
            return None
        if not _is_same_origin(req):
            return JSONResponse({"ok": False, "error": "forbidden origin"}, status_code=403)
        return None

    def _require_mcp_auth(req: Request) -> JSONResponse | None:
        if not _has_token(req):
            return JSONResponse({"ok": False, "error": "unauthorized MCP bridge call"}, status_code=401)
        return None

    async def _index_uwp_bg() -> None:
        try:
            uwp = await asyncio.to_thread(index_uwp_apps)
            if uwp:
                op.uwp_apps = uwp
                op.log(f"Indexed {len(uwp)} Microsoft Store / UWP apps.")
        except Exception:
            pass

    @asynccontextmanager
    async def lifespan(_: Starlette):
        loop = asyncio.get_running_loop()
        op.start_input_monitor(loop)
        ep = _hub_endpoint_path()
        try:
            ep.parent.mkdir(parents=True, exist_ok=True)
            ep.write_text(json.dumps({"port": port, "pid": os.getpid(), "token": hub_token}), encoding="utf-8")
        except Exception:
            pass
        op.log(f"Indexed {len(op.installed_apps)} Windows apps. Hub live on http://127.0.0.1:{port}")
        tasks = [
            asyncio.create_task(op.screen_and_ui_loop()),
            asyncio.create_task(voice_loop(op)),
            asyncio.create_task(_warm_ollama_bg(op)),
            asyncio.create_task(_index_uwp_bg()),
        ]
        try:
            yield
        finally:
            try:
                if ep.exists():
                    data = json.loads(ep.read_text(encoding="utf-8"))
                    if data.get("token") == hub_token:
                        ep.unlink(missing_ok=True)
            except Exception:
                pass
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if op.monitor:
                op.monitor.stop()

    async def index(_: Request) -> HTMLResponse:
        return HTMLResponse(DASHBOARD_HTML)

    async def status(_: Request) -> JSONResponse:
        now_m = time.monotonic()
        if (now_m - ollama_cache["ts"]) > 3.0 and not op.busy:
            ollama_url = op.cfg.base_url_unchecked("ollama")
            ollama_ok, models = await _ollama_status(ollama_url)
            ollama_cache["ok"] = ollama_ok
            ollama_cache["ts"] = now_m
            if models:
                op.available_models = models
        return JSONResponse(
            {
                "ollama_ok": ollama_cache["ok"],
                "model": op.cfg.provider,
                "available_models": op.available_models or [op.cfg.provider],
                "voice_enabled": op.voice_enabled,
                "partial_voice": op.partial_voice,
                "mode": op.mode,
                "speak_replies": op.speak_replies,
                "smooth_cursor": op.smooth_cursor,
                "wake_word_only": op.wake_word_only,
                "stt_language": op.stt_language,
                "busy": op.busy,
                "paused": op.paused,
                "pause_reason": op.pause_reason,
                "active_task_id": op._current_task_id,
                "brain_label": op.brain_label,
                "last_latency_ms": op.last_latency_ms,
                "window_title": op.latest_ui.window_title,
                "ui_elements": len(op.latest_ui.elements),
                "apps_count": len(op.installed_apps) + len(op.uwp_apps),
                "pending_confirm": op.pending_confirm,
                "logs": list(op.logs),
            }
        )

    async def api_run(req: Request) -> JSONResponse:
        if err := _require_dashboard_auth(req):
            return err
        data = await req.json()
        res = await op.start_task_tracked(str(data.get("text") or ""), source="dashboard")
        return JSONResponse(res)

    async def api_voice_toggle(req: Request) -> JSONResponse:
        if err := _require_dashboard_auth(req):
            return err
        op.voice_enabled = not op.voice_enabled
        op.mic_muted = False
        op.log(f"Voice assistant {'ENABLED' if op.voice_enabled else 'PAUSED'}.")
        return JSONResponse({"voice_enabled": op.voice_enabled})

    async def api_prefs(req: Request) -> JSONResponse:
        if err := _require_dashboard_auth(req):
            return err
        data = await req.json()
        if data.get("mode") in ("drive", "dry-run"):
            op.mode = data["mode"]
            op.executor = op._make_executor()
            op.safety_gate = op._make_safety_gate()
        if isinstance(data.get("model"), str) and ":" in data["model"]:
            op.cfg.provider = data["model"]
            asyncio.create_task(_warm_ollama_bg(op))
        if "partial_voice" in data:
            op.partial_voice = bool(data["partial_voice"])
        if "speak_replies" in data:
            op.speak_replies = bool(data["speak_replies"])
        if "smooth_cursor" in data:
            op.smooth_cursor = bool(data["smooth_cursor"])
        if "wake_word_only" in data:
            op.wake_word_only = bool(data["wake_word_only"])
        if data.get("stt_language") in ("auto", "en", "hi"):
            op.stt_language = data["stt_language"]
        op.log(
            f"Preferences: model={op.cfg.provider}, mode={op.mode}, lang={op.stt_language}, "
            f"partial={op.partial_voice}, speak={op.speak_replies}, smooth={op.smooth_cursor}, wake={op.wake_word_only}"
        )
        return JSONResponse({"ok": True})

    async def api_pause(req: Request) -> JSONResponse:
        if err := _require_dashboard_auth(req):
            return err
        return JSONResponse(op.pause_task("Paused via API"))

    async def api_resume(req: Request) -> JSONResponse:
        if err := _require_dashboard_auth(req):
            return err
        return JSONResponse(op.resume_task())

    async def api_stop(req: Request) -> JSONResponse:
        if err := _require_dashboard_auth(req):
            return err
        return JSONResponse({"stopped": await op.stop_task()})

    async def api_confirm(req: Request) -> JSONResponse:
        if err := _require_dashboard_auth(req):
            return err
        data = await req.json()
        ok = await op.send_confirm(bool(data.get("approved")))
        return JSONResponse({"sent": ok})

    async def api_clear_logs(req: Request) -> JSONResponse:
        if err := _require_dashboard_auth(req):
            return err
        op.logs.clear()
        return JSONResponse({"cleared": True})

    async def api_unload(req: Request) -> JSONResponse:
        if err := _require_dashboard_auth(req):
            return err
        base_url = op.cfg.base_url_unchecked("ollama").removesuffix("/v1")
        unloaded = []
        try:
            async with httpx.AsyncClient(timeout=3.0) as http:
                ps = await http.get(f"{base_url}/api/ps")
                models = [m.get("name") for m in (ps.json().get("models") or [])] if ps.status_code == 200 else []
                for mname in models:
                    if mname:
                        await http.post(f"{base_url}/api/generate", json={"model": mname, "keep_alive": 0})
                        unloaded.append(mname)
        except Exception:
            pass
        op.log(f"Freed Ollama memory: {unloaded or 'already idle'}")
        return JSONResponse({"unloaded": unloaded})

    async def api_screen(_: Request) -> Response:
        if op.latest_jpeg:
            return Response(op.latest_jpeg, media_type="image/jpeg")
        return Response(status_code=204)

    # ---- Authenticated MCP Bridge Routes (used when jarvis_mcp_server attaches to live Hub) ----
    async def api_mcp_status(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        return JSONResponse(await op.mcp_status_dict())

    async def api_mcp_screen(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        include_ui = req.query_params.get("include_ui") == "1"
        return JSONResponse(await op.mcp_get_screen(include_ui=include_ui))

    async def api_mcp_ui(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        data = await req.json()
        return JSONResponse(
            await op.mcp_find_ui_targets(
                query=data.get("query"),
                region=data.get("region"),
                limit=int(data.get("limit") or 40),
            )
        )

    async def api_mcp_click(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        data = await req.json()
        return JSONResponse(
            await op.mcp_click(
                x=data.get("x"),
                y=data.get("y"),
                target=data.get("target"),
                element_id=data.get("element_id"),
                button=str(data.get("button") or "left"),
                double=bool(data.get("double")),
                confirm_approved=bool(data.get("confirm_approved")),
            )
        )

    async def api_mcp_type(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        data = await req.json()
        return JSONResponse(
            await op.mcp_type_text(
                str(data.get("text") or ""),
                target=data.get("target"),
                element_id=data.get("element_id"),
                press_enter=bool(data.get("press_enter")),
                confirm_approved=bool(data.get("confirm_approved")),
            )
        )

    async def api_mcp_press(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        data = await req.json()
        return JSONResponse(
            await op.mcp_press_key(str(data.get("keys") or ""), confirm_approved=bool(data.get("confirm_approved")))
        )

    async def api_mcp_scroll(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        data = await req.json()
        return JSONResponse(
            await op.mcp_scroll(
                dy=int(data.get("dy", 450)),
                dx=int(data.get("dx", 0)),
                x=data.get("x"),
                y=data.get("y"),
            )
        )

    async def api_mcp_run_task(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        data = await req.json()
        return JSONResponse(await op.start_task_tracked(str(data.get("instruction") or ""), source="mcp"))

    async def api_mcp_pause(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        data = await req.json() if req.headers.get("content-length") else {}
        return JSONResponse(op.pause_task(str(data.get("reason") or "Paused via MCP")))

    async def api_mcp_resume(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        return JSONResponse(op.resume_task())

    async def api_mcp_stop(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        stopped = await op.stop_task()
        return JSONResponse({"ok": True, "stopped": stopped, "task_id": op._current_task_id})

    async def api_mcp_task_status(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        tid = req.query_params.get("task_id")
        return JSONResponse(op.get_task_status_dict(tid))

    async def api_mcp_confirm(req: Request) -> JSONResponse:
        if err := _require_mcp_auth(req):
            return err
        data = await req.json()
        sent = await op.send_confirm(bool(data.get("approved")))
        if not bool(data.get("approved")):
            op.pending_confirm = None
        return JSONResponse({"ok": True, "sent": sent})

    return Starlette(
        routes=[
            Route("/", index),
            Route("/api/status", status),
            Route("/api/run", api_run, methods=["POST"]),
            Route("/api/voice/toggle", api_voice_toggle, methods=["POST"]),
            Route("/api/prefs", api_prefs, methods=["POST"]),
            Route("/api/pause", api_pause, methods=["POST"]),
            Route("/api/resume", api_resume, methods=["POST"]),
            Route("/api/stop", api_stop, methods=["POST"]),
            Route("/api/confirm", api_confirm, methods=["POST"]),
            Route("/api/logs/clear", api_clear_logs, methods=["POST"]),
            Route("/api/unload", api_unload, methods=["POST"]),
            Route("/api/screen.jpg", api_screen),
            Route("/api/mcp/status", api_mcp_status),
            Route("/api/mcp/screen", api_mcp_screen),
            Route("/api/mcp/ui", api_mcp_ui, methods=["POST"]),
            Route("/api/mcp/click", api_mcp_click, methods=["POST"]),
            Route("/api/mcp/type", api_mcp_type, methods=["POST"]),
            Route("/api/mcp/press", api_mcp_press, methods=["POST"]),
            Route("/api/mcp/scroll", api_mcp_scroll, methods=["POST"]),
            Route("/api/mcp/run_task", api_mcp_run_task, methods=["POST"]),
            Route("/api/mcp/pause_task", api_mcp_pause, methods=["POST"]),
            Route("/api/mcp/resume_task", api_mcp_resume, methods=["POST"]),
            Route("/api/mcp/stop_task", api_mcp_stop, methods=["POST"]),
            Route("/api/mcp/task_status", api_mcp_task_status),
            Route("/api/mcp/confirm", api_mcp_confirm, methods=["POST"]),
        ],
        lifespan=lifespan,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="JARVIS / Freefall Single-Shot Windows Operator")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8780)
    parser.add_argument("--brain", default="ws://127.0.0.1:8765/v1/session")
    parser.add_argument("--no-voice", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--hands-free", action="store_true")  # kept for CLI compatibility
    parser.add_argument("--no-speak", action="store_true")
    parser.add_argument("--open-browser", action="store_true")
    args = parser.parse_args()

    op = JarvisDesktopOperator(
        brain_url=args.brain,
        voice_enabled=not args.no_voice,
        mode="dry-run" if args.dry_run else "drive",
        speak_replies=not args.no_speak,
    )
    app = build_app(op, port=args.port)
    if args.open_browser:
        webbrowser.open(f"http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
