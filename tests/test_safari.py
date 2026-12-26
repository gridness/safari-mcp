# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""Unit tests for SafariClient using in-memory mock bridge and capture runners."""

from __future__ import annotations

import base64
import io
import json
import plistlib
import re
from pathlib import Path
from typing import Any

import pytest
from PIL import Image as PILImage

from safari_cli.policy import (
    ALLOW_EVAL_JS_ENV,
    ALLOWED_DOMAINS_ENV,
    BLOCKED_DOMAINS_ENV,
    DEBUG_TIMING_ENV,
    MAX_UPLOAD_MB_ENV,
    READ_ONLY_ENV,
    REDACT_BLOCKED_TABS_ENV,
    RESPECT_SCREEN_TIME_ENV,
    SCREEN_TIME_PLIST_ENV,
)
from safari_cli.safari import (
    DOM_ENGINE_VERSION,
    BlockedDomainError,
    ReadOnlyModeError,
    SafariClient,
    SafariError,
    SafariValidationError,
    _looks_like_js_statements,
    _resize_image,
    _translate_jxa_error,
    format_snapshot,
    normalize_navigation_url,
)


@pytest.fixture(autouse=True)
def _isolate_host_screen_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RESPECT_SCREEN_TIME_ENV, "false")


def _png_bytes(width: int, height: int, color: tuple[int, int, int, int]) -> bytes:
    img = PILImage.new("RGBA", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_normalize_navigation_url() -> None:
    assert normalize_navigation_url("example.com") == "https://example.com"
    assert normalize_navigation_url("https://example.com/a") == "https://example.com/a"
    assert normalize_navigation_url("about:blank") == "about:blank"
    with pytest.raises(SafariError):
        normalize_navigation_url("javascript:alert(1)")
    with pytest.raises(SafariError):
        normalize_navigation_url("   ")


def test_translate_jxa_error() -> None:
    msg = _translate_jxa_error(
        "You must enable the 'Allow JavaScript from Apple Events' option in Safari's Develop menu."
    )
    assert "Settings → Advanced" in msg
    auth = _translate_jxa_error("Not authorized to send Apple events to Safari.", -1743)
    assert "Privacy & Security → Automation" in auth
    auth_raw = _translate_jxa_error("Error: An error occurred. (-1743)")
    assert "Privacy & Security → Automation" in auth_raw


def test_format_snapshot() -> None:
    snap = {
        "title": "Demo App",
        "url": "https://demo.example.com/",
        "readyState": "complete",
        "scope": "main",
        "viewportOnly": True,
        "query": "email",
        "scroll": {"x": 0, "y": 100, "height": 2000, "viewportWidth": 1280, "viewportHeight": 800},
        "totalElements": 3,
        "truncatedElements": True,
        "crossOriginIframes": ["https://js.stripe.com/v3/elements"],
        "elements": [
            {
                "ref": "e1",
                "kind": "input[email]",
                "label": "Work email",
                "value": "",
                "placeholder": "you@acme.com",
                "required": True,
            },
            {
                "ref": "e2",
                "kind": "select",
                "label": "Country",
                "value": "US",
                "options": ["US", "UK", "DE"],
            },
        ],
        "text": "Welcome to Demo App",
        "textTruncated": False,
    }
    text = format_snapshot(snap, window_id=42, tab_index=1)
    assert "Page: Demo App" in text
    assert "window_id=42 tab_index=1" in text
    assert "scope=main" in text
    assert "viewport_only=true" in text
    assert 'query="email"' in text
    assert "Cross-origin iframes" in text
    assert "js.stripe.com" in text
    assert "(2 of 3 shown)" in text
    assert '[e1] input[email] "Work email" placeholder="you@acme.com" required' in text
    assert '[e2] select "Country" value="US" options=[US, UK, DE]' in text
    assert "Welcome to Demo App" in text


def test_resize_image_downscales_and_converts() -> None:
    raw = _png_bytes(2400, 1200, (20, 40, 80, 255))

    jpeg_bytes = _resize_image(raw, max_width=1200, image_format="jpeg", quality=80)
    with PILImage.open(io.BytesIO(jpeg_bytes)) as out:
        assert out.format == "JPEG"
        assert out.size == (1200, 600)

    png_bytes = _resize_image(raw, max_width=600, image_format="png", quality=80)
    with PILImage.open(io.BytesIO(png_bytes)) as out:
        assert out.format == "PNG"
        assert out.size == (600, 300)


async def test_list_tabs_filtering_and_redaction(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(BLOCKED_DOMAINS_ENV, "bank.example.com")

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        assert payload["action"] == "list_tabs"
        return {
            "running": True,
            "windows": [
                {
                    "window_id": 10,
                    "frontmost": True,
                    "tabs": [
                        {
                            "tab_index": 1,
                            "active": True,
                            "title": "Python Docs",
                            "url": "https://docs.python.org/3/",
                        },
                        {
                            "tab_index": 2,
                            "active": False,
                            "title": "Secret Bank",
                            "url": "https://login.bank.example.com",
                        },
                        {
                            "tab_index": 3,
                            "active": False,
                            "title": "GitHub PR",
                            "url": "https://github.com/gridness/safari-cli",
                        },
                    ],
                }
            ],
        }

    client = SafariClient(runner=runner)
    res = await client.list_tabs()
    tabs = res["windows"][0]["tabs"]
    assert [t["blocked"] for t in tabs] == [False, True, False]

    # Filter by domain and query
    gh = await client.list_tabs(domain="github.com")
    assert [t["tab_index"] for t in gh["windows"][0]["tabs"]] == [3]

    py = await client.list_tabs(query="python")
    assert [t["tab_index"] for t in py["windows"][0]["tabs"]] == [1]

    # Filter by window_id
    w_hit = await client.list_tabs(window_id=10)
    assert len(w_hit["windows"]) == 1 and w_hit["windows"][0]["window_id"] == 10
    w_miss = await client.list_tabs(window_id=999)
    assert w_miss["windows"] == []

    # Redact blocked tabs
    monkeypatch.setenv(REDACT_BLOCKED_TABS_ENV, "true")
    redacted = await client.list_tabs()
    blocked_tab = redacted["windows"][0]["tabs"][1]
    assert blocked_tab["blocked"] is True
    assert blocked_tab["title"] == "[Blocked]"
    assert blocked_tab["url"] == ""
    # Redacted tabs must not leak via query filter
    leaked = await client.list_tabs(query="Secret Bank")
    assert leaked["windows"] == []


async def test_blocked_and_allowlisted_domains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(BLOCKED_DOMAINS_ENV, "secret.bank")
    calls: list[dict[str, Any]] = []

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        calls.append(payload)
        if payload["action"] == "run_js":
            # Verify inline policy was forwarded so bridge.js blocks before doJavaScript,
            # and also exercise defense-in-depth check on returned tab URL.
            assert any(
                r["host"] == "secret.bank"
                for r in (payload.get("policy") or {}).get("block_rules", [])
            )
            return {
                "window_id": 1,
                "tab_index": 1,
                "title": "Vault",
                "url": "https://app.secret.bank/",
                "result": json.dumps({"ok": True, "data": {}}),
            }
        raise AssertionError(f"Unexpected action {payload['action']}")

    client = SafariClient(runner=runner)

    with pytest.raises(BlockedDomainError, match="SAFARI_BLOCKED_DOMAINS"):
        await client.open_tab("https://secret.bank/login")
    assert calls == []

    with pytest.raises(BlockedDomainError, match="SAFARI_BLOCKED_DOMAINS"):
        await client.snapshot()
    assert [c["action"] for c in calls] == ["run_js"]

    # Allowlist mode
    monkeypatch.delenv(BLOCKED_DOMAINS_ENV)
    monkeypatch.setenv(ALLOWED_DOMAINS_ENV, "docs.python.org")
    with pytest.raises(BlockedDomainError, match="SAFARI_ALLOWED_DOMAINS"):
        await client.open_tab("https://example.com/")


async def test_read_only_mode_blocks_mutations_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(READ_ONLY_ENV, "true")

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        if payload["action"] == "list_tabs":
            return {"running": True, "windows": []}
        if payload["action"] == "get_window_bounds":
            return {"window_id": 1, "bounds": {"x": 0, "y": 0, "width": 1200, "height": 800}}
        if payload["action"] == "get_tab_info":
            return {"window_id": 1, "tab_index": 1, "title": "T", "url": "https://example.com"}
        if payload["action"] == "run_js":
            return {
                "window_id": 1,
                "tab_index": 1,
                "title": "T",
                "url": "https://example.com",
                "result": json.dumps({"ok": True, "data": {"capturing": False, "entries": []}}),
            }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)

    # Read operations succeed
    assert (await client.list_tabs())["running"] is True
    assert (await client.window_bounds(action="get"))["bounds"]["width"] == 1200
    assert (await client.devtools("console"))["capturing"] is False
    assert (await client.storage("local", "list"))["window_id"] == 1
    assert (await client.dialog("history"))["window_id"] == 1

    # Mutations are rejected
    with pytest.raises(ReadOnlyModeError):
        await client.open_tab("https://example.com")
    with pytest.raises(ReadOnlyModeError):
        await client.close_tab()
    with pytest.raises(ReadOnlyModeError):
        await client.close_tabs(domain="example.com")
    with pytest.raises(ReadOnlyModeError):
        await client.navigate(url="https://example.com")
    with pytest.raises(ReadOnlyModeError):
        await client.click(ref="e1")
    with pytest.raises(ReadOnlyModeError):
        await client.fill("hi", ref="e1")
    with pytest.raises(ReadOnlyModeError):
        await client.fill_form([{"ref": "e1", "value": "hi"}])
    with pytest.raises(ReadOnlyModeError):
        await client.interact("scroll", direction="down")
    with pytest.raises(ReadOnlyModeError):
        await client.eval_js("1+1")
    with pytest.raises(ReadOnlyModeError):
        await client.devtools("start")
    with pytest.raises(ReadOnlyModeError):
        await client.storage("local", "set", key="a", value="b")
    with pytest.raises(ReadOnlyModeError):
        await client.dialog("install")
    with pytest.raises(ReadOnlyModeError):
        await client.window_bounds(action="set", preset="mobile")


async def test_close_tabs_and_window_bounds() -> None:
    seen: list[dict[str, Any]] = []

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        seen.append(payload)
        action = payload["action"]
        if action == "list_tabs":
            return {
                "running": True,
                "windows": [
                    {
                        "window_id": 1,
                        "frontmost": True,
                        "tabs": [
                            {
                                "tab_index": 1,
                                "active": True,
                                "title": "Main",
                                "url": "https://github.com/a",
                            },
                            {
                                "tab_index": 2,
                                "active": False,
                                "title": "PR",
                                "url": "https://github.com/b",
                            },
                            {
                                "tab_index": 3,
                                "active": False,
                                "title": "Docs",
                                "url": "https://docs.python.org/",
                            },
                        ],
                    }
                ],
            }
        if action == "close_tabs":
            return {"closed_count": len(payload["targets"]), "closed": payload["targets"]}
        if action == "set_window_bounds":
            return {
                "window_id": 1,
                "bounds": {
                    "x": 0,
                    "y": 25,
                    "width": payload["width"],
                    "height": payload["height"],
                },
            }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)

    with pytest.raises(SafariError, match="Specify at least one filter"):
        await client.close_tabs()

    closed = await client.close_tabs(domain="github.com", exclude_active=True)
    assert closed["closed_count"] == 1
    assert seen[-1]["targets"] == [{"window_id": 1, "tab_index": 2}]

    resized = await client.window_bounds(action="set", preset="mobile")
    assert resized["bounds"]["width"] == 390
    assert resized["bounds"]["height"] == 844


async def test_screen_time_blocks_domain_and_path_live(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plist_file = tmp_path / "com.apple.familycontrols.contentfilter.plist"
    plist_file.write_bytes(
        plistlib.dumps(
            {
                "filterDenyList": [
                    "https://distraction.example",
                    "https://forum.example/blocked-section/",
                ]
            }
        )
    )
    monkeypatch.setenv(RESPECT_SCREEN_TIME_ENV, "true")
    monkeypatch.setenv(SCREEN_TIME_PLIST_ENV, str(plist_file))

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        if payload["action"] == "list_tabs":
            return {
                "running": True,
                "windows": [
                    {
                        "window_id": 1,
                        "frontmost": True,
                        "tabs": [
                            {
                                "tab_index": 1,
                                "active": True,
                                "title": "Allowed",
                                "url": "https://forum.example/general",
                            },
                            {
                                "tab_index": 2,
                                "active": False,
                                "title": "Blocked Path",
                                "url": "https://forum.example/blocked-section/thread/1",
                            },
                            {
                                "tab_index": 3,
                                "active": False,
                                "title": "Blocked Site",
                                "url": "https://m.distraction.example/",
                            },
                        ],
                    }
                ],
            }
        if payload["action"] == "open_tab":
            return {"window_id": 1, "tab_index": 4, "title": "", "url": payload["url"]}
        raise AssertionError(payload)

    client = SafariClient(runner=runner)
    listed = await client.list_tabs()
    tabs = listed["windows"][0]["tabs"]
    assert [t["blocked"] for t in tabs] == [False, True, True]

    with pytest.raises(BlockedDomainError, match="macOS Screen Time"):
        await client.open_tab("https://distraction.example/feed")

    with pytest.raises(BlockedDomainError, match="macOS Screen Time"):
        await client.open_tab("https://forum.example/blocked-section/new")

    opened = await client.open_tab("https://forum.example/general")
    assert opened["url"] == "https://forum.example/general"


async def test_snapshot_markdown_and_get_element_table() -> None:
    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        if payload["action"] == "get_tab_info":
            return {"window_id": 2, "tab_index": 1, "title": "Doc", "url": "https://example.com"}
        if payload["action"] == "run_js":
            code = payload["code"]
            if 'dispatch("snapshot"' in code:
                data = {
                    "title": "Article",
                    "url": "https://example.com/post",
                    "readyState": "complete",
                    "scroll": {
                        "x": 0,
                        "y": 0,
                        "height": 900,
                        "viewportWidth": 1200,
                        "viewportHeight": 800,
                    },
                    "totalElements": 0,
                    "truncatedElements": False,
                    "elements": [],
                    "text": "",
                    "textTruncated": False,
                    "html": (
                        "<nav>Skip me</nav><article><h1>Title</h1>"
                        "<p>Long enough article body text for reader mode selection in test.</p>"
                        "<p>More useful content with <a href='https://a.test'>link</a>.</p>"
                        "</article>"
                    ),
                    "crossOriginIframes": [],
                }
            elif 'dispatch("get_element"' in code:
                data = {
                    "tag": "table",
                    "kind": "table",
                    "label": "",
                    "visible": True,
                    "inViewport": True,
                    "enabled": True,
                    "rect": {"x": 0, "y": 0, "width": 300, "height": 100},
                    "value": None,
                    "text": "K V",
                    "textTruncated": False,
                    "attributes": {"id": "stats"},
                    "outerHTML": (
                        "<table id='stats'><tr><th>K</th><th>V</th></tr>"
                        "<tr><td>CPU</td><td>99%</td></tr></table>"
                    ),
                }
            else:
                raise AssertionError(code)
            return {
                "window_id": 2,
                "tab_index": 1,
                "title": "Doc",
                "url": "https://example.com",
                "result": json.dumps({"ok": True, "data": data}),
            }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)
    md_snap = await client.snapshot(content_format="markdown", reader_mode=True)
    assert "## Page Markdown" in md_snap
    assert "# Title" in md_snap
    assert "[link](https://a.test)" in md_snap
    assert "Skip me" not in md_snap

    el = await client.get_element(selector="#stats", extract_table_data=True, table_format="json")
    assert "outerHTML" not in el
    assert el["table"]["rows"] == [{"K": "CPU", "V": "99%"}]


async def test_upload_file_reads_encodes_and_enforces_limit(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    sample = tmp_path / "hello.txt"
    sample.write_text("hello safari", encoding="utf-8")
    captured_code: list[str] = []

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        if payload["action"] == "get_tab_info":
            return {"window_id": 1, "tab_index": 1, "title": "Up", "url": "https://example.com"}
        if payload["action"] == "run_js":
            captured_code.append(payload["code"])
            return {
                "window_id": 1,
                "tab_index": 1,
                "title": "Up",
                "url": "https://example.com",
                "result": json.dumps(
                    {
                        "ok": True,
                        "data": {
                            "uploaded": True,
                            "mode": "input",
                            "fileCount": 1,
                            "files": ["hello.txt"],
                        },
                    }
                ),
            }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)
    res = await client.upload_file(str(sample), selector="input[type=file]")
    assert res["uploaded"] is True
    assert res["total_bytes"] == len(b"hello safari")
    assert base64.b64encode(b"hello safari").decode("ascii") in captured_code[0]

    with pytest.raises(SafariError, match="not found"):
        await client.upload_file(str(tmp_path / "missing.txt"), selector="input[type=file]")

    # Enforce MAX_UPLOAD_MB
    monkeypatch.setenv(MAX_UPLOAD_MB_ENV, "1")
    big = tmp_path / "big.bin"
    big.write_bytes(b"x" * (1024 * 1024 + 10))
    with pytest.raises(SafariError, match="exceeds limit"):
        await client.upload_file(str(big), selector="input[type=file]")


def test_looks_like_js_statements() -> None:
    assert _looks_like_js_statements("const x = 40; return x + 2;") is True
    assert _looks_like_js_statements("// probe\nlet a = 1;\nreturn a;") is True
    assert _looks_like_js_statements("window.__x = 1;\nreturn window.__x;") is True
    assert _looks_like_js_statements("return { ok: true };") is True
    assert _looks_like_js_statements("document.title") is False
    assert _looks_like_js_statements("await fetch('/me')") is False
    assert _looks_like_js_statements("(() => { const x = /don't;stop/; return x; })()") is False
    assert _looks_like_js_statements("arr.map(x => { const y = x; return y; })") is False
    assert _looks_like_js_statements("{ a: 1, b: 2 }") is False


async def test_eval_js_sync_and_async_promise() -> None:
    attempts: list[str] = []
    actions: list[str] = []

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        actions.append(payload["action"])
        if payload["action"] == "run_js":
            code = payload["code"]
            attempts.append(code)
            if "__safariCliJobs" in code and "started: true" in code:
                return {
                    "window_id": 7,
                    "tab_index": 2,
                    "title": "Test",
                    "url": "https://example.com",
                    "result": json.dumps({"ok": True, "started": True, "jobId": "x"}),
                }
            if "__safariCliJobs" in code and "pending: true" in code:
                # Poll #1 pending, poll #2 resolved
                poll_idx = sum(1 for a in attempts if "pending: true" in a)
                if poll_idx == 1:
                    return {
                        "window_id": 7,
                        "tab_index": 2,
                        "title": "Test",
                        "url": "https://example.com",
                        "result": json.dumps({"ok": True, "pending": True}),
                    }
                return {
                    "window_id": 7,
                    "tab_index": 2,
                    "title": "Test",
                    "url": "https://example.com",
                    "result": json.dumps(
                        {"ok": True, "pending": False, "isUndefined": False, "data": {"user": "ok"}}
                    ),
                }
            # Fallback case when expression attempt returns empty
            if "fallback_needed" in code and "return (\n" in code:
                return {
                    "window_id": 7,
                    "tab_index": 2,
                    "title": "Test",
                    "url": "https://example.com",
                    "result": None,
                }
            return {
                "window_id": 7,
                "tab_index": 2,
                "title": "Test",
                "url": "https://example.com",
                "result": json.dumps({"ok": True, "isUndefined": False, "data": 42}),
            }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)
    # Statement block skips wasted expression attempt AND skips get_tab_info (1 total bridge call)
    res = await client.eval_js("const x = 40; return x + 2;")
    assert len(attempts) == 1
    assert actions == ["run_js"]
    assert "return (\n" not in attempts[0]
    assert res["result"] == 42

    # Fallback still recovers if first mode fails
    fb_start = len(attempts)
    fb_res = await client.eval_js("fallback_needed")
    assert len(attempts) - fb_start == 2
    assert fb_res["result"] == 42

    async_res = await client.eval_js("await fetch('/me')", await_promise=True, timeout_seconds=3.0)
    assert async_res["result"] == {"user": "ok"}


async def test_run_dom_reuses_injected_engine_and_recovers_after_navigation() -> None:
    js_payloads: list[str] = []
    actions: list[str] = []
    call_idx = 0

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        nonlocal call_idx
        actions.append(payload["action"])
        if payload["action"] == "run_js":
            call_idx += 1
            code = payload["code"]
            js_payloads.append(code)
            # Simulate page navigation wiping window.__safariCli on call #3
            if call_idx == 3:
                return {
                    "window_id": 3,
                    "tab_index": 1,
                    "title": "App",
                    "url": "https://example.com/next",
                    "result": json.dumps({"ok": False, "needsEngine": True}),
                }
            return {
                "window_id": 3,
                "tab_index": 1,
                "title": "App",
                "url": "https://example.com",
                "result": json.dumps({"ok": True, "data": {"ready": True}}),
            }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)
    await client.run_dom("wait_check", {"load": True}, window_id=3, tab_index=1)
    await client.run_dom("wait_check", {"load": True}, window_id=3, tab_index=1)
    await client.run_dom("wait_check", {"load": True}, window_id=3, tab_index=1)

    # Zero get_tab_info calls: #1 injects dom.js, #2 fast-paths, #3 misses -> #4 reinjects
    assert actions == ["run_js", "run_js", "run_js", "run_js"]
    assert len(js_payloads) == 4
    assert len(js_payloads[0]) > 10000
    assert len(js_payloads[1]) < 500
    assert len(js_payloads[2]) < 500
    assert len(js_payloads[3]) > 10000


async def test_debug_timing_emits_stderr(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(DEBUG_TIMING_ENV, "1")

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        return {
            "window_id": 1,
            "tab_index": 1,
            "title": "T",
            "url": "https://example.com",
            "result": json.dumps({"ok": True, "isUndefined": False, "data": 1}),
        }

    client = SafariClient(runner=runner)
    await client.eval_js("1")
    err = capsys.readouterr().err
    assert "[safari timing] action=run_js" in err
    assert client.bridge_call_count == 1


async def test_wait_min_text_and_devtools_options_validation() -> None:
    seen_args: list[str] = []

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        if payload["action"] == "get_tab_info":
            return {"window_id": 4, "tab_index": 1, "title": "SPA", "url": "https://example.com"}
        if payload["action"] == "run_js":
            seen_args.append(payload["code"])
            return {
                "window_id": 4,
                "tab_index": 1,
                "title": "SPA",
                "url": "https://example.com",
                "result": json.dumps(
                    {"ok": True, "data": {"ready": True, "readyState": "complete"}}
                ),
            }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)
    with pytest.raises(SafariValidationError, match="min_text"):
        await client.wait(min_text=0)
    with pytest.raises(SafariValidationError, match="max_body"):
        await client.devtools("start", max_body=60000)

    res = await client.wait(min_text=50)
    assert res["ready"] is True
    assert '"minText": 50' in seen_args[0]

    await client.devtools("start", max_body=12000, url_filter="/ajax/")
    assert '"maxBodyChars": 12000' in seen_args[-1]
    assert '"urlFilter": "/ajax/"' in seen_args[-1]


async def test_eval_js_disabled_by_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOW_EVAL_JS_ENV, "false")
    client = SafariClient(runner=lambda *_: pytest.fail("Should not call bridge"))  # type: ignore[arg-type]
    with pytest.raises(SafariError, match="SAFARI_ALLOW_EVAL_JS=false"):
        await client.eval_js("document.title")
    with pytest.raises(SafariError, match="SAFARI_ALLOW_EVAL_JS=false"):
        await client.wait(js_condition="window.ready === true")


async def test_wait_polls_with_url_changed_and_js_condition() -> None:
    polls = 0
    wait_code_lens: list[int] = []

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        nonlocal polls
        if payload["action"] == "get_tab_info":
            return {"window_id": 5, "tab_index": 1, "title": "App", "url": "https://example.com/a"}
        if payload["action"] == "run_js":
            code = payload["code"]
            if "const __a = " in code:
                polls += 1
                wait_code_lens.append(len(code))
                ready = polls >= 2
                return {
                    "window_id": 5,
                    "tab_index": 1,
                    "title": "App",
                    "url": "https://example.com/b" if ready else "https://example.com/a",
                    "result": json.dumps(
                        {
                            "ok": True,
                            "data": {
                                "ready": ready,
                                "readyState": "complete",
                                "url": "https://example.com/b"
                                if ready
                                else "https://example.com/a",
                                "title": "App",
                            },
                        }
                    ),
                }
            # js_condition check
            return {
                "window_id": 5,
                "tab_index": 1,
                "title": "App",
                "url": "https://example.com/b",
                "result": json.dumps({"ok": True, "isUndefined": False, "data": True}),
            }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)
    res = await client.wait(
        url_changed=True,
        js_condition="window.__done === true",
        timeout_seconds=3.0,
        poll_interval_seconds=0.1,
    )
    assert res["ready"] is True
    assert res["url"] == "https://example.com/b"
    assert polls == 2
    # Non-selector wait uses compact JS without 75KB dom.js
    assert all(n < 2000 for n in wait_code_lens)


async def test_screenshot_full_page_annotate_and_tab_restore() -> None:
    events: list[str] = []
    scroll_y = 0

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        nonlocal scroll_y
        action = payload["action"]
        if action == "get_tab_info":
            return {"window_id": 9, "tab_index": 3, "title": "Long", "url": "https://example.com"}
        if action == "switch_tab_silent":
            events.append(f"switch:{payload['tab_index']}")
            return {
                "window_id": 9,
                "previous_tab_index": 1,
                "tab_index": payload["tab_index"],
                "title": "Long",
                "url": "https://example.com",
            }
        if action == "get_window_bounds":
            return {"window_id": 9, "bounds": {"x": 0, "y": 0, "width": 500, "height": 500}}
        if action == "run_js":
            code = payload["code"]
            if 'dispatch("annotate_show"' in code:
                events.append("annotate_show")
                data: dict[str, Any] = {"annotated": 4}
            elif 'dispatch("annotate_clear"' in code:
                events.append("annotate_clear")
                data = {"cleared": True}
            elif 'dispatch("viewport_metrics"' in code:
                data = {
                    "innerWidth": 500,
                    "innerHeight": 400,
                    "scrollX": 0,
                    "scrollY": 50,
                    "scrollHeight": 1000,
                    "elementRect": None,
                }
            elif 'dispatch("scroll_to"' in code:
                # Parse target y from dispatch call
                tail = code.split('dispatch("scroll_to", ', 1)[1]
                target_y = json.JSONDecoder().raw_decode(tail)[0]["y"]
                scroll_y = min(max(0, target_y), 600)  # max scroll = 1000 - 400 = 600
                events.append(f"scroll_to:{scroll_y}")
                data = {"x": 0, "y": scroll_y, "scrollHeight": 1000, "innerHeight": 400}
            else:
                raise AssertionError(code)
            return {
                "window_id": 9,
                "tab_index": 3,
                "title": "Long",
                "url": "https://example.com",
                "result": json.dumps({"ok": True, "data": data}),
            }
        raise AssertionError(payload)

    async def capture(win_id: int) -> bytes:
        assert win_id == 9
        return _png_bytes(500, 500, (100, 150, 200, 255))

    client = SafariClient(runner=runner, capture_runner=capture)
    img_bytes, fmt, _ = await client.screenshot(
        window_id=9,
        tab_index=3,
        target="full_page",
        annotate=True,
        image_format="png",
    )
    assert fmt == "png"
    with PILImage.open(io.BytesIO(img_bytes)) as img:
        # 3 viewport slices: y=0 (400px), y=400 (400px), y=600 (delta 200px) -> 1000px total
        assert img.size == (500, 1000)

    assert events[0] == "switch:3"
    assert "annotate_show" in events
    assert "annotate_clear" in events
    assert events[-1] == "switch:1"  # restored original tab
    assert "scroll_to:50" in events  # restored original scroll position


async def test_download_authenticated_url_and_page_markdown(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv(BLOCKED_DOMAINS_ENV, "blocked.example")

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        if payload["action"] == "get_tab_info":
            return {"window_id": 1, "tab_index": 1, "title": "Docs", "url": "https://docs.example"}
        if payload["action"] == "run_js":
            code = payload["code"]
            if 'dispatch("snapshot"' in code:
                return {
                    "window_id": 1,
                    "tab_index": 1,
                    "title": "Docs",
                    "url": "https://docs.example",
                    "result": json.dumps(
                        {
                            "ok": True,
                            "data": {"html": "<main><h1>Hello</h1><p>Saved content.</p></main>"},
                        }
                    ),
                }
            if "started: true" in code:
                return {
                    "window_id": 1,
                    "tab_index": 1,
                    "title": "Docs",
                    "url": "https://docs.example",
                    "result": json.dumps({"ok": True, "started": True, "jobId": "d1"}),
                }
            if "pending: true" in code:
                return {
                    "window_id": 1,
                    "tab_index": 1,
                    "title": "Docs",
                    "url": "https://docs.example",
                    "result": json.dumps(
                        {
                            "ok": True,
                            "pending": False,
                            "isUndefined": False,
                            "data": {
                                "status": 200,
                                "url": "https://docs.example/report.csv",
                                "contentType": "text/csv",
                                "byteLength": 7,
                                "base64": base64.b64encode(b"a,b\n1,2").decode("ascii"),
                            },
                        }
                    ),
                }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)

    # Blocked target URL is rejected before fetching
    with pytest.raises(BlockedDomainError):
        await client.download(str(tmp_path / "nope.bin"), url="https://blocked.example/file.bin")

    # Authenticated URL download
    csv_dest = tmp_path / "sub" / "report.csv"
    dl = await client.download(str(csv_dest), url="https://docs.example/report.csv")
    assert dl["saved"] is True
    assert dl["bytes"] == 7
    assert csv_dest.read_bytes() == b"a,b\n1,2"

    # Page markdown export
    md_dest = tmp_path / "page.md"
    exp = await client.download(str(md_dest), source="page_markdown", reader_mode=True)
    assert exp["saved"] is True
    assert "# Hello" in md_dest.read_text(encoding="utf-8")


def test_dom_engine_version_matches_dom_js() -> None:
    dom_path = Path(__file__).resolve().parents[1] / "src" / "safari_cli" / "dom.js"
    match = re.search(r"const ENGINE_VERSION\s*=\s*(\d+);", dom_path.read_text(encoding="utf-8"))
    assert match is not None
    assert int(match.group(1)) == DOM_ENGINE_VERSION


async def test_navigate_waits_for_url_change_and_skips_redundant_get_tab_info() -> None:
    actions: list[str] = []
    wait_codes: list[str] = []
    polls = 0

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        nonlocal polls
        action = payload["action"]
        actions.append(action)
        if action == "navigate_url":
            return {
                "window_id": 10,
                "tab_index": 2,
                "previous_url": "https://old.example/search",
                "url": payload["url"],
                "title": "",
            }
        if action == "run_js":
            wait_codes.append(payload["code"])
            polls += 1
            if polls == 1:
                # Old page still readyState=complete before navigation commits
                return {
                    "window_id": 10,
                    "tab_index": 2,
                    "title": "",
                    "url": "https://old.example/search",
                    "result": json.dumps(
                        {
                            "ok": True,
                            "data": {
                                "ready": False,
                                "readyState": "complete",
                                "url": "https://old.example/search",
                                "title": "Old",
                            },
                        }
                    ),
                }
            return {
                "window_id": 10,
                "tab_index": 2,
                "title": "",
                "url": "https://new.example/product/1",
                "result": json.dumps(
                    {
                        "ok": True,
                        "data": {
                            "ready": True,
                            "readyState": "complete",
                            "url": "https://new.example/product/1",
                            "title": "New Product",
                        },
                    }
                ),
            }
        raise AssertionError(f"Unexpected action (e.g. redundant get_tab_info): {payload}")

    client = SafariClient(runner=runner)
    res = await client.navigate(
        url="https://new.example/product/1",
        window_id=10,
        tab_index=2,
        wait_until_loaded=True,
    )
    assert res["url"] == "https://new.example/product/1"
    assert res["title"] == "New Product"
    assert actions == ["navigate_url", "run_js", "run_js"]
    assert "get_tab_info" not in actions
    assert '"urlNotEqual": "https://old.example/search"' in wait_codes[0]
    assert len(wait_codes[0]) < 2000


async def test_wait_selector_vs_lightweight_and_inline_focus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_payloads: list[dict[str, Any]] = []
    polls = 0

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        nonlocal polls
        seen_payloads.append(payload)
        code = payload["code"]
        if "const __a = " in code or 'dispatch("wait_check"' in code:
            polls += 1
            ready = polls >= 2 or 'dispatch("wait_check"' in code
            return {
                "window_id": 8,
                "tab_index": 3,
                "title": "",
                "url": "https://shop.example/",
                "result": json.dumps(
                    {
                        "ok": True,
                        "data": {
                            "ready": ready,
                            "readyState": "complete",
                            "url": "https://shop.example/",
                            "title": "Shop",
                        },
                    }
                ),
            }
        return {
            "window_id": 8,
            "tab_index": 3,
            "title": "Shop",
            "url": "https://shop.example/",
            "result": json.dumps({"ok": True, "isUndefined": False, "data": "ok"}),
        }

    client = SafariClient(runner=runner)
    await client.wait(min_text=100, focus=True, window_id=8, tab_index=3, poll_interval_seconds=0.1)
    assert seen_payloads[0].get("focus") is True
    assert seen_payloads[0].get("include_meta") is False
    assert len(seen_payloads[0]["code"]) < 2000
    assert "focus" not in seen_payloads[1]

    # Selector wait still injects dom.js for querySelectorDeep
    seen_payloads.clear()
    await client.wait(selector=".card", focus=True, window_id=8, tab_index=3)
    assert seen_payloads[0].get("focus") is True
    assert len(seen_payloads[0]["code"]) > 10000

    # eval_js forwards focus=True
    seen_payloads.clear()
    await client.eval_js("document.title", focus=True, window_id=8, tab_index=3)
    assert seen_payloads[0].get("focus") is True

    # wait(focus=True) respects SAFARI_READ_ONLY
    monkeypatch.setenv(READ_ONLY_ENV, "true")
    with pytest.raises(ReadOnlyModeError):
        await client.wait(min_text=50, focus=True)


async def test_close_tabs_window_only_single_bridge_call_and_redaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(BLOCKED_DOMAINS_ENV, "secret.bank")
    monkeypatch.setenv(REDACT_BLOCKED_TABS_ENV, "true")
    seen: list[dict[str, Any]] = []

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        seen.append(payload)
        action = payload["action"]
        if action == "close_tabs":
            return {
                "closed_count": 2,
                "closed": [
                    {
                        "window_id": 9,
                        "tab_index": 2,
                        "title": "Vault",
                        "url": "https://secret.bank/acct",
                    },
                    {
                        "window_id": 9,
                        "tab_index": 1,
                        "title": "Public",
                        "url": "https://example.com/",
                    },
                ],
            }
        if action in ("focus_tab", "close_tab"):
            return {
                "window_id": 9,
                "tab_index": 2,
                "title": "Vault",
                "url": "https://secret.bank/acct",
            }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)

    # Window-only close_tabs skips list_tabs and uses 1 bridge call
    closed = await client.close_tabs(window_id=9)
    assert [p["action"] for p in seen] == ["close_tabs"]
    assert seen[0]["window_id"] == 9
    assert closed["closed"][0]["title"] == "[Blocked]"
    assert closed["closed"][0]["url"] == ""
    assert closed["closed"][1]["title"] == "Public"

    # focus_tab and close_tab also redact blocked metadata when SAFARI_REDACT_BLOCKED_TABS=true
    focused = await client.focus_tab(window_id=9, tab_index=2)
    assert focused["title"] == "[Blocked]"
    assert focused["url"] == ""

    closed_one = await client.close_tab(window_id=9, tab_index=2)
    assert closed_one["title"] == "[Blocked]"
    assert closed_one["url"] == ""
