# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""End-to-end FastMCP server tool registration and invocation tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from safari_mcp.policy import RESPECT_SCREEN_TIME_ENV
from safari_mcp.safari import SafariClient
from safari_mcp.server import create_server


@pytest.fixture(autouse=True)
def _isolate_host_screen_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RESPECT_SCREEN_TIME_ENV, "false")


EXPECTED_TOOLS = {
    "tabs",
    "open_tab",
    "focus_tab",
    "close_tab",
    "close_tabs",
    "window",
    "navigate",
    "snapshot",
    "get_element",
    "click",
    "fill",
    "fill_form",
    "interact",
    "upload_file",
    "wait",
    "screenshot",
    "eval_js",
    "devtools",
    "storage",
    "dialog",
    "download",
}


async def test_mcp_tool_surface_and_calls(tmp_path: Path) -> None:
    async def runner(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        action = payload["action"]
        if action == "list_tabs":
            return {
                "running": True,
                "windows": [
                    {
                        "window_id": 101,
                        "frontmost": True,
                        "tabs": [
                            {
                                "tab_index": 1,
                                "active": True,
                                "title": "Example",
                                "url": "https://example.com/",
                            }
                        ],
                    }
                ],
            }
        if action == "get_window_bounds":
            return {
                "window_id": 101,
                "bounds": {"x": 10, "y": 25, "width": 1280, "height": 800},
            }
        if action == "get_tab_info":
            return {
                "window_id": 101,
                "tab_index": 1,
                "title": "Example",
                "url": "https://example.com/",
            }
        if action == "run_js":
            code = payload["code"]
            if 'dispatch("snapshot"' in code:
                dom_resp: dict[str, Any] = {
                    "ok": True,
                    "data": {
                        "title": "Example",
                        "url": "https://example.com/",
                        "readyState": "complete",
                        "scroll": {
                            "x": 0,
                            "y": 0,
                            "height": 600,
                            "viewportWidth": 1024,
                            "viewportHeight": 600,
                        },
                        "totalElements": 1,
                        "truncatedElements": False,
                        "elements": [{"ref": "e1", "kind": "button", "label": "Sign in"}],
                        "text": "Hello Safari",
                        "textTruncated": False,
                        "html": "<main><h1>Hello Safari</h1></main>",
                        "crossOriginIframes": [],
                    },
                }
            elif 'dispatch("click"' in code:
                dom_resp = {
                    "ok": True,
                    "data": {
                        "clicked": True,
                        "button": "right",
                        "kind": "button",
                        "label": "Sign in",
                        "url": "https://example.com/login",
                        "title": "Login",
                    },
                }
            elif 'dispatch("fill_form"' in code:
                dom_resp = {
                    "ok": True,
                    "data": {
                        "count": 2,
                        "succeeded": 2,
                        "failed": 0,
                        "results": [],
                        "submitResult": None,
                        "url": "https://example.com/",
                        "title": "Example",
                    },
                }
            elif 'dispatch("devtools"' in code:
                dom_resp = {"ok": True, "data": {"capturing": True, "alreadyActive": False}}
            elif 'dispatch("storage"' in code:
                dom_resp = {"ok": True, "data": {"kind": "local", "count": 1, "items": {"k": "v"}}}
            elif 'dispatch("dialog"' in code:
                dom_resp = {
                    "ok": True,
                    "data": {"installed": True, "mode": "accept", "promptText": "", "once": False},
                }
            else:
                dom_resp = {"ok": False, "error": "unexpected command"}
            return {
                "window_id": 101,
                "tab_index": 1,
                "title": "Example",
                "url": "https://example.com/",
                "result": json.dumps(dom_resp),
            }
        raise AssertionError(f"Unhandled action: {action}")

    server = create_server(SafariClient(runner=runner))

    async with Client(server) as client:
        tools = await client.list_tools()
        assert {t.name for t in tools} == EXPECTED_TOOLS

        tabs_res = await client.call_tool("tabs", {"domain": "example.com"})
        assert tabs_res.data["running"] is True
        assert tabs_res.data["windows"][0]["window_id"] == 101

        snap_res = await client.call_tool("snapshot", {})
        assert '[e1] button "Sign in"' in snap_res.data
        assert "Hello Safari" in snap_res.data

        click_res = await client.call_tool("click", {"ref": "e1", "button": "right"})
        assert click_res.data["clicked"] is True
        assert click_res.data["button"] == "right"

        form_res = await client.call_tool(
            "fill_form",
            {
                "fields": [
                    {"ref": "e1", "action": "fill", "value": "alice"},
                    {"ref": "e2", "action": "check"},
                ]
            },
        )
        assert form_res.data["succeeded"] == 2

        win_res = await client.call_tool("window", {"action": "get"})
        assert win_res.data["bounds"]["width"] == 1280

        dev_res = await client.call_tool("devtools", {"action": "start"})
        assert dev_res.data["capturing"] is True

        st_res = await client.call_tool("storage", {"kind": "local", "action": "list"})
        assert st_res.data["items"] == {"k": "v"}

        dlg_res = await client.call_tool("dialog", {"action": "install", "mode": "accept"})
        assert dlg_res.data["installed"] is True

        out_md = tmp_path / "exported.md"
        dl_res = await client.call_tool(
            "download",
            {"save_path": str(out_md), "source": "page_markdown"},
        )
        assert dl_res.data["saved"] is True
        assert "# Hello Safari" in out_md.read_text(encoding="utf-8")

        with pytest.raises(ToolError, match="exactly one of 'url' or 'action'"):
            await client.call_tool("navigate", {})
