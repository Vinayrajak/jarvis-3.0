"""Universal sub-second Windows 11 & browser instant command matcher + multi-step splitter.

Supports English, Hindi & Hinglish commands across the ENTIRE Windows 11 laptop:
- Tab controls without accidental tab-shifting ("opened tab close kro" -> active Ctrl+W)
- Full-laptop OS controls: volume, mute, brightness, media play/pause/next/prev,
  window snap left/right, virtual desktops, screenshot, Explorer new folder, Settings pages
- Repeated navigation/scroll ("scroll down", "niche scroll karo", "next tab", "volume up")
- Spatial & named UI Automation clicks ("click Settings", "left side mein Extensions par click karo")
- Installed Windows apps & folders in English/Hinglish ("Notepad kholo", "open Task Manager")
- Deterministic multi-step chains ("open notepad, type hello, and save")
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from urllib.parse import quote_plus

from hinglish_brain import parse_number_command, transliterate_devanagari_to_hinglish
from win_vision import (
    COMMON_APP_ALIASES,
    USER_FOLDERS,
    WEB_APP_FALLBACKS,
    ScreenContext,
    find_best_ui_element,
    find_ordinal_ui_element,
)
from freefall import instant as ff_instant


@dataclass
class FastPlan:
    description: str
    lines: list[str]
    open_target: str | None = None
    focus_window: str | None = None
    sys_action: str | None = None
    research_topic: str | None = None
    repeatable: bool = False
    used_ui_lookup: bool = False


_POLITE_PREFIX = re.compile(
    r"^(?:hey\s+jarvis|jarvis|freefall|please|can\s+you|could\s+you|ok|okay|ab|accha|acha|yaar|bhai|pehle|pahle|firstly)[,\s]+",
    re.I,
)
_POLITE_SUFFIX = re.compile(r"[\s,.!?]+(?:please|yaar|bhai|na)?$", re.I)

# Devanagari -> Hinglish/English quick normalizations for Whisper Hindi/auto mode
_DEVANAGARI_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("बंद करो", "band karo"),
    ("बंद कर दो", "band karo"),
    ("खोलो", "kholo"),
    ("खोल दो", "kholo"),
    ("सेलेक्ट करो", "select karo"),
    ("सेलेक्ट करना", "select karo"),
    ("सर्च करो", "search"),
    ("नीचे स्क्रॉल करो", "niche scroll karo"),
    ("नीचे जाओ", "scroll down"),
    ("नीचे स्क्रॉल", "niche scroll"),
    ("स्क्रॉल डाउन", "scroll down"),
    ("ऊपर स्क्रॉल करो", "upar scroll karo"),
    ("ऊपर जाओ", "scroll up"),
    ("ऊपर स्क्रॉल", "upar scroll"),
    ("स्क्रॉल अप", "scroll up"),
    ("नया टैब", "new tab"),
    ("टैब", "tab"),
    ("पहला", "first"),
    ("दूसरा", "second"),
    ("तीसरा", "third"),
    ("चौथा", "fourth"),
    ("पांचवा", "fifth"),
    ("आखिरी", "last"),
    ("लिंक", "link"),
    ("रिजल्ट", "result"),
    ("बटन", "button"),
    ("कैनवा", "canva"),
    ("क्रॉम", "chrome"),
    ("क्रोम", "chrome"),
    ("यूट्यूब", "youtube"),
    ("गूगल", "google"),
    ("नोटपैड", "notepad"),
    ("डाउनलोड्स", "downloads"),
    ("डाउनलोड", "downloads"),
    ("डेस्कटॉप", "desktop"),
    ("डॉक्यूमेंट्स", "documents"),
    ("सेटिंग्स", "settings"),
    ("रीसाइकल बिन", "recycle bin"),
    ("टेक्स्ट", "text"),
    ("पूरा", "pura"),
    ("सब", "sab"),
    ("वापस जाओ", "go back"),
    ("आगे जाओ", "go forward"),
    ("बैक", "back"),
    ("आवाज़ बढ़ाओ", "volume up"),
    ("आवाज़ कम करो", "volume down"),
    ("म्यूट", "mute"),
    ("ब्राइटनेस बढ़ाओ", "brightness up"),
    ("ब्राइटनेस कम करो", "brightness down"),
    ("स्क्रीनशॉट", "screenshot"),
    ("कॉपी", "copy"),
    ("पेस्ट", "paste"),
    ("सेव", "save"),
    ("प्रिंट", "print"),
    ("क्लिक करो", "click karo"),
    ("क्लिक", "click"),
    ("ये", "ye"),
    ("यह", "ye"),
    ("इस", "is"),
    ("करो", "karo"),
    ("कर दो", "karo"),
    ("जाओ", "jao"),
    ("और", "and"),
    ("फिर", "phir"),
    ("को", "ko"),
    ("में", "mein"),
    ("पर", "par"),
)

# Common Whisper phonetic variants of Hinglish words
_PHONETIC_FIXES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bchat\s+gpt\b", re.I), "chatgpt"),
    (re.compile(r"\byou\s+tube\b", re.I), "youtube"),
    (re.compile(r"\s+dot\s+(com|org|net|io|ai|in|co|dev|app|edu|gov|tv|me)\b", re.I), r".\1"),
    (re.compile(r"([a-z0-9-])\.\s+(com|org|net|io|ai|in|co|dev|app|edu|gov|tv|me)\b", re.I), r"\1.\2"),
    (re.compile(r"\b(?:kro|crow|krow|carlo)\b", re.I), "karo"),
    (re.compile(r"\bkarna(?:\s+hai)?\b", re.I), "karo"),
    (re.compile(r"\bbandh\b", re.I), "band"),
    (re.compile(r"\bkhol\s+do\b", re.I), "kholo"),
    (re.compile(r"\bkar\s+do\b", re.I), "karo"),
    (re.compile(r"\bope[nm]ed\b", re.I), "opened"),
    (re.compile(r"\bpoora\b", re.I), "pura"),
    (re.compile(r"\bpehla\b", re.I), "first"),
    (re.compile(r"\bdusra|doosra\b", re.I), "second"),
    (re.compile(r"\btisra|teesra\b", re.I), "third"),
    (re.compile(r"\bchautha\b", re.I), "fourth"),
    (re.compile(r"\bwifi\b", re.I), "wifi"),
    (re.compile(r"\bwi-fi\b", re.I), "wifi"),
)

_NEW_TAB_RE = re.compile(
    r"^(?:open\s+(?:a\s+)?new\s+tab|new\s+tab(?:\s+(?:open(?:\s+karo)?|kholo))?|naya\s+tab\s+(?:open\s+karo|kholo))(?:\s+(?:in|on|me|mein)\s+(chrome|google\s+chrome|edge|browser))?$",
    re.I,
)
_CLOSE_TAB_RE = re.compile(
    r"^(?:"
    r"close\s+(?:(?:the|this|that|current|currently|active|opened|open|present)\s+)*tab(?:\s+(?:now|please|in\s+(?:chrome|edge|browser)))?"
    r"|(?:(?:the|this|that|ye|yeh|is|current|currently|active|opened|open|jo)\s+)*tab(?:\s+ko)?\s+(?:close|band)(?:\s+karo)?"
    r"|(?:close|band)\s+(?:karo\s+)?(?:(?:the|this|that|ye|yeh|current|opened|open)\s+)*tab"
    r")$",
    re.I,
)
_REOPEN_TAB_RE = re.compile(
    r"^(?:reopen|undo\s+close|restore)\s+(?:the\s+|last\s+|closed\s+)?tab$",
    re.I,
)
_SWITCH_TAB_NUM_RE = re.compile(
    r"^(?:switch\s+(?:to\s+)?|go\s+to\s+|open\s+)?(?:tab\s*(?:number\s*)?([1-9])|([1-9])(?:st|nd|rd|th)?\s+tab|last\s+tab)$",
    re.I,
)
_SWITCH_TAB_RE = re.compile(
    r"^(?:switch\s+(?:to\s+)?(?:the\s+)?|go\s+to\s+(?:the\s+)?|)(next|previous|prev)\s+tab$",
    re.I,
)
_CLOSE_WINDOW_RE = re.compile(
    r"^(?:"
    r"close\s+(?:this\s+|current\s+|the\s+|active\s+)?(?:window|app|application)"
    r"|(?:this|ye|yeh|current)\s+(?:window|app)(?:\s+ko)?\s+(?:close|band)\s+karo"
    r"|close\s+(notepad|calculator|calc|paint|explorer|file\s+explorer|chrome|edge|vs\s*code|vscode|cmd|terminal|settings|task\s+manager)"
    r"|(notepad|calculator|calc|paint|explorer|chrome|edge|vs\s*code|vscode|cmd|terminal|settings)\s+(?:ko\s+)?(?:close|band)\s+karo"
    r")$",
    re.I,
)
_SWITCH_APP_RE = re.compile(
    r"^(?:switch\s+to|focus(?:\s+on)?|bring\s+up|go\s+to|show)\s+(?:the\s+)?(.+?)(?:\s+(?:window|app))?$",
    re.I,
)
_DOMAIN_RE = re.compile(
    r"^(?:https?://)?(?:[a-z0-9-]+\.)+(?:com|org|net|io|ai|in|co|dev|app|edu|gov|tv|me)(?:/[^\s]*)?$",
    re.I,
)
_SEARCH_SITE_RE = re.compile(
    r"^(?:search|open|go\s+to|visit|load|browse|google)\s+(?:for\s+)?(.+?)(?:\s+(?:in|on|me|mein)\s+(?:the\s+|a\s+)?(?:new\s+tab|chrome|browser|google|youtube))?$",
    re.I,
)
_YOUTUBE_SEARCH_RE = re.compile(r"^(?:search|play|find)\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+youtube$", re.I)
_OPEN_APP_RE = re.compile(
    r"^(?:open\s+(?:the\s+)?(.+?)(?:\s+(?:app|application|folder|page))?|(.+?)\s+(?:app|folder)?\s*(?:open\s+karo|kholo))$",
    re.I,
)
_RESEARCH_DOC_RE = re.compile(
    r"^(?:"
    r"(?:chatgpt\s+(?:mein|me|pe|par)\s+(?:jaake|jake|ja\s+ke)?\s*)?(?:do\s+)?research\s+(?:on|about)?\s*(.+?)(?:\s+(?:and|aur)\s+(?:create|make|bana(?:o|\s+ke)|save|download).*)?"
    r"|(?:mujhe\s+)?(.+?)\s+(?:par|pe)\s+research\s+karo(?:\s+(?:aur|and).*)?"
    r"|(?:create|make|write|download)\s+(?:a\s+)?(?:doc|word|document)(?:\s+file)?\s+(?:on|about|for)\s+(.+?)"
    r"|(.+?)\s+(?:ki|ka)\s+(?:doc|word|research)\s+file\s+(?:banao|bana\s+do|download\s+karo)"
    r")$",
    re.I,
)
_CHATGPT_ASK_RE = re.compile(
    r"^(?:"
    r"(?:open\s+)?chatgpt(?:\.com)?\s+(?:mein|me|pe|par)\s+(?:jaake|jake|ja\s+ke)?\s*(.+?)\s+(?:search|pucho|ask|likho)(?:\s+karo)?"
    r"|(?:ask|search)\s+(?:on\s+)?chatgpt(?:\.com)?\s+(?:about|for|to)?\s*(.+?)"
    r"|(?:search|ask)\s+(.+?)\s+(?:on|in)\s+chatgpt(?:\.com)?"
    r"|open\s+chatgpt(?:\.com)?\s+(?:and|then)\s+(?:search|ask)\s+(?:for\s+)?(.+?)"
    r")$",
    re.I,
)
_SCROLL_RE = re.compile(
    r"^(?:scroll\s+(up|down)(?:\s+(\d+))?|(niche|neeche|down|upar|up)\s+scroll(?:\s+karo)?|scroll\s+(up|down)\s+karo)$",
    re.I,
)
_FIND_RE = re.compile(r"^(?:find|search\s+on\s+page\s+for)\s+(.+)$", re.I)
_TYPE_IN_RE = re.compile(r"^(?:type|write|likho|enter)\s+(.+?)\s+(?:in|into|on)\s+(?:the\s+)?(.+)$", re.I)
_TYPE_PLAIN_RE = re.compile(r"^(?:(?:type|write|likho)\s+(.+)|(.+?)\s+(?:type\s+karo|likho|likh\s+do))$", re.I)
_ORDINAL_WORDS: dict[str, int] = {
    "first": 1,
    "1st": 1,
    "1": 1,
    "second": 2,
    "2nd": 2,
    "2": 2,
    "third": 3,
    "3rd": 3,
    "3": 3,
    "fourth": 4,
    "4th": 4,
    "4": 4,
    "fifth": 5,
    "5th": 5,
    "5": 5,
    "last": -1,
}
_ORDINAL_CLICK_RE = re.compile(
    r"^(?:click(?:\s+on)?|open|select|press|tap)\s+(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\s+(link|result|button|option|item|field|input)(?:\s+(?:on\s+the\s+)?(left|right|top|bottom)(?:\s+side)?)?$"
    r"|^(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\s+(link|result|button|option|item)(?:\s+(?:par|pe))?\s+(?:click|kholo|open)(?:\s+karo)?$"
    r"|^(?:click(?:\s+on)?|open)\s+(?:the\s+|this\s+)?(link|result)$"
    r"|^(?:this|ye|yeh|is)?\s*(link|result)(?:\s+(?:par|pe|ko))?\s+(?:click|kholo|open)(?:\s+karo)?$",
    re.I,
)
_DRIVE_OPEN_RE = re.compile(r"^(?:open\s+)?([a-z])\s+drive(?:\s+kholo)?$", re.I)

_CLICK_PATTERNS = [
    re.compile(r"^(?:(double|right)[\s-]+)?click\s+(?:on\s+)?(?:the\s+)?(.+)$", re.I),
    re.compile(r"^(?:select|choose|pick|tap|press)\s+(?:on\s+)?(?:the\s+)?(.+)$", re.I),
    re.compile(r"^(.+?)\s+(?:par|pe)\s+click(?:\s+karo)?$", re.I),
    re.compile(r"^(.+?)\s+(?:select|choose|pick)\s+karo$", re.I),
    re.compile(r"^(?:click|select|choose)\s+karo\s+(.+)$", re.I),
]
_REGION_RE = re.compile(
    r"\b(?:on\s+the\s+|at\s+the\s+|in\s+the\s+|screen\s+ke\s+)?(left|right|top|bottom)(?:\s+side)?(?:\s+(?:mein|me|pe|par|of\s+the\s+screen))?\b",
    re.I,
)
_FILLER_WORDS = re.compile(
    r"\b(?:the|button|tab|link|icon|option|menu|item|written|likha|hai|hain|us|par|pe|is|mein|me|side|screen|ke|where|ko)\b",
    re.I,
)

# Multi-step delimiters: ordered cleanly; avoid splitting URLs or normal phrases
_STEP_SPLIT_RE = re.compile(
    r"\s*(?:;+|->|\band\s+then\b|\baur\s+phir\b|\bthen\b|\bphir\b|\bfir\b|\buske\s+baad\b|\bafter\s+that\b|\bnext\s+step\b|,\s+and\s+|,\s*)\s*",
    re.I,
)


def _clean(text: str) -> str:
    s = " ".join(text.strip().split())
    for src, dst in _DEVANAGARI_REPLACEMENTS:
        if src in s:
            s = s.replace(src, f" {dst} ")
    s = transliterate_devanagari_to_hinglish(s)
    for pat, repl in _PHONETIC_FIXES:
        s = pat.sub(repl, s)
    s = " ".join(s.split())
    for _ in range(3):
        s2 = _POLITE_PREFIX.sub("", s).strip()
        if s2 == s:
            break
        s = s2
    return _POLITE_SUFFIX.sub("", s).strip()


def _to_frame_xy(cx: int, cy: int, screen_w: int, screen_h: int, frame_w: int, frame_h: int) -> tuple[int, int]:
    fx = max(0, min(frame_w - 1, round(cx * frame_w / max(screen_w, 1))))
    fy = max(0, min(frame_h - 1, round(cy * frame_h / max(screen_h, 1))))
    return fx, fy


def _extract_region_and_target(raw_target: str) -> tuple[str | None, str]:
    region: str | None = None
    if m := _REGION_RE.search(raw_target):
        region = m.group(1).lower()
    stripped = _REGION_RE.sub(" ", raw_target)
    stripped = _FILLER_WORDS.sub(" ", stripped)
    cleaned = " ".join(stripped.split()).strip(" '\".,!?")
    return region, cleaned


def match_fast_plan(
    text: str,
    ui_ctx: ScreenContext | None = None,
    *,
    screen_size: tuple[int, int] = (1920, 1080),
    frame_size: tuple[int, int] = (1280, 720),
    installed_apps: dict[str, Path] | None = None,
    last_scroll: tuple[float, int, int] | None = None,
    now: float | None = None,
    pointer: tuple[int, int] | None = None,
) -> FastPlan | None:
    """Return a deterministic single-step plan, or None for multi-step / vision planner."""
    s = _clean(text)
    if not s:
        return None
    low = s.lower()
    sw, sh = screen_size
    fw, fh = frame_size

    # 0. Autonomous Research -> Doc & Direct ChatGPT Ask (lightweight, skips heavy vision LLM)
    if m := _RESEARCH_DOC_RE.match(s):
        topic = (m.group(1) or m.group(2) or m.group(3) or m.group(4) or "").strip(" '\".,!?")
        topic = re.sub(r"\s+(?:and|aur)\s+(?:create|make|save|download|banao).*$", "", topic, flags=re.I).strip()
        if topic:
            url = f"https://chatgpt.com/?q={quote_plus('Research in detail with structured sections and key takeaways: ' + topic)}"
            return FastPlan(
                description=f"Research & download .docx for {topic!r}",
                open_target=url,
                research_topic=topic,
                lines=[],
            )

    if m := _CHATGPT_ASK_RE.match(s):
        q = (m.group(1) or m.group(2) or m.group(3) or m.group(4) or "").strip(" '\".,!?")
        if q:
            url = f"https://chatgpt.com/?q={quote_plus(q)}"
            return FastPlan(description=f"Ask ChatGPT: {q!r}", open_target=url, lines=[])

    # 0.5 Browser tab controls FIRST so "opened tab close kro" never gets confused with switching/closing windows
    if _CLOSE_TAB_RE.match(s):
        return FastPlan(description="Close current tab", lines=["press control+w"], repeatable=True)

    if _REOPEN_TAB_RE.match(s):
        return FastPlan(description="Reopen closed tab", lines=["press control+shift+t"], repeatable=True)

    if m := _NEW_TAB_RE.match(s):
        app = (m.group(1) or "").strip().lower()
        focus = "msedge" if "edge" in app else ("chrome" if "chrome" in app else None)
        return FastPlan(description="Open new browser tab", focus_window=focus, lines=["press control+t"], repeatable=True)

    if m := _SWITCH_TAB_NUM_RE.match(s):
        if "last tab" in low:
            return FastPlan(description="Switch to last tab", lines=["press control+9"], repeatable=True)
        num = m.group(1) or m.group(2)
        return FastPlan(description=f"Switch to tab {num}", lines=[f"press control+{num}"], repeatable=True)

    if m := _SWITCH_TAB_RE.match(s):
        direction = m.group(1).lower()
        key = "control+shift+tab" if direction in ("previous", "prev") else "control+tab"
        return FastPlan(description=f"Switch to {direction} tab", lines=[f"press {key}"], repeatable=True)

    # 1. Close window / app (explicitly AFTER tab checks)
    if m := _CLOSE_WINDOW_RE.match(s):
        app = (m.group(1) or m.group(2) or "").strip()
        if app:
            return FastPlan(description=f"Close {app}", focus_window=app, lines=["press alt+f4"], repeatable=False)
        return FastPlan(description="Close current window", lines=["press alt+f4"], repeatable=True)

    # 2. Full-laptop universal shortcuts, window management & volume
    simple_keys: dict[str, tuple[str, list[str], bool]] = {
        "copy": ("Copy selection", ["press control+c"], True),
        "copy that": ("Copy selection", ["press control+c"], True),
        "copy link": ("Copy current URL", ["press control+l", "wait 80", "press control+c"], True),
        "copy url": ("Copy current URL", ["press control+l", "wait 80", "press control+c"], True),
        "copy current url": ("Copy current URL", ["press control+l", "wait 80", "press control+c"], True),
        "open copied link": ("Open copied link", ["press control+t", "wait 120", "press control+v", "wait 60", "press return"], True),
        "paste link": ("Open copied link", ["press control+t", "wait 120", "press control+v", "wait 60", "press return"], True),
        "paste and go": ("Open copied link", ["press control+t", "wait 120", "press control+v", "wait 60", "press return"], True),
        "paste": ("Paste clipboard", ["press control+v"], True),
        "paste it": ("Paste clipboard", ["press control+v"], True),
        "cut": ("Cut selection", ["press control+x"], True),
        "undo": ("Undo", ["press control+z"], True),
        "redo": ("Redo", ["press control+y"], True),
        "select all": ("Select all", ["press control+a"], False),
        "select all text": ("Select all text", ["press control+a"], False),
        "select text": ("Select all text", ["press control+a"], False),
        "select the text": ("Select all text", ["press control+a"], False),
        "select everything": ("Select all", ["press control+a"], False),
        "pura text select karo": ("Select all text", ["press control+a"], False),
        "text select karo": ("Select all text", ["press control+a"], False),
        "sab select karo": ("Select all", ["press control+a"], False),
        "select line": ("Select current line", ["press home", "press shift+end"], True),
        "line select karo": ("Select current line", ["press home", "press shift+end"], True),
        "copy all": ("Copy all", ["press control+a", "wait 50", "press control+c"], False),
        "copy all text": ("Copy all text", ["press control+a", "wait 50", "press control+c"], False),
        "pura copy karo": ("Copy all", ["press control+a", "wait 50", "press control+c"], False),
        "sab copy karo": ("Copy all", ["press control+a", "wait 50", "press control+c"], False),
        "delete all": ("Clear all text", ["press control+a", "wait 50", "press backspace"], False),
        "clear all": ("Clear all text", ["press control+a", "wait 50", "press backspace"], False),
        "save": ("Save file", ["press control+s"], True),
        "save file": ("Save file", ["press control+s"], True),
        "print": ("Print", ["press control+p"], False),
        "find": ("Find on page", ["press control+f"], False),
        "new folder": ("Create new folder", ["press control+shift+n"], True),
        "create new folder": ("Create new folder", ["press control+shift+n"], True),
        "new window": ("Open new window", ["press control+n"], True),
        "press enter": ("Press Enter", ["press return"], True),
        "enter": ("Press Enter", ["press return"], True),
        "hit enter": ("Press Enter", ["press return"], True),
        "press escape": ("Press Escape", ["press escape"], True),
        "escape": ("Press Escape", ["press escape"], True),
        "backspace": ("Backspace", ["press backspace"], True),
        "switch window": ("Switch window", ["press alt+tab"], True),
        "next window": ("Switch window", ["press alt+tab"], True),
        "window switch karo": ("Switch window", ["press alt+tab"], True),
        "minimize window": ("Minimize window", ["press win+down"], True),
        "minimize": ("Minimize window", ["press win+down"], True),
        "maximize window": ("Maximize window", ["press win+up"], True),
        "maximize": ("Maximize window", ["press win+up"], True),
        "snap left": ("Snap window left", ["press win+left"], True),
        "window left": ("Snap window left", ["press win+left"], True),
        "split left": ("Snap window left", ["press win+left"], True),
        "snap right": ("Snap window right", ["press win+right"], True),
        "window right": ("Snap window right", ["press win+right"], True),
        "split right": ("Snap window right", ["press win+right"], True),
        "show desktop": ("Show desktop", ["press win+d"], False),
        "minimize all": ("Show desktop", ["press win+d"], False),
        "desktop dikhao": ("Show desktop", ["press win+d"], False),
        "task view": ("Open Task View", ["press win+tab"], False),
        "next desktop": ("Next virtual desktop", ["press control+win+right"], True),
        "previous desktop": ("Previous virtual desktop", ["press control+win+left"], True),
        "quick settings": ("Open Quick Settings", ["press win+a"], False),
        "notifications": ("Open Notifications", ["press win+n"], False),
        "search windows": ("Search Windows", ["press win+s"], False),
        "screenshot": ("Take screenshot", ["press win+shift+s"], True),
        "take screenshot": ("Take screenshot", ["press win+shift+s"], True),
        "take a screenshot": ("Take screenshot", ["press win+shift+s"], True),
        "screenshot lo": ("Take screenshot", ["press win+shift+s"], True),
        "refresh": ("Reload / Refresh", ["press control+r"], True),
        "refresh page": ("Reload page", ["press control+r"], True),
        "reload": ("Reload page", ["press control+r"], True),
        "go back": ("Go back", ["press alt+left"], True),
        "back": ("Go back", ["press alt+left"], True),
        "go forward": ("Go forward", ["press alt+right"], True),
        "forward": ("Go forward", ["press alt+right"], True),
        "zoom in": ("Zoom in", ["press control+="], True),
        "zoom out": ("Zoom out", ["press control+-"], True),
        "scroll top": ("Scroll to top", ["press control+home"], False),
        "scroll to top": ("Scroll to top", ["press control+home"], False),
        "scroll bottom": ("Scroll to bottom", ["press control+end"], False),
        "scroll to bottom": ("Scroll to bottom", ["press control+end"], False),
        "page down": ("Page down", ["press pagedown"], True),
        "page up": ("Page up", ["press pageup"], True),
        "volume up": ("Increase volume", ["press volumeup", "press volumeup", "press volumeup"], True),
        "increase volume": ("Increase volume", ["press volumeup", "press volumeup", "press volumeup"], True),
        "volume badhao": ("Increase volume", ["press volumeup", "press volumeup", "press volumeup"], True),
        "awaz badhao": ("Increase volume", ["press volumeup", "press volumeup", "press volumeup"], True),
        "volume down": ("Decrease volume", ["press volumedown", "press volumedown", "press volumedown"], True),
        "decrease volume": ("Decrease volume", ["press volumedown", "press volumedown", "press volumedown"], True),
        "volume kam karo": ("Decrease volume", ["press volumedown", "press volumedown", "press volumedown"], True),
        "awaz kam karo": ("Decrease volume", ["press volumedown", "press volumedown", "press volumedown"], True),
        "mute": ("Toggle mute", ["press mute"], True),
        "unmute": ("Toggle mute", ["press mute"], True),
        "mute volume": ("Toggle mute", ["press mute"], True),
        "mute audio": ("Toggle mute", ["press mute"], True),
    }
    if low in simple_keys:
        desc, lines, rep = simple_keys[low]
        return FastPlan(description=desc, lines=lines, repeatable=rep)

    # 3. Laptop-wide hardware media & brightness system actions
    sys_aliases: dict[str, tuple[str, str, bool]] = {
        "play pause": ("Play / Pause media", "media_play_pause", True),
        "pause music": ("Play / Pause media", "media_play_pause", True),
        "play music": ("Play / Pause media", "media_play_pause", True),
        "pause video": ("Play / Pause media", "media_play_pause", True),
        "play video": ("Play / Pause media", "media_play_pause", True),
        "next song": ("Next media track", "media_next", True),
        "next track": ("Next media track", "media_next", True),
        "previous song": ("Previous media track", "media_prev", True),
        "previous track": ("Previous media track", "media_prev", True),
        "brightness up": ("Increase brightness", "brightness_up", True),
        "increase brightness": ("Increase brightness", "brightness_up", True),
        "brightness badhao": ("Increase brightness", "brightness_up", True),
        "brightness down": ("Decrease brightness", "brightness_down", True),
        "decrease brightness": ("Decrease brightness", "brightness_down", True),
        "brightness kam karo": ("Decrease brightness", "brightness_down", True),
    }
    if low in sys_aliases:
        desc, sys_act, rep = sys_aliases[low]
        return FastPlan(description=desc, lines=[], sys_action=sys_act, repeatable=rep)

    # 4. Switch to an already-open window by app/title
    if m := _SWITCH_APP_RE.match(s):
        target_app = m.group(1).strip()
        if target_app and len(target_app) <= 45 and not re.search(r"\b(?:and|then|phir)\b", target_app.lower()):
            return FastPlan(description=f"Focus {target_app}", focus_window=target_app, lines=[])

    # 5. Scroll (English + Hinglish, repeatable!)
    if m := _SCROLL_RE.match(s):
        dir_word = (m.group(1) or m.group(3) or m.group(4) or "down").lower()
        is_up = dir_word in ("up", "upar")
        dy = -450 if is_up else 450
        if m.group(2):
            dy = dy * min(5, max(1, int(m.group(2))))
        return FastPlan(
            description=f"Scroll {'up' if is_up else 'down'}",
            lines=[f"scroll {fw // 2} {fh // 2} 0 {dy}"],
            repeatable=True,
        )

    # 6. Find text on current window/page
    if (m := _FIND_RE.match(s)) and "file" not in low:
        q_txt = m.group(1).strip().strip("'\"")
        if q_txt and not re.search(r"\b(?:and|then|phir)\b", q_txt.lower()):
            return FastPlan(
                description=f"Find {q_txt!r}",
                lines=["press control+f", "wait 120", f'type "{q_txt}"', "wait 80", "press return"],
                repeatable=True,
            )

    # 7. Type into a named UI element OR type plain text directly
    if (m := _TYPE_IN_RE.match(s)) and ui_ctx is not None:
        txt = m.group(1).strip().strip("'\"")
        region, target_name = _extract_region_and_target(m.group(2))
        el = find_best_ui_element(ui_ctx, target_name, region_hint=region, screen_size=screen_size)
        if el is not None and txt:
            fx, fy = _to_frame_xy(el.cx, el.cy, sw, sh, fw, fh)
            return FastPlan(
                description=f'Type into "{el.name}"',
                lines=[f"click {fx} {fy} left", "wait 100", f'type "{txt}"'],
                used_ui_lookup=True,
            )

    if m := _TYPE_PLAIN_RE.match(s):
        txt = (m.group(1) or m.group(2) or "").strip().strip("'\"")
        if txt and not re.search(r"\b(?:in|into|and|then|phir)\b", txt.lower()):
            return FastPlan(description=f"Type {txt!r}", lines=[f'type "{txt}"'])

    # 7.4 Numbered UI element commands (Jiwa controls/numbers style: "show numbers", "click #4", "click number 3")
    if num_cmd := parse_number_command(s):
        act, num_val = num_cmd
        if act == "show":
            return FastPlan(description="Show UI element numbers", sys_action="list_ui_numbers", lines=[])
        if act == "click" and num_val is not None and ui_ctx is not None:
            for el in ui_ctx.elements:
                if el.id == num_val:
                    fx, fy = _to_frame_xy(el.cx, el.cy, sw, sh, fw, fh)
                    return FastPlan(
                        description=f'Click #{el.id} "{el.name}"',
                        lines=[f"click {fx} {fy} left"],
                        repeatable=True,
                        used_ui_lookup=True,
                    )

    # 7.5 Drive access ("open D drive", "C drive kholo") & Ordinal links/results ("click the first link")
    if m := _DRIVE_OPEN_RE.match(s):
        drv = f"{m.group(1).upper()}:\\"
        return FastPlan(description=f"Open {drv}", open_target=drv, lines=[])

    if (m := _ORDINAL_CLICK_RE.match(s)) and ui_ctx is not None:
        if m.group(1) or m.group(4):
            ord_word = (m.group(1) or m.group(4) or "first").lower()
            kind = (m.group(2) or m.group(5) or "link").lower()
            region = m.group(3).lower() if m.group(3) else None
        else:
            ord_word = "first"
            kind = (m.group(6) or m.group(7) or "link").lower()
            region = None
        ord_num = _ORDINAL_WORDS.get(ord_word, 1)
        el = find_ordinal_ui_element(ui_ctx, ord_num, kind=kind, region_hint=region, screen_size=screen_size)
        if el is not None:
            fx, fy = _to_frame_xy(el.cx, el.cy, sw, sh, fw, fh)
            return FastPlan(
                description=f'Click {ord_word} {kind} "{el.name}"',
                lines=[f"click {fx} {fy} left"],
                repeatable=True,
                used_ui_lookup=True,
            )

    # 8. Click a visible UI Automation element by name + optional left/right/top/bottom hint
    if ui_ctx is not None:
        for pat in _CLICK_PATTERNS:
            if m := pat.match(s):
                mod = (m.group(1) or "").lower() if len(m.groups()) >= 2 else ""
                raw_target = m.group(2) if len(m.groups()) >= 2 else m.group(1)
                region, target_name = _extract_region_and_target(raw_target)
                if target_name and not re.search(r"\b(?:and|then|phir)\b", target_name.lower()):
                    role_hint = "button" if "button" in raw_target.lower() else None
                    el = find_best_ui_element(
                        ui_ctx,
                        target_name,
                        role_hint=role_hint,
                        region_hint=region,
                        screen_size=screen_size,
                    )
                    if el is None and role_hint is not None:
                        el = find_best_ui_element(
                            ui_ctx, target_name, region_hint=region, screen_size=screen_size
                        )
                    if el is None and "size" in target_name.lower():
                        trimmed = re.sub(r"\bsize\b", " ", target_name, flags=re.I)
                        trimmed = " ".join(trimmed.split())
                        if trimmed:
                            el = find_best_ui_element(
                                ui_ctx, trimmed, region_hint=region, screen_size=screen_size
                            )
                    if el is not None:
                        fx, fy = _to_frame_xy(el.cx, el.cy, sw, sh, fw, fh)
                        if mod == "double":
                            line = f"double {fx} {fy}"
                        elif mod == "right":
                            line = f"click {fx} {fy} right"
                        else:
                            line = f"click {fx} {fy} left"
                        return FastPlan(
                            description=f'Click "{el.name}"',
                            lines=[line],
                            repeatable=True,
                            used_ui_lookup=True,
                        )
                break

    # 9. Direct domain / YouTube search / URL / Google search (guard against multi-step connectors)
    if _DOMAIN_RE.match(s):
        url = s if low.startswith(("http://", "https://")) else f"https://{s}"
        return FastPlan(description=f"Open {url}", open_target=url, lines=[])

    if (m := _YOUTUBE_SEARCH_RE.match(s)) and not re.search(r"\b(?:then|phir|after that)\b|,", low):
        query = m.group(1).strip()
        url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
        return FastPlan(description=f"Search YouTube for {query}", open_target=url, lines=[])

    if (m := _SEARCH_SITE_RE.match(s)) and not re.search(r"\b(?:then|phir|after that)\b|,", low):
        target = m.group(1).strip().strip("'\"")
        wants_new_tab = bool(re.search(r"\b(?:in|into|me|mein)\s+(?:the\s+|a\s+)?new\s+tab\b", low))
        if _DOMAIN_RE.match(target):
            url = target if target.lower().startswith(("http://", "https://")) else f"https://{target}"
            if wants_new_tab:
                return FastPlan(
                    description=f"Open {target} in browser",
                    focus_window="chrome",
                    lines=["press control+l", "wait 120", f'type "{url}"', "wait 80", "press return"],
                )
            return FastPlan(description=f"Open {url}", open_target=url, lines=[])
        if target.lower() in WEB_APP_FALLBACKS and not low.startswith(("search ", "google ", "look up ")):
            return FastPlan(description=f"Open {target}", open_target=WEB_APP_FALLBACKS[target.lower()], lines=[])
        if low.startswith(("search ", "google ", "look up ")) and " and " not in low:
            if wants_new_tab:
                return FastPlan(
                    description=f"Search {target!r} in browser",
                    focus_window="chrome",
                    lines=["press control+l", "wait 120", f'type "{target}"', "wait 80", "press return"],
                )
            url = f"https://www.google.com/search?q={quote_plus(target)}"
            return FastPlan(description=f"Google search for {target!r}", open_target=url, lines=[])

    # 10. Open ANY installed Windows app, domain, Start Menu shortcut, Settings page, or user folder
    if (m := _OPEN_APP_RE.match(s)) and not re.search(r"\b(?:and|then|phir|to)\b|,", low):
        app_name = (m.group(1) or m.group(2) or "").strip()
        if app_name and len(app_name) <= 45:
            app_l = app_name.lower()
            known_app = (
                bool(_DOMAIN_RE.match(app_l))
                or app_l in COMMON_APP_ALIASES
                or app_l in USER_FOLDERS
                or app_l in WEB_APP_FALLBACKS
                or (installed_apps is not None and any(app_l in k for k in installed_apps))
            )
            if not known_app and ui_ctx is not None:
                el = find_best_ui_element(ui_ctx, app_name, screen_size=screen_size)
                if el is not None:
                    fx, fy = _to_frame_xy(el.cx, el.cy, sw, sh, fw, fh)
                    return FastPlan(
                        description=f'Open UI "{el.name}"',
                        lines=[f"click {fx} {fy} left"],
                        used_ui_lookup=True,
                    )
            return FastPlan(description=f"Open {app_name}", open_target=app_name, lines=[])

    # 11. Freefall core instant grammar ("a little more", "another page", "scroll down 2 pages", "press ctrl+...")
    try:
        intent = ff_instant.match(s, last_scroll=last_scroll, now=now, platform="windows")
        if intent is not None:
            if intent.kind == "open":
                return FastPlan(description=f"Open {intent.text}", open_target=intent.text, lines=[])
            if intent.kind == "click" and pointer is None:
                return None
            ff_lines = ff_instant.plan(intent, fw, fh, pointer=pointer)
            return FastPlan(
                description=f"Instant {intent.kind}",
                lines=ff_lines,
                repeatable=intent.kind in ("scroll", "repeat", "press", "click"),
            )
    except Exception:
        pass

    return None


def strip_executed_prefix(full_text: str, executed_partial: str) -> str:
    """When mid-speech partial already ran (e.g. 'open Canva'), return only remaining steps."""
    full_c = _clean(full_text)
    part_c = _clean(executed_partial)
    if not part_c:
        return full_text
    if full_c.lower() == part_c.lower():
        return ""
    if full_c.lower().startswith(part_c.lower()):
        rest = full_c[len(part_c) :].strip(" ,.;:-")
        rest = re.sub(
            r"^(?:and\s+then|aur\s+phir|and|then|phir|fir|uske\s+baad|after\s+that|next)\b[,\s]*",
            "",
            rest,
            flags=re.I,
        ).strip()
        return rest
    return full_text


def match_multi_step_fast_plan(
    text: str,
    ui_ctx: ScreenContext | None = None,
    *,
    screen_size: tuple[int, int] = (1920, 1080),
    frame_size: tuple[int, int] = (1280, 720),
    installed_apps: dict[str, Path] | None = None,
    last_scroll: tuple[float, int, int] | None = None,
    now: float | None = None,
    pointer: tuple[int, int] | None = None,
) -> list[FastPlan] | None:
    """Resolve either a single deterministic command OR a full deterministic multi-step chain.

    Returns None when any step requires fresh visual observation on the next screen
    (e.g. opening an app/page and then visually clicking something inside it), so the
    closed-loop vision agent takes over seamlessly.
    """
    single = match_fast_plan(
        text,
        ui_ctx=ui_ctx,
        screen_size=screen_size,
        frame_size=frame_size,
        installed_apps=installed_apps,
        last_scroll=last_scroll,
        now=now,
        pointer=pointer,
    )
    if single is not None:
        return [single]

    s = _clean(text)
    if not s:
        return None

    # Candidate step splits: first try explicit step markers / commas, else fallback to " and "
    parts = [p.strip() for p in _STEP_SPLIT_RE.split(s) if p.strip()]
    if len(parts) <= 1 and " and " in s.lower():
        parts = [p.strip() for p in re.split(r"\s+\band\b\s+", s, flags=re.I) if p.strip()]
    elif any(" and " in p.lower() for p in parts):
        expanded: list[str] = []
        for p in parts:
            if " and " in p.lower() and (
                match_fast_plan(
                    p,
                    ui_ctx=ui_ctx,
                    screen_size=screen_size,
                    frame_size=frame_size,
                    installed_apps=installed_apps,
                )
                is None
            ):
                sub = [x.strip() for x in re.split(r"\s+\band\b\s+", p, flags=re.I) if x.strip()]
                expanded.extend(sub)
            else:
                expanded.append(p)
        parts = expanded

    if len(parts) <= 1:
        return None

    plans: list[FastPlan] = []
    window_changed = False
    for idx, part in enumerate(parts[:8]):
        plan = match_fast_plan(
            part,
            ui_ctx=None if window_changed else ui_ctx,
            screen_size=screen_size,
            frame_size=frame_size,
            installed_apps=installed_apps,
            last_scroll=last_scroll,
            now=now,
            pointer=pointer,
        )
        if plan is None:
            return None
        if idx > 0 and window_changed and plan.used_ui_lookup:
            # Target UI belongs to the NEW window, let the closed-loop Vision Agent observe it
            return None
        plans.append(plan)
        if plan.open_target or plan.focus_window:
            window_changed = True

    return plans
