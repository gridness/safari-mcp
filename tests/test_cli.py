# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""End-to-end AI-first Typer CLI tests (commands, JSON/text/raw, exit codes, schema, skill)."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

import pytest
from PIL import Image as PILImage
from typer.testing import CliRunner

from safari_cli import __version__
from safari_cli import cli as cli_mod
from safari_cli.cli import app
from safari_cli.cli_output import (
    EXIT_NOT_FOUND,
    EXIT_PERMISSION,
    EXIT_TIMEOUT,
    EXIT_USAGE,
    render_status_text,
)
from safari_cli.policy import (
    ALLOW_EVAL_JS_ENV,
    BLOCKED_DOMAINS_ENV,
    DEBUG_TIMING_ENV,
    READ_ONLY_ENV,
    RESPECT_SCREEN_TIME_ENV,
    TAB_INDEX_ENV,
    WINDOW_ID_ENV,
)
from safari_cli.safari import (
    SafariClient,
    SafariNotFoundError,
    SafariPermissionError,
    SafariTimeoutError,
)

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RESPECT_SCREEN_TIME_ENV, "false")
    monkeypatch.delenv(WINDOW_ID_ENV, raising=False)
    monkeypatch.delenv(TAB_INDEX_ENV, raising=False)
    monkeypatch.delenv(BLOCKED_DOMAINS_ENV, raising=False)
    monkeypatch.delenv(READ_ONLY_ENV, raising=False)
    monkeypatch.delenv(ALLOW_EVAL_JS_ENV, raising=False)


def _png_bytes(width: int = 120, height: int = 80) -> bytes:
    img = PILImage.new("RGBA", (width, height), (30, 120, 220, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_mock_client(calls: list[dict[str, Any]]) -> SafariClient:
    async def bridge(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        calls.append(payload)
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
                            },
                            {
                                "tab_index": 2,
                                "active": False,
                                "title": "Docs",
                                "url": "https://docs.example.com/guide",
                            },
                        ],
                    }
                ],
            }
        if action == "open_tab":
            wid = 202 if payload.get("new_window") else (payload.get("window_id") or 101)
            return {
                "window_id": wid,
                "tab_index": 1 if payload.get("new_window") else 3,
                "title": "",
                "url": payload["url"],
            }
        if action == "focus_tab":
            return {
                "window_id": payload.get("window_id") or 101,
                "tab_index": payload.get("tab_index") or 1,
                "title": "Example",
                "url": "https://example.com/",
            }
        if action == "close_tab":
            return {
                "closed": True,
                "window_id": payload.get("window_id") or 101,
                "tab_index": payload.get("tab_index") or 1,
                "title": "Example",
                "url": "https://example.com/",
            }
        if action == "close_tabs":
            if payload.get("window_id") is not None and not payload.get("targets"):
                return {
                    "closed_count": 2,
                    "closed": [
                        {
                            "window_id": payload["window_id"],
                            "tab_index": 2,
                            "title": "Docs",
                            "url": "https://docs.example.com/guide",
                        },
                        {
                            "window_id": payload["window_id"],
                            "tab_index": 1,
                            "title": "Example",
                            "url": "https://example.com/",
                        },
                    ],
                }
            return {
                "closed_count": len(payload.get("targets") or []),
                "closed": [
                    {
                        "window_id": t["window_id"],
                        "tab_index": t["tab_index"],
                        "title": "Docs",
                        "url": "https://docs.example.com/guide",
                    }
                    for t in payload.get("targets") or []
                ],
            }
        if action == "get_window_bounds":
            return {
                "window_id": payload.get("window_id") or 101,
                "bounds": {"x": 10, "y": 25, "width": 1280, "height": 800},
            }
        if action == "set_window_bounds":
            return {
                "window_id": payload.get("window_id") or 101,
                "bounds": {
                    "x": payload.get("x") or 10,
                    "y": payload.get("y") or 25,
                    "width": payload.get("width") or 390,
                    "height": payload.get("height") or 844,
                },
            }
        if action == "navigate_url":
            return {
                "window_id": payload.get("window_id") or 101,
                "tab_index": payload.get("tab_index") or 1,
                "title": "Navigated",
                "url": payload["url"],
            }
        if action == "get_tab_info":
            return {
                "window_id": payload.get("window_id") or 101,
                "tab_index": payload.get("tab_index") or 1,
                "title": "Example",
                "url": "https://example.com/",
            }
        if action == "switch_tab_silent":
            return {
                "window_id": payload.get("window_id") or 101,
                "previous_tab_index": 1,
                "tab_index": payload.get("tab_index") or 1,
                "title": "Example",
                "url": "https://example.com/",
            }
        if action == "run_js":
            wid = payload.get("window_id") or 101
            tidx = payload.get("tab_index") or 1
            code = payload["code"]
            if code == "1 + 1":
                return {
                    "window_id": wid,
                    "tab_index": tidx,
                    "title": "Example",
                    "url": "https://example.com/",
                    "result": 2,
                }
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
                            "viewportWidth": 1280,
                            "viewportHeight": 720,
                        },
                        "elements": [{"ref": "e1", "kind": "button", "label": "Save"}],
                        "totalElements": 1,
                        "truncatedElements": False,
                        "text": "Hello world",
                        "textTruncated": False,
                        "html": "<main><h1>Example</h1><p>Hello world</p></main>",
                    },
                }
                return {
                    "window_id": wid,
                    "tab_index": tidx,
                    "title": "Example",
                    "url": "https://example.com/",
                    "result": json.dumps(dom_resp),
                }
            if 'dispatch("get_element"' in code:
                return {
                    "window_id": wid,
                    "tab_index": tidx,
                    "title": "Example",
                    "url": "https://example.com/",
                    "result": json.dumps(
                        {
                            "ok": True,
                            "data": {
                                "tag": "table",
                                "text": "Name Price\nMilk 99",
                                "outerHTML": (
                                    "<table><thead><tr><th>Name</th><th>Price</th></tr></thead>"
                                    "<tbody><tr><td>Milk</td><td>99</td></tr></tbody></table>"
                                ),
                            },
                        }
                    ),
                }
            if 'dispatch("wait_check"' in code or "const __a = " in code:
                return {
                    "window_id": wid,
                    "tab_index": tidx,
                    "title": "Example",
                    "url": "https://example.com/",
                    "result": json.dumps(
                        {
                            "ok": True,
                            "data": {
                                "ready": True,
                                "readyState": "complete",
                                "url": "https://example.com/",
                                "title": "Example",
                            },
                        }
                    ),
                }
            if 'dispatch("viewport_metrics"' in code:
                return {
                    "window_id": wid,
                    "tab_index": tidx,
                    "title": "Example",
                    "url": "https://example.com/",
                    "result": json.dumps(
                        {
                            "ok": True,
                            "data": {
                                "innerWidth": 1280,
                                "innerHeight": 720,
                                "scrollX": 0,
                                "scrollY": 0,
                                "scrollHeight": 720,
                            },
                        }
                    ),
                }
            if "__safariCli.dispatch(" in code:
                return {
                    "window_id": wid,
                    "tab_index": tidx,
                    "title": "Example",
                    "url": "https://example.com/",
                    "result": json.dumps({"ok": True, "data": {"ok": True, "handled": True}}),
                }
            # Direct eval_js wrapper
            if "return_array" in code:
                return {
                    "window_id": wid,
                    "tab_index": tidx,
                    "title": "Example",
                    "url": "https://example.com/",
                    "result": json.dumps(
                        {"ok": True, "isUndefined": False, "data": [{"name": "A", "price": 10}]}
                    ),
                }
            if "return_undef" in code:
                return {
                    "window_id": wid,
                    "tab_index": tidx,
                    "title": "Example",
                    "url": "https://example.com/",
                    "result": json.dumps({"ok": True, "isUndefined": True, "data": None}),
                }
            return {
                "window_id": wid,
                "tab_index": tidx,
                "title": "Example",
                "url": "https://example.com/",
                "result": json.dumps({"ok": True, "isUndefined": False, "data": "Example Title"}),
            }
        raise AssertionError(f"Unexpected action: {action}")

    async def capture(window_id: int) -> bytes:
        return _png_bytes()

    return SafariClient(runner=bridge, capture_runner=capture)


def test_version_and_schema() -> None:
    ver = runner.invoke(app, ["--version"])
    assert ver.exit_code == 0
    assert ver.stdout.strip() == f"safari {__version__}"

    full = runner.invoke(app, ["schema"])
    assert full.exit_code == 0
    payload = json.loads(full.stdout)
    assert payload["cli"] == "safari"
    assert payload["version"] == __version__
    assert "4" in payload["exit_codes"]
    names = {c["command"] for c in payload["commands"]}
    assert {
        "status",
        "tabs",
        "open",
        "focus",
        "close",
        "close-tabs",
        "window get",
        "window set",
        "nav",
        "wait",
        "snap",
        "get",
        "shot",
        "eval",
        "download",
        "click",
        "fill",
        "fill-form",
        "select",
        "press",
        "scroll",
        "hover",
        "check",
        "drag",
        "upload",
        "devtools start",
        "storage list",
        "dialog install",
        "schema",
        "skill install",
    }.issubset(names)

    one = runner.invoke(app, ["schema", "--command", "snap"])
    assert one.exit_code == 0
    assert [c["command"] for c in json.loads(one.stdout)["commands"]] == ["snap"]

    missing = runner.invoke(app, ["schema", "--command", "does-not-exist"])
    assert missing.exit_code == EXIT_NOT_FOUND
    assert json.loads(missing.stderr)["error"]["code"] == "not_found"


def test_status_tabs_open_focus_close_and_window(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    client = _make_mock_client(calls)
    monkeypatch.setattr(cli_mod, "_create_client", lambda: client)

    st = runner.invoke(app, ["status"])
    assert st.exit_code == 0
    st_json = json.loads(st.stdout)
    assert st_json["safari_running"] is True
    assert st_json["window_count"] == 1
    assert st_json["tab_count"] == 2
    assert st_json["js_apple_events"] == "ok"
    assert isinstance(st_json["skills"], list) and len(st_json["skills"]) >= 1

    st_txt = runner.invoke(app, ["status", "--text"])
    assert st_txt.exit_code == 0
    assert "Apple Events JS: ok" in st_txt.stdout
    assert "Skill:" in st_txt.stdout

    outdated_txt = render_status_text(
        {
            "version": "0.3.0",
            "platform": "darwin",
            "safari_running": True,
            "window_count": 1,
            "tab_count": 1,
            "automation_permission": "ok",
            "js_apple_events": "ok",
            "policy": {},
            "skills": [
                {
                    "target": "agents",
                    "state": "outdated",
                    "installed_version": "0.2.0",
                    "bundled_version": "0.3.0",
                }
            ],
        }
    )
    assert "agents=outdated (0.2.0->0.3.0)" in outdated_txt
    assert "safari skill install" in outdated_txt

    tabs = runner.invoke(app, ["tabs", "--domain", "docs.example.com"])
    assert tabs.exit_code == 0
    tabs_json = json.loads(tabs.stdout)
    assert len(tabs_json["windows"][0]["tabs"]) == 1

    tabs_txt = runner.invoke(app, ["tabs", "--text"])
    assert tabs_txt.exit_code == 0
    assert "Window 101 [frontmost]" in tabs_txt.stdout

    tabs_win = runner.invoke(app, ["tabs", "-w", "101"])
    assert tabs_win.exit_code == 0
    assert [w["window_id"] for w in json.loads(tabs_win.stdout)["windows"]] == [101]

    tabs_other = runner.invoke(app, ["tabs", "-w", "999"])
    assert tabs_other.exit_code == 0
    assert json.loads(tabs_other.stdout)["windows"] == []

    # Dry-run close-tabs does not invoke bridge close_tabs
    dry = runner.invoke(app, ["close-tabs", "--domain", "docs.example.com", "--dry-run"])
    assert dry.exit_code == 0
    dry_json = json.loads(dry.stdout)
    assert dry_json["dry_run"] is True
    assert dry_json["would_close_count"] == 1
    assert not any(c["action"] == "close_tabs" for c in calls)

    closed = runner.invoke(app, ["close-tabs", "--domain", "docs.example.com", "--text"])
    assert closed.exit_code == 0
    assert "Closed 1 tab(s)" in closed.stdout

    # Ambient window targeting + --new-window ignoring ambient window
    monkeypatch.setenv(WINDOW_ID_ENV, "777")
    monkeypatch.setenv(TAB_INDEX_ENV, "3")
    focus = runner.invoke(app, ["focus", "--no-front"])
    assert focus.exit_code == 0
    focus_call = [c for c in calls if c["action"] == "focus_tab"][-1]
    assert focus_call["window_id"] == 777
    assert focus_call["tab_index"] == 3
    assert focus_call["bring_to_front"] is False

    opened = runner.invoke(app, ["open", "https://example.org", "--new-window", "--no-activate"])
    assert opened.exit_code == 0
    open_call = [c for c in calls if c["action"] == "open_tab"][-1]
    assert open_call["new_window"] is True
    assert open_call["activate"] is False
    assert open_call["window_id"] is None

    opened_bg = runner.invoke(app, ["open", "https://example.org/bg", "--no-activate"])
    assert opened_bg.exit_code == 0
    open_bg_call = [c for c in calls if c["action"] == "open_tab"][-1]
    assert open_bg_call["new_window"] is False
    assert open_bg_call["activate"] is False
    assert open_bg_call["window_id"] == 777

    win_default = runner.invoke(app, ["window"])
    assert win_default.exit_code == 0
    assert json.loads(win_default.stdout)["bounds"]["width"] == 1280

    win_set = runner.invoke(app, ["window", "set", "--preset", "mobile"])
    assert win_set.exit_code == 0
    assert json.loads(win_set.stdout)["bounds"]["width"] == 390


def test_snap_get_shot_eval_and_download(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[dict[str, Any]] = []
    client = _make_mock_client(calls)
    monkeypatch.setattr(cli_mod, "_create_client", lambda: client)

    # snap JSON default + --text compact LLM view
    snap_json_res = runner.invoke(app, ["snap", "--reader"])
    assert snap_json_res.exit_code == 0
    snap_data = json.loads(snap_json_res.stdout)
    assert snap_data["format"] == "markdown"
    assert snap_data["elements"][0]["ref"] == "e1"
    assert "# Example" in snap_data["text"]

    snap_txt_res = runner.invoke(app, ["snap", "--text"])
    assert snap_txt_res.exit_code == 0
    assert '[e1] button "Save"' in snap_txt_res.stdout
    assert "Hello world" in snap_txt_res.stdout

    # get table raw CSV
    csv_res = runner.invoke(app, ["get", "e1", "--table", "--table-format", "csv", "-r"])
    assert csv_res.exit_code == 0
    assert "Name,Price" in csv_res.stdout
    assert "Milk,99" in csv_res.stdout

    # shot saves file and prints metadata JSON
    shot_file = tmp_path / "cap.jpg"
    shot_res = runner.invoke(app, ["shot", str(shot_file), "--target", "viewport"])
    assert shot_res.exit_code == 0
    shot_meta = json.loads(shot_res.stdout)
    assert Path(shot_meta["path"]) == shot_file.resolve()
    assert shot_file.exists() and shot_file.stat().st_size > 0
    assert shot_meta["format"] == "jpeg"
    assert shot_meta["width"] == 120

    # shot --stdout writes raw bytes
    shot_stdout = runner.invoke(app, ["shot", "--format", "png", "--stdout"])
    assert shot_stdout.exit_code == 0
    assert shot_stdout.stdout_bytes.startswith(b"\x89PNG")

    # eval inline, --raw string, --raw JSON array via stdin, --file, undefined
    ev1 = runner.invoke(app, ["eval", "document.title"])
    assert ev1.exit_code == 0
    assert json.loads(ev1.stdout)["result"] == "Example Title"

    ev_raw_str = runner.invoke(app, ["eval", "-r", "document.title"])
    assert ev_raw_str.exit_code == 0
    assert ev_raw_str.stdout.strip() == "Example Title"

    ev_stdin = runner.invoke(app, ["eval", "-r", "-"], input="return_array")
    assert ev_stdin.exit_code == 0
    assert json.loads(ev_stdin.stdout) == [{"name": "A", "price": 10}]

    ev_undef = runner.invoke(app, ["eval", "-r", "return_undef"])
    assert ev_undef.exit_code == 0
    assert ev_undef.stdout == ""
    assert "undefined" in ev_undef.stderr
    assert "return" in ev_undef.stderr

    js_file = tmp_path / "probe.js"
    js_file.write_text("return_array", encoding="utf-8")
    ev_file = runner.invoke(app, ["eval", "--file", str(js_file), "-r"])
    assert ev_file.exit_code == 0
    assert json.loads(ev_file.stdout)[0]["price"] == 10

    # download page markdown
    md_out = tmp_path / "page.md"
    dl = runner.invoke(app, ["download", str(md_out), "--source", "page_markdown", "--reader"])
    assert dl.exit_code == 0
    assert md_out.exists()
    assert "# Example" in md_out.read_text(encoding="utf-8")


def test_interactions_devtools_storage_dialog(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[dict[str, Any]] = []
    client = _make_mock_client(calls)
    monkeypatch.setattr(cli_mod, "_create_client", lambda: client)

    sample = tmp_path / "hello.txt"
    sample.write_text("hi", encoding="utf-8")

    commands: list[tuple[list[str], str | None]] = [
        (["nav", "example.com", "--no-wait"], None),
        (["nav", "--back", "--no-wait"], None),
        (["wait", "--has-text", "Hello", "--min-text", "50", "--load", "--focus"], None),
        (["eval", "--focus", "document.title"], None),
        (["close-tabs", "-w", "101"], None),
        (["click", "e1", "--double", "--mod", "meta"], None),
        (["fill", "e2", "alice@example.com", "--submit"], None),
        (["fill", "--selector", "#q", "search term", "--type"], None),
        (["fill", "e2", "--stdin"], "multiline\ntext"),
        (["fill-form", "-", "--submit-ref", "e9"], '[{"ref":"e2","value":"ok"}]'),
        (["select", "e3", "--value", "Express"], None),
        (["press", "Enter", "--ref", "e2"], None),
        (["scroll", "down", "--amount", "300"], None),
        (["hover", "e4"], None),
        (["check", "e5"], None),
        (["check", "e5", "--off"], None),
        (["drag", "e6", "--dx", "40", "--dy", "0"], None),
        (["upload", str(sample), "--ref", "e7"], None),
        (["devtools", "start", "--max-body", "12000", "--url-filter", "/api/"], None),
        (["devtools", "console", "--level", "error"], None),
        (["devtools", "network", "--url-filter", "api"], None),
        (["devtools", "clear"], None),
        (["devtools", "stop"], None),
        (["storage", "list", "local"], None),
        (["storage", "get", "session", "token"], None),
        (["storage", "set", "cookie", "k", "v"], None),
        (["storage", "remove", "local", "k"], None),
        (["storage", "clear", "session"], None),
        (["dialog", "install", "--mode", "dismiss", "--once"], None),
        (["dialog", "history"], None),
        (["dialog", "clear"], None),
        (["dialog", "restore"], None),
    ]
    for argv, stdin_text in commands:
        res = runner.invoke(app, argv, input=stdin_text)
        assert res.exit_code == 0, f"Failed {argv}: stdout={res.stdout!r} stderr={res.stderr!r}"
        assert json.loads(res.stdout)


def test_semantic_exit_codes_and_structured_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    client = _make_mock_client(calls)
    monkeypatch.setattr(cli_mod, "_create_client", lambda: client)

    # Exit 2: validation errors
    r_nav = runner.invoke(app, ["nav", "--back", "--reload"])
    assert r_nav.exit_code == EXIT_USAGE
    assert json.loads(r_nav.stderr)["error"]["code"] == "invalid_argument"

    r_bad_json = runner.invoke(app, ["fill-form", "not-json"])
    assert r_bad_json.exit_code == EXIT_USAGE
    assert json.loads(r_bad_json.stderr)["error"]["code"] == "invalid_argument"

    # Exit 4: policy / read-only / eval disabled / permission
    monkeypatch.setenv(READ_ONLY_ENV, "true")
    r_ro = runner.invoke(app, ["click", "e1"])
    assert r_ro.exit_code == EXIT_PERMISSION
    assert json.loads(r_ro.stderr)["error"]["code"] == "read_only"
    monkeypatch.delenv(READ_ONLY_ENV)

    monkeypatch.setenv(BLOCKED_DOMAINS_ENV, "example.com")
    r_blk = runner.invoke(app, ["snap"])
    assert r_blk.exit_code == EXIT_PERMISSION
    assert json.loads(r_blk.stderr)["error"]["code"] == "blocked_domain"
    monkeypatch.delenv(BLOCKED_DOMAINS_ENV)

    # Exit 3: not found + --text error format + distinct tab vs ref hints
    async def fail_not_found(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        raise SafariNotFoundError("Element ref 'e99' not found.")

    monkeypatch.setattr(cli_mod, "_create_client", lambda: SafariClient(runner=fail_not_found))
    r_nf = runner.invoke(app, ["click", "e99", "--text"])
    assert r_nf.exit_code == EXIT_NOT_FOUND
    assert "error[not_found]:" in r_nf.stderr
    assert "safari snap --text" in r_nf.stderr

    async def fail_tab_shifted(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        raise SafariNotFoundError("Tab index 3 out of range (1..2) in window 484.")

    monkeypatch.setattr(cli_mod, "_create_client", lambda: SafariClient(runner=fail_tab_shifted))
    r_tab_nf = runner.invoke(app, ["wait", "-w", "484", "-t", "3", "--load"])
    assert r_tab_nf.exit_code == EXIT_NOT_FOUND
    tab_err = json.loads(r_tab_nf.stderr)["error"]
    assert "safari tabs --text" in tab_err["hint"]
    assert "safari snap --text" not in tab_err["hint"]

    # On-demand SAFARI_DEBUG_TIMING=1 logs to stderr without polluting stdout JSON
    monkeypatch.setattr(cli_mod, "_create_client", lambda: _make_mock_client(calls))
    monkeypatch.setenv(DEBUG_TIMING_ENV, "1")
    r_timed = runner.invoke(app, ["eval", "document.title"])
    assert r_timed.exit_code == 0
    assert json.loads(r_timed.stdout)["result"] == "Example Title"
    assert "[safari timing] action=run_js" in r_timed.stderr
    assert "bridge_calls=1 ok=true" in r_timed.stderr
    monkeypatch.delenv(DEBUG_TIMING_ENV)

    # Exit 4: macOS permission denied
    async def fail_perm(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        raise SafariPermissionError("Safari blocked JavaScript from Apple Events.")

    monkeypatch.setattr(cli_mod, "_create_client", lambda: SafariClient(runner=fail_perm))
    r_perm = runner.invoke(app, ["snap"])
    assert r_perm.exit_code == EXIT_PERMISSION
    err_obj = json.loads(r_perm.stderr)["error"]
    assert err_obj["code"] == "permission_denied"
    assert "Allow JavaScript from Apple Events" in err_obj["hint"]

    # Exit 5: timeout
    async def fail_timeout(payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        raise SafariTimeoutError("Timed out after 10.0s waiting for condition.")

    monkeypatch.setattr(cli_mod, "_create_client", lambda: SafariClient(runner=fail_timeout))
    r_to = runner.invoke(app, ["wait", "--load"])
    assert r_to.exit_code == EXIT_TIMEOUT
    assert json.loads(r_to.stderr)["error"]["code"] == "timeout"


def test_skill_lifecycle(tmp_path: Path) -> None:
    skill_dir = tmp_path / "custom-skill"

    st0 = runner.invoke(app, ["skill", "status", "--dir", str(skill_dir)])
    assert st0.exit_code == 0
    assert json.loads(st0.stdout)["targets"][0]["state"] == "not_installed"

    inst = runner.invoke(app, ["skill", "install", "--dir", str(skill_dir)])
    assert inst.exit_code == 0
    assert json.loads(inst.stdout)["results"][0]["action"] == "installed"
    skill_file = skill_dir / "SKILL.md"
    assert skill_file.is_file()

    # Idempotent re-install
    inst2 = runner.invoke(app, ["skill", "install", "--dir", str(skill_dir)])
    assert inst2.exit_code == 0
    assert json.loads(inst2.stdout)["results"][0]["action"] == "unchanged"

    # Protect local edits unless --force
    skill_file.write_text("# modified locally\n", encoding="utf-8")
    blocked = runner.invoke(app, ["skill", "install", "--dir", str(skill_dir)])
    assert blocked.exit_code == EXIT_USAGE

    forced = runner.invoke(app, ["skill", "install", "--dir", str(skill_dir), "--force", "--text"])
    assert forced.exit_code == 0
    assert "installed" in forced.stdout

    printed = runner.invoke(app, ["skill", "print"])
    assert printed.exit_code == 0
    assert "name: safari" in printed.stdout

    uninst = runner.invoke(app, ["skill", "uninstall", "--dir", str(skill_dir)])
    assert uninst.exit_code == 0
    assert json.loads(uninst.stdout)["results"][0]["removed"] is True
    assert not skill_file.exists()


def test_skill_md_commands_and_flags_match_schema() -> None:
    schema_res = runner.invoke(app, ["schema"])
    assert schema_res.exit_code == 0
    schema = json.loads(schema_res.stdout)

    cmd_opts: dict[str, set[str]] = {}
    for entry in schema["commands"]:
        opts: set[str] = set()
        for param in entry["params"]:
            opts.update(param.get("opts") or [])
        cmd_opts[entry["command"]] = opts

    skill_path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "safari_cli"
        / "skills"
        / "safari"
        / "SKILL.md"
    )
    text = skill_path.read_text(encoding="utf-8")

    # Key high-leverage multi-tab / background flags stay documented in SKILL.md
    for required_snippet in (
        "--no-wait",
        "--focus",
        "close-tabs",
        "tabs [-w ID]",
        "-w ID",
    ):
        assert required_snippet in text, f"Missing {required_snippet!r} in SKILL.md"

    # Every `safari <cmd> ...` invocation in SKILL.md must reference valid commands and --flags
    subgroups = {"window", "devtools", "storage", "dialog", "skill"}
    for line in text.splitlines():
        for match in re.finditer(r"`(safari [^`]+)`", line):
            snippet = match.group(1)
            tokens = re.findall(r"--[a-z][a-z0-9-]*|[a-z][a-z0-9-]*", snippet)
            if len(tokens) < 2 or tokens[1] in {"cmd", "status"}:
                continue
            cmd = tokens[1]
            if cmd in subgroups and len(tokens) > 2 and not tokens[2].startswith("-"):
                candidate = f"{cmd} {tokens[2]}"
                if candidate in cmd_opts:
                    cmd = candidate
            if cmd not in cmd_opts:
                continue
            valid_opts = cmd_opts[cmd]
            for flag in re.findall(r"--[a-z][a-z0-9-]*", snippet):
                if flag == "--help":
                    continue
                # Stop checking after pipes or chained commands inside the same backtick span
                after_cmd = snippet.split("&&")[0].split("|")[0].split(",")[0]
                if flag in after_cmd:
                    assert flag in valid_opts, (
                        f"Unknown flag {flag!r} for `safari {cmd}` in SKILL.md: {snippet}"
                    )
