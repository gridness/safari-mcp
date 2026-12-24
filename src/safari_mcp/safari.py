# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""Async Python bridge to macOS Safari via JXA (osascript) and screencapture."""

from __future__ import annotations

import asyncio
import io
import json
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from PIL import Image as PILImage

from safari_mcp.policy import is_eval_js_allowed, match_block_rule

BridgeRunner = Callable[[dict[str, Any], float], Awaitable[dict[str, Any]]]


class SafariError(RuntimeError):
    """Actionable error raised when controlling Safari fails."""


class BlockedDomainError(SafariError):
    """Raised when access to a URL is blocked by policy or macOS Screen Time."""


def _load_asset_text(filename: str) -> str:
    return resources.files("safari_mcp").joinpath(filename).read_text(encoding="utf-8")


def _bridge_script_path() -> Path:
    return Path(__file__).with_name("bridge.js")


def _translate_jxa_error(message: str, error_number: int | None = None) -> str:
    lower = message.lower()
    if "allow javascript from apple events" in lower or (
        "javascript" in lower and ("developer" in lower or error_number in (-1728, 1728))
    ):
        return (
            "Safari blocked JavaScript from Apple Events. Enable it in Safari: "
            "Settings → Advanced → 'Show features for web developers', then "
            "Develop → 'Allow JavaScript from Apple Events'."
        )
    if (
        "not authorized to send apple events" in lower
        or error_number == -1743
        or "(-1743)" in message
    ):
        return (
            "macOS denied Automation permission for Safari (-1743). Grant permission in "
            "System Settings → Privacy & Security → Automation."
        )
    return message


def normalize_navigation_url(raw_url: str) -> str:
    """Validate and normalize a navigation URL."""
    url = raw_url.strip()
    if not url:
        raise SafariError("URL cannot be empty.")
    lower = url.lower()
    if lower.startswith(("javascript:", "data:", "vbscript:")):
        raise SafariError(f"Navigation to '{url.split(':', 1)[0]}:' URLs is not allowed.")
    if "://" not in url and not lower.startswith("about:"):
        url = f"https://{url}"
    return url


def wrap_eval_js(code: str, *, as_expression: bool) -> str:
    """Wrap arbitrary JS in a CSP-safe IIFE returning a JSON envelope."""
    body = f"return (\n{code}\n);" if as_expression else code
    return (
        "(() => {\n"
        "  try {\n"
        f"    const __v = (() => {{\n{body}\n    }})();\n"
        "    if (__v === undefined) {\n"
        "      return JSON.stringify({ ok: true, isUndefined: true, data: null });\n"
        "    }\n"
        "    try {\n"
        "      return JSON.stringify({ ok: true, isUndefined: false, data: __v });\n"
        "    } catch (_) {\n"
        "      return JSON.stringify({ ok: true, isUndefined: false, data: String(__v) });\n"
        "    }\n"
        "  } catch (__err) {\n"
        "    return JSON.stringify({\n"
        "      ok: false,\n"
        "      error: __err && __err.message ? String(__err.message) : String(__err),\n"
        "    });\n"
        "  }\n"
        "})()"
    )


def format_snapshot(snap: dict[str, Any], window_id: int, tab_index: int) -> str:
    """Format a DOM snapshot into compact, LLM-friendly text."""
    scroll = snap.get("scroll") or {}
    lines: list[str] = [
        f"Page: {snap.get('title') or '(untitled)'}",
        f"URL: {snap.get('url') or '(empty)'}",
        (
            f"Tab: window_id={window_id} tab_index={tab_index} "
            f"| ready={snap.get('readyState') or 'unknown'} "
            f"| scroll={scroll.get('y', 0)}/{scroll.get('height', 0)}px "
            f"(viewport {scroll.get('viewportWidth', 0)}x{scroll.get('viewportHeight', 0)})"
        ),
    ]

    iframes = snap.get("crossOriginIframes") or []
    if iframes:
        lines.append(
            f"Cross-origin iframes (inaccessible via JXA): {', '.join(iframes[:5])}"
            + (f" (+{len(iframes) - 5} more)" if len(iframes) > 5 else "")
        )

    elements = snap.get("elements") or []
    total_elements = snap.get("totalElements", len(elements))
    header = f"\n## Interactive Elements ({len(elements)}"
    if snap.get("truncatedElements"):
        header += f" of {total_elements} shown"
    header += ")"
    lines.append(header)

    if not elements:
        lines.append("(none)")
    else:
        for el in elements:
            parts = [f"[{el['ref']}]", el["kind"]]
            if el.get("label"):
                parts.append(json.dumps(el["label"], ensure_ascii=False))
            if "value" in el and el["value"] != "":
                parts.append(f"value={json.dumps(el['value'], ensure_ascii=False)}")
            if el.get("placeholder"):
                parts.append(f"placeholder={json.dumps(el['placeholder'], ensure_ascii=False)}")
            if "checked" in el:
                parts.append("checked" if el["checked"] else "unchecked")
            if el.get("expanded") is True:
                parts.append("expanded")
            elif el.get("expanded") is False:
                parts.append("collapsed")
            if el.get("selected"):
                parts.append("selected")
            if el.get("disabled"):
                parts.append("disabled")
            if el.get("readonly"):
                parts.append("readonly")
            if el.get("required"):
                parts.append("required")
            if el.get("href"):
                parts.append(f"href={json.dumps(el['href'], ensure_ascii=False)}")
            if el.get("options"):
                opts = ", ".join(el["options"])
                more = f" (+{el['moreOptions']} more)" if el.get("moreOptions") else ""
                parts.append(f"options=[{opts}{more}]")
            lines.append(" ".join(parts))

    text = snap.get("text") or ""
    if text:
        suffix = " (truncated)" if snap.get("textTruncated") else ""
        lines.append(f"\n## Page Text{suffix}")
        lines.append(text)

    return "\n".join(lines)


class SafariClient:
    """High-level async controller for live macOS Safari."""

    def __init__(self, runner: BridgeRunner | None = None) -> None:
        self._runner = runner or self._default_run_bridge
        self._dom_js = _load_asset_text("dom.js")

    async def _default_run_bridge(
        self,
        payload: dict[str, Any],
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        if sys.platform != "darwin":
            raise SafariError("safari-mcp requires macOS with Safari installed.")

        proc = await asyncio.create_subprocess_exec(
            "osascript",
            "-l",
            "JavaScript",
            str(_bridge_script_path()),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        raw_input = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(input=raw_input),
                timeout=timeout,
            )
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise SafariError(f"Safari JXA command timed out after {timeout:.0f}s.") from exc

        out_text = stdout.decode("utf-8", errors="replace").strip()
        err_text = stderr.decode("utf-8", errors="replace").strip()

        if proc.returncode != 0 and not out_text:
            raise SafariError(
                _translate_jxa_error(err_text or f"osascript exited {proc.returncode}")
            )

        if not out_text:
            raise SafariError(_translate_jxa_error(err_text or "Empty response from Safari JXA."))

        try:
            response = json.loads(out_text)
        except json.JSONDecodeError as exc:
            raise SafariError(f"Unexpected response from Safari bridge: {out_text[:200]}") from exc

        if not response.get("ok"):
            raise SafariError(
                _translate_jxa_error(
                    str(response.get("error") or "Unknown Safari error"),
                    response.get("errorNumber"),
                )
            )
        return response["data"]

    def _assert_url_allowed(self, url: str) -> None:
        rule = match_block_rule(url)
        if rule:
            if rule.source == "screen_time":
                raise BlockedDomainError(
                    f"Access blocked by macOS Screen Time rule '{rule.display}' for URL: {url}"
                )
            raise BlockedDomainError(
                f"Access blocked by SAFARI_MCP_BLOCKED_DOMAINS rule '{rule.display}' for URL: {url}"
            )

    async def _assert_tab_allowed(
        self,
        window_id: int | None,
        tab_index: int | None,
    ) -> dict[str, Any]:
        info = await self._runner(
            {"action": "get_tab_info", "window_id": window_id, "tab_index": tab_index},
            15.0,
        )
        self._assert_url_allowed(info.get("url", ""))
        return info

    async def list_tabs(self) -> dict[str, Any]:
        data = await self._runner({"action": "list_tabs"}, 15.0)
        for win in data.get("windows", []):
            for tab in win.get("tabs", []):
                rule = match_block_rule(tab.get("url", ""))
                tab["blocked"] = rule is not None
        return data

    async def open_tab(
        self,
        url: str = "about:blank",
        *,
        window_id: int | None = None,
        activate: bool = True,
        new_window: bool = False,
    ) -> dict[str, Any]:
        normalized = normalize_navigation_url(url)
        self._assert_url_allowed(normalized)
        return await self._runner(
            {
                "action": "open_tab",
                "url": normalized,
                "window_id": window_id,
                "activate": activate,
                "new_window": new_window,
            },
            20.0,
        )

    async def focus_tab(
        self,
        *,
        window_id: int | None = None,
        tab_index: int | None = None,
        bring_to_front: bool = True,
    ) -> dict[str, Any]:
        return await self._runner(
            {
                "action": "focus_tab",
                "window_id": window_id,
                "tab_index": tab_index,
                "bring_to_front": bring_to_front,
            },
            15.0,
        )

    async def close_tab(
        self,
        *,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        return await self._runner(
            {
                "action": "close_tab",
                "window_id": window_id,
                "tab_index": tab_index,
            },
            15.0,
        )

    async def run_dom(
        self,
        command: str,
        args: dict[str, Any] | None = None,
        *,
        window_id: int | None = None,
        tab_index: int | None = None,
        timeout: float = 30.0,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        tab_info = await self._assert_tab_allowed(window_id, tab_index)
        js_code = (
            f"{self._dom_js}\n"
            f"window.__safariMcp.dispatch({json.dumps(command)}, {json.dumps(args or {})});"
        )
        res = await self._runner(
            {
                "action": "run_js",
                "window_id": tab_info["window_id"],
                "tab_index": tab_info["tab_index"],
                "code": js_code,
            },
            timeout,
        )
        raw = res.get("result")
        if raw is None or raw == "":
            raise SafariError(
                "Safari could not execute JavaScript in this tab "
                "(Start Page, PDF viewer, or restricted page). Navigate to a web page first."
            )
        if not isinstance(raw, str):
            raise SafariError(f"Unexpected DOM response type: {type(raw).__name__}")
        try:
            envelope = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SafariError(f"Malformed DOM response: {raw[:200]}") from exc
        if not envelope.get("ok"):
            raise SafariError(str(envelope.get("error") or "DOM command failed."))
        return envelope["data"], res

    async def navigate(
        self,
        *,
        url: str | None = None,
        action: Literal["back", "forward", "reload"] | None = None,
        window_id: int | None = None,
        tab_index: int | None = None,
        wait_until_loaded: bool = True,
        timeout_seconds: float = 15.0,
    ) -> dict[str, Any]:
        if bool(url) == bool(action):
            raise SafariError(
                "Provide exactly one of 'url' or 'action' ('back'|'forward'|'reload')."
            )

        if url is not None:
            normalized = normalize_navigation_url(url)
            self._assert_url_allowed(normalized)
            info = await self._runner(
                {
                    "action": "navigate_url",
                    "url": normalized,
                    "window_id": window_id,
                    "tab_index": tab_index,
                },
                20.0,
            )
        else:
            _, info = await self.run_dom(
                "history",
                {"action": action},
                window_id=window_id,
                tab_index=tab_index,
            )

        target_win = info["window_id"]
        target_tab = info["tab_index"]
        if wait_until_loaded:
            await asyncio.sleep(0.15)
            await self.wait(
                load=True,
                window_id=target_win,
                tab_index=target_tab,
                timeout_seconds=min(max(timeout_seconds, 1.0), 60.0),
                ignore_transient_errors=True,
            )
            info = await self._runner(
                {"action": "get_tab_info", "window_id": target_win, "tab_index": target_tab},
                15.0,
            )

        return {
            "window_id": info["window_id"],
            "tab_index": info["tab_index"],
            "url": info.get("url", ""),
            "title": info.get("title", ""),
        }

    async def snapshot(
        self,
        *,
        window_id: int | None = None,
        tab_index: int | None = None,
        interactive_only: bool = False,
        max_elements: int = 200,
        max_text_chars: int = 8000,
    ) -> str:
        data, meta = await self.run_dom(
            "snapshot",
            {
                "interactiveOnly": interactive_only,
                "maxElements": max_elements,
                "maxTextChars": max_text_chars,
            },
            window_id=window_id,
            tab_index=tab_index,
        )
        return format_snapshot(data, meta["window_id"], meta["tab_index"])

    async def click(
        self,
        *,
        ref: str | None = None,
        selector: str | None = None,
        double_click: bool = False,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        data, meta = await self.run_dom(
            "click",
            {"ref": ref, "selector": selector, "doubleClick": double_click},
            window_id=window_id,
            tab_index=tab_index,
        )
        data["window_id"] = meta["window_id"]
        data["tab_index"] = meta["tab_index"]
        return data

    async def fill(
        self,
        value: str,
        *,
        ref: str | None = None,
        selector: str | None = None,
        clear: bool = True,
        submit: bool = False,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        data, meta = await self.run_dom(
            "fill",
            {
                "ref": ref,
                "selector": selector,
                "value": value,
                "clear": clear,
                "submit": submit,
            },
            window_id=window_id,
            tab_index=tab_index,
        )
        data["window_id"] = meta["window_id"]
        data["tab_index"] = meta["tab_index"]
        return data

    async def interact(
        self,
        action: Literal["select", "press_key", "hover", "scroll", "check", "uncheck"],
        *,
        ref: str | None = None,
        selector: str | None = None,
        value: str | None = None,
        key: str | None = None,
        modifiers: list[str] | None = None,
        direction: Literal["up", "down", "left", "right", "top", "bottom"] | None = None,
        amount: int | None = None,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        if action == "select":
            if value is None:
                raise SafariError("Parameter 'value' is required when action='select'.")
            dom_cmd, dom_args = "select", {"ref": ref, "selector": selector, "value": value}
        elif action == "press_key":
            if not key:
                raise SafariError("Parameter 'key' is required when action='press_key'.")
            dom_cmd = "press_key"
            dom_args = {
                "ref": ref,
                "selector": selector,
                "key": key,
                "modifiers": modifiers or [],
            }
        elif action == "hover":
            dom_cmd, dom_args = "hover", {"ref": ref, "selector": selector}
        elif action == "scroll":
            dom_cmd = "scroll"
            dom_args = {
                "ref": ref,
                "selector": selector,
                "direction": direction,
                "amount": amount,
            }
        elif action in ("check", "uncheck"):
            dom_cmd = "check"
            dom_args = {"ref": ref, "selector": selector, "checked": action == "check"}
        else:
            raise SafariError(f"Unsupported interact action: {action}")

        data, meta = await self.run_dom(
            dom_cmd,
            dom_args,
            window_id=window_id,
            tab_index=tab_index,
        )
        data["window_id"] = meta["window_id"]
        data["tab_index"] = meta["tab_index"]
        return data

    async def wait(
        self,
        *,
        text: str | None = None,
        text_gone: str | None = None,
        selector: str | None = None,
        load: bool = False,
        timeout_seconds: float = 10.0,
        poll_interval_seconds: float = 0.25,
        window_id: int | None = None,
        tab_index: int | None = None,
        ignore_transient_errors: bool = False,
    ) -> dict[str, Any]:
        if not any((text, text_gone, selector, load)):
            raise SafariError(
                "Specify at least one condition: text, text_gone, selector, or load=True."
            )
        timeout = min(max(timeout_seconds, 0.5), 60.0)
        interval = min(max(poll_interval_seconds, 0.1), 2.0)
        deadline = time.monotonic() + timeout
        last_state: dict[str, Any] = {}

        while True:
            try:
                data, meta = await self.run_dom(
                    "wait_check",
                    {
                        "text": text,
                        "textGone": text_gone,
                        "selector": selector,
                        "load": load,
                    },
                    window_id=window_id,
                    tab_index=tab_index,
                )
                last_state = data
                if data.get("ready"):
                    return {
                        "ready": True,
                        "window_id": meta["window_id"],
                        "tab_index": meta["tab_index"],
                        "readyState": data.get("readyState"),
                        "url": data.get("url"),
                        "title": data.get("title"),
                    }
            except SafariError as exc:
                msg = str(exc)
                fatal = (
                    isinstance(exc, BlockedDomainError)
                    or "Allow JavaScript from Apple Events" in msg
                    or "Automation permission" in msg
                )
                if fatal or not ignore_transient_errors:
                    raise

            if time.monotonic() >= deadline:
                if ignore_transient_errors:
                    return {"ready": False, **last_state}
                raise SafariError(
                    f"Timed out after {timeout:.1f}s waiting for condition "
                    f"(last readyState={last_state.get('readyState', 'unknown')}, "
                    f"url={last_state.get('url', '')})."
                )
            await asyncio.sleep(interval)

    async def eval_js(
        self,
        code: str,
        *,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        if not is_eval_js_allowed():
            raise SafariError("eval_js is disabled by SAFARI_MCP_ALLOW_EVAL_JS=false.")
        stripped = code.strip()
        if not stripped:
            raise SafariError("JavaScript code cannot be empty.")

        tab_info = await self._assert_tab_allowed(window_id, tab_index)

        # First attempt wraps as expression (CSP-safe, no eval/new Function).
        # If Safari returns null due to parse-time SyntaxError (e.g. multi-statement code
        # with `return`), fall back once to statement-block mode.
        raw: Any = None
        meta: dict[str, Any] = {}
        for as_expr in (True, False):
            wrapped = wrap_eval_js(stripped, as_expression=as_expr)
            meta = await self._runner(
                {
                    "action": "run_js",
                    "window_id": tab_info["window_id"],
                    "tab_index": tab_info["tab_index"],
                    "code": wrapped,
                },
                30.0,
            )
            raw = meta.get("result")
            if isinstance(raw, str) and raw:
                break

        if not isinstance(raw, str) or not raw:
            raise SafariError(
                "Safari returned no result for eval_js "
                "(syntax error, Start Page, or restricted tab)."
            )

        try:
            envelope = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SafariError(f"Malformed eval_js response: {raw[:200]}") from exc

        if not envelope.get("ok"):
            raise SafariError(f"JavaScript error: {envelope.get('error')}")

        return {
            "window_id": meta["window_id"],
            "tab_index": meta["tab_index"],
            "url": meta.get("url", ""),
            "title": meta.get("title", ""),
            "is_undefined": bool(envelope.get("isUndefined")),
            "result": envelope.get("data"),
        }

    async def screenshot(
        self,
        *,
        window_id: int | None = None,
        max_width: int = 1280,
        image_format: Literal["jpeg", "png"] = "jpeg",
        quality: int = 80,
    ) -> tuple[bytes, Literal["jpeg", "png"], dict[str, Any]]:
        if sys.platform != "darwin":
            raise SafariError("safari-mcp screenshots require macOS.")

        # Verify target window exists and its active tab is not blocked.
        tab_info = await self._assert_tab_allowed(window_id, None)
        target_win = tab_info["window_id"]

        with tempfile.TemporaryDirectory(prefix="safari-mcp-") as tmpdir:
            png_path = Path(tmpdir) / "capture.png"
            proc = await asyncio.create_subprocess_exec(
                "screencapture",
                "-x",
                "-o",
                "-l",
                str(target_win),
                str(png_path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                _, stderr = await asyncio.wait_for(proc.communicate(), timeout=15.0)
            except TimeoutError as exc:
                proc.kill()
                await proc.wait()
                raise SafariError("screencapture timed out after 15s.") from exc

            if proc.returncode != 0 or not png_path.exists() or png_path.stat().st_size == 0:
                err_msg = stderr.decode("utf-8", errors="replace").strip()
                raise SafariError(
                    "Failed to capture Safari window screenshot. Ensure Safari window is visible "
                    "and grant Screen Recording permission in System Settings → Privacy & Security "
                    f"→ Screen & System Audio Recording. ({err_msg or 'empty capture'})"
                )

            raw_bytes = png_path.read_bytes()

        encoded = _resize_image(
            raw_bytes,
            max_width=max(200, min(max_width, 4096)),
            image_format=image_format,
            quality=max(20, min(quality, 95)),
        )
        return encoded, image_format, tab_info


def _resize_image(
    png_bytes: bytes,
    *,
    max_width: int,
    image_format: Literal["jpeg", "png"],
    quality: int,
) -> bytes:
    with PILImage.open(io.BytesIO(png_bytes)) as img:
        if img.width > max_width:
            ratio = max_width / img.width
            new_size = (max_width, max(1, round(img.height * ratio)))
            img = img.resize(new_size, PILImage.Resampling.LANCZOS)

        buf = io.BytesIO()
        if image_format == "jpeg":
            if img.mode in ("RGBA", "LA", "P"):
                background = PILImage.new("RGB", img.size, (255, 255, 255))
                converted = img.convert("RGBA")
                background.paste(converted, mask=converted.split()[-1])
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")
            img.save(buf, format="JPEG", quality=quality, optimize=True)
        else:
            img.save(buf, format="PNG", optimize=True)
        return buf.getvalue()
