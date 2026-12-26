# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""Async Python bridge to macOS Safari via JXA (osascript) and screencapture."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import mimetypes
import re
import sys
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from safari_cli import __version__
from safari_cli.content import (
    crop_window_image,
    extract_table,
    html_to_markdown,
    image_dimensions,
    resize_image,
    stitch_vertical_images,
)
from safari_cli.policy import (
    BlockRule,
    check_url_restriction,
    get_max_download_bytes,
    get_max_upload_bytes,
    is_debug_timing,
    is_eval_js_allowed,
    is_read_only,
    normalize_domain,
    policy_summary,
    serialize_url_policy,
    should_redact_blocked_tabs,
)
from safari_cli.skill_cmd import inspect_skill_status, resolve_target_dirs

BridgeRunner = Callable[[dict[str, Any], float], Awaitable[dict[str, Any]]]
CaptureRunner = Callable[[int], Awaitable[bytes]]

DOM_ENGINE_VERSION = 4

_JS_STATEMENT_KEYWORDS = frozenset(
    {
        "const",
        "let",
        "var",
        "return",
        "if",
        "for",
        "while",
        "do",
        "switch",
        "try",
        "throw",
        "debugger",
        "with",
    }
)
_JS_REGEX_PREFIX_KEYWORDS = frozenset(
    {"return", "case", "throw", "typeof", "in", "of", "void", "delete", "new", "yield", "await"}
)
_JS_REGEX_PREFIX_CHARS = set("=(,:;[{!?&|~+-*%^<>")
_JS_IDENT_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")

WINDOW_PRESETS: dict[str, tuple[int, int]] = {
    "mobile": (390, 844),
    "tablet": (768, 1024),
    "desktop": (1440, 900),
}

# Re-exported for backwards compatibility with existing imports/tests.
_resize_image = resize_image


class SafariError(RuntimeError):
    """Actionable error raised when controlling Safari fails."""


class SafariValidationError(SafariError):
    """Raised when CLI/API arguments or inputs fail validation (exit 2)."""


class SafariNotFoundError(SafariError):
    """Raised when a Safari window, tab, DOM element, ref, or local file is missing (exit 3)."""


class SafariPermissionError(SafariError):
    """Raised when macOS permissions or security guardrails block an operation (exit 4)."""


class BlockedDomainError(SafariPermissionError):
    """Raised when access to a URL is blocked by policy or macOS Screen Time."""


class ReadOnlyModeError(SafariPermissionError):
    """Raised when a mutating action is attempted while SAFARI_READ_ONLY is enabled."""


class SafariTimeoutError(SafariError):
    """Raised when a Safari JXA command, wait condition, or async JS job times out (exit 5)."""


def _load_asset_text(filename: str) -> str:
    return resources.files("safari_cli").joinpath(filename).read_text(encoding="utf-8")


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


def _classify_jxa_error(
    message: str,
    error_number: int | None = None,
    code: str | None = None,
) -> SafariError:
    translated = _translate_jxa_error(message, error_number)
    if code == "BLOCKED_DOMAIN":
        return BlockedDomainError(translated)
    if code in {"WINDOW_NOT_FOUND", "TAB_NOT_FOUND", "NO_WINDOWS", "SAFARI_NOT_RUNNING"}:
        return SafariNotFoundError(translated)
    lower = message.lower()
    if (
        "allow javascript from apple events" in lower
        or ("javascript" in lower and ("developer" in lower or error_number in (-1728, 1728)))
        or "not authorized to send apple events" in lower
        or error_number == -1743
        or "(-1743)" in message
    ):
        return SafariPermissionError(translated)
    return SafariError(translated)


def _classify_dom_error(message: str) -> SafariError:
    lower = message.lower()
    if any(
        token in lower
        for token in (
            "not found",
            "detached from the page",
            "no element matched selector",
            "no container matched snapshot selector",
        )
    ):
        return SafariNotFoundError(message)
    if lower.startswith(("provide ", "parameter ", "unsupported ", "this <select>")) or (
        lower.startswith("element ")
        and ("is not a <select>" in lower or "does not support" in lower)
    ):
        return SafariValidationError(message)
    return SafariError(message)


def normalize_navigation_url(raw_url: str) -> str:
    """Validate and normalize a navigation URL."""
    url = raw_url.strip()
    if not url:
        raise SafariValidationError("URL cannot be empty.")
    lower = url.lower()
    if lower.startswith(("javascript:", "data:", "vbscript:")):
        raise SafariValidationError(f"Navigation to '{url.split(':', 1)[0]}:' URLs is not allowed.")
    if "://" not in url and not lower.startswith("about:"):
        url = f"https://{url}"
    return url


def _looks_like_js_statements(code: str) -> bool:
    """Heuristically detect JS statement blocks so eval avoids a wasted expression attempt."""
    n = len(code)
    i = 0
    depth = 0
    saw_top_level_semi = False
    last_token = ""

    while i < n:
        ch = code[i]
        if ch.isspace():
            i += 1
            continue

        # Line comment
        if ch == "/" and i + 1 < n and code[i + 1] == "/":
            nl = code.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            continue

        # Block comment
        if ch == "/" and i + 1 < n and code[i + 1] == "*":
            end = code.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue

        if depth == 0 and saw_top_level_semi:
            return True

        # String or template literal
        if ch in ("'", '"', "`"):
            quote = ch
            i += 1
            while i < n:
                c = code[i]
                if c == "\\":
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                i += 1
            last_token = "lit"
            continue

        # Regex literal
        if ch == "/" and (
            last_token == ""
            or last_token in _JS_REGEX_PREFIX_CHARS
            or last_token in _JS_REGEX_PREFIX_KEYWORDS
        ):
            i += 1
            in_class = False
            while i < n:
                c = code[i]
                if c == "\\":
                    i += 2
                    continue
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    i += 1
                    while i < n and code[i].isalpha():
                        i += 1
                    break
                elif c == "\n":
                    break
                i += 1
            last_token = "lit"
            continue

        if ch in "([{":
            depth += 1
            last_token = ch
            i += 1
            continue

        if ch in ")]}":
            depth = max(0, depth - 1)
            last_token = ch
            i += 1
            continue

        if ch == ";" and depth == 0:
            saw_top_level_semi = True
            last_token = ch
            i += 1
            continue

        ident = _JS_IDENT_RE.match(code, i)
        if ident:
            word = ident.group(0)
            if depth == 0 and word in _JS_STATEMENT_KEYWORDS and last_token != ".":
                return True
            last_token = word
            i = ident.end()
            continue

        last_token = ch
        i += 1

    return False


def wrap_eval_js(code: str, *, as_expression: bool) -> str:
    """Wrap arbitrary synchronous JS in a CSP-safe IIFE returning a JSON envelope."""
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


def wrap_eval_js_async(code: str, job_id: str, *, as_expression: bool) -> str:
    """Wrap async JS (supports top-level await / Promise) storing settled state on window."""
    body = f"return (\n{code}\n);" if as_expression else code
    id_json = json.dumps(job_id)
    return (
        "(() => {\n"
        "  const __jobs = (\n"
        "    window.__safariCliJobs = window.__safariCliJobs || Object.create(null)\n"
        "  );\n"
        f"  const __id = {id_json};\n"
        "  __jobs[__id] = { status: 'pending' };\n"
        "  (async () => {\n"
        f"{body}\n"
        "  })().then(\n"
        "    (__v) => {\n"
        "      if (__v === undefined) {\n"
        "        __jobs[__id] = { status: 'resolved', isUndefined: true, data: null };\n"
        "        return;\n"
        "      }\n"
        "      try {\n"
        "        JSON.stringify(__v);\n"
        "        __jobs[__id] = { status: 'resolved', isUndefined: false, data: __v };\n"
        "      } catch (_) {\n"
        "        __jobs[__id] = { status: 'resolved', isUndefined: false, data: String(__v) };\n"
        "      }\n"
        "    },\n"
        "    (__err) => {\n"
        "      __jobs[__id] = {\n"
        "        status: 'rejected',\n"
        "        error: __err && __err.message ? String(__err.message) : String(__err),\n"
        "      };\n"
        "    }\n"
        "  );\n"
        "  return JSON.stringify({ ok: true, started: true, jobId: __id });\n"
        "})()"
    )


def wrap_lightweight_wait_check(args: dict[str, Any]) -> str:
    """Build a compact wait_check JS snippet (no 75KB dom.js) for non-selector waits."""
    args_json = json.dumps(args, ensure_ascii=False)
    return (
        "(() => {\n"
        "  try {\n"
        f"    const __a = {args_json};\n"
        "    const readyState = document.readyState || '';\n"
        "    const href = location.href || '';\n"
        "    const title = document.title || '';\n"
        "    const rawText = (document.body && document.body.innerText) || '';\n"
        "    const pageText = rawText.toLowerCase();\n"
        "    let ready = true;\n"
        "    if (__a.load && readyState !== 'complete') ready = false;\n"
        "    if (ready && __a.minText > 0 && rawText.trim().length < Number(__a.minText)) {\n"
        "      ready = false;\n"
        "    }\n"
        "    if (ready && __a.urlContains) {\n"
        "      if (!href.toLowerCase().includes(String(__a.urlContains).toLowerCase())) {\n"
        "        ready = false;\n"
        "      }\n"
        "    }\n"
        "    if (ready && __a.urlNotEqual && href === String(__a.urlNotEqual)) ready = false;\n"
        "    if (ready && __a.text && !pageText.includes(String(__a.text).toLowerCase())) {\n"
        "      ready = false;\n"
        "    }\n"
        "    if (ready && __a.textGone) {\n"
        "      if (pageText.includes(String(__a.textGone).toLowerCase())) ready = false;\n"
        "    }\n"
        "    return JSON.stringify({ ok: true, data: { ready, readyState, url: href, title } });\n"
        "  } catch (__err) {\n"
        "    return JSON.stringify({\n"
        "      ok: false,\n"
        "      error: __err && __err.message ? String(__err.message) : String(__err),\n"
        "    });\n"
        "  }\n"
        "})()"
    )


def wrap_poll_async_job(job_id: str) -> str:
    """Build JS snippet that reads (and cleans up once settled) a pending async job."""
    id_json = json.dumps(job_id)
    return (
        "(() => {\n"
        "  const __jobs = window.__safariCliJobs;\n"
        f"  const __id = {id_json};\n"
        "  if (!__jobs || !Object.prototype.hasOwnProperty.call(__jobs, __id)) {\n"
        "    return JSON.stringify({\n"
        "      ok: false,\n"
        "      missing: true,\n"
        "      error: 'Async job lost (page may have navigated).',\n"
        "    });\n"
        "  }\n"
        "  const __entry = __jobs[__id];\n"
        "  if (__entry.status === 'pending') {\n"
        "    return JSON.stringify({ ok: true, pending: true });\n"
        "  }\n"
        "  delete __jobs[__id];\n"
        "  if (__entry.status === 'rejected') {\n"
        "    return JSON.stringify({ ok: false, error: __entry.error || 'Promise rejected.' });\n"
        "  }\n"
        "  return JSON.stringify({\n"
        "    ok: true,\n"
        "    pending: false,\n"
        "    isUndefined: Boolean(__entry.isUndefined),\n"
        "    data: __entry.data,\n"
        "  });\n"
        "})()"
    )


def wrap_fetch_download_job(url: str, job_id: str, max_bytes: int) -> str:
    """Build async job JS that fetches an authenticated URL inside the tab and returns base64."""
    url_json = json.dumps(url)
    code = (
        f"const __resp = await fetch({url_json}, {{ credentials: 'include' }});\n"
        "if (!__resp.ok) {\n"
        "  throw new Error(`HTTP ${__resp.status} ${__resp.statusText || ''}`.trim());\n"
        "}\n"
        "const __buf = await __resp.arrayBuffer();\n"
        f"if (__buf.byteLength > {max_bytes}) {{\n"
        f"  throw new Error(`Download size (${{__buf.byteLength}} B) > limit ({max_bytes} B).`);\n"
        "}\n"
        "const __bytes = new Uint8Array(__buf);\n"
        "const __chunk = 0x8000;\n"
        "let __bin = '';\n"
        "for (let __i = 0; __i < __bytes.length; __i += __chunk) {\n"
        "  __bin += String.fromCharCode.apply(null, __bytes.subarray(__i, __i + __chunk));\n"
        "}\n"
        "const __ct = (__resp.headers && __resp.headers.get('content-type')) || '';\n"
        "const __cd = (__resp.headers && __resp.headers.get('content-disposition')) || '';\n"
        "return {\n"
        "  status: __resp.status,\n"
        "  url: __resp.url || location.href,\n"
        "  contentType: __ct || 'application/octet-stream',\n"
        "  contentDisposition: __cd,\n"
        "  byteLength: __buf.byteLength,\n"
        "  base64: btoa(__bin),\n"
        "};"
    )
    return wrap_eval_js_async(code, job_id, as_expression=False)


def format_snapshot(
    snap: dict[str, Any],
    window_id: int,
    tab_index: int,
    *,
    content_format: Literal["text", "markdown"] = "text",
) -> str:
    """Format a DOM snapshot into compact, LLM-friendly text or Markdown."""
    scroll = snap.get("scroll") or {}
    ready_state = snap.get("ready_state") or snap.get("readyState") or "unknown"
    viewport_only = snap.get("viewport_only") or snap.get("viewportOnly")
    meta_parts = [
        f"window_id={window_id} tab_index={tab_index}",
        f"ready={ready_state}",
        f"scroll={scroll.get('y', 0)}/{scroll.get('height', 0)}px "
        f"(viewport {scroll.get('viewportWidth', 0)}x{scroll.get('viewportHeight', 0)})",
    ]
    if snap.get("scope"):
        meta_parts.append(f"scope={snap['scope']}")
    if viewport_only:
        meta_parts.append("viewport_only=true")
    if snap.get("query"):
        meta_parts.append(f"query={json.dumps(snap['query'], ensure_ascii=False)}")

    lines: list[str] = [
        f"Page: {snap.get('title') or '(untitled)'}",
        f"URL: {snap.get('url') or '(empty)'}",
        f"Tab: {' | '.join(meta_parts)}",
    ]

    iframes = snap.get("cross_origin_iframes") or snap.get("crossOriginIframes") or []
    if iframes:
        lines.append(
            f"Cross-origin iframes (inaccessible via JXA): {', '.join(iframes[:5])}"
            + (f" (+{len(iframes) - 5} more)" if len(iframes) > 5 else "")
        )

    elements = snap.get("elements") or []
    total_elements = snap.get("total_elements", snap.get("totalElements", len(elements)))
    truncated_elements = snap.get("truncated_elements") or snap.get("truncatedElements")
    header = f"\n## Interactive Elements ({len(elements)}"
    if truncated_elements:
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
        section = "Page Markdown" if content_format == "markdown" else "Page Text"
        text_truncated = snap.get("text_truncated") or snap.get("textTruncated")
        suffix = " (truncated)" if text_truncated else ""
        lines.append(f"\n## {section}{suffix}")
        lines.append(text)

    return "\n".join(lines)


class SafariClient:
    """High-level async controller for live macOS Safari."""

    def __init__(
        self,
        runner: BridgeRunner | None = None,
        capture_runner: CaptureRunner | None = None,
    ) -> None:
        self._runner = runner or self._default_run_bridge
        self._capture_runner = capture_runner or self._default_capture_window
        self._dom_js = _load_asset_text("dom.js")
        self._engine_tabs: set[tuple[int, int]] = set()
        self.bridge_call_count: int = 0

    async def _call_bridge(
        self,
        payload: dict[str, Any],
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        self.bridge_call_count += 1
        debug = is_debug_timing()
        t0 = time.perf_counter() if debug else 0.0
        try:
            return await self._runner(payload, timeout)
        finally:
            if debug:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                action = payload.get("action", "unknown")
                code_len = len(str(payload.get("code") or "")) if action == "run_js" else 0
                extra = f" code_bytes={code_len}" if code_len else ""
                sys.stderr.write(f"[safari timing] action={action} ms={elapsed_ms:.1f}{extra}\n")

    async def _default_run_bridge(
        self,
        payload: dict[str, Any],
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        if sys.platform != "darwin":
            raise SafariError("safari-cli requires macOS with Safari installed.")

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
            raise SafariTimeoutError(f"Safari JXA command timed out after {timeout:.0f}s.") from exc

        out_text = stdout.decode("utf-8", errors="replace").strip()
        err_text = stderr.decode("utf-8", errors="replace").strip()

        if proc.returncode != 0 and not out_text:
            raise _classify_jxa_error(err_text or f"osascript exited {proc.returncode}")

        if not out_text:
            raise _classify_jxa_error(err_text or "Empty response from Safari JXA.")

        try:
            response = json.loads(out_text)
        except json.JSONDecodeError as exc:
            raise SafariError(f"Unexpected response from Safari bridge: {out_text[:200]}") from exc

        if not response.get("ok"):
            raise _classify_jxa_error(
                str(response.get("error") or "Unknown Safari error"),
                response.get("errorNumber"),
                response.get("code"),
            )
        return response["data"]

    async def _default_capture_window(self, window_id: int) -> bytes:
        if sys.platform != "darwin":
            raise SafariError("safari-cli screenshots require macOS.")

        with tempfile.TemporaryDirectory(prefix="safari-cli-") as tmpdir:
            png_path = Path(tmpdir) / "capture.png"
            proc = await asyncio.create_subprocess_exec(
                "screencapture",
                "-x",
                "-o",
                "-l",
                str(window_id),
                str(png_path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                _, stderr = await asyncio.wait_for(proc.communicate(), timeout=15.0)
            except TimeoutError as exc:
                proc.kill()
                await proc.wait()
                raise SafariTimeoutError("screencapture timed out after 15s.") from exc

            if proc.returncode != 0 or not png_path.exists() or png_path.stat().st_size == 0:
                err_msg = stderr.decode("utf-8", errors="replace").strip()
                raise SafariPermissionError(
                    "Failed to capture Safari window screenshot. Ensure Safari window is visible "
                    "and grant Screen Recording permission in System Settings → Privacy & Security "
                    f"→ Screen & System Audio Recording. ({err_msg or 'empty capture'})"
                )

            return png_path.read_bytes()

    def _assert_writable(self, action_name: str) -> None:
        if is_read_only():
            raise ReadOnlyModeError(
                f"Action '{action_name}' is disabled because SAFARI_READ_ONLY is enabled."
            )

    def _assert_url_allowed(self, url: str) -> None:
        restriction = check_url_restriction(url)
        if restriction is None:
            return
        source, detail = restriction
        if source == "screen_time":
            raise BlockedDomainError(
                f"Access blocked by macOS Screen Time rule '{detail}' for URL: {url}"
            )
        if source == "allowlist":
            raise BlockedDomainError(
                f"Access blocked: URL is not in SAFARI_ALLOWED_DOMAINS ({detail}): {url}"
            )
        raise BlockedDomainError(
            f"Access blocked by SAFARI_BLOCKED_DOMAINS rule '{detail}' for URL: {url}"
        )

    async def _assert_tab_allowed(
        self,
        window_id: int | None,
        tab_index: int | None,
    ) -> dict[str, Any]:
        info = await self._call_bridge(
            {"action": "get_tab_info", "window_id": window_id, "tab_index": tab_index},
            15.0,
        )
        self._assert_url_allowed(info.get("url", ""))
        return info

    def _redact_tab_meta(self, info: dict[str, Any]) -> dict[str, Any]:
        if (
            should_redact_blocked_tabs()
            and check_url_restriction(str(info.get("url", ""))) is not None
        ):
            return {**info, "title": "[Blocked]", "url": ""}
        return info

    async def _run_js(
        self,
        code: str,
        *,
        window_id: int | None,
        tab_index: int | None,
        timeout: float = 30.0,
        focus: bool = False,
        include_meta: bool = True,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "action": "run_js",
            "window_id": window_id,
            "tab_index": tab_index,
            "code": code,
            "policy": serialize_url_policy(),
        }
        if focus:
            payload["focus"] = True
        if not include_meta:
            payload["include_meta"] = False
        res = await self._call_bridge(payload, timeout)
        # Defense-in-depth for custom/mocked runners that ignore inline policy.
        self._assert_url_allowed(str(res.get("url", "")))
        return res

    async def status(self, *, probe_js: bool = True) -> dict[str, Any]:
        """Inspect Safari availability, Apple Events JS readiness, and active guardrails."""
        pol = policy_summary()
        skill_targets: list[dict[str, Any]] = []
        for label, skill_dir in resolve_target_dirs("all"):
            st = inspect_skill_status(label, skill_dir)
            if label == "agents" or st["state"] != "not_installed":
                skill_targets.append(st)

        result: dict[str, Any] = {
            "version": __version__,
            "platform": sys.platform,
            "safari_running": False,
            "automation_permission": "ok",
            "window_count": 0,
            "tab_count": 0,
            "js_apple_events": "untested",
            "js_error": None,
            "policy": pol,
            "skills": skill_targets,
        }
        try:
            tab_data = await self._call_bridge({"action": "list_tabs"}, 15.0)
        except SafariPermissionError as exc:
            result["automation_permission"] = "denied"
            result["js_error"] = str(exc)
            return result

        windows = tab_data.get("windows") or []
        result["safari_running"] = bool(tab_data.get("running", False))
        result["window_count"] = len(windows)
        result["tab_count"] = sum(len(w.get("tabs") or []) for w in windows)

        if not probe_js or not result["safari_running"]:
            return result

        # Find a non-blocked http(s) tab for a non-destructive read-only JS probe.
        probe_target: tuple[int, int] | None = None
        for win in windows:
            wid = win.get("window_id")
            if wid is None:
                continue
            tabs = win.get("tabs") or []
            ordered = sorted(tabs, key=lambda t: not bool(t.get("active")))
            for tab in ordered:
                raw_url = str(tab.get("url") or "")
                if not raw_url.startswith(("http://", "https://")):
                    continue
                if check_url_restriction(raw_url) is not None:
                    continue
                probe_target = (int(wid), int(tab["tab_index"]))
                break
            if probe_target is not None:
                break

        if probe_target is None:
            return result

        wid, tidx = probe_target
        try:
            probe_res = await self._call_bridge(
                {
                    "action": "run_js",
                    "window_id": wid,
                    "tab_index": tidx,
                    "code": "1 + 1",
                },
                10.0,
            )
            if probe_res.get("result") in (2, "2"):
                result["js_apple_events"] = "ok"
            else:
                result["js_apple_events"] = "untested"
        except SafariPermissionError as exc:
            msg = str(exc)
            result["js_apple_events"] = (
                "disabled" if "Allow JavaScript from Apple Events" in msg else "permission_denied"
            )
            result["js_error"] = msg
        except SafariError as exc:
            result["js_apple_events"] = "error"
            result["js_error"] = str(exc)

        return result

    async def list_tabs(
        self,
        *,
        query: str | None = None,
        domain: str | None = None,
        window_id: int | None = None,
    ) -> dict[str, Any]:
        data = await self._call_bridge({"action": "list_tabs"}, 15.0)
        redact = should_redact_blocked_tabs()
        q_lower = query.strip().lower() if query else ""
        domain_rule = (
            BlockRule(host=normalize_domain(domain))
            if domain and normalize_domain(domain)
            else None
        )
        filtering = bool(q_lower or domain_rule)

        filtered_windows: list[dict[str, Any]] = []
        for win in data.get("windows", []):
            if window_id is not None and win.get("window_id") != window_id:
                continue
            kept_tabs: list[dict[str, Any]] = []
            for tab in win.get("tabs", []):
                raw_url = str(tab.get("url", ""))
                raw_title = str(tab.get("title", ""))
                blocked = check_url_restriction(raw_url) is not None
                tab_out = {**tab, "blocked": blocked}

                if blocked and redact:
                    tab_out["title"] = "[Blocked]"
                    tab_out["url"] = ""
                    if filtering:
                        continue
                else:
                    if domain_rule is not None and not domain_rule.matches(raw_url):
                        continue
                    if q_lower and (
                        q_lower not in raw_title.lower() and q_lower not in raw_url.lower()
                    ):
                        continue

                kept_tabs.append(tab_out)

            if not filtering or kept_tabs:
                filtered_windows.append({**win, "tabs": kept_tabs})

        return {"running": data.get("running", False), "windows": filtered_windows}

    async def open_tab(
        self,
        url: str = "about:blank",
        *,
        window_id: int | None = None,
        activate: bool = True,
        new_window: bool = False,
    ) -> dict[str, Any]:
        self._assert_writable("open_tab")
        normalized = normalize_navigation_url(url)
        self._assert_url_allowed(normalized)
        return await self._call_bridge(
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
        self._assert_writable("focus_tab")
        info = await self._call_bridge(
            {
                "action": "focus_tab",
                "window_id": window_id,
                "tab_index": tab_index,
                "bring_to_front": bring_to_front,
            },
            15.0,
        )
        return self._redact_tab_meta(info)

    async def close_tab(
        self,
        *,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        self._assert_writable("close_tab")
        info = await self._call_bridge(
            {
                "action": "close_tab",
                "window_id": window_id,
                "tab_index": tab_index,
            },
            15.0,
        )
        return self._redact_tab_meta(info)

    async def close_tabs(
        self,
        *,
        query: str | None = None,
        domain: str | None = None,
        window_id: int | None = None,
        exclude_active: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if not dry_run:
            self._assert_writable("close_tabs")
        if not any((query, domain, window_id is not None)):
            raise SafariValidationError(
                "Specify at least one filter for close_tabs: query, domain, or window_id."
            )

        redact = should_redact_blocked_tabs()
        if (
            window_id is not None
            and not query
            and not domain
            and not exclude_active
            and not dry_run
        ):
            res = await self._call_bridge(
                {"action": "close_tabs", "window_id": window_id},
                20.0,
            )
            if redact:
                for item in res.get("closed", []):
                    if check_url_restriction(str(item.get("url", ""))) is not None:
                        item["title"] = "[Blocked]"
                        item["url"] = ""
            return res

        data = await self._call_bridge({"action": "list_tabs"}, 15.0)
        q_lower = query.strip().lower() if query else ""
        domain_rule = (
            BlockRule(host=normalize_domain(domain))
            if domain and normalize_domain(domain)
            else None
        )

        targets: list[dict[str, int]] = []
        preview: list[dict[str, Any]] = []
        for win in data.get("windows", []):
            wid = win["window_id"]
            if window_id is not None and wid != window_id:
                continue
            for tab in win.get("tabs", []):
                if exclude_active and tab.get("active"):
                    continue
                raw_url = str(tab.get("url", ""))
                raw_title = str(tab.get("title", ""))
                blocked = check_url_restriction(raw_url) is not None
                if blocked and redact and (q_lower or domain_rule is not None):
                    continue
                if domain_rule is not None and not domain_rule.matches(raw_url):
                    continue
                if q_lower and (
                    q_lower not in raw_title.lower() and q_lower not in raw_url.lower()
                ):
                    continue
                targets.append({"window_id": wid, "tab_index": tab["tab_index"]})
                preview.append(
                    {
                        "window_id": wid,
                        "tab_index": tab["tab_index"],
                        "title": "[Blocked]" if (blocked and redact) else raw_title,
                        "url": "" if (blocked and redact) else raw_url,
                    }
                )

        if dry_run:
            return {
                "dry_run": True,
                "would_close_count": len(preview),
                "would_close": preview,
            }

        if not targets:
            return {"closed_count": 0, "closed": []}

        res = await self._call_bridge({"action": "close_tabs", "targets": targets}, 20.0)
        if redact:
            for item in res.get("closed", []):
                if check_url_restriction(str(item.get("url", ""))) is not None:
                    item["title"] = "[Blocked]"
                    item["url"] = ""
        return res

    async def window_bounds(
        self,
        *,
        action: Literal["get", "set"] = "get",
        window_id: int | None = None,
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
        preset: Literal["mobile", "tablet", "desktop"] | None = None,
    ) -> dict[str, Any]:
        if action == "get":
            return await self._call_bridge(
                {"action": "get_window_bounds", "window_id": window_id}, 15.0
            )
        if action != "set":
            raise SafariValidationError(f"Unsupported window action: {action}")

        self._assert_writable("window")
        target_w = width
        target_h = height
        if preset is not None:
            preset_dims = WINDOW_PRESETS.get(preset)
            if preset_dims is None:
                raise SafariValidationError(f"Unknown window preset: {preset}")
            if target_w is None:
                target_w = preset_dims[0]
            if target_h is None:
                target_h = preset_dims[1]

        if all(v is None for v in (x, y, target_w, target_h)):
            raise SafariValidationError(
                "Specify preset or at least one of x, y, width, height when action='set'."
            )

        return await self._call_bridge(
            {
                "action": "set_window_bounds",
                "window_id": window_id,
                "x": x,
                "y": y,
                "width": target_w,
                "height": target_h,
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
        focus: bool = False,
        include_meta: bool = True,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        tab_key = (
            (int(window_id), int(tab_index))
            if window_id is not None and tab_index is not None
            else None
        )
        dispatch_call = (
            f"window.__safariCli.dispatch({json.dumps(command)}, {json.dumps(args or {})})"
        )

        res: dict[str, Any] | None = None
        envelope: dict[str, Any] | None = None
        focused_already = False

        if tab_key is not None and tab_key in self._engine_tabs:
            fast_code = (
                f"(window.__safariCli && window.__safariCli.version === {DOM_ENGINE_VERSION}) "
                f"? {dispatch_call} "
                ": JSON.stringify({ok:false,needsEngine:true});"
            )
            fast_res = await self._run_js(
                fast_code,
                window_id=window_id,
                tab_index=tab_index,
                timeout=timeout,
                focus=focus,
                include_meta=include_meta,
            )
            focused_already = focus
            fast_raw = fast_res.get("result")
            if isinstance(fast_raw, str) and fast_raw:
                try:
                    fast_env = json.loads(fast_raw)
                except json.JSONDecodeError:
                    fast_env = None
                if isinstance(fast_env, dict) and not fast_env.get("needsEngine"):
                    res = fast_res
                    envelope = fast_env
            if envelope is None:
                self._engine_tabs.discard(tab_key)

        if res is None or envelope is None:
            js_code = f"{self._dom_js}\n{dispatch_call};"
            res = await self._run_js(
                js_code,
                window_id=window_id,
                tab_index=tab_index,
                timeout=timeout,
                focus=focus and not focused_already,
                include_meta=include_meta,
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
            resolved_wid = res.get("window_id")
            resolved_tidx = res.get("tab_index")
            if resolved_wid is not None and resolved_tidx is not None:
                self._engine_tabs.add((int(resolved_wid), int(resolved_tidx)))

        if not envelope.get("ok"):
            raise _classify_dom_error(str(envelope.get("error") or "DOM command failed."))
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
        self._assert_writable("navigate")
        if bool(url) == bool(action):
            raise SafariValidationError(
                "Provide exactly one of 'url' or 'action' ('back'|'forward'|'reload')."
            )

        normalized: str | None = None
        if url is not None:
            normalized = normalize_navigation_url(url)
            self._assert_url_allowed(normalized)
            info = await self._call_bridge(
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
        self._engine_tabs.discard((int(target_win), int(target_tab)))
        if wait_until_loaded:
            prev_url = str(info.get("previous_url") or "")
            url_not_equal = (
                prev_url
                if (
                    normalized is not None
                    and prev_url
                    and prev_url.rstrip("/") != normalized.rstrip("/")
                )
                else None
            )
            await asyncio.sleep(0.15)
            wait_res = await self.wait(
                load=True,
                window_id=target_win,
                tab_index=target_tab,
                timeout_seconds=min(max(timeout_seconds, 1.0), 60.0),
                ignore_transient_errors=True,
                _url_not_equal=url_not_equal,
            )
            if wait_res.get("url"):
                info = {
                    "window_id": wait_res.get("window_id", target_win),
                    "tab_index": wait_res.get("tab_index", target_tab),
                    "url": wait_res.get("url", ""),
                    "title": wait_res.get("title", ""),
                }
            else:
                info = await self._call_bridge(
                    {"action": "get_tab_info", "window_id": target_win, "tab_index": target_tab},
                    15.0,
                )

        return {
            "window_id": info["window_id"],
            "tab_index": info["tab_index"],
            "url": info.get("url", ""),
            "title": info.get("title", ""),
        }

    async def snapshot_data(
        self,
        *,
        window_id: int | None = None,
        tab_index: int | None = None,
        interactive_only: bool = False,
        max_elements: int = 200,
        max_text_chars: int = 8000,
        selector: str | None = None,
        viewport_only: bool = False,
        query: str | None = None,
        content_format: Literal["text", "markdown"] = "text",
        reader_mode: bool = False,
    ) -> dict[str, Any]:
        use_markdown = content_format == "markdown" or reader_mode
        data, meta = await self.run_dom(
            "snapshot",
            {
                "interactiveOnly": interactive_only,
                "maxElements": max_elements,
                "maxTextChars": max_text_chars,
                "selector": selector,
                "viewportOnly": viewport_only,
                "query": query,
                "includeHtml": use_markdown and not interactive_only,
            },
            window_id=window_id,
            tab_index=tab_index,
        )
        if use_markdown and not interactive_only:
            md_text, md_truncated = html_to_markdown(
                str(data.get("html") or ""),
                reader_mode=reader_mode,
                max_chars=max_text_chars,
            )
            data["text"] = md_text
            data["textTruncated"] = md_truncated

        elements = data.get("elements") or []
        out: dict[str, Any] = {
            "window_id": meta["window_id"],
            "tab_index": meta["tab_index"],
            "title": data.get("title") or "",
            "url": data.get("url") or "",
            "ready_state": data.get("readyState") or "unknown",
            "format": "markdown" if use_markdown else "text",
            "scroll": data.get("scroll") or {},
            "cross_origin_iframes": data.get("crossOriginIframes") or [],
            "total_elements": int(data.get("totalElements", len(elements))),
            "truncated_elements": bool(data.get("truncatedElements")),
            "elements": elements,
            "text": data.get("text") or "",
            "text_truncated": bool(data.get("textTruncated")),
        }
        if data.get("scope"):
            out["scope"] = data["scope"]
        if data.get("viewportOnly"):
            out["viewport_only"] = True
        if data.get("query"):
            out["query"] = data["query"]
        return out

    async def snapshot(
        self,
        *,
        window_id: int | None = None,
        tab_index: int | None = None,
        interactive_only: bool = False,
        max_elements: int = 200,
        max_text_chars: int = 8000,
        selector: str | None = None,
        viewport_only: bool = False,
        query: str | None = None,
        content_format: Literal["text", "markdown"] = "text",
        reader_mode: bool = False,
    ) -> str:
        data = await self.snapshot_data(
            window_id=window_id,
            tab_index=tab_index,
            interactive_only=interactive_only,
            max_elements=max_elements,
            max_text_chars=max_text_chars,
            selector=selector,
            viewport_only=viewport_only,
            query=query,
            content_format=content_format,
            reader_mode=reader_mode,
        )
        fmt: Literal["text", "markdown"] = (
            "markdown" if data.get("format") == "markdown" else "text"
        )
        return format_snapshot(
            data,
            data["window_id"],
            data["tab_index"],
            content_format=fmt,
        )

    async def click(
        self,
        *,
        ref: str | None = None,
        selector: str | None = None,
        double_click: bool = False,
        button: Literal["left", "right", "middle"] = "left",
        modifiers: list[str] | None = None,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        self._assert_writable("click")
        data, meta = await self.run_dom(
            "click",
            {
                "ref": ref,
                "selector": selector,
                "doubleClick": double_click,
                "button": button,
                "modifiers": modifiers or [],
            },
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
        mode: Literal["fill", "type"] = "fill",
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        self._assert_writable("fill")
        data, meta = await self.run_dom(
            "fill",
            {
                "ref": ref,
                "selector": selector,
                "value": value,
                "clear": clear,
                "submit": submit,
                "mode": mode,
            },
            window_id=window_id,
            tab_index=tab_index,
        )
        data["window_id"] = meta["window_id"]
        data["tab_index"] = meta["tab_index"]
        return data

    async def fill_form(
        self,
        fields: list[dict[str, Any]],
        *,
        submit_ref: str | None = None,
        submit_selector: str | None = None,
        stop_on_error: bool = True,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        self._assert_writable("fill_form")
        if not fields:
            raise SafariValidationError("Parameter 'fields' must contain at least one field.")
        data, meta = await self.run_dom(
            "fill_form",
            {
                "fields": fields,
                "submitRef": submit_ref,
                "submitSelector": submit_selector,
                "stopOnError": stop_on_error,
            },
            window_id=window_id,
            tab_index=tab_index,
        )
        data["window_id"] = meta["window_id"]
        data["tab_index"] = meta["tab_index"]
        return data

    async def interact(
        self,
        action: Literal["select", "press_key", "hover", "scroll", "check", "uncheck", "drag"],
        *,
        ref: str | None = None,
        selector: str | None = None,
        value: str | None = None,
        values: list[str] | None = None,
        key: str | None = None,
        modifiers: list[str] | None = None,
        direction: Literal["up", "down", "left", "right", "top", "bottom"] | None = None,
        amount: int | None = None,
        target_ref: str | None = None,
        target_selector: str | None = None,
        delta_x: int | None = None,
        delta_y: int | None = None,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        self._assert_writable(f"interact:{action}")
        if action == "select":
            if value is None and values is None:
                raise SafariValidationError(
                    "Parameter 'value' or 'values' is required when action='select'."
                )
            dom_cmd = "select"
            dom_args: dict[str, Any] = {
                "ref": ref,
                "selector": selector,
                "value": value,
                "values": values,
            }
        elif action == "press_key":
            if not key:
                raise SafariValidationError("Parameter 'key' is required when action='press_key'.")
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
        elif action == "drag":
            if not any((target_ref, target_selector, delta_x is not None, delta_y is not None)):
                raise SafariValidationError(
                    "Provide target_ref/target_selector or delta_x/delta_y when action='drag'."
                )
            dom_cmd = "drag"
            dom_args = {
                "ref": ref,
                "selector": selector,
                "targetRef": target_ref,
                "targetSelector": target_selector,
                "deltaX": delta_x,
                "deltaY": delta_y,
            }
        else:
            raise SafariValidationError(f"Unsupported interact action: {action}")

        data, meta = await self.run_dom(
            dom_cmd,
            dom_args,
            window_id=window_id,
            tab_index=tab_index,
        )
        data["window_id"] = meta["window_id"]
        data["tab_index"] = meta["tab_index"]
        return data

    async def get_element(
        self,
        *,
        ref: str | None = None,
        selector: str | None = None,
        include_html: bool = False,
        extract_table_data: bool = False,
        table_format: Literal["json", "csv"] = "json",
        max_chars: int = 20000,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        data, meta = await self.run_dom(
            "get_element",
            {
                "ref": ref,
                "selector": selector,
                "includeHtml": include_html,
                "extractTable": extract_table_data,
                "maxChars": max_chars,
            },
            window_id=window_id,
            tab_index=tab_index,
        )
        if extract_table_data:
            raw_html = str(data.get("outerHTML") or "")
            data["table"] = extract_table(raw_html, table_format=table_format)
            if not include_html:
                data.pop("outerHTML", None)
        elif not include_html:
            data.pop("outerHTML", None)

        data["window_id"] = meta["window_id"]
        data["tab_index"] = meta["tab_index"]
        return data

    async def upload_file(
        self,
        paths: str | list[str],
        *,
        ref: str | None = None,
        selector: str | None = None,
        dropzone: bool = False,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        self._assert_writable("upload_file")
        path_list = [paths] if isinstance(paths, str) else list(paths)
        if not path_list:
            raise SafariValidationError("Provide at least one local file path to upload.")

        max_bytes = get_max_upload_bytes()
        total_bytes = 0
        encoded_files: list[dict[str, str]] = []

        for raw_path in path_list:
            file_path = Path(raw_path).expanduser().resolve()
            if not file_path.exists():
                raise SafariNotFoundError(f"Upload file not found: {file_path}")
            if not file_path.is_file():
                raise SafariValidationError(f"Upload path is not a regular file: {file_path}")
            size = file_path.stat().st_size
            total_bytes += size
            if total_bytes > max_bytes:
                raise SafariValidationError(
                    f"Total upload size ({total_bytes} bytes) exceeds limit "
                    f"({max_bytes} bytes; adjust SAFARI_MAX_UPLOAD_MB)."
                )
            mime, _ = mimetypes.guess_type(file_path.name)
            encoded_files.append(
                {
                    "name": file_path.name,
                    "mimeType": mime or "application/octet-stream",
                    "base64": base64.b64encode(file_path.read_bytes()).decode("ascii"),
                }
            )

        data, meta = await self.run_dom(
            "upload_file",
            {
                "ref": ref,
                "selector": selector,
                "dropzone": dropzone,
                "files": encoded_files,
            },
            window_id=window_id,
            tab_index=tab_index,
        )
        data["total_bytes"] = total_bytes
        data["window_id"] = meta["window_id"]
        data["tab_index"] = meta["tab_index"]
        return data

    async def devtools(
        self,
        action: Literal["start", "stop", "console", "network", "clear"],
        *,
        level: str | None = None,
        url_filter: str | None = None,
        limit: int = 100,
        max_body: int | None = None,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        if action in ("start", "stop", "clear"):
            self._assert_writable(f"devtools:{action}")
        if max_body is not None and not (0 <= max_body <= 50000):
            raise SafariValidationError("max_body must be between 0 and 50000.")
        payload: dict[str, Any] = {
            "action": action,
            "level": level,
            "urlFilter": url_filter,
            "limit": limit,
        }
        if max_body is not None:
            payload["maxBodyChars"] = max_body
        data, meta = await self.run_dom(
            "devtools",
            payload,
            window_id=window_id,
            tab_index=tab_index,
        )
        data["window_id"] = meta["window_id"]
        data["tab_index"] = meta["tab_index"]
        return data

    async def storage(
        self,
        kind: Literal["local", "session", "cookie"],
        action: Literal["list", "get", "set", "remove", "clear"],
        *,
        key: str | None = None,
        value: str | None = None,
        max_chars: int = 4000,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        if action in ("set", "remove", "clear"):
            self._assert_writable(f"storage:{action}")
        data, meta = await self.run_dom(
            "storage",
            {
                "kind": kind,
                "action": action,
                "key": key,
                "value": value,
                "maxChars": max_chars,
            },
            window_id=window_id,
            tab_index=tab_index,
        )
        data["window_id"] = meta["window_id"]
        data["tab_index"] = meta["tab_index"]
        return data

    async def dialog(
        self,
        action: Literal["install", "history", "clear", "restore"],
        *,
        mode: Literal["accept", "dismiss"] = "accept",
        prompt_text: str = "",
        once: bool = False,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        if action in ("install", "clear", "restore"):
            self._assert_writable(f"dialog:{action}")
        data, meta = await self.run_dom(
            "dialog",
            {
                "action": action,
                "mode": mode,
                "promptText": prompt_text,
                "once": once,
            },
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
        selector_gone: str | None = None,
        url_contains: str | None = None,
        url_changed: bool = False,
        js_condition: str | None = None,
        min_text: int | None = None,
        load: bool = False,
        focus: bool = False,
        timeout_seconds: float = 10.0,
        poll_interval_seconds: float = 0.25,
        window_id: int | None = None,
        tab_index: int | None = None,
        ignore_transient_errors: bool = False,
        _url_not_equal: str | None = None,
    ) -> dict[str, Any]:
        if focus:
            self._assert_writable("focus_tab")
        if min_text is not None and min_text < 1:
            raise SafariValidationError("min_text must be at least 1.")
        if not any(
            (
                text,
                text_gone,
                selector,
                selector_gone,
                url_contains,
                url_changed,
                js_condition,
                min_text,
                load,
            )
        ):
            raise SafariValidationError(
                "Specify at least one condition: text, text_gone, selector, selector_gone, "
                "url_contains, url_changed=True, js_condition, min_text, or load=True."
            )
        if js_condition and not is_eval_js_allowed():
            raise SafariPermissionError("js_condition is disabled by SAFARI_ALLOW_EVAL_JS=false.")

        target_win = window_id
        target_tab = tab_index
        initial_url: str | None = _url_not_equal
        if url_changed:
            tab_info = await self._assert_tab_allowed(window_id, tab_index)
            initial_url = str(tab_info.get("url", ""))
            target_win = int(tab_info["window_id"])
            target_tab = int(tab_info["tab_index"])

        needs_dom = bool(selector or selector_gone)
        wait_args: dict[str, Any] = {
            "text": text,
            "textGone": text_gone,
            "selector": selector,
            "selectorGone": selector_gone,
            "urlContains": url_contains,
            "urlNotEqual": initial_url,
            "minText": min_text,
            "load": load,
        }
        lightweight_code = None if needs_dom else wrap_lightweight_wait_check(wait_args)

        timeout = min(max(timeout_seconds, 0.5), 60.0)
        interval = min(max(poll_interval_seconds, 0.1), 2.0)
        deadline = time.monotonic() + timeout
        last_state: dict[str, Any] = {}
        need_focus = focus

        while True:
            try:
                if lightweight_code is not None:
                    meta = await self._run_js(
                        lightweight_code,
                        window_id=target_win,
                        tab_index=target_tab,
                        focus=need_focus,
                        include_meta=False,
                    )
                    need_focus = False
                    raw = meta.get("result")
                    if raw is None or raw == "":
                        raise SafariError(
                            "Safari could not execute JavaScript in this tab "
                            "(Start Page, PDF viewer, or restricted page). "
                            "Navigate to a web page first."
                        )
                    if not isinstance(raw, str):
                        raise SafariError(f"Unexpected wait response type: {type(raw).__name__}")
                    try:
                        envelope = json.loads(raw)
                    except json.JSONDecodeError as exc:
                        raise SafariError(f"Malformed wait response: {raw[:200]}") from exc
                    if not envelope.get("ok"):
                        raise _classify_dom_error(
                            str(envelope.get("error") or "Wait check failed.")
                        )
                    data = envelope["data"]
                else:
                    data, meta = await self.run_dom(
                        "wait_check",
                        wait_args,
                        window_id=target_win,
                        tab_index=target_tab,
                        focus=need_focus,
                        include_meta=False,
                    )
                    need_focus = False
                target_win = meta["window_id"]
                target_tab = meta["tab_index"]
                last_state = data
                ready = bool(data.get("ready"))
                if ready and js_condition:
                    eval_res = await self._eval_js_sync_unchecked(
                        js_condition,
                        window_id=meta["window_id"],
                        tab_index=meta["tab_index"],
                    )
                    ready = bool(eval_res.get("result"))
                if ready:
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
                    isinstance(exc, SafariPermissionError)
                    or "Allow JavaScript from Apple Events" in msg
                    or "Automation permission" in msg
                )
                if fatal or not ignore_transient_errors:
                    raise

            if time.monotonic() >= deadline:
                if ignore_transient_errors:
                    return {"ready": False, **last_state}
                raise SafariTimeoutError(
                    f"Timed out after {timeout:.1f}s waiting for condition "
                    f"(last readyState={last_state.get('readyState', 'unknown')}, "
                    f"url={last_state.get('url', '')})."
                )
            await asyncio.sleep(interval)

    async def _eval_js_sync_unchecked(
        self,
        stripped: str,
        *,
        window_id: int | None,
        tab_index: int | None,
        focus: bool = False,
    ) -> dict[str, Any]:
        raw: Any = None
        meta: dict[str, Any] = {}
        order = (False, True) if _looks_like_js_statements(stripped) else (True, False)
        need_focus = focus
        for as_expr in order:
            wrapped = wrap_eval_js(stripped, as_expression=as_expr)
            meta = await self._run_js(
                wrapped,
                window_id=window_id,
                tab_index=tab_index,
                timeout=30.0,
                focus=need_focus,
            )
            need_focus = False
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

    async def _run_async_js_job(
        self,
        *,
        window_id: int | None,
        tab_index: int | None,
        start_scripts: list[str],
        job_id: str,
        timeout_seconds: float,
        poll_interval_seconds: float = 0.15,
        focus: bool = False,
    ) -> dict[str, Any]:
        raw: Any = None
        meta: dict[str, Any] = {}
        need_focus = focus
        for script in start_scripts:
            meta = await self._run_js(
                script,
                window_id=window_id,
                tab_index=tab_index,
                timeout=30.0,
                focus=need_focus,
                include_meta=False,
            )
            need_focus = False
            raw = meta.get("result")
            if isinstance(raw, str) and raw:
                break

        if not isinstance(raw, str) or not raw:
            raise SafariError(
                "Safari returned no result starting async JavaScript "
                "(syntax error, Start Page, or restricted tab)."
            )

        resolved_win = meta["window_id"]
        resolved_tab = meta["tab_index"]
        timeout = min(max(timeout_seconds, 0.5), 120.0)
        deadline = time.monotonic() + timeout
        poll_code = wrap_poll_async_job(job_id)

        # Let microtasks/short timers settle before first poll, then step backoff up to 0.5s.
        initial_delay = min(0.08, poll_interval_seconds, max(0.0, deadline - time.monotonic()))
        if initial_delay > 0:
            await asyncio.sleep(initial_delay)
        delay = max(0.05, poll_interval_seconds)

        while True:
            poll_meta = await self._run_js(
                poll_code,
                window_id=resolved_win,
                tab_index=resolved_tab,
                timeout=15.0,
            )
            poll_raw = poll_meta.get("result")
            if not isinstance(poll_raw, str) or not poll_raw:
                raise SafariError("Async JavaScript polling failed (page may have navigated).")
            try:
                envelope = json.loads(poll_raw)
            except json.JSONDecodeError as exc:
                raise SafariError(f"Malformed async JS response: {poll_raw[:200]}") from exc

            if not envelope.get("ok"):
                raise SafariError(f"JavaScript error: {envelope.get('error')}")
            if not envelope.get("pending"):
                return {
                    "window_id": poll_meta["window_id"],
                    "tab_index": poll_meta["tab_index"],
                    "url": poll_meta.get("url", ""),
                    "title": poll_meta.get("title", ""),
                    "is_undefined": bool(envelope.get("isUndefined")),
                    "result": envelope.get("data"),
                }

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SafariTimeoutError(f"Async JavaScript timed out after {timeout:.1f}s.")
            await asyncio.sleep(min(delay, remaining))
            delay = min(delay * 1.5, 0.5)

    async def eval_js(
        self,
        code: str,
        *,
        await_promise: bool = False,
        timeout_seconds: float = 15.0,
        window_id: int | None = None,
        tab_index: int | None = None,
        focus: bool = False,
    ) -> dict[str, Any]:
        self._assert_writable("eval_js")
        if not is_eval_js_allowed():
            raise SafariPermissionError("eval_js is disabled by SAFARI_ALLOW_EVAL_JS=false.")
        stripped = code.strip()
        if not stripped:
            raise SafariValidationError("JavaScript code cannot be empty.")

        if not await_promise:
            return await self._eval_js_sync_unchecked(
                stripped,
                window_id=window_id,
                tab_index=tab_index,
                focus=focus,
            )

        job_id = uuid.uuid4().hex
        order = (False, True) if _looks_like_js_statements(stripped) else (True, False)
        return await self._run_async_js_job(
            window_id=window_id,
            tab_index=tab_index,
            start_scripts=[
                wrap_eval_js_async(stripped, job_id, as_expression=as_expr) for as_expr in order
            ],
            job_id=job_id,
            timeout_seconds=timeout_seconds,
            focus=focus,
        )

    async def download(
        self,
        save_path: str,
        *,
        url: str | None = None,
        source: Literal["url", "page_html", "page_markdown", "page_text"] = "url",
        reader_mode: bool = False,
        timeout_seconds: float = 30.0,
        window_id: int | None = None,
        tab_index: int | None = None,
    ) -> dict[str, Any]:
        dest = Path(save_path).expanduser().resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)

        if source in ("page_html", "page_markdown", "page_text"):
            data, meta = await self.run_dom(
                "snapshot",
                {
                    "interactiveOnly": False,
                    "maxElements": 1,
                    "maxTextChars": 100000,
                    "includeHtml": source != "page_text",
                },
                window_id=window_id,
                tab_index=tab_index,
            )
            if source == "page_html":
                content = str(data.get("html") or "")
            elif source == "page_markdown":
                content, _ = html_to_markdown(
                    str(data.get("html") or ""),
                    reader_mode=reader_mode,
                    max_chars=2_000_000,
                )
            else:
                content = str(data.get("text") or "")

            payload_bytes = content.encode("utf-8")
            dest.write_bytes(payload_bytes)
            return {
                "saved": True,
                "source": source,
                "path": str(dest),
                "bytes": len(payload_bytes),
                "url": meta.get("url", ""),
                "title": meta.get("title", ""),
                "window_id": meta["window_id"],
                "tab_index": meta["tab_index"],
            }

        if source != "url":
            raise SafariValidationError(f"Unsupported download source: {source}")

        tab_info = await self._assert_tab_allowed(window_id, tab_index)
        target_url = normalize_navigation_url(url) if url else str(tab_info.get("url", ""))
        if not target_url:
            raise SafariValidationError("Provide 'url' or open a web page in the target tab.")
        self._assert_url_allowed(target_url)

        max_bytes = get_max_download_bytes()
        job_id = uuid.uuid4().hex
        res = await self._run_async_js_job(
            window_id=tab_info["window_id"],
            tab_index=tab_info["tab_index"],
            start_scripts=[wrap_fetch_download_job(target_url, job_id, max_bytes)],
            job_id=job_id,
            timeout_seconds=timeout_seconds,
        )
        payload = res.get("result") or {}
        if not isinstance(payload, dict) or "base64" not in payload:
            raise SafariError("Download job did not return file bytes.")
        raw_bytes = base64.b64decode(payload["base64"])
        dest.write_bytes(raw_bytes)
        return {
            "saved": True,
            "source": "url",
            "path": str(dest),
            "bytes": len(raw_bytes),
            "status": payload.get("status"),
            "content_type": payload.get("contentType"),
            "url": payload.get("url", target_url),
            "window_id": tab_info["window_id"],
            "tab_index": tab_info["tab_index"],
        }

    async def screenshot(
        self,
        *,
        window_id: int | None = None,
        tab_index: int | None = None,
        target: Literal["window", "viewport", "element", "full_page"] = "window",
        ref: str | None = None,
        selector: str | None = None,
        annotate: bool = False,
        max_width: int = 1280,
        image_format: Literal["jpeg", "png"] = "jpeg",
        quality: int = 80,
    ) -> tuple[bytes, Literal["jpeg", "png"], dict[str, Any]]:
        if target == "element" and not (ref or selector):
            raise SafariValidationError("Provide 'ref' or 'selector' when target='element'.")

        # Verify target tab exists and is allowed by policy.
        tab_info = await self._assert_tab_allowed(window_id, tab_index)
        target_win = tab_info["window_id"]
        target_tab = tab_info["tab_index"]

        switched_from: int | None = None
        if tab_index is not None:
            switch_res = await self._call_bridge(
                {"action": "switch_tab_silent", "window_id": target_win, "tab_index": target_tab},
                15.0,
            )
            prev_idx = switch_res.get("previous_tab_index")
            if isinstance(prev_idx, int) and prev_idx != target_tab:
                switched_from = prev_idx
                await asyncio.sleep(0.15)

        annotated = False
        try:
            if annotate:
                await self.run_dom(
                    "annotate_show",
                    {"refresh": False},
                    window_id=target_win,
                    tab_index=target_tab,
                )
                annotated = True
                await asyncio.sleep(0.05)

            if target == "window":
                raw_png = await self._capture_runner(target_win)
            elif target in ("viewport", "element"):
                bounds_res = await self._call_bridge(
                    {"action": "get_window_bounds", "window_id": target_win},
                    15.0,
                )
                metrics, _ = await self.run_dom(
                    "viewport_metrics",
                    {
                        "ref": ref if target == "element" else None,
                        "selector": selector if target == "element" else None,
                        "scrollIntoView": target == "element",
                    },
                    window_id=target_win,
                    tab_index=target_tab,
                )
                if target == "element":
                    await asyncio.sleep(0.08)
                window_png = await self._capture_runner(target_win)
                raw_png = crop_window_image(
                    window_png,
                    win_bounds=bounds_res["bounds"],
                    viewport=metrics,
                    element_rect=metrics.get("elementRect") if target == "element" else None,
                )
            elif target == "full_page":
                bounds_res = await self._call_bridge(
                    {"action": "get_window_bounds", "window_id": target_win},
                    15.0,
                )
                init_metrics, _ = await self.run_dom(
                    "viewport_metrics",
                    {},
                    window_id=target_win,
                    tab_index=target_tab,
                )
                orig_x = int(init_metrics.get("scrollX") or 0)
                orig_y = int(init_metrics.get("scrollY") or 0)
                vp_h = max(1, int(init_metrics.get("innerHeight") or 800))
                scroll_h = max(vp_h, int(init_metrics.get("scrollHeight") or vp_h))

                slices: list[tuple[bytes, float, float]] = []
                try:
                    pos, _ = await self.run_dom(
                        "scroll_to",
                        {"x": orig_x, "y": 0},
                        window_id=target_win,
                        tab_index=target_tab,
                    )
                    await asyncio.sleep(0.08)
                    curr_y = int(pos.get("y") or 0)
                    first_win = await self._capture_runner(target_win)
                    first_crop = crop_window_image(
                        first_win,
                        win_bounds=bounds_res["bounds"],
                        viewport=init_metrics,
                    )
                    slices.append((first_crop, float(vp_h), float(vp_h)))

                    max_slices = 15
                    while curr_y + vp_h < scroll_h and len(slices) < max_slices:
                        next_pos, _ = await self.run_dom(
                            "scroll_to",
                            {"x": orig_x, "y": curr_y + vp_h},
                            window_id=target_win,
                            tab_index=target_tab,
                        )
                        actual_y = int(next_pos.get("y") or 0)
                        delta_y = actual_y - curr_y
                        if delta_y <= 0:
                            break
                        await asyncio.sleep(0.08)
                        win_png = await self._capture_runner(target_win)
                        cropped = crop_window_image(
                            win_png,
                            win_bounds=bounds_res["bounds"],
                            viewport=init_metrics,
                        )
                        slices.append((cropped, float(delta_y), float(vp_h)))
                        curr_y = actual_y
                finally:
                    with contextlib.suppress(SafariError):
                        await self.run_dom(
                            "scroll_to",
                            {"x": orig_x, "y": orig_y},
                            window_id=target_win,
                            tab_index=target_tab,
                        )

                raw_png = stitch_vertical_images(slices)
            else:
                raise SafariValidationError(f"Unsupported screenshot target: {target}")
        finally:
            if annotated:
                with contextlib.suppress(SafariError):
                    await self.run_dom(
                        "annotate_clear",
                        {},
                        window_id=target_win,
                        tab_index=target_tab,
                    )
            if switched_from is not None:
                with contextlib.suppress(SafariError):
                    await self._call_bridge(
                        {
                            "action": "switch_tab_silent",
                            "window_id": target_win,
                            "tab_index": switched_from,
                        },
                        10.0,
                    )

        encoded = resize_image(
            raw_png,
            max_width=max(200, min(max_width, 4096)),
            image_format=image_format,
            quality=max(20, min(quality, 95)),
        )
        width, height = image_dimensions(encoded)
        shot_meta = {
            **tab_info,
            "target": target,
            "format": image_format,
            "width": width,
            "height": height,
            "bytes": len(encoded),
        }
        return encoded, image_format, shot_meta
