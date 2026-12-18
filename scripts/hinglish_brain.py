"""Pure-Python Hindi/Devanagari-to-Hinglish brain, wake-word filter & numbered UI command parser.

Cleanly adapts the syllabifier, schwa-deletion, and Hinglish command ergonomics
studied from Jiwa's Windows brain into Jarvis 3.0's lightweight Python runtime.
"""

from __future__ import annotations

import re
import unicodedata

_CONSONANTS: dict[str, str] = {
    "क": "k",
    "ख": "kh",
    "ग": "g",
    "घ": "gh",
    "ङ": "n",
    "च": "ch",
    "छ": "chh",
    "ज": "j",
    "झ": "jh",
    "ञ": "n",
    "ट": "t",
    "ठ": "th",
    "ड": "d",
    "ढ": "dh",
    "ण": "n",
    "त": "t",
    "थ": "th",
    "द": "d",
    "ध": "dh",
    "न": "n",
    "प": "p",
    "फ": "ph",
    "ब": "b",
    "भ": "bh",
    "म": "m",
    "य": "y",
    "र": "r",
    "ल": "l",
    "ळ": "l",
    "व": "v",
    "श": "sh",
    "ष": "sh",
    "स": "s",
    "ह": "h",
}

_NUKTA: dict[str, str] = {
    "क": "q",
    "ख": "kh",
    "ग": "gh",
    "ज": "z",
    "ड": "r",
    "ढ": "rh",
    "फ": "f",
    "य": "y",
}

_VOWELS: dict[str, str] = {
    "अ": "a",
    "आ": "A",
    "इ": "i",
    "ई": "I",
    "उ": "u",
    "ऊ": "U",
    "ऋ": "ri",
    "ए": "e",
    "ऐ": "ai",
    "ओ": "o",
    "औ": "au",
    "ऑ": "o",
    "ऍ": "e",
    "ऎ": "e",
    "ऒ": "o",
}

_SIGNS: dict[str, str] = {
    "ा": "A",
    "ि": "i",
    "ी": "I",
    "ु": "u",
    "ू": "U",
    "ृ": "ri",
    "े": "e",
    "ै": "ai",
    "ो": "o",
    "ौ": "au",
    "ॉ": "o",
    "ॅ": "e",
    "ॆ": "e",
    "ॊ": "o",
}

_VIRAMA = "्"
_DOT = "़"
_NASALS = {"ं", "ँ"}
_VISARGA = "ः"
_LABIAL = re.compile(r"^(?:p|ph|b|bh|m|f)$")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")
_DEVANAGARI_WORD_RE = re.compile(r"[\u0900-\u097f\u200c\u200d]+")

# Common words and desktop/app terms normalized for Hinglish speech understanding
_KNOWN_WORDS: dict[str, str] = {
    unicodedata.normalize("NFC", k): v
    for k, v in {
        "है": "hai",
        "हैं": "hain",
        "मैं": "main",
        "में": "mein",
        "नहीं": "nahi",
        "नही": "nahi",
        "हूँ": "hoon",
        "हूं": "hoon",
        "हाँ": "haan",
        "हां": "haan",
        "क्या": "kya",
        "यह": "ye",
        "वह": "woh",
        "ये": "ye",
        "वो": "wo",
        "इस": "is",
        "उस": "us",
        "और": "and",
        "भी": "bhi",
        "ही": "hi",
        "तो": "to",
        "कि": "ki",
        "की": "ki",
        "के": "ke",
        "का": "ka",
        "को": "ko",
        "से": "se",
        "पर": "par",
        "पे": "pe",
        "अब": "ab",
        "अभी": "abhi",
        "सब": "sab",
        "पूरा": "pura",
        "कुछ": "kuch",
        "ठीक": "theek",
        "आप": "aap",
        "हम": "hum",
        "तुम": "tum",
        "मुझे": "mujhe",
        "मेरा": "mera",
        "मेरी": "meri",
        "मेरे": "mere",
        "कर": "kar",
        "करो": "karo",
        "करना": "karo",
        "रहा": "raha",
        "रही": "rahi",
        "रहे": "rahe",
        "गया": "gaya",
        "गई": "gayi",
        "गयी": "gayi",
        "गए": "gaye",
        "दिया": "diya",
        "किया": "kiya",
        "लिया": "liya",
        "हो": "ho",
        "एक": "ek",
        "यहाँ": "yahan",
        "वहाँ": "wahan",
        "यहां": "yahan",
        "वहां": "wahan",
        "कहाँ": "kahan",
        "कहां": "kahan",
        "कैसे": "kaise",
        "क्यों": "kyon",
        "जी": "ji",
        "ना": "na",
        "लेकिन": "lekin",
        "अपना": "apna",
        "सही": "sahi",
        "बहुत": "bahut",
        "थोड़ा": "thoda",
        "पहले": "pehle",
        "पहला": "first",
        "दूसरा": "second",
        "तीसरा": "third",
        "चौथा": "fourth",
        "पांचवा": "fifth",
        "आखिरी": "last",
        "फिर": "phir",
        "बाद": "baad",
        "चलो": "chalo",
        "देखो": "dekho",
        "बताओ": "batao",
        "बोलो": "bolo",
        "खोलो": "kholo",
        "खोल": "khol",
        "बंद": "band",
        "दो": "do",
        "नीचे": "niche",
        "ऊपर": "upar",
        "बाएं": "left",
        "दाएं": "right",
        "लेफ्ट": "left",
        "राइट": "right",
        "साइड": "side",
        "क्लिक": "click",
        "सेलेक्ट": "select",
        "लिखो": "likho",
        "टाइप": "type",
        "कॉपी": "copy",
        "पेस्ट": "paste",
        "सेव": "save",
        "प्रिंट": "print",
        "हटाओ": "delete",
        "चलाओ": "play",
        "रोको": "stop",
        "आवाज़": "volume",
        "आवाज": "volume",
        "म्यूट": "mute",
        "ब्राइटनेस": "brightness",
        "बढ़ाओ": "up",
        "कम": "down",
        "स्क्रीनशॉट": "screenshot",
        "स्क्रीन": "screen",
        "स्क्रॉल": "scroll",
        "डाउन": "down",
        "अप": "up",
        "वापस": "back",
        "आगे": "forward",
        "नया": "new",
        "यूट्यूब": "youtube",
        "सर्च": "search",
        "वीडियो": "video",
        "बटन": "button",
        "ओपन": "open",
        "ब्राउज़र": "browser",
        "ब्राउजर": "browser",
        "क्रोम": "chrome",
        "क्रॉम": "chrome",
        "नोटपैड": "notepad",
        "कैलकुलेटर": "calculator",
        "व्हाट्सएप": "whatsapp",
        "चैटजीपीटी": "chatgpt",
        "कैनवा": "canva",
        "विंडो": "window",
        "गूगल": "google",
        "सेटिंग्स": "settings",
        "सेटिंग": "settings",
        "डाउनलोड्स": "downloads",
        "डाउनलोड": "download",
        "डेस्कटॉप": "desktop",
        "डॉक्यूमेंट्स": "documents",
        "रीसाइकल": "recycle",
        "बिन": "bin",
        "फ़ाइल": "file",
        "फाइल": "file",
        "फोल्डर": "folder",
        "ऐप": "app",
        "लिंक": "link",
        "रिजल्ट": "result",
        "पेज": "page",
        "टैब": "tab",
        "टेक्स्ट": "text",
        "नंबर": "number",
        "नंबर्स": "numbers",
        "मैसेज": "message",
        "ईमेल": "email",
        "ओके": "okay",
        "प्लीज़": "please",
        "प्लीज": "please",
        "माउस": "mouse",
        "कीबोर्ड": "keyboard",
        "वेबसाइट": "website",
        "अकाउंट": "account",
    }.items()
}


def _parse_devanagari(word: str) -> list[dict[str, object]]:
    units: list[dict[str, object]] = []
    for ch in word:
        last = units[-1] if units else None
        if ch in _CONSONANTS:
            units.append({"raw": ch, "c": _CONSONANTS[ch], "v": "a*", "initial": False, "nasal": False, "anusvara": False, "visarga": False})
        elif ch in _VOWELS:
            units.append({"raw": ch, "c": "", "v": _VOWELS[ch], "initial": True, "nasal": False, "anusvara": False, "visarga": False})
        elif ch == _DOT and last and str(last["raw"]) in _NUKTA:
            last["c"] = _NUKTA[str(last["raw"])]
        elif ch in _SIGNS and last and last["c"]:
            last["v"] = _SIGNS[ch]
        elif ch == _VIRAMA and last and last["c"]:
            last["v"] = ""
        elif ch in _NASALS and last:
            last["nasal"] = True
            last["anusvara"] = ch == "ं"
        elif ch == _VISARGA and last:
            last["visarga"] = True
    return units


def _drop_schwa(units: list[dict[str, object]]) -> None:
    n = len(units)
    if n > 1 and units[-1]["v"] == "a*" and not units[-1]["nasal"]:
        units[-1]["v"] = ""
    for i in range(n - 2, 0, -1):
        u = units[i]
        if u["v"] != "a*" or u["nasal"] or not u["c"]:
            continue
        if units[i - 1]["v"] != "" and units[i + 1]["c"] and units[i + 1]["v"] != "":
            u["v"] = ""


def _spell_units(units: list[dict[str, object]]) -> str:
    out: list[str] = []
    last_idx = len(units) - 1
    for i, u in enumerate(units):
        nxt = units[i + 1] if i < last_idx else None
        end = i == last_idx
        closed = bool(nxt and nxt["v"] == "")
        c = str(u["c"])
        v = str(u["v"])
        if c == "v" and v not in ("i", "I", "u", "U", "ri"):
            c = "w"
        if v == "a*":
            v = "a"
        elif v == "A":
            v = "aa" if (u["initial"] or closed or (u["nasal"] and end)) else "a"
        elif v == "I":
            v = "ee" if closed else "i"
        elif v == "U":
            v = "oo" if (closed or (u["nasal"] and end)) else "u"
        nasal = ""
        if u["nasal"]:
            if v == "e" and end:
                v = "ei"
            nasal = "m" if (u["anusvara"] and nxt and _LABIAL.match(str(nxt["c"]))) else "n"
        glide = "y" if (v.endswith("i") and nxt and nxt["initial"] and nxt["v"] in ("e", "A", "a")) else ""
        out.append(c + v + nasal + ("h" if u["visarga"] else "") + glide)
    return "".join(out)


def _romanize_word(word: str) -> str:
    clean = word.replace("\u200c", "").replace("\u200d", "")
    if clean in _KNOWN_WORDS:
        return _KNOWN_WORDS[clean]
    units = _parse_devanagari(clean)
    if not units:
        return ""
    _drop_schwa(units)
    return _spell_units(units)


def transliterate_devanagari_to_hinglish(text: str) -> str:
    """Convert any Devanagari Hindi/Hinglish text cleanly into Roman Hinglish."""
    if not isinstance(text, str) or not _DEVANAGARI_RE.search(text):
        return text
    norm = unicodedata.normalize("NFC", text)
    # Devanagari numerals ०-९ -> ASCII 0-9, danda -> period
    trans = str.maketrans("०१२३४५६७८९।॥", "0123456789..")
    norm = norm.translate(trans)
    return _DEVANAGARI_WORD_RE.sub(lambda m: _romanize_word(m.group(0)), norm)


_WAKE_PREFIX_RE = re.compile(
    r"^(?:hey|ok|okay|hi|hello|yo|sun|suno|bhai)?\s*(?:jarvis|jarves|jarvish)\b[\s,!.:;-]*",
    re.I,
)
_ALWAYS_ALLOW_WAKE = {"stop", "cancel", "ruko", "pause", "stop listening"}


def strip_wake_prefix(text: str, *, require_wake: bool = False) -> tuple[bool, str]:
    """Strip an optional `Hey Jarvis` wake phrase; enforce it only when `require_wake` is True."""
    clean = " ".join((text or "").strip().split())
    if not clean:
        return False, ""
    if clean.lower().strip(" .!?") in _ALWAYS_ALLOW_WAKE:
        return True, clean
    m = _WAKE_PREFIX_RE.match(clean)
    if m and m.group(0).strip():
        rest = clean[m.end():].strip(" ,!.:;-")
        return (True, rest) if rest else (not require_wake, "")
    if require_wake:
        return False, ""
    return True, clean


_NUMBER_WORDS: dict[str, int] = {
    "one": 1,
    "first": 1,
    "1st": 1,
    "pehla": 1,
    "two": 2,
    "second": 2,
    "2nd": 2,
    "dusra": 2,
    "doosra": 2,
    "three": 3,
    "third": 3,
    "3rd": 3,
    "tisra": 3,
    "teesra": 3,
    "four": 4,
    "fourth": 4,
    "4th": 4,
    "chautha": 4,
    "five": 5,
    "fifth": 5,
    "5th": 5,
    "six": 6,
    "sixth": 6,
    "6th": 6,
    "seven": 7,
    "seventh": 7,
    "7th": 7,
    "eight": 8,
    "eighth": 8,
    "8th": 8,
    "nine": 9,
    "ninth": 9,
    "9th": 9,
    "ten": 10,
    "tenth": 10,
    "10th": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
}

_CLICK_NUM_RE = re.compile(
    r"^(?:"
    r"(?:click|press|tap|select|open)\s+(?:on\s+)?(?:number\s+|num\s+|#|no\.?\s*)?([a-z0-9]+)"
    r"|(?:number|#|no\.?)\s*([a-z0-9]+)\s+(?:par\s+|pe\s+|ko\s+)?(?:click|press|tap|open)(?:\s+karo)?"
    r"|([a-z0-9]+)\s+number\s+(?:par\s+|pe\s+|ko\s+)?(?:click|press|tap|open)(?:\s+karo)?"
    r")$",
    re.I,
)


def parse_number_command(text: str) -> tuple[str, int | None] | None:
    """Parse Jiwa-style numbered control commands (`show numbers`, `click #4`, `click number 3`)."""
    norm = transliterate_devanagari_to_hinglish(text).lower().strip(" .,!?")
    if not norm:
        return None
    if re.match(r"^(?:show\s+(?:the\s+)?numbers|numbers\s+(?:dikhao|show\s+karo)|list\s+(?:ui\s+)?numbers)$", norm):
        return ("show", None)
    if re.match(r"^(?:hide\s+(?:the\s+)?numbers|numbers\s+(?:hatao|hide\s+karo|band\s+karo))$", norm):
        return ("hide", None)
    m = _CLICK_NUM_RE.match(norm)
    if not m:
        return None
    token = next((g for g in m.groups() if g), "").lower()
    if not token:
        return None
    # Distinguish explicit number/hash or pure digit/word-number from generic phrases like "click settings"
    is_explicit_num = (
        "#" in norm
        or "number" in norm
        or "num " in norm
        or "no." in norm
        or token.isdigit()
    )
    if token.isdigit():
        val = int(token)
        return ("click", val) if 1 <= val <= 99 else None
    if is_explicit_num and token in _NUMBER_WORDS:
        return ("click", _NUMBER_WORDS[token])
    return None
