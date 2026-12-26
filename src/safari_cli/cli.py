# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""AI-first Typer CLI for controlling live macOS Safari."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Annotated, Any, Literal, get_args, get_origin

import typer

from safari_cli import __version__
from safari_cli.cli_output import (
    EXIT_CODE_DOCS,
    EXIT_NOT_FOUND,
    emit,
    emit_error,
    render_close_tabs_text,
    render_shot_text,
    render_skill_text,
    render_snapshot_text,
    render_status_text,
    render_tabs_text,
)
from safari_cli.policy import get_default_tab_index, get_default_window_id, is_debug_timing


def _make_app(help_text: str, *, no_args_is_help: bool = True) -> typer.Typer:
    return typer.Typer(
        help=help_text,
        no_args_is_help=no_args_is_help,
        rich_markup_mode=None,
        pretty_exceptions_enable=False,
        add_completion=False,
    )


app = _make_app("AI-first CLI for controlling live, logged-in macOS Safari via JXA.")
window_app = _make_app(
    "Inspect or resize/reposition a Safari window.",
    no_args_is_help=False,
)
devtools_app = _make_app("Capture and inspect in-page console logs, errors, and network requests.")
storage_app = _make_app("Read or modify localStorage, sessionStorage, and non-HttpOnly cookies.")
dialog_app = _make_app("Stub and inspect JS alert/confirm/prompt dialogs.")
skill_app = _make_app(
    "Manage the bundled Agent Skill (SKILL.md) for Antigravity, Claude, and Codex.",
    no_args_is_help=False,
)

app.add_typer(window_app, name="window")
app.add_typer(devtools_app, name="devtools")
app.add_typer(storage_app, name="storage")
app.add_typer(dialog_app, name="dialog")
app.add_typer(skill_app, name="skill")

# Common option aliases
TextOpt = Annotated[bool, typer.Option("--text", help="Render concise human/LLM-readable text.")]
PrettyOpt = Annotated[bool, typer.Option("--pretty", help="Pretty-print indented JSON.")]
WindowOpt = Annotated[
    int | None,
    typer.Option(
        "-w", "--window", help="Safari window_id (defaults to SAFARI_WINDOW_ID or frontmost)."
    ),
]
TabOpt = Annotated[
    int | None,
    typer.Option(
        "-t", "--tab", help="1-based tab index (defaults to SAFARI_TAB_INDEX or active tab)."
    ),
]
SkillTargetType = Literal["agents", "claude", "codex", "all"]
WindowPresetType = Literal["mobile", "tablet", "desktop"]
MouseButtonType = Literal["left", "right", "middle"]
ScrollDirectionType = Literal["up", "down", "left", "right", "top", "bottom"]
ShotTargetType = Literal["window", "viewport", "element", "full_page"]
ShotFormatType = Literal["jpeg", "png"]
TableFormatType = Literal["json", "csv"]
DownloadSourceType = Literal["url", "page_html", "page_markdown", "page_text"]
ConsoleLevelType = Literal["log", "info", "warn", "error", "debug"]
StorageKindType = Literal["local", "session", "cookie"]
DialogModeType = Literal["accept", "dismiss"]


def _create_client() -> Any:
    """Lazy SafariClient factory (monkeypatchable in tests)."""
    from safari_cli.safari import SafariClient

    return SafariClient()


def _resolve_target(window_id: int | None, tab_index: int | None) -> tuple[int | None, int | None]:
    wid = window_id if window_id is not None else get_default_window_id()
    tidx = tab_index if tab_index is not None else get_default_tab_index()
    return wid, tidx


def _exec_safari(
    fn: Callable[[Any], Coroutine[Any, Any, Any]],
    *,
    text: bool = False,
) -> Any:
    debug = is_debug_timing()
    t0 = time.perf_counter() if debug else 0.0
    client: Any = None
    try:
        client = _create_client()
        result = asyncio.run(fn(client))
    except typer.Exit:
        raise
    except Exception as exc:
        if debug:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            calls = getattr(client, "bridge_call_count", 0)
            sys.stderr.write(
                f"[safari timing] total_ms={elapsed_ms:.1f} bridge_calls={calls} ok=false\n"
            )
        emit_error(exc, text=text)
    if debug:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        calls = getattr(client, "bridge_call_count", 0)
        sys.stderr.write(
            f"[safari timing] total_ms={elapsed_ms:.1f} bridge_calls={calls} ok=true\n"
        )
    return result


def _run_safari(
    fn: Callable[[Any], Coroutine[Any, Any, Any]],
    *,
    text: bool = False,
    pretty: bool = False,
    raw: bool = False,
    text_renderer: Callable[[Any], str] | None = None,
) -> None:
    result = _exec_safari(fn, text=text)
    emit(result, text=text, pretty=pretty, raw=raw, text_renderer=text_renderer)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"safari {__version__}")
        raise typer.Exit(code=0)


@app.callback()
def _root_callback(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show CLI version and exit.",
        ),
    ] = False,
) -> None:
    """AI-first CLI for controlling live, logged-in macOS Safari."""
    _ = version


# ---------- Diagnostics & Tab / Window Management ----------


@app.command("status")
def cmd_status(
    no_probe: Annotated[
        bool,
        typer.Option("--no-probe", help="Skip the read-only Apple Events JS readiness probe."),
    ] = False,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Check Safari status, Automation/Apple Events JS readiness, and active guardrails."""
    _run_safari(
        lambda c: c.status(probe_js=not no_probe),
        text=text,
        pretty=pretty,
        text_renderer=render_status_text,
    )


@app.command("tabs")
def cmd_tabs(
    window_id: Annotated[
        int | None,
        typer.Option("-w", "--window", help="Filter to a single Safari window_id."),
    ] = None,
    query: Annotated[
        str | None,
        typer.Option("--query", "-q", help="Case-insensitive filter matching tab title or URL."),
    ] = None,
    domain: Annotated[
        str | None,
        typer.Option("--domain", "-d", help="Domain filter (matches subdomains)."),
    ] = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """List open Safari windows and tabs."""
    _run_safari(
        lambda c: c.list_tabs(query=query, domain=domain, window_id=window_id),
        text=text,
        pretty=pretty,
        text_renderer=render_tabs_text,
    )


@app.command("open")
def cmd_open(
    url: Annotated[
        str,
        typer.Argument(help="URL to open (default: about:blank)."),
    ] = "about:blank",
    window_id: WindowOpt = None,
    new_window: Annotated[
        bool,
        typer.Option("--new-window", help="Open in a new Safari window instead of a tab."),
    ] = False,
    no_activate: Annotated[
        bool,
        typer.Option(
            "--no-activate",
            help="Open tab or new window in the background without stealing focus.",
        ),
    ] = False,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Open a new Safari tab or window at URL."""
    wid = window_id if window_id is not None else (None if new_window else get_default_window_id())
    _run_safari(
        lambda c: c.open_tab(
            url,
            window_id=wid,
            activate=not no_activate,
            new_window=new_window,
        ),
        text=text,
        pretty=pretty,
    )


@app.command("focus")
def cmd_focus(
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    no_front: Annotated[
        bool,
        typer.Option(
            "--no-front",
            help=(
                "Switch active tab inside the target window without raising it "
                "or activating Safari."
            ),
        ),
    ] = False,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Switch to a Safari tab (use --no-front to unthrottle background SPA tabs silently)."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.focus_tab(window_id=wid, tab_index=tidx, bring_to_front=not no_front),
        text=text,
        pretty=pretty,
    )


@app.command("close")
def cmd_close(
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Close a single Safari tab."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.close_tab(window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@app.command("close-tabs")
def cmd_close_tabs(
    query: Annotated[
        str | None,
        typer.Option("--query", "-q", help="Close tabs whose title or URL contains this text."),
    ] = None,
    domain: Annotated[
        str | None,
        typer.Option("--domain", "-d", help="Close tabs matching this domain (incl. subdomains)."),
    ] = None,
    window_id: WindowOpt = None,
    exclude_active: Annotated[
        bool,
        typer.Option("--exclude-active", help="Keep each window's currently active tab open."),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview matching tabs without closing them."),
    ] = False,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Batch-close Safari tabs matching query, domain, and/or window_id."""
    wid = window_id if window_id is not None else get_default_window_id()
    _run_safari(
        lambda c: c.close_tabs(
            query=query,
            domain=domain,
            window_id=wid,
            exclude_active=exclude_active,
            dry_run=dry_run,
        ),
        text=text,
        pretty=pretty,
        text_renderer=render_close_tabs_text,
    )


@window_app.callback(invoke_without_command=True)
def _window_default(
    ctx: typer.Context,
    window_id: WindowOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    if ctx.invoked_subcommand is None:
        cmd_window_get(window_id=window_id, text=text, pretty=pretty)


@window_app.command("get")
def cmd_window_get(
    window_id: WindowOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Get bounds (x, y, width, height) for a Safari window."""
    wid = window_id if window_id is not None else get_default_window_id()
    _run_safari(
        lambda c: c.window_bounds(action="get", window_id=wid),
        text=text,
        pretty=pretty,
    )


@window_app.command("set")
def cmd_window_set(
    window_id: WindowOpt = None,
    x: Annotated[int | None, typer.Option("--x", help="Window left coordinate (points).")] = None,
    y: Annotated[int | None, typer.Option("--y", help="Window top coordinate (points).")] = None,
    width: Annotated[
        int | None, typer.Option("--width", help="Window width in points (>=200).")
    ] = None,
    height: Annotated[
        int | None, typer.Option("--height", help="Window height in points (>=200).")
    ] = None,
    preset: Annotated[
        WindowPresetType | None,
        typer.Option(
            "--preset",
            help="Viewport preset: mobile (390x844), tablet (768x1024), desktop (1440x900).",
        ),
    ] = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Resize or reposition a Safari window."""
    wid = window_id if window_id is not None else get_default_window_id()
    _run_safari(
        lambda c: c.window_bounds(
            action="set",
            window_id=wid,
            x=x,
            y=y,
            width=width,
            height=height,
            preset=preset,
        ),
        text=text,
        pretty=pretty,
    )


# ---------- Navigation & Waiting ----------


@app.command("nav")
def cmd_nav(
    url: Annotated[
        str | None,
        typer.Argument(help="Destination URL (mutually exclusive with --back/--forward/--reload)."),
    ] = None,
    back: Annotated[bool, typer.Option("--back", help="Navigate back in tab history.")] = False,
    forward: Annotated[
        bool, typer.Option("--forward", help="Navigate forward in tab history.")
    ] = False,
    reload_page: Annotated[bool, typer.Option("--reload", help="Reload the current page.")] = False,
    no_wait: Annotated[
        bool,
        typer.Option(
            "--no-wait", help="Return immediately without waiting for readyState complete."
        ),
    ] = False,
    timeout: Annotated[
        float,
        typer.Option("--timeout", help="Max seconds to wait for load completion (1..60)."),
    ] = 15.0,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Navigate a Safari tab to a URL or trigger --back, --forward, or --reload."""
    actions: list[Literal["back", "forward", "reload"]] = []
    if back:
        actions.append("back")
    if forward:
        actions.append("forward")
    if reload_page:
        actions.append("reload")
    if len(actions) > 1:
        from safari_cli.safari import SafariValidationError

        emit_error(
            SafariValidationError("Specify at most one of --back, --forward, or --reload."),
            text=text,
        )
    action = actions[0] if actions else None
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.navigate(
            url=url,
            action=action,
            window_id=wid,
            tab_index=tidx,
            wait_until_loaded=not no_wait,
            timeout_seconds=timeout,
        ),
        text=text,
        pretty=pretty,
    )


@app.command("wait")
def cmd_wait(
    has_text: Annotated[
        str | None,
        typer.Option("--has-text", help="Wait until this text appears on the page."),
    ] = None,
    text_gone: Annotated[
        str | None,
        typer.Option("--text-gone", help="Wait until this text disappears from the page."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Wait until a matching CSS element is visible."),
    ] = None,
    selector_gone: Annotated[
        str | None,
        typer.Option("--selector-gone", help="Wait until no visible element matches selector."),
    ] = None,
    url_contains: Annotated[
        str | None,
        typer.Option("--url-contains", help="Wait until location.href contains this substring."),
    ] = None,
    url_changed: Annotated[
        bool,
        typer.Option("--url-changed", help="Wait until location.href changes from current URL."),
    ] = False,
    js: Annotated[
        str | None,
        typer.Option("--js", help="Wait until this synchronous JS expression returns truthy."),
    ] = None,
    min_text: Annotated[
        int | None,
        typer.Option(
            "--min-text",
            help="Wait until trimmed document.body.innerText has at least N chars (SPA hydration).",
        ),
    ] = None,
    load: Annotated[
        bool,
        typer.Option("--load", help="Wait until document.readyState == 'complete'."),
    ] = False,
    focus: Annotated[
        bool,
        typer.Option(
            "--focus",
            help=(
                "Silently activate the target tab inside its window (like `focus --no-front`) "
                "before polling."
            ),
        ),
    ] = False,
    timeout: Annotated[
        float,
        typer.Option("--timeout", help="Maximum seconds to wait (0.5..60)."),
    ] = 10.0,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Wait for text, CSS selector, URL change, JS predicate, min text length, or page load."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.wait(
            text=has_text,
            text_gone=text_gone,
            selector=selector,
            selector_gone=selector_gone,
            url_contains=url_contains,
            url_changed=url_changed,
            js_condition=js,
            min_text=min_text,
            load=load,
            focus=focus,
            timeout_seconds=timeout,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


# ---------- Inspection, Extraction & Captures ----------


@app.command("snap")
def cmd_snap(
    interactive: Annotated[
        bool,
        typer.Option(
            "-i", "--interactive", help="Skip page text and list only interactive controls."
        ),
    ] = False,
    max_elements: Annotated[
        int,
        typer.Option("--max-elements", help="Maximum interactive elements to list (1..1000)."),
    ] = 200,
    max_chars: Annotated[
        int,
        typer.Option("--max-chars", help="Maximum page text/Markdown characters (0..100000)."),
    ] = 8000,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Scope snapshot to a container CSS selector."),
    ] = None,
    viewport: Annotated[
        bool,
        typer.Option("--viewport", help="Only list interactive elements visible in the viewport."),
    ] = False,
    query: Annotated[
        str | None,
        typer.Option("--query", "-q", help="Filter interactive elements by text/label/href."),
    ] = None,
    markdown: Annotated[
        bool,
        typer.Option("--markdown", "-m", help="Convert visible page content to clean Markdown."),
    ] = False,
    reader: Annotated[
        bool,
        typer.Option("--reader", help="Focus on main article content and output clean Markdown."),
    ] = False,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Capture page text/Markdown and numbered interactive refs (e1, e2, ...)."""
    wid, tidx = _resolve_target(window_id, tab_index)
    fmt: Literal["text", "markdown"] = "markdown" if (markdown or reader) else "text"
    _run_safari(
        lambda c: c.snapshot_data(
            window_id=wid,
            tab_index=tidx,
            interactive_only=interactive,
            max_elements=max_elements,
            max_text_chars=max_chars,
            selector=selector,
            viewport_only=viewport,
            query=query,
            content_format=fmt,
            reader_mode=reader,
        ),
        text=text,
        pretty=pretty,
        text_renderer=render_snapshot_text,
    )


@app.command("get")
def cmd_get(
    ref: Annotated[
        str | None,
        typer.Argument(help="Element ref from latest snapshot (e.g. e4)."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Fallback CSS selector if ref is omitted."),
    ] = None,
    html: Annotated[
        bool,
        typer.Option("--html", help="Include element outerHTML."),
    ] = False,
    table: Annotated[
        bool,
        typer.Option("--table", help="Parse an HTML <table> into structured JSON or CSV."),
    ] = False,
    table_format: Annotated[
        TableFormatType,
        typer.Option("--table-format", help="Table format when --table is set (json or csv)."),
    ] = "json",
    max_chars: Annotated[
        int,
        typer.Option("--max-chars", help="Maximum text characters to return (0..200000)."),
    ] = 20000,
    raw: Annotated[
        bool,
        typer.Option(
            "-r",
            "--raw",
            help="Print bare element text (or bare CSV/JSON table when --table is set).",
        ),
    ] = False,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Inspect an element's text, attributes, bounding box, outerHTML, or table data."""
    wid, tidx = _resolve_target(window_id, tab_index)

    async def _op(client: Any) -> Any:
        res = await client.get_element(
            ref=ref,
            selector=selector,
            include_html=html,
            extract_table_data=table,
            table_format=table_format,
            max_chars=max_chars,
            window_id=wid,
            tab_index=tidx,
        )
        if raw:
            if table:
                tbl = res.get("table") or {}
                if table_format == "csv":
                    return str(tbl.get("csv") or "")
                return tbl.get("rows", [])
            if html and "outerHTML" in res:
                return str(res["outerHTML"])
            return str(res.get("text") or "")
        return res

    _run_safari(_op, text=text, pretty=pretty, raw=raw)


@app.command("shot")
def cmd_shot(
    out: Annotated[
        Path | None,
        typer.Argument(help="Destination file path (defaults to a temp file in system tmpdir)."),
    ] = None,
    target: Annotated[
        ShotTargetType,
        typer.Option("--target", help="Capture scope: window, viewport, element, or full_page."),
    ] = "window",
    ref: Annotated[
        str | None,
        typer.Option("--ref", help="Element ref when --target element."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Element CSS selector when --target element."),
    ] = None,
    annotate: Annotated[
        bool,
        typer.Option("--annotate", help="Overlay temporary Set-of-Mark [e1], [e2] badges."),
    ] = False,
    max_width: Annotated[
        int,
        typer.Option("--max-width", help="Downscale width to at most N pixels (200..4096)."),
    ] = 1280,
    image_format: Annotated[
        ShotFormatType,
        typer.Option("--format", "-f", help="Image format: jpeg or png."),
    ] = "jpeg",
    quality: Annotated[
        int,
        typer.Option("--quality", help="JPEG quality 20..95 (ignored for png)."),
    ] = 80,
    to_stdout: Annotated[
        bool,
        typer.Option("--stdout", help="Write raw image bytes directly to stdout (no file/JSON)."),
    ] = False,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Capture a Safari window, viewport, element, or stitched full-page screenshot."""
    wid, tidx = _resolve_target(window_id, tab_index)
    data, fmt, meta = _exec_safari(
        lambda c: c.screenshot(
            window_id=wid,
            tab_index=tidx,
            target=target,
            ref=ref,
            selector=selector,
            annotate=annotate,
            max_width=max_width,
            image_format=image_format,
            quality=quality,
        ),
        text=text,
    )

    if to_stdout:
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        return

    ext = "jpg" if fmt == "jpeg" else "png"
    if out is not None:
        dest = out.expanduser().resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
    else:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = Path(tempfile.gettempdir()) / f"safari-shot-{stamp}-{uuid.uuid4().hex[:6]}.{ext}"
    dest.write_bytes(data)

    payload = {
        "path": str(dest),
        "format": fmt,
        "target": meta.get("target", target),
        "width": meta.get("width"),
        "height": meta.get("height"),
        "bytes": len(data),
        "window_id": meta.get("window_id"),
        "tab_index": meta.get("tab_index"),
        "url": meta.get("url", ""),
    }
    emit(payload, text=text, pretty=pretty, text_renderer=render_shot_text)


@app.command("eval")
def cmd_eval(
    code: Annotated[
        str | None,
        typer.Argument(help="JS code, or '-' for stdin (also reads piped stdin when omitted)."),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option("--file", "-f", help="Read JavaScript source from a local file."),
    ] = None,
    await_promise: Annotated[
        bool,
        typer.Option("--await", help="Run inside an async IIFE and poll until Promise settles."),
    ] = False,
    focus: Annotated[
        bool,
        typer.Option(
            "--focus",
            help=(
                "Silently activate the target tab inside its window (like `focus --no-front`) "
                "before evaluating."
            ),
        ),
    ] = False,
    raw: Annotated[
        bool,
        typer.Option(
            "-r",
            "--raw",
            help="Print only the result value (bare string or compact JSON, no envelope).",
        ),
    ] = False,
    timeout: Annotated[
        float,
        typer.Option("--timeout", help="Max seconds to wait when --await is set (0.5..120)."),
    ] = 15.0,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Execute synchronous or async/Promise JavaScript in a Safari tab."""
    from safari_cli.safari import SafariNotFoundError, SafariValidationError

    try:
        if file is not None and code is not None:
            raise SafariValidationError("Provide either inline CODE/'-' or --file, not both.")
        if file is not None:
            resolved = file.expanduser().resolve()
            if not resolved.is_file():
                raise SafariNotFoundError(f"JavaScript file not found: {resolved}")
            source = resolved.read_text(encoding="utf-8")
        elif code == "-" or (code is None and not sys.stdin.isatty()):
            source = sys.stdin.read()
        elif code is not None:
            source = code
        else:
            raise SafariValidationError("Provide JavaScript CODE, '-' for stdin, or --file PATH.")
    except Exception as exc:
        emit_error(exc, text=text)

    wid, tidx = _resolve_target(window_id, tab_index)
    res = _exec_safari(
        lambda c: c.eval_js(
            source,
            await_promise=await_promise,
            timeout_seconds=timeout,
            window_id=wid,
            tab_index=tidx,
            focus=focus,
        ),
        text=text,
    )

    if raw:
        if res.get("is_undefined"):
            sys.stderr.write(
                "warning: eval returned undefined "
                "(multi-statement JS requires an explicit 'return' or an IIFE).\n"
            )
            return
        emit(res.get("result"), pretty=pretty, raw=True)
        return
    emit(res, text=text, pretty=pretty)


@app.command("download")
def cmd_download(
    save_path: Annotated[
        str,
        typer.Argument(help="Local file path where downloaded bytes or page export will be saved."),
    ],
    url: Annotated[
        str | None,
        typer.Option("--url", help="URL to fetch via live Safari session cookies (source=url)."),
    ] = None,
    source: Annotated[
        DownloadSourceType,
        typer.Option(
            "--source",
            help="Source: url (authenticated fetch), page_html, page_markdown, or page_text.",
        ),
    ] = "url",
    reader: Annotated[
        bool,
        typer.Option("--reader", help="Use Reader extraction when --source page_markdown."),
    ] = False,
    timeout: Annotated[
        float,
        typer.Option("--timeout", help="Max seconds to wait for authenticated fetch (1..120)."),
    ] = 30.0,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Download an auth-gated URL via Safari's cookies or export the current page."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.download(
            save_path,
            url=url,
            source=source,
            reader_mode=reader,
            timeout_seconds=timeout,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


# ---------- Interactions ----------


@app.command("click")
def cmd_click(
    ref: Annotated[
        str | None,
        typer.Argument(help="Element ref from latest snapshot (e.g. e3)."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Fallback CSS selector if ref is omitted."),
    ] = None,
    double: Annotated[
        bool,
        typer.Option("--double", help="Dispatch a double-click (when --button left)."),
    ] = False,
    button: Annotated[
        MouseButtonType,
        typer.Option("--button", help="Mouse button: left, right, or middle."),
    ] = "left",
    mod: Annotated[
        list[str] | None,
        typer.Option("--mod", help="Modifier key (repeatable): meta, ctrl, alt, shift."),
    ] = None,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Scroll to and click an element."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.click(
            ref=ref,
            selector=selector,
            double_click=double,
            button=button,
            modifiers=mod,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


@app.command("fill")
def cmd_fill(
    ref: Annotated[
        str | None,
        typer.Argument(help="Element ref (e.g. e2); or VALUE when --selector is provided."),
    ] = None,
    value: Annotated[
        str | None,
        typer.Argument(help="Text/value to enter (use --stdin or '-' to read from stdin)."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Fallback CSS selector if ref is omitted."),
    ] = None,
    value_opt: Annotated[
        str | None,
        typer.Option("--value", "-v", help="Explicit value option (useful with --selector)."),
    ] = None,
    from_stdin: Annotated[
        bool,
        typer.Option("--stdin", help="Read field value from stdin."),
    ] = False,
    append: Annotated[
        bool,
        typer.Option("--append", help="Append to existing value instead of replacing it."),
    ] = False,
    submit: Annotated[
        bool,
        typer.Option("--submit", help="Press Enter / submit enclosing form after filling."),
    ] = False,
    type_mode: Annotated[
        bool,
        typer.Option(
            "--type",
            help="Type character-by-character with key events (for autocomplete/typeahead inputs).",
        ),
    ] = False,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Fill or type into an input, textarea, range/date field, or rich-text contenteditable."""
    from safari_cli.safari import SafariValidationError

    resolved_ref = ref
    resolved_val = value_opt

    if selector is not None and value is None and resolved_val is None and not from_stdin:
        # Support `safari fill --selector "#q" "hello"`
        if resolved_ref is not None:
            resolved_val = resolved_ref
            resolved_ref = None
    elif resolved_val is None:
        resolved_val = value

    if from_stdin or resolved_val == "-":
        resolved_val = sys.stdin.read()

    if resolved_val is None:
        emit_error(
            SafariValidationError("Provide VALUE (or --value / --stdin) for `safari fill`."),
            text=text,
        )

    wid, tidx = _resolve_target(window_id, tab_index)
    mode: Literal["fill", "type"] = "type" if type_mode else "fill"
    _run_safari(
        lambda c: c.fill(
            resolved_val,
            ref=resolved_ref,
            selector=selector,
            clear=not append,
            submit=submit,
            mode=mode,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


@app.command("fill-form")
def cmd_fill_form(
    spec: Annotated[
        str | None,
        typer.Argument(
            help="JSON array of field actions, or '-' to read from stdin (also reads piped stdin)."
        ),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option("--file", "-f", help="Read JSON array of field actions from a local file."),
    ] = None,
    submit_ref: Annotated[
        str | None,
        typer.Option("--submit-ref", help="Submit button ref to click after filling all fields."),
    ] = None,
    submit_selector: Annotated[
        str | None,
        typer.Option(
            "--submit-selector", help="Submit button CSS selector to click after filling."
        ),
    ] = None,
    continue_on_error: Annotated[
        bool,
        typer.Option(
            "--continue-on-error", help="Continue remaining fields on error instead of stopping."
        ),
    ] = False,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Batch fill/type/select/check multiple form fields in a single Safari round trip."""
    from safari_cli.safari import SafariNotFoundError, SafariValidationError

    try:
        if file is not None and spec is not None:
            raise SafariValidationError("Provide either inline JSON/'-' or --file, not both.")
        if file is not None:
            resolved = file.expanduser().resolve()
            if not resolved.is_file():
                raise SafariNotFoundError(f"Form spec file not found: {resolved}")
            raw_json = resolved.read_text(encoding="utf-8")
        elif spec == "-" or (spec is None and not sys.stdin.isatty()):
            raw_json = sys.stdin.read()
        elif spec is not None:
            raw_json = spec
        else:
            raise SafariValidationError("Provide a JSON field array, '-' for stdin, or --file.")

        parsed = json.loads(raw_json)
        if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
            raise SafariValidationError("Form spec must be a JSON array of field objects.")
    except json.JSONDecodeError as exc:
        emit_error(SafariValidationError(f"Invalid JSON form spec: {exc}"), text=text)
    except Exception as exc:
        emit_error(exc, text=text)

    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.fill_form(
            parsed,
            submit_ref=submit_ref,
            submit_selector=submit_selector,
            stop_on_error=not continue_on_error,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


@app.command("select")
def cmd_select(
    ref: Annotated[
        str | None,
        typer.Argument(help="Select element ref from latest snapshot."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Fallback CSS selector."),
    ] = None,
    value: Annotated[
        str | None,
        typer.Option("--value", "-v", help="Single option value or label to select."),
    ] = None,
    values: Annotated[
        list[str] | None,
        typer.Option("--values", help="Repeatable option values/labels for <select multiple>."),
    ] = None,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Select one or multiple options in a <select> dropdown."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.interact(
            "select",
            ref=ref,
            selector=selector,
            value=value,
            values=values,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


@app.command("press")
def cmd_press(
    key: Annotated[
        str,
        typer.Argument(help="Key name (e.g. Enter, Escape, Tab, ArrowDown, a)."),
    ],
    ref: Annotated[
        str | None,
        typer.Option("--ref", help="Optional target element ref."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Optional target CSS selector."),
    ] = None,
    mod: Annotated[
        list[str] | None,
        typer.Option("--mod", help="Modifier key (repeatable): meta, ctrl, alt, shift."),
    ] = None,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Dispatch a keyboard key press."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.interact(
            "press_key",
            ref=ref,
            selector=selector,
            key=key,
            modifiers=mod,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


@app.command("scroll")
def cmd_scroll(
    direction: Annotated[
        ScrollDirectionType | None,
        typer.Argument(help="Direction: up, down, left, right, top, bottom (omit to scroll ref)."),
    ] = None,
    ref: Annotated[
        str | None,
        typer.Option("--ref", help="Element ref to scroll into view or scroll container."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="CSS selector to scroll into view or scroll."),
    ] = None,
    amount: Annotated[
        int | None,
        typer.Option("--amount", help="Scroll distance in pixels (defaults to 80% viewport)."),
    ] = None,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Scroll the viewport, a scrollable container, or scroll an element into view."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.interact(
            "scroll",
            ref=ref,
            selector=selector,
            direction=direction,
            amount=amount,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


@app.command("hover")
def cmd_hover(
    ref: Annotated[
        str | None,
        typer.Argument(help="Element ref from latest snapshot."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Fallback CSS selector."),
    ] = None,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Hover over an element to reveal menus or tooltips."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.interact("hover", ref=ref, selector=selector, window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@app.command("check")
def cmd_check(
    ref: Annotated[
        str | None,
        typer.Argument(help="Checkbox, radio, or switch ref from latest snapshot."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Fallback CSS selector."),
    ] = None,
    off: Annotated[
        bool,
        typer.Option("--off", help="Uncheck instead of check."),
    ] = False,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Check (or --off uncheck) a checkbox, radio button, or ARIA switch."""
    wid, tidx = _resolve_target(window_id, tab_index)
    action: Literal["check", "uncheck"] = "uncheck" if off else "check"
    _run_safari(
        lambda c: c.interact(action, ref=ref, selector=selector, window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@app.command("drag")
def cmd_drag(
    ref: Annotated[
        str | None,
        typer.Argument(help="Source element ref from latest snapshot."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Source element CSS selector."),
    ] = None,
    to: Annotated[
        str | None,
        typer.Option("--to", help="Drop target element ref."),
    ] = None,
    to_selector: Annotated[
        str | None,
        typer.Option("--to-selector", help="Drop target CSS selector."),
    ] = None,
    dx: Annotated[
        int | None,
        typer.Option("--dx", help="Horizontal drag offset in pixels (e.g. sliders)."),
    ] = None,
    dy: Annotated[
        int | None,
        typer.Option("--dy", help="Vertical drag offset in pixels."),
    ] = None,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Drag an element to a drop target (--to/--to-selector) or by pixel offset (--dx/--dy)."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.interact(
            "drag",
            ref=ref,
            selector=selector,
            target_ref=to,
            target_selector=to_selector,
            delta_x=dx,
            delta_y=dy,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


@app.command("upload")
def cmd_upload(
    paths: Annotated[
        list[str],
        typer.Argument(help="One or more local file paths to upload."),
    ],
    ref: Annotated[
        str | None,
        typer.Option("--ref", help="Target <input type='file'> or dropzone ref."),
    ] = None,
    selector: Annotated[
        str | None,
        typer.Option("--selector", "-s", help="Fallback CSS selector for file input or dropzone."),
    ] = None,
    dropzone: Annotated[
        bool,
        typer.Option("--dropzone", help="Force drag-and-drop DataTransfer upload."),
    ] = False,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Upload local file(s) to an <input type='file'> or dropzone via DataTransfer."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.upload_file(
            paths,
            ref=ref,
            selector=selector,
            dropzone=dropzone,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


# ---------- DevTools, Storage & Dialogs ----------


@devtools_app.command("start")
def cmd_devtools_start(
    max_body: Annotated[
        int,
        typer.Option(
            "--max-body",
            help="Max chars to capture per fetch/XHR response body (0..50000).",
        ),
    ] = 4000,
    url_filter: Annotated[
        str | None,
        typer.Option(
            "--url-filter",
            help="Only record fetch/XHR requests whose URL contains this substring.",
        ),
    ] = None,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Start capturing in-page console.*, uncaught errors, fetch, and XHR."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.devtools(
            "start",
            max_body=max_body,
            url_filter=url_filter,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


@devtools_app.command("stop")
def cmd_devtools_stop(
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Stop capturing console and network events and restore original hooks."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.devtools("stop", window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@devtools_app.command("console")
def cmd_devtools_console(
    level: Annotated[
        ConsoleLevelType | None,
        typer.Option("--level", help="Filter console messages by level."),
    ] = None,
    limit: Annotated[
        int,
        typer.Option("--limit", help="Maximum entries to return (1..500)."),
    ] = 100,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Read captured console logs and uncaught errors."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.devtools("console", level=level, limit=limit, window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@devtools_app.command("network")
def cmd_devtools_network(
    url_filter: Annotated[
        str | None,
        typer.Option("--url-filter", help="Case-insensitive URL substring filter."),
    ] = None,
    limit: Annotated[
        int,
        typer.Option("--limit", help="Maximum entries to return (1..500)."),
    ] = 100,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Read hooked fetch/XHR calls plus retroactive Performance resource entries."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.devtools(
            "network", url_filter=url_filter, limit=limit, window_id=wid, tab_index=tidx
        ),
        text=text,
        pretty=pretty,
    )


@devtools_app.command("clear")
def cmd_devtools_clear(
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Clear captured console and network buffers."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.devtools("clear", window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@storage_app.command("list")
def cmd_storage_list(
    kind: Annotated[
        StorageKindType,
        typer.Argument(help="Storage kind: local, session, or cookie."),
    ],
    max_chars: Annotated[
        int,
        typer.Option(
            "--max-chars", help="Truncate returned values to at most N chars (50..50000)."
        ),
    ] = 4000,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """List keys/values in localStorage, sessionStorage, or non-HttpOnly cookies."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.storage(kind, "list", max_chars=max_chars, window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@storage_app.command("get")
def cmd_storage_get(
    kind: Annotated[
        StorageKindType,
        typer.Argument(help="Storage kind: local, session, or cookie."),
    ],
    key: Annotated[str, typer.Argument(help="Key or cookie name.")],
    max_chars: Annotated[
        int,
        typer.Option("--max-chars", help="Truncate returned value to at most N chars (50..50000)."),
    ] = 4000,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Read a single key from localStorage, sessionStorage, or cookies."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.storage(
            kind, "get", key=key, max_chars=max_chars, window_id=wid, tab_index=tidx
        ),
        text=text,
        pretty=pretty,
    )


@storage_app.command("set")
def cmd_storage_set(
    kind: Annotated[
        StorageKindType,
        typer.Argument(help="Storage kind: local, session, or cookie."),
    ],
    key: Annotated[str, typer.Argument(help="Key or cookie name.")],
    value: Annotated[str, typer.Argument(help="Value to store.")],
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Set a key in localStorage, sessionStorage, or cookies."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.storage(kind, "set", key=key, value=value, window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@storage_app.command("remove")
def cmd_storage_remove(
    kind: Annotated[
        StorageKindType,
        typer.Argument(help="Storage kind: local, session, or cookie."),
    ],
    key: Annotated[str, typer.Argument(help="Key or cookie name to remove.")],
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Remove a key from localStorage, sessionStorage, or cookies."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.storage(kind, "remove", key=key, window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@storage_app.command("clear")
def cmd_storage_clear(
    kind: Annotated[
        StorageKindType,
        typer.Argument(help="Storage kind: local, session, or cookie."),
    ],
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Clear all entries in localStorage, sessionStorage, or non-HttpOnly cookies."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.storage(kind, "clear", window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@dialog_app.command("install")
def cmd_dialog_install(
    mode: Annotated[
        DialogModeType,
        typer.Option("--mode", help="Auto-response for confirm/prompt: accept or dismiss."),
    ] = "accept",
    prompt_text: Annotated[
        str,
        typer.Option("--prompt-text", help="Text returned to window.prompt() when --mode accept."),
    ] = "",
    once: Annotated[
        bool,
        typer.Option("--once", help="Restore original dialogs after intercepting one dialog."),
    ] = False,
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Stub alert/confirm/prompt so native Safari sheets do not block JS."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.dialog(
            "install",
            mode=mode,
            prompt_text=prompt_text,
            once=once,
            window_id=wid,
            tab_index=tidx,
        ),
        text=text,
        pretty=pretty,
    )


@dialog_app.command("history")
def cmd_dialog_history(
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Read intercepted alert/confirm/prompt dialog history."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.dialog("history", window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@dialog_app.command("clear")
def cmd_dialog_clear(
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Clear intercepted dialog history."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.dialog("clear", window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


@dialog_app.command("restore")
def cmd_dialog_restore(
    window_id: WindowOpt = None,
    tab_index: TabOpt = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Restore original browser alert/confirm/prompt functions."""
    wid, tidx = _resolve_target(window_id, tab_index)
    _run_safari(
        lambda c: c.dialog("restore", window_id=wid, tab_index=tidx),
        text=text,
        pretty=pretty,
    )


# ---------- Machine-Readable Schema ----------


def _describe_param(param: Any, ctx: Any) -> dict[str, Any]:
    td = getattr(param, "type_descriptor", None)
    ann = getattr(td, "annotation", None) if td is not None else None
    type_name = (
        param.display_type(ctx)
        if callable(getattr(param, "display_type", None))
        else str(getattr(getattr(param, "type", None), "name", None) or ann or "text")
    )
    info: dict[str, Any] = {
        "name": param.name,
        "kind": getattr(param, "param_type_name", "option"),
        "opts": list(param.opts),
        "type": type_name,
        "required": bool(param.required),
        "multiple": bool(param.multiple),
    }
    if ann is not None and get_origin(ann) is Literal:
        info["choices"] = list(get_args(ann))
    elif hasattr(getattr(param, "type", None), "choices"):
        info["choices"] = list(param.type.choices)
    if getattr(param, "is_flag", False):
        info["is_flag"] = True
    if param.default is not None and not callable(param.default):
        info["default"] = str(param.default) if isinstance(param.default, Path) else param.default
    help_s = getattr(param, "help", None)
    if help_s:
        info["help"] = help_s
    return info


def _walk_command_tree(cmd: Any, prefix: list[str]) -> list[dict[str, Any]]:
    ctx = typer.Context(cmd)
    if hasattr(cmd, "list_commands"):
        out: list[dict[str, Any]] = []
        for name in sorted(cmd.list_commands(ctx)):
            sub = cmd.get_command(ctx, name)
            if sub is not None:
                out.extend(_walk_command_tree(sub, [*prefix, name]))
        return out

    params = [_describe_param(p, ctx) for p in cmd.params if p.name not in {"help", "version"}]
    return [
        {
            "command": " ".join(prefix),
            "help": (cmd.help or "").strip().splitlines()[0] if cmd.help else "",
            "params": params,
        }
    ]


@app.command("schema")
def cmd_schema(
    command: Annotated[
        str | None,
        typer.Option("--command", help="Inspect one command or group (e.g. 'snap', 'storage')."),
    ] = None,
    pretty: PrettyOpt = False,
) -> None:
    """Emit machine-readable CLI command & parameter schema plus exit codes."""
    root = typer.main.get_command(app)
    commands = _walk_command_tree(root, [])
    if command:
        needle = " ".join(command.strip().split())
        matched = [
            c for c in commands if c["command"] == needle or c["command"].startswith(f"{needle} ")
        ]
        if not matched:
            sys.stderr.write(
                json.dumps(
                    {
                        "ok": False,
                        "error": {
                            "code": "not_found",
                            "message": f"Unknown command '{needle}'.",
                        },
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )
            raise typer.Exit(code=EXIT_NOT_FOUND)
        commands = matched

    emit(
        {
            "cli": "safari",
            "version": __version__,
            "exit_codes": EXIT_CODE_DOCS,
            "commands": commands,
        },
        pretty=pretty,
    )


# ---------- Bundled Agent Skill ----------


@skill_app.callback(invoke_without_command=True)
def _skill_default(
    ctx: typer.Context,
    target: Annotated[
        SkillTargetType, typer.Option("--target", help="Skill directory target.")
    ] = "agents",
    directory: Annotated[
        Path | None, typer.Option("--dir", help="Custom skill directory override.")
    ] = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    if ctx.invoked_subcommand is None:
        cmd_skill_status(target=target, directory=directory, text=text, pretty=pretty)


@skill_app.command("status")
def cmd_skill_status(
    target: Annotated[
        SkillTargetType,
        typer.Option("--target", help="Target agent home: agents, claude, codex, or all."),
    ] = "agents",
    directory: Annotated[
        Path | None, typer.Option("--dir", help="Custom skill directory override.")
    ] = None,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Inspect bundled Agent Skill installation status."""
    from safari_cli.skill_cmd import (
        get_bundled_skill_text,
        inspect_skill_status,
        resolve_target_dirs,
    )

    try:
        bundled = get_bundled_skill_text()
        rows = [
            inspect_skill_status(label, path, bundled_text=bundled)
            for label, path in resolve_target_dirs(target, custom_dir=directory)
        ]
    except Exception as exc:
        emit_error(exc, text=text)
    emit({"targets": rows}, text=text, pretty=pretty, text_renderer=render_skill_text)


@skill_app.command("install")
def cmd_skill_install(
    target: Annotated[
        SkillTargetType,
        typer.Option("--target", help="Target agent home: agents, claude, codex, or all."),
    ] = "agents",
    directory: Annotated[
        Path | None, typer.Option("--dir", help="Custom skill directory override.")
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", help="Overwrite locally modified SKILL.md.")
    ] = False,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Install the bundled Agent Skill (SKILL.md) into an agent skills directory."""
    from safari_cli.skill_cmd import install_skill

    try:
        results = install_skill(target, custom_dir=directory, force=force)
    except Exception as exc:
        emit_error(exc, text=text)
    emit({"results": results}, text=text, pretty=pretty, text_renderer=render_skill_text)


@skill_app.command("uninstall")
def cmd_skill_uninstall(
    target: Annotated[
        SkillTargetType,
        typer.Option("--target", help="Target agent home: agents, claude, codex, or all."),
    ] = "agents",
    directory: Annotated[
        Path | None, typer.Option("--dir", help="Custom skill directory override.")
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", help="Remove even if SKILL.md was modified locally.")
    ] = False,
    text: TextOpt = False,
    pretty: PrettyOpt = False,
) -> None:
    """Remove the bundled Agent Skill from an agent skills directory."""
    from safari_cli.skill_cmd import uninstall_skill

    try:
        results = uninstall_skill(target, custom_dir=directory, force=force)
    except Exception as exc:
        emit_error(exc, text=text)
    emit({"results": results}, text=text, pretty=pretty, text_renderer=render_skill_text)


@skill_app.command("print")
def cmd_skill_print() -> None:
    """Print the bundled SKILL.md contents to stdout."""
    from safari_cli.skill_cmd import get_bundled_skill_text

    try:
        sys.stdout.write(get_bundled_skill_text())
    except Exception as exc:
        emit_error(exc, text=False)


def main(argv: list[str] | None = None) -> None:
    """Run the Safari CLI."""
    app(args=argv)


if __name__ == "__main__":
    main()
