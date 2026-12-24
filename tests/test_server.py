# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""End-to-end FastMCP server tool registration and invocation tests."""

from __future__ import annotations

import json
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
    "navigate",
    "snapshot",
    "click",
    "fill",
    "interact",
    "wait",
    "screenshot",
    "eval_js",
}


async def test_mcp_tool_surface_and_calls() -> None:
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
        if action == "get_tab_info":
            return {
                "window_id": 101,
                "tab_index": 1,
                "title": "Example",
                "url": "https://example.com/",
            }
        if action == "run_js":
            if 'dispatch("snapshot"' in payload["code"]:
                dom_resp = {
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
                        "crossOriginIframes": [],
                    },
                }
            elif 'dispatch("click"' in payload["code"]:
                dom_resp = {
                    "ok": True,
                    "data": {
                        "clicked": True,
                        "kind": "button",
                        "label": "Sign in",
                        "url": "https://example.com/login",
                        "title": "Login",
                    },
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

        tabs_res = await client.call_tool("tabs", {})
        assert tabs_res.data["running"] is True
        assert tabs_res.data["windows"][0]["window_id"] == 101

        snap_res = await client.call_tool("snapshot", {})
        assert '[e1] button "Sign in"' in snap_res.data
        assert "Hello Safari" in snap_res.data

        click_res = await client.call_tool("click", {"ref": "e1"})
        assert click_res.data["clicked"] is True

        with pytest.raises(ToolError, match="exactly one of 'url' or 'action'"):
            await client.call_tool("navigate", {})
