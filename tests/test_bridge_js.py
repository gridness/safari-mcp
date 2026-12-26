# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""Behavioral Node.js tests exercising the real bridge.js JXA bridge logic."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BRIDGE_JS_PATH = ROOT / "src" / "safari_cli" / "bridge.js"
HARNESS_JS_PATH = ROOT / "tests" / "bridge_harness.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="node binary not available")
def test_bridge_js_in_node() -> None:
    proc = subprocess.run(
        ["node", str(HARNESS_JS_PATH), str(BRIDGE_JS_PATH)],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, (
        f"Node bridge harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload == {"ok": True, "tests": 14}
