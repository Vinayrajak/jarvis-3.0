# Third-Party Notices & Attributions

JARVIS 3.0 builds upon open-source foundations and adapts selected Windows design patterns under permissive licenses. All third-party copyright notices and license terms are preserved below.

---

## 1. Freefall (`walidboulanouar/freefall`)
- **Upstream Repository:** https://github.com/walidboulanouar/freefall
- **License:** MIT License
- **Copyright:** `Copyright (c) 2026 Freefall contributors`
- **Usage in JARVIS 3.0:** Core Python package (`src/freefall/` — Windows `SendInput` `WindowsBackend`, `Executor`, `UserInputMonitor` hooks, `KillSwitch`, `SafetyGate`, `EnergyVAD`, `EarlyTranscriber`, `onnx-asr` local STT, `LineParser`, `Session`/`MCP` primitives, and test suite).

```text
MIT License

Copyright (c) 2026 Freefall contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 2. Jiwa / Opensky (`AryaBandhu/jiwa`)
- **Upstream Repository:** https://github.com/AryaBandhu/jiwa
- **License:** MIT License
- **Copyright:**
  - `Copyright (c) 2026 Aryabandhu and Yashu Developer (Jiwa)`
  - `Copyright (c) 2026 Saad Kamal and Opensky contributors`
- **Usage in JARVIS 3.0:** Selected Windows interaction algorithms re-implemented natively in Python without Electron binaries:
  - `scripts/hinglish_brain.py` — Devanagari-to-Hinglish syllabifier/schwa-dropping logic, wake-word filtering, and `#N` numbered control command grammar (adapted from Jiwa `app/hinglish.js`, `app/wake.json`, and `app/controls/numbers.js`).
  - `scripts/win_vision.py` — Sensitive UI label PII guard (`is_sensitive_ui_name`), accessible target coordinate snapping (`aim_ui_snap`), and minimum-jerk curved pointer trajectory (`build_human_path`) (adapted from Jiwa `app/controls/map.js` and `app/motion.js`).
  - `scripts/jarvis_hub.py` — Unchanged-screen loop retry prompt guard (adapted from Jiwa `app/local-vision.js`).

```text
MIT License

Copyright (c) 2026 Aryabandhu and Yashu Developer (Jiwa)
Copyright (c) 2026 Saad Kamal and Opensky contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 3. Core Runtime Libraries
- **MCP Python SDK (`mcp`)** — MIT License (Model Context Protocol / Anthropic)
- **Starlette & Uvicorn** — BSD-3-Clause License
- **HTTPX** — BSD-3-Clause License
- **Pillow (`PIL`)** — HPND / MIT-CMU License
- **MSS (`mss`)** — MIT License
- **uiautomation** — Apache-2.0 License
- **sounddevice** — MIT License
- **onnx-asr & onnxruntime** — MIT License
- **Pydantic** — MIT License
