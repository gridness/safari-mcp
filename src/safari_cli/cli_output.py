# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""AI-first CLI output formatting: compact JSON stdout, structured stderr, semantic exits."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, NoReturn

import typer

from safari_cli.safari import (
    BlockedDomainError,
    ReadOnlyModeError,
    SafariError,
    SafariNotFoundError,
    SafariPermissionError,
    SafariTimeoutError,
    SafariValidationError,
    format_snapshot,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3
EXIT_PERMISSION = 4
EXIT_TIMEOUT = 5

EXIT_CODE_DOCS: dict[int, str] = {
    EXIT_OK: "Success",
    EXIT_ERROR: "General Safari, JXA, or JavaScript execution error",
    EXIT_USAGE: "Invalid arguments or validation error (fix flags; do not retry)",
    EXIT_NOT_FOUND: "Window, tab, element ref, selector, or file not found (refresh via tabs/snap)",
    EXIT_PERMISSION: "Blocked by macOS permission, Screen Time, domain policy, or read-only mode",
    EXIT_TIMEOUT: "Timed out waiting for Safari, page load, condition, or async JS",
}


@dataclass(frozen=True, slots=True)
class ClassifiedError:
    """Structured error envelope with semantic exit code and recovery hint."""

    exit_code: int
    code: str
    message: str
    hint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        err: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.hint:
            err["hint"] = self.hint
        return {"ok": False, "error": err}


def classify_error(exc: Exception) -> ClassifiedError:
    """Classify an exception into a structured error envelope and semantic exit code."""
    msg = str(exc) or exc.__class__.__name__

    if isinstance(exc, BlockedDomainError):
        return ClassifiedError(
            exit_code=EXIT_PERMISSION,
            code="blocked_domain",
            message=msg,
            hint="Check macOS Screen Time, SAFARI_BLOCKED_DOMAINS, or SAFARI_ALLOWED_DOMAINS.",
        )
    if isinstance(exc, ReadOnlyModeError):
        return ClassifiedError(
            exit_code=EXIT_PERMISSION,
            code="read_only",
            message=msg,
            hint="Unset SAFARI_READ_ONLY to allow browser or page mutations.",
        )
    if isinstance(exc, SafariPermissionError):
        lower = msg.lower()
        hint: str | None = None
        if "javascript from apple events" in lower:
            hint = "Enable Safari -> Develop -> Allow JavaScript from Apple Events."
        elif "automation" in lower or "-1743" in lower:
            hint = "Grant Automation access in System Settings -> Privacy & Security -> Automation."
        elif "screen recording" in lower:
            hint = "Grant Screen Recording access in System Settings -> Privacy & Security."
        elif "safari_allow_eval_js" in lower:
            hint = "Unset SAFARI_ALLOW_EVAL_JS=false to allow JavaScript evaluation."
        return ClassifiedError(
            exit_code=EXIT_PERMISSION,
            code="permission_denied",
            message=msg,
            hint=hint,
        )
    if isinstance(exc, (SafariValidationError, ValueError)):
        return ClassifiedError(
            exit_code=EXIT_USAGE,
            code="invalid_argument",
            message=msg,
        )
    if isinstance(exc, SafariNotFoundError):
        lower = msg.lower()
        if any(
            tok in lower
            for tok in (
                "tab index",
                "safari window ",
                "no open browser windows",
                "safari is not running",
            )
        ):
            not_found_hint = (
                "Tab indexes shift when tabs open or close; "
                "run `safari tabs --text` to check current window_id and tab_index."
            )
        elif "file not found" in lower:
            not_found_hint = "Check that the local file path exists."
        else:
            not_found_hint = "Run `safari snap --text` to refresh element refs after DOM changes."
        return ClassifiedError(
            exit_code=EXIT_NOT_FOUND,
            code="not_found",
            message=msg,
            hint=not_found_hint,
        )
    if isinstance(exc, SafariTimeoutError):
        return ClassifiedError(
            exit_code=EXIT_TIMEOUT,
            code="timeout",
            message=msg,
            hint=(
                "Page may still be loading or throttled in a background tab; "
                "try `safari focus --no-front` or increase `--timeout`."
            ),
        )
    if isinstance(exc, SafariError):
        return ClassifiedError(
            exit_code=EXIT_ERROR,
            code="safari_error",
            message=msg,
        )
    return ClassifiedError(
        exit_code=EXIT_ERROR,
        code="internal_error",
        message=msg,
    )


def emit(
    data: Any,
    *,
    text: bool = False,
    pretty: bool = False,
    raw: bool = False,
    text_renderer: Callable[[Any], str] | None = None,
) -> None:
    """Write deterministic compact JSON (default), --raw, --pretty, or --text to stdout."""
    if raw:
        if isinstance(data, str):
            sys.stdout.write(data if data.endswith("\n") else data + "\n")
        elif pretty:
            sys.stdout.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        else:
            sys.stdout.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
        return

    if text:
        if text_renderer is not None:
            sys.stdout.write(text_renderer(data).rstrip("\n") + "\n")
        elif isinstance(data, str):
            sys.stdout.write(data.rstrip("\n") + "\n")
        else:
            sys.stdout.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        return

    if pretty:
        sys.stdout.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")


def emit_error(exc: Exception, *, text: bool = False) -> NoReturn:
    """Emit structured JSON (or concise text) error to stderr and exit with semantic code."""
    err = classify_error(exc)
    if text:
        msg = f"error[{err.code}]: {err.message}"
        if err.hint:
            msg += f" ({err.hint})"
        sys.stderr.write(msg + "\n")
    else:
        sys.stderr.write(
            json.dumps(err.to_dict(), ensure_ascii=False, separators=(",", ":")) + "\n"
        )
    raise typer.Exit(code=err.exit_code)


def render_status_text(data: dict[str, Any]) -> str:
    pol = data.get("policy") or {}
    running = "running" if data.get("safari_running") else "not running"
    win_count = data.get("window_count", 0)
    tab_count = data.get("tab_count", 0)
    lines = [
        f"safari-cli {data.get('version')} ({data.get('platform')})",
        f"Safari: {running} ({win_count} windows, {tab_count} tabs)",
        f"Automation: {data.get('automation_permission', 'unknown')}",
        f"Apple Events JS: {data.get('js_apple_events', 'untested')}",
    ]
    if data.get("js_error"):
        lines.append(f"Detail: {data['js_error']}")
    st = (
        f"enabled ({pol.get('screen_time_rules', 0)} rules)"
        if pol.get("screen_time_enabled")
        else "disabled"
    )
    blocked = pol.get("blocked_domains") or []
    allowed = pol.get("allowed_domains") or []
    flags = [
        f"screen_time={st}",
        f"blocked={len(blocked)}",
        f"allowed={len(allowed)}",
        f"read_only={bool(pol.get('read_only'))}",
        f"eval_js={bool(pol.get('allow_eval_js', True))}",
    ]
    lines.append("Policy: " + ", ".join(flags))
    skills = data.get("skills") or []
    if skills:
        skill_parts: list[str] = []
        has_outdated = False
        for row in skills:
            state = str(row.get("state", "unknown"))
            target = str(row.get("target", ""))
            if state == "outdated":
                has_outdated = True
                inst = row.get("installed_version") or "?"
                bund = row.get("bundled_version") or "?"
                skill_parts.append(f"{target}=outdated ({inst}->{bund})")
            else:
                skill_parts.append(f"{target}={state}")
        skill_line = "Skill: " + ", ".join(skill_parts)
        if has_outdated:
            skill_line += " (run `safari skill install`)"
        lines.append(skill_line)
    return "\n".join(lines)


def render_tabs_text(data: dict[str, Any]) -> str:
    if not data.get("running"):
        return "Safari is not running."
    windows = data.get("windows") or []
    if not windows:
        return "No matching tabs."
    lines: list[str] = []
    for win in windows:
        wid = win.get("window_id")
        front = " [frontmost]" if win.get("frontmost") else ""
        lines.append(f"Window {wid}{front}")
        for tab in win.get("tabs") or []:
            mark = "*" if tab.get("active") else " "
            blk = " [BLOCKED]" if tab.get("blocked") else ""
            title = tab.get("title") or "(untitled)"
            url = tab.get("url") or ""
            lines.append(f"  {mark} [{tab.get('tab_index')}] {title}{blk} — {url}")
    return "\n".join(lines)


def render_snapshot_text(data: dict[str, Any]) -> str:
    fmt: Literal["text", "markdown"] = "markdown" if data.get("format") == "markdown" else "text"
    return format_snapshot(
        data,
        int(data.get("window_id", 0)),
        int(data.get("tab_index", 1)),
        content_format=fmt,
    )


def render_close_tabs_text(data: dict[str, Any]) -> str:
    if data.get("dry_run"):
        items = data.get("would_close") or []
        lines = [f"Dry run: would close {data.get('would_close_count', len(items))} tab(s)"]
        for item in items:
            lines.append(
                f"  w:{item['window_id']} t:{item['tab_index']} "
                f"{item.get('title') or '(untitled)'} — {item.get('url') or ''}"
            )
        return "\n".join(lines)
    items = data.get("closed") or []
    lines = [f"Closed {data.get('closed_count', len(items))} tab(s)"]
    for item in items:
        lines.append(
            f"  w:{item['window_id']} t:{item['tab_index']} "
            f"{item.get('title') or '(untitled)'} — {item.get('url') or ''}"
        )
    return "\n".join(lines)


def render_shot_text(data: dict[str, Any]) -> str:
    return (
        f"{data.get('path')} ({data.get('format')}, "
        f"{data.get('width')}x{data.get('height')}, {data.get('bytes')} bytes, "
        f"w:{data.get('window_id')} t:{data.get('tab_index')})"
    )


def render_skill_text(data: dict[str, Any]) -> str:
    rows = data.get("targets") or data.get("results") or []
    lines = []
    for row in rows:
        if "state" in row:
            ver = row.get("installed_version") or "-"
            lines.append(
                f"{row['target']}: {row['state']} "
                f"(installed={ver}, bundled={row.get('bundled_version')}) -> {row['path']}"
            )
        elif "action" in row:
            lines.append(
                f"{row['target']}: {row['action']} (v{row.get('version')}) -> {row['path']}"
            )
        else:
            verb = "removed" if row.get("removed") else "not_installed"
            lines.append(f"{row['target']}: {verb} -> {row['path']}")
    return "\n".join(lines)
