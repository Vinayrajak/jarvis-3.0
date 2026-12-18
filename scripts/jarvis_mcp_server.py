"""Official MCP stdio server exposing JARVIS 3.0 capabilities to Claude Desktop.

Design guarantees:
- Zero duplicate execution controllers: attaches to a live JARVIS Hub over
  authenticated loopback (`~/.freefall/jarvis-hub.json` + `X-Jarvis-Token`) if running,
  otherwise spins up a single headless in-process `JarvisDesktopOperator` reusing
  the exact same `WindowsBackend`, `SafetyGate`, `UserInputMonitor`, and `win_vision`.
- Uses `stderr` for diagnostics only so `stdout` stays clean JSON-RPC stdio.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Literal

import httpx
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.server import Settings
from mcp.types import ImageContent, TextContent

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from jarvis_hub import JarvisDesktopOperator, _hub_endpoint_path  # noqa: E402


class JarvisMCPBridge:
    """Routes MCP calls to live JARVIS Hub if reachable, else a single in-process operator."""

    def __init__(self, *, mode_override: str | None = None) -> None:
        self._mode_override = mode_override or os.environ.get("JARVIS_MCP_MODE", "").strip().lower() or "drive"
        self._local_op: JarvisDesktopOperator | None = None
        self._local_loop_started = False
        self._http: httpx.AsyncClient | None = None

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=httpx.Timeout(connect=1.0, read=15.0, write=5.0, pool=2.0))
        return self._http

    async def _discover_hub(self) -> tuple[str, str] | None:
        ep = _hub_endpoint_path()
        if not ep.exists():
            return None
        try:
            info = json.loads(ep.read_text(encoding="utf-8"))
            port = int(info["port"])
            token = str(info["token"])
            if not (1 <= port <= 65535 and token):
                return None
            base = f"http://127.0.0.1:{port}"
            r = await self._client().get(f"{base}/api/mcp/status", headers={"X-Jarvis-Token": token}, timeout=0.6)
            if r.status_code == 200:
                return base, token
        except Exception:
            return None
        return None

    async def _ensure_local(self) -> JarvisDesktopOperator:
        if self._local_op is None:
            mode = "dry-run" if self._mode_override == "dry-run" else "drive"
            self._local_op = JarvisDesktopOperator(
                voice_enabled=False,
                mode=mode,
                speak_replies=False,
                log_to_stdout=False,
            )
            try:
                loop = asyncio.get_running_loop()
                self._local_op.start_input_monitor(loop)
            except Exception as exc:
                print(f"[jarvis-mcp] input monitor note: {exc}", file=sys.stderr, flush=True)
            self._local_loop_started = True
        return self._local_op

    async def call_hub_or_local(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        local_fn,
    ) -> Any:
        hub = await self._discover_hub()
        if hub is not None:
            base, token = hub
            headers = {"X-Jarvis-Token": token}
            try:
                if method == "GET":
                    r = await self._client().get(f"{base}{path}", headers=headers, params=params)
                else:
                    r = await self._client().post(f"{base}{path}", headers=headers, json=payload or {})
                if r.status_code == 200:
                    data = r.json()
                    if isinstance(data, dict):
                        data.setdefault("backend", "live-hub")
                    return data
                if r.status_code in (401, 403):
                    return {"ok": False, "error": f"Hub authentication error HTTP {r.status_code}"}
            except httpx.HTTPError:
                pass

        op = await self._ensure_local()
        res = await local_fn(op)
        if isinstance(res, dict):
            res.setdefault("backend", "standalone-operator")
        return res

    async def close(self) -> None:
        if self._local_op is not None:
            try:
                await self._local_op.stop_task()
                self._local_op.executor.release_all()
                if self._local_op.monitor:
                    self._local_op.monitor.stop()
            except Exception:
                pass
            self._local_op = None
        if self._http is not None:
            try:
                await self._http.aclose()
            except Exception:
                pass
            self._http = None


def build_mcp_server(bridge: JarvisMCPBridge | None = None) -> FastMCP:
    br = bridge or JarvisMCPBridge()

    @asynccontextmanager
    async def lifespan(_server: FastMCP):
        try:
            yield {}
        finally:
            await br.close()

    Settings.model_rebuild()
    mcp = FastMCP("jarvis-3.0", lifespan=lifespan)

    @mcp.tool()
    async def jarvis_status() -> dict[str, Any]:
        """Get current JARVIS runtime status: backend mode (live-hub or standalone), drive/dry-run mode, busy/paused state, active window, UI control count, Ollama model, SafetyGate state, and pending confirmations."""
        return await br.call_hub_or_local(
            "GET",
            "/api/mcp/status",
            local_fn=lambda op: op.mcp_status_dict(),
        )

    @mcp.tool()
    async def get_screen(include_ui: bool = False) -> list[TextContent | ImageContent]:
        """Capture the current Windows screen as a JPEG image (plus optional UI Automation control list). Returns metadata and ImageContent for visual inspection."""
        data = await br.call_hub_or_local(
            "GET",
            "/api/mcp/screen",
            params={"include_ui": "1" if include_ui else "0"},
            local_fn=lambda op: op.mcp_get_screen(include_ui=include_ui),
        )
        jpeg_b64 = data.pop("jpeg_b64", None)
        out: list[TextContent | ImageContent] = [TextContent(type="text", text=json.dumps(data))]
        if jpeg_b64:
            out.append(ImageContent(type="image", data=jpeg_b64, mimeType="image/jpeg"))
        return out

    @mcp.tool()
    async def find_ui_targets(
        query: str | None = None,
        region: Literal["left", "right", "top", "bottom"] | None = None,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Inspect interactive Windows UI Automation elements on the active foreground window (with sensitive credentials/OTP/token names redacted). Returns element IDs (#id), roles, names, and frame coordinates."""
        return await br.call_hub_or_local(
            "POST",
            "/api/mcp/ui",
            payload={"query": query, "region": region, "limit": limit},
            local_fn=lambda op: op.mcp_find_ui_targets(query=query, region=region, limit=limit),
        )

    @mcp.tool()
    async def click(
        x: int | None = None,
        y: int | None = None,
        target: str | None = None,
        element_id: int | None = None,
        button: Literal["left", "right", "middle"] = "left",
        double: bool = False,
        confirm_approved: bool = False,
    ) -> dict[str, Any]:
        """Click on a UI element by `element_id` (#id from find_ui_targets), visible `target` name, or frame pixel `(x, y)`. Runs through JARVIS's shared SafetyGate, `aim_ui_snap`, and smooth Win32 pointer controller."""
        return await br.call_hub_or_local(
            "POST",
            "/api/mcp/click",
            payload={
                "x": x,
                "y": y,
                "target": target,
                "element_id": element_id,
                "button": button,
                "double": double,
                "confirm_approved": confirm_approved,
            },
            local_fn=lambda op: op.mcp_click(
                x=x,
                y=y,
                target=target,
                element_id=element_id,
                button=button,
                double=double,
                confirm_approved=confirm_approved,
            ),
        )

    @mcp.tool()
    async def type_text(
        text: str,
        target: str | None = None,
        element_id: int | None = None,
        press_enter: bool = False,
        confirm_approved: bool = False,
    ) -> dict[str, Any]:
        """Type text into the focused control (or click `target` / `element_id` first). Enforces Freefall SafetyGate shell/newline/password checks before injecting Unicode input."""
        return await br.call_hub_or_local(
            "POST",
            "/api/mcp/type",
            payload={
                "text": text,
                "target": target,
                "element_id": element_id,
                "press_enter": press_enter,
                "confirm_approved": confirm_approved,
            },
            local_fn=lambda op: op.mcp_type_text(
                text,
                target=target,
                element_id=element_id,
                press_enter=press_enter,
                confirm_approved=confirm_approved,
            ),
        )

    @mcp.tool()
    async def press_key(keys: str, confirm_approved: bool = False) -> dict[str, Any]:
        """Press a key or chord (e.g., 'return', 'escape', 'control+l', 'control+w', 'alt+f4'). Destructive/close/send chords require explicit confirmation through SafetyGate."""
        return await br.call_hub_or_local(
            "POST",
            "/api/mcp/press",
            payload={"keys": keys, "confirm_approved": confirm_approved},
            local_fn=lambda op: op.mcp_press_key(keys, confirm_approved=confirm_approved),
        )

    @mcp.tool()
    async def scroll(dy: int = 450, dx: int = 0, x: int | None = None, y: int | None = None) -> dict[str, Any]:
        """Scroll vertically (`dy` > 0 scrolls down, `dy` < 0 scrolls up) and/or horizontally (`dx`) at `(x, y)` or screen center."""
        return await br.call_hub_or_local(
            "POST",
            "/api/mcp/scroll",
            payload={"dy": dy, "dx": dx, "x": x, "y": y},
            local_fn=lambda op: op.mcp_scroll(dy=dy, dx=dx, x=x, y=y),
        )

    @mcp.tool()
    async def run_task(
        instruction: str,
        wait_for_completion: bool = False,
        timeout_s: float = 30.0,
        ctx: Context | None = None,
    ) -> dict[str, Any]:
        """Execute a natural-language desktop instruction (English, Hindi, or Hinglish) via JARVIS fast-command router + vision fallback. Returns structured `task_id` immediately unless `wait_for_completion=True` (streams non-blocking progress)."""
        start_res = await br.call_hub_or_local(
            "POST",
            "/api/mcp/run_task",
            payload={"instruction": instruction},
            local_fn=lambda op: op.start_task_tracked(instruction, source="mcp"),
        )
        if not wait_for_completion or not start_res.get("started") or not start_res.get("task_id"):
            return start_res

        task_id = str(start_res["task_id"])
        deadline = time.monotonic() + max(1.0, min(timeout_s, 180.0))
        last_step_count = -1
        while time.monotonic() < deadline:
            st = await get_task_status(task_id=task_id)
            steps = st.get("steps") or []
            if ctx is not None and len(steps) != last_step_count:
                last_step_count = len(steps)
                try:
                    await ctx.report_progress(progress=float(len(steps)), total=None)
                except Exception:
                    pass
            if st.get("status") in ("completed", "stopped", "error", "denied", "not_found"):
                return st
            await asyncio.sleep(0.25)
        st = await get_task_status(task_id=task_id)
        st["timed_out_waiting"] = True
        return st

    @mcp.tool()
    async def pause_task(reason: str = "Paused by Claude Desktop") -> dict[str, Any]:
        """Pause the currently running JARVIS task cleanly without discarding it (can be resumed later with `resume_task`)."""

        async def _local_pause(op: JarvisDesktopOperator) -> dict[str, Any]:
            return op.pause_task(reason)

        return await br.call_hub_or_local(
            "POST",
            "/api/mcp/pause_task",
            payload={"reason": reason},
            local_fn=_local_pause,
        )

    @mcp.tool()
    async def resume_task() -> dict[str, Any]:
        """Resume a paused JARVIS task (including tasks paused by human mouse/keyboard takeover or `pause_task`)."""

        async def _local_resume(op: JarvisDesktopOperator) -> dict[str, Any]:
            return op.resume_task()

        return await br.call_hub_or_local(
            "POST",
            "/api/mcp/resume_task",
            payload={},
            local_fn=_local_resume,
        )

    @mcp.tool()
    async def stop_task() -> dict[str, Any]:
        """Emergency stop: trigger KillSwitch, release any held keys/mouse buttons, and cancel the active JARVIS task."""

        async def _local_stop(op: JarvisDesktopOperator) -> dict[str, Any]:
            stopped = await op.stop_task()
            return {"ok": True, "stopped": stopped, "task_id": op._current_task_id}

        return await br.call_hub_or_local(
            "POST",
            "/api/mcp/stop_task",
            payload={},
            local_fn=_local_stop,
        )

    @mcp.tool()
    async def get_task_status(task_id: str | None = None) -> dict[str, Any]:
        """Inspect status, completed steps, pause reason, errors, and latency for a `task_id` (or the latest task)."""

        async def _local_status(op: JarvisDesktopOperator) -> dict[str, Any]:
            return op.get_task_status_dict(task_id)

        return await br.call_hub_or_local(
            "GET",
            "/api/mcp/task_status",
            params={"task_id": task_id} if task_id else None,
            local_fn=_local_status,
        )

    @mcp.tool()
    async def confirm_action(approved: bool) -> dict[str, Any]:
        """Approve or deny a pending JARVIS SafetyGate confirmation prompt."""

        async def _local_confirm(op: JarvisDesktopOperator) -> dict[str, Any]:
            sent = await op.send_confirm(approved)
            if not approved:
                op.pending_confirm = None
            return {"ok": True, "sent": sent}

        return await br.call_hub_or_local(
            "POST",
            "/api/mcp/confirm",
            payload={"approved": approved},
            local_fn=_local_confirm,
        )

    return mcp


def main() -> None:
    build_mcp_server().run(transport="stdio")


if __name__ == "__main__":
    main()
