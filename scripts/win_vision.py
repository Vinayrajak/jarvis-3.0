"""Always-on Windows 11 Screen & UI Automation Awareness + Installed App Indexer.

Maintains a live snapshot of:
- Current foreground window (title, process/app name, bounds)
- All visible open windows (for instant window switching)
- Deep interactive & text UI Automation controls on the foreground window
  (depth up to 14, bounded to 250 ms) with exact physical pixel centers (cx, cy)
- Spatial + fuzzy UI element matching ("left side", "right side", "top", "bottom")
- Installed Windows Start Menu shortcuts + App Paths
"""

from __future__ import annotations

from collections import deque
import ctypes
from dataclasses import dataclass
from difflib import SequenceMatcher
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import time
import unicodedata
import winreg

import uiautomation as auto


INTERACTIVE_TYPES = {
    "ButtonControl": "button",
    "EditControl": "input",
    "DocumentControl": "editor",
    "TabItemControl": "tab",
    "MenuItemControl": "menu",
    "MenuBarItemControl": "menu",
    "HyperlinkControl": "link",
    "ListItemControl": "item",
    "TreeItemControl": "item",
    "DataItemControl": "item",
    "CheckBoxControl": "checkbox",
    "RadioButtonControl": "radio",
    "ComboBoxControl": "combo",
    "CustomControl": "option",
    "TextControl": "text",
}

WEB_APP_FALLBACKS: dict[str, str] = {
    "canva": "https://www.canva.com",
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "figma": "https://www.figma.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "notion": "https://www.notion.so",
    "linkedin": "https://www.linkedin.com",
    "instagram": "https://www.instagram.com",
    "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com",
    "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com",
    "google docs": "https://docs.google.com",
    "docs": "https://docs.google.com",
    "google sheets": "https://sheets.google.com",
    "sheets": "https://sheets.google.com",
    "google meet": "https://meet.google.com",
    "whatsapp web": "https://web.whatsapp.com",
}

COMMON_APP_ALIASES: dict[str, str] = {
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "files": "explorer.exe",
    "this pc": "explorer.exe",
    "my computer": "explorer.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "vs code": "Code.exe",
    "vscode": "Code.exe",
    "visual studio code": "Code.exe",
    "task manager": "taskmgr.exe",
    "control panel": "control.exe",
    "device manager": "devmgmt.msc",
    "snipping tool": "SnippingTool.exe",
    "word": "WINWORD.EXE",
    "excel": "EXCEL.EXE",
    "powerpoint": "POWERPNT.EXE",
    "vlc": "vlc.exe",
    "spotify": "Spotify.exe",
    "discord": "Discord.exe",
    "whatsapp": "whatsapp:",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "wifi settings": "ms-settings:network-wifi",
    "wi-fi settings": "ms-settings:network-wifi",
    "bluetooth settings": "ms-settings:bluetooth",
    "display settings": "ms-settings:display",
    "sound settings": "ms-settings:sound",
    "audio settings": "ms-settings:sound",
    "battery settings": "ms-settings:batterysaver",
    "update settings": "ms-settings:windowsupdate",
    "windows update": "ms-settings:windowsupdate",
    "apps settings": "ms-settings:appsfeatures",
    "recycle bin": "shell:RecycleBinFolder",
    "microsoft store": "ms-windows-store:",
    "store": "ms-windows-store:",
    "clock": "ms-clock:",
    "camera": "microsoft.windows.camera:",
    "photos": "ms-photos:",
}

_SENSITIVE_UI_NAME_RE = re.compile(
    r"(?:"
    r"\b(?:sk-|gh[pousr]_|xox[baprs]-|bearer\b|otp\b)"
    r"|@|://|www\."
    r"|\b(?:password|passcode|secret|token|api[ _-]?key|verification code)\b"
    r"|[\w-]{26}"
    r"|(?:\d[ -]?){6}"
    r")",
    re.I,
)


def is_sensitive_ui_name(name: str) -> bool:
    """Reject UI control labels containing tokens, keys, emails, OTPs, or secrets (Jiwa cleanName guard)."""
    if not name or len(name) > 96:
        return len(name) > 96
    if any(unicodedata.category(ch) in ("Cc", "Cf") for ch in name):
        return True
    return bool(_SENSITIVE_UI_NAME_RE.search(name))

USER_FOLDERS: dict[str, Path] = {
    "downloads": Path.home() / "Downloads",
    "download": Path.home() / "Downloads",
    "documents": Path.home() / "Documents",
    "document": Path.home() / "Documents",
    "desktop": Path.home() / "Desktop",
    "pictures": Path.home() / "Pictures",
    "screenshots": Path.home() / "Pictures" / "Screenshots",
    "music": Path.home() / "Music",
    "videos": Path.home() / "Videos",
}


def run_system_action(action: str) -> str:
    """Execute safe laptop-wide Windows system controls (media keys, brightness)."""
    import subprocess

    act = action.strip().lower()
    vk_map = {
        "media_play_pause": 0xB3,
        "media_next": 0xB0,
        "media_prev": 0xB1,
        "media_stop": 0xB2,
    }
    if act in vk_map:
        vk = vk_map[act]
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
        return f"ok:{act}"
    if act in ("brightness_up", "brightness_down"):
        delta = 15 if act == "brightness_up" else -15
        ps = (
            "$b = (Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction SilentlyContinue).CurrentBrightness; "
            f"if ($null -ne $b) {{ $n = [Math]::Max(5, [Math]::Min(100, [int]$b + ({delta}))); "
            "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods).WmiSetBrightness(1, $n) }"
        )
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return "ok:brightness" if res.returncode == 0 else f"brightness_err:{res.returncode}"
    return f"unknown_sys_action:{act}"


@dataclass(frozen=True)
class UIElementInfo:
    id: int
    role: str
    name: str
    cx: int
    cy: int
    w: int
    h: int


@dataclass
class ScreenContext:
    window_title: str = ""
    elements: list[UIElementInfo] = None  # type: ignore[assignment]
    captured_at: float = 0.0

    def __post_init__(self) -> None:
        if self.elements is None:
            self.elements = []

    def format_table(
        self,
        max_items: int = 80,
        screen_size: tuple[int, int] = (1920, 1080),
        frame_size: tuple[int, int] = (1280, 720),
    ) -> str:
        """Format UI elements in screenshot (frame_size) pixel coordinates."""
        if not self.elements:
            return "(no UI elements detected)"
        sw, sh = screen_size
        fw, fh = frame_size
        lines = []
        for el in self.elements[:max_items]:
            fx = max(0, min(fw - 1, round(el.cx * fw / max(sw, 1))))
            fy = max(0, min(fh - 1, round(el.cy * fh / max(sh, 1))))
            lines.append(f'#{el.id} {el.role} "{el.name}" @({fx},{fy})')
        return "\n".join(lines)


def index_start_menu_apps() -> dict[str, Path]:
    """Scan Windows Start Menu .lnk shortcuts + top-level Desktop links quickly (<50 ms)."""
    apps: dict[str, Path] = {}
    start_roots = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    for root in start_roots:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            key = lnk.stem.strip().lower()
            if key and "uninstall" not in key and "readme" not in key:
                apps.setdefault(key, lnk)
    desktop = Path.home() / "Desktop"
    if desktop.exists():
        # Non-recursive on Desktop so large nested project folders never stall startup
        for lnk in desktop.glob("*.lnk"):
            key = lnk.stem.strip().lower()
            if key and "uninstall" not in key and "readme" not in key:
                apps.setdefault(key, lnk)
    return apps


def index_uwp_apps(timeout_s: float = 2.5) -> dict[str, str]:
    """Discover Microsoft Store / UWP AppUserModelIDs (`shell:AppsFolder\\<id>`) quickly."""
    apps: dict[str, str] = {}
    ps = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"
    )
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return apps
        data = json.loads(res.stdout)
        rows = data if isinstance(data, list) else ([data] if isinstance(data, dict) else [])
        for row in rows:
            name = str(row.get("Name") or "").strip().lower()
            appid = str(row.get("AppID") or "").strip()
            if name and appid and "uninstall" not in name and "readme" not in name:
                apps.setdefault(name, f"shell:AppsFolder\\{appid}")
    except Exception:
        pass
    return apps


def lookup_app_path(exe_name: str) -> str | None:
    found = shutil.which(exe_name)
    if found:
        return found
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
        try:
            with winreg.OpenKey(hive, subkey) as key:
                val, _ = winreg.QueryValueEx(key, "")
                if val and Path(val).exists():
                    return str(val)
        except OSError:
            continue
    return None


def list_open_windows() -> list[tuple[int, str]]:
    """Return list of (hwnd, window_title) for visible top-level windows."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    windows: list[tuple[int, str]] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title and title not in {"Program Manager", "Windows Input Experience"}:
            windows.append((hwnd, title))
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return windows


def focus_window_matching(query: str) -> str | None:
    """Bring the first visible window whose title matches `query` to the foreground."""
    q = query.strip().lower()
    if not q:
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    for hwnd, title in list_open_windows():
        if q in title.lower():
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            return title
    return None


def capture_foreground_ui(
    max_elements: int = 140,
    max_depth: int = 18,
    time_budget_s: float = 0.25,
) -> ScreenContext:
    """Read foreground window title and visible UI Automation elements within a strict 250 ms budget."""
    t0 = time.perf_counter()
    with auto.UIAutomationInitializerInThread():
        fg = auto.GetForegroundControl()
        if fg is None:
            return ScreenContext(window_title="", elements=[], captured_at=time.monotonic())

        win_title = (fg.Name or "").strip()[:100]
        elements: list[UIElementInfo] = []
        seen: set[tuple[str, int, int]] = set()

        queue: deque[tuple[auto.Control, int]] = deque([(fg, 0)])
        idx = 0
        while queue and len(elements) < max_elements:
            if (time.perf_counter() - t0) > time_budget_s:
                break
            ctrl, depth = queue.popleft()
            if depth > max_depth:
                continue
            try:
                try:
                    if ctrl.IsOffscreen:
                        continue
                except Exception:
                    pass
                ctype = ctrl.ControlTypeName
                role = INTERACTIVE_TYPES.get(ctype)
                if role:
                    if role == "button":
                        try:
                            if ctrl.GetTogglePattern() is not None:
                                role = "switch"
                        except Exception:
                            pass
                    is_pw = False
                    try:
                        is_pw = bool(ctrl.IsPassword)
                    except Exception:
                        pass
                    if not is_pw:
                        rect = ctrl.BoundingRectangle
                        if rect and rect.width() >= 6 and rect.height() >= 6:
                            name = " ".join((ctrl.Name or "").split())[:60]
                            if name and is_sensitive_ui_name(name):
                                name = ""
                            # Keep actionable/named controls, skip noisy unnamed Custom/Text
                            if (name and (role not in ("text", "option") or len(name) <= 50)) or role in ("input", "editor"):
                                cx = int((rect.left + rect.right) / 2)
                                cy = int((rect.top + rect.bottom) / 2)
                                if cx >= 0 and cy >= 0:
                                    sig = (name.lower(), cx // 8, cy // 8)
                                    if sig not in seen:
                                        seen.add(sig)
                                        idx += 1
                                        elements.append(
                                            UIElementInfo(
                                                id=idx,
                                                role=role,
                                                name=name or f"({role})",
                                                cx=cx,
                                                cy=cy,
                                                w=int(rect.width()),
                                                h=int(rect.height()),
                                            )
                                        )
                if depth < max_depth:
                    children = ctrl.GetChildren()
                    for ch in children[:60]:
                        queue.append((ch, depth + 1))
            except Exception:
                continue

        return ScreenContext(window_title=win_title, elements=elements, captured_at=time.monotonic())


def _in_region(el: UIElementInfo, region: str | None, screen_size: tuple[int, int]) -> bool:
    if not region:
        return True
    sw, sh = screen_size
    if region == "left":
        return el.cx <= sw * 0.48
    if region == "right":
        return el.cx >= sw * 0.52
    if region == "top":
        return el.cy <= sh * 0.40
    if region == "bottom":
        return el.cy >= sh * 0.60
    return True


def _norm_tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def find_best_ui_element(
    ctx: ScreenContext,
    query: str,
    *,
    role_hint: str | None = None,
    region_hint: str | None = None,
    screen_size: tuple[int, int] = (1920, 1080),
) -> UIElementInfo | None:
    """Match a spoken element name against the live UI element cache with optional spatial hint."""
    q = " ".join(query.lower().strip().split())
    if not q or not ctx.elements:
        return None
    q_tokens = _norm_tokens(q)

    def _search(require_region: bool) -> UIElementInfo | None:
        best_score = 0.0
        best_el: UIElementInfo | None = None
        for el in ctx.elements:
            if role_hint and el.role != role_hint:
                continue
            if require_region and not _in_region(el, region_hint, screen_size):
                continue
            name_l = el.name.lower()
            if not name_l or name_l.startswith("("):
                continue
            # Prefer non-plain-text interactive controls slightly when names tie
            role_bonus = 0.03 if el.role != "text" else 0.0
            if name_l == q:
                return el
            if q in name_l:
                score = 0.88 + (len(q) / max(len(name_l), 1)) * 0.09 + role_bonus
            elif name_l in q:
                score = 0.82 + (len(name_l) / max(len(q), 1)) * 0.09 + role_bonus
            else:
                el_tokens = _norm_tokens(name_l)
                overlap = (len(q_tokens & el_tokens) / max(len(q_tokens), 1)) if q_tokens else 0.0
                seq = SequenceMatcher(None, q, name_l).ratio()
                score = max(seq, overlap * 0.88) + role_bonus
            if score > best_score:
                best_score = score
                best_el = el
        return best_el if best_score >= 0.65 else None

    hit = _search(require_region=bool(region_hint))
    if hit is not None or not region_hint:
        return hit
    return _search(require_region=False)


def find_ordinal_ui_element(
    ctx: ScreenContext,
    ordinal: int,
    kind: str = "link",
    *,
    region_hint: str | None = None,
    screen_size: tuple[int, int] = (1920, 1080),
) -> UIElementInfo | None:
    """Locate the Nth visible link/result/button/tab/input on screen (1-based, -1 for last)."""
    if not ctx.elements or ordinal == 0:
        return None
    _, sh = screen_size
    role_map = {
        "link": {"link"},
        "result": {"link"},
        "url": {"link"},
        "button": {"button"},
        "tab": {"tab"},
        "input": {"input", "editor"},
        "field": {"input", "editor"},
        "item": {"item", "option", "link"},
        "option": {"option", "item", "button"},
    }
    wanted_roles = role_map.get(kind.lower(), {"link"})
    candidates = [
        el
        for el in ctx.elements
        if el.role in wanted_roles
        and _in_region(el, region_hint, screen_size)
        and el.name
        and not el.name.startswith("(")
        and len(el.name.strip()) >= 2
    ]
    if kind.lower() in ("link", "result", "url"):
        # Skip top browser chrome/bookmark strip (top ~13% of screen) when page links exist below
        page_links = [el for el in candidates if el.cy >= int(sh * 0.13)]
        if page_links:
            candidates = page_links
    candidates.sort(key=lambda e: (e.cy, e.cx))
    if not candidates:
        return None
    if ordinal < 0:
        return candidates[-1]
    idx = ordinal - 1
    return candidates[idx] if 0 <= idx < len(candidates) else None


def find_local_file(query: str, roots: list[Path] | None = None) -> Path | None:
    """Locate an in-system file or folder matching `query` inside Desktop/Downloads/Documents."""
    q = " ".join(re.findall(r"[a-z0-9.]+", query.lower()))
    if not q or len(q) < 2:
        return None
    search_roots = roots or [
        Path.home() / "Desktop",
        Path.home() / "Downloads",
        Path.home() / "Documents",
    ]
    q_tokens = set(q.split())
    best_score = 0.0
    best_path: Path | None = None
    for root in search_roots:
        if not root.exists():
            continue
        try:
            entries = list(root.iterdir())[:120]
        except OSError:
            continue
        for entry in entries:
            name_l = entry.name.lower()
            stem_l = entry.stem.lower()
            if name_l == q or stem_l == q:
                return entry
            if q in name_l:
                score = 0.85 + len(q) / max(len(name_l), 1) * 0.10
            else:
                tokens = set(re.findall(r"[a-z0-9]+", stem_l))
                overlap = (len(q_tokens & tokens) / max(len(q_tokens), 1)) if q_tokens else 0.0
                score = overlap * 0.80
            if score > best_score:
                best_score = score
                best_path = entry
    return best_path if best_score >= 0.72 else None


def _aim_words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", text or "").lower()))


def _aim_name_score(name: str, target: str) -> int:
    a = _aim_words(name)
    b = _aim_words(target)
    if not a or not b:
        return 0
    if a == b:
        return 3
    if len(b) >= 2 and f" {b} " in f" {a} ":
        return 2
    if len(a) >= 2 and f" {a} " in f" {b} ":
        return 2
    return 0


def aim_ui_snap(
    ctx: ScreenContext,
    x_frame: int,
    y_frame: int,
    target_hint: str | None = None,
    *,
    screen_size: tuple[int, int] = (1920, 1080),
    frame_size: tuple[int, int] = (1280, 720),
) -> tuple[int, int, UIElementInfo | None]:
    """Snap a model's slightly off-center click onto the matching accessible UI control (Jiwa `aim()`).

    Returns `(snapped_x_frame, snapped_y_frame, matched_element_or_None)`.
    """
    if not ctx.elements:
        return x_frame, y_frame, None
    sw, sh = max(screen_size[0], 1), max(screen_size[1], 1)
    fw, fh = max(frame_size[0], 1), max(frame_size[1], 1)
    px = x_frame * sw / fw
    py = y_frame * sh / fh

    def _gap(el: UIElementInfo) -> float:
        left = el.cx - el.w / 2.0
        top = el.cy - el.h / 2.0
        dx = max(left - px, 0.0, px - (left + el.w))
        dy = max(top - py, 0.0, py - (top + el.h))
        return math.hypot(dx, dy)

    def _area(el: UIElementInfo) -> float:
        return float(max(el.w, 1) * max(el.h, 1))

    def _to_frame(cx: float, cy: float) -> tuple[int, int]:
        return (
            max(0, min(fw - 1, round(cx * fw / sw))),
            max(0, min(fh - 1, round(cy * fh / sh))),
        )

    def _snap_pos(el: UIElementInfo) -> tuple[int, int]:
        if el.role in ("input", "editor") and _gap(el) == 0.0:
            left = el.cx - el.w / 2.0
            if (left + 2) < px < (left + el.w - 2):
                return x_frame, max(0, min(fh - 1, round(el.cy * fh / sh)))
        return _to_frame(float(el.cx), float(el.cy))

    reach = 0.10 * max(sw, sh)
    if target_hint:
        best_score = 0
        found: list[UIElementInfo] = []
        for el in ctx.elements:
            if el.role == "text" or el.name.startswith("("):
                continue
            sc = _aim_name_score(el.name, target_hint)
            if not sc or _gap(el) > reach:
                continue
            if sc > best_score:
                best_score = sc
                found = []
            if sc == best_score:
                found.append(el)
        found.sort(key=lambda e: (_gap(e), _area(e)))
        if found:
            first = found[0]
            second = found[1] if len(found) > 1 else None
            if not (second and (_gap(second) - _gap(first)) < 4 and _gap(first) > 0):
                sx, sy = _snap_pos(first)
                return sx, sy, first
        else:
            far = sorted(
                (el for el in ctx.elements if _aim_name_score(el.name, target_hint) == 3 and _gap(el) <= 2.0 * reach),
                key=lambda e: (_gap(e), _area(e)),
            )
            if far:
                near = far[0]
                other = far[1] if len(far) > 1 else None
                if not (other and _gap(other) < 2.0 * _gap(near)):
                    sx, sy = _to_frame(float(near.cx), float(near.cy))
                    return sx, sy, near

    under = sorted(
        (el for el in ctx.elements if _gap(el) == 0.0 and el.role != "text"),
        key=_area,
    )
    if not under:
        return x_frame, y_frame, None
    picked = under[0]
    sx, sy = _snap_pos(picked)
    return sx, sy, picked


def _minimum_jerk(t: float) -> float:
    return t * t * t * (10.0 + t * (-15.0 + 6.0 * t))


def build_human_path(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    duration_ms: int | None = None,
    step_ms: float = 12.0,
) -> list[tuple[int, int, float]]:
    """Generate a fast minimum-jerk human cursor path (Jiwa `motion.js` adapted for low latency)."""
    dx = x1 - x0
    dy = y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 2.0:
        return [(round(x1), round(y1), 0.0)]

    if duration_ms is None:
        # Fast desktop responsiveness: 75 ms to 195 ms regardless of span
        raw_ms = 75.0 + 28.0 * math.log2(1.0 + dist / 45.0)
        duration_ms = max(75, min(195, round(raw_ms)))

    steps = max(4, round(duration_ms / step_ms))
    ux, uy = -dy / dist, dx / dist
    arc_amp = min(22.0, dist * 0.055) * (1.0 if (int(x1) + int(y1)) % 2 == 0 else -1.0)
    rng = random.Random(int(x0 * 31 + y1 * 17))
    points: list[tuple[int, int, float]] = []
    dt_s = duration_ms / float(steps) / 1000.0
    for i in range(1, steps + 1):
        u = i / float(steps)
        s = _minimum_jerk(u)
        bend = math.sin(math.pi * u) * arc_amp
        jitter = rng.uniform(-0.8, 0.8) * (1.0 - u) if i < steps else 0.0
        px = round(x0 + dx * s + ux * bend + jitter)
        py = round(y0 + dy * s + uy * bend + jitter)
        points.append((px, py, dt_s))
    points[-1] = (round(x1), round(y1), dt_s)
    return points


def smooth_move_with_backend(backend: object, x0: int, y0: int, x1: int, y1: int) -> None:
    """Glide the cursor smoothly along `build_human_path` using Freefall's `SendInput` `OUR_TAG` backend."""
    from freefall.act.events import OSEvent

    post = getattr(backend, "post", None)
    if not callable(post):
        return
    for px, py, dt_s in build_human_path(x0, y0, x1, y1):
        post(OSEvent(kind="mouse_move", x=float(px), y=float(py)))
        if dt_s > 0:
            time.sleep(dt_s)

