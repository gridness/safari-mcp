# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""Unit tests for SafariClient using an in-memory mock bridge runner."""

from __future__ import annotations

import io
import json
import plistlib
from pathlib import Path
from typing import Any

import pytest
from PIL import Image as PILImage

from safari_mcp.policy import (
    ALLOW_EVAL_JS_ENV,
    BLOCKED_DOMAINS_ENV,
    RESPECT_SCREEN_TIME_ENV,
    SCREEN_TIME_PLIST_ENV,
)
from safari_mcp.safari import (
    BlockedDomainError,
    SafariClient,
    SafariError,
    _resize_image,
    _translate_jxa_error,
    format_snapshot,
    normalize_navigation_url,
)


@pytest.fixture(autouse=True)
def _isolate_host_screen_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RESPECT_SCREEN_TIME_ENV, "false")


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
    assert "Cross-origin iframes" in text
    assert "js.stripe.com" in text
    assert "(2 of 3 shown)" in text
    assert '[e1] input[email] "Work email" placeholder="you@acme.com" required' in text
    assert '[e2] select "Country" value="US" options=[US, UK, DE]' in text
    assert "Welcome to Demo App" in text


def test_resize_image_downscales_and_converts() -> None:
    src = PILImage.new("RGBA", (2400, 1200), (20, 40, 80, 255))
    buf = io.BytesIO()
    src.save(buf, format="PNG")
    raw = buf.getvalue()

    jpeg_bytes = _resize_image(raw, max_width=1200, image_format="jpeg", quality=80)
    with PILImage.open(io.BytesIO(jpeg_bytes)) as out:
        assert out.format == "JPEG"
        assert out.size == (1200, 600)

    png_bytes = _resize_image(raw, max_width=600, image_format="png", quality=80)
    with PILImage.open(io.BytesIO(png_bytes)) as out:
        assert out.format == "PNG"
        assert out.size == (600, 300)


async def test_list_tabs_marks_blocked_domains(monkeypatch: pytest.MonkeyPatch) -> None:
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
                            "title": "Docs",
                            "url": "https://docs.python.org",
                        },
                        {
                            "tab_index": 2,
                            "active": False,
                            "title": "Bank",
                            "url": "https://login.bank.example.com",
                        },
                    ],
                }
            ],
        }

    client = SafariClient(runner=runner)
    res = await client.list_tabs()
    tabs = res["windows"][0]["tabs"]
    assert tabs[0]["blocked"] is False
    assert tabs[1]["blocked"] is True


async def test_blocked_domain_prevents_dom_and_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(BLOCKED_DOMAINS_ENV, "secret.bank")
    calls: list[str] = []

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        calls.append(payload["action"])
        if payload["action"] == "get_tab_info":
            return {
                "window_id": 1,
                "tab_index": 1,
                "title": "Vault",
                "url": "https://app.secret.bank/",
            }
        raise AssertionError(f"Should never execute {payload['action']} on blocked tab")

    client = SafariClient(runner=runner)

    with pytest.raises(BlockedDomainError, match="SAFARI_MCP_BLOCKED_DOMAINS"):
        await client.open_tab("https://secret.bank/login")
    assert calls == []

    with pytest.raises(BlockedDomainError, match="SAFARI_MCP_BLOCKED_DOMAINS"):
        await client.snapshot()
    assert calls == ["get_tab_info"]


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


async def test_eval_js_falls_back_from_expression_to_statements() -> None:
    attempts: list[str] = []

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        if payload["action"] == "get_tab_info":
            return {"window_id": 7, "tab_index": 2, "title": "Test", "url": "https://example.com"}
        if payload["action"] == "run_js":
            code = payload["code"]
            attempts.append(code)
            # Simulate Safari returning None on expression SyntaxError, succeeding on block mode.
            if len(attempts) == 1:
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
    res = await client.eval_js("const x = 40; return x + 2;")
    assert len(attempts) == 2
    assert res["result"] == 42
    assert res["is_undefined"] is False


async def test_eval_js_disabled_by_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOW_EVAL_JS_ENV, "false")
    client = SafariClient(runner=lambda *_: pytest.fail("Should not call bridge"))  # type: ignore[arg-type]
    with pytest.raises(SafariError, match="SAFARI_MCP_ALLOW_EVAL_JS=false"):
        await client.eval_js("document.title")


async def test_wait_polls_until_ready() -> None:
    polls = 0

    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        nonlocal polls
        if payload["action"] == "get_tab_info":
            return {"window_id": 5, "tab_index": 1, "title": "App", "url": "https://example.com"}
        if payload["action"] == "run_js":
            polls += 1
            ready = polls >= 2
            return {
                "window_id": 5,
                "tab_index": 1,
                "title": "App",
                "url": "https://example.com",
                "result": json.dumps(
                    {
                        "ok": True,
                        "data": {
                            "ready": ready,
                            "readyState": "complete" if ready else "loading",
                            "url": "https://example.com",
                            "title": "App",
                        },
                    }
                ),
            }
        raise AssertionError(payload)

    client = SafariClient(runner=runner)
    res = await client.wait(text="Done", timeout_seconds=3.0, poll_interval_seconds=0.1)
    assert res["ready"] is True
    assert polls == 2
