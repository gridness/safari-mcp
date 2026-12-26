# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""Unit tests for domain allow/blocklist, Screen Time, read-only, and eval_js policy."""

from __future__ import annotations

import os
import plistlib
from pathlib import Path

from safari_cli.policy import (
    ALLOW_EVAL_JS_ENV,
    ALLOWED_DOMAINS_ENV,
    BLOCKED_DOMAINS_ENV,
    MAX_DOWNLOAD_MB_ENV,
    MAX_UPLOAD_MB_ENV,
    READ_ONLY_ENV,
    REDACT_BLOCKED_TABS_ENV,
    RESPECT_SCREEN_TIME_ENV,
    SCREEN_TIME_PLIST_ENV,
    BlockRule,
    check_url_restriction,
    get_allowed_domains,
    get_block_rules,
    get_blocked_domains,
    get_max_download_bytes,
    get_max_upload_bytes,
    is_eval_js_allowed,
    is_read_only,
    is_screen_time_enabled,
    is_url_blocked_by_allowlist,
    load_screen_time_rules,
    match_block_rule,
    match_blocked_domain,
    normalize_domain,
    parse_block_rule,
    should_redact_blocked_tabs,
)


def test_normalize_domain() -> None:
    assert normalize_domain("Chase.com") == "chase.com"
    assert normalize_domain("*.bank.example.com") == "bank.example.com"
    assert normalize_domain("https://Secure.PayPal.com:443/login") == "secure.paypal.com"
    assert normalize_domain("  .example.org.  ") == "example.org"
    assert normalize_domain("") == ""


def test_parse_block_rule_with_and_without_path() -> None:
    domain_rule = parse_block_rule("https://Example.COM/", source="screen_time", preserve_path=True)
    assert domain_rule == BlockRule(host="example.com", path_prefix="", source="screen_time")

    path_rule = parse_block_rule(
        "https://chat.example.org/channels/blocked/",
        source="screen_time",
        preserve_path=True,
    )
    assert path_rule == BlockRule(
        host="chat.example.org",
        path_prefix="/channels/blocked",
        source="screen_time",
    )


def test_block_rule_path_matching_is_segment_safe() -> None:
    rule = BlockRule(host="example.org", path_prefix="/channels/blocked", source="screen_time")
    assert rule.matches("https://example.org/channels/blocked") is True
    assert rule.matches("https://example.org/channels/blocked/") is True
    assert rule.matches("https://example.org/channels/blocked/post/1") is True
    assert rule.matches("https://sub.example.org/CHANNELS/BLOCKED/1") is True
    # Segment boundary: must not match siblings or root
    assert rule.matches("https://example.org/channels/blocked2") is False
    assert rule.matches("https://example.org/channels/allowed") is False
    assert rule.matches("https://example.org/") is False


def test_get_blocked_domains_parsing() -> None:
    env = {
        BLOCKED_DOMAINS_ENV: "chase.com, *.paypal.com; https://mail.proton.me/u/0  chase.com",
    }
    assert get_blocked_domains(env) == ("chase.com", "paypal.com", "mail.proton.me")


def test_match_blocked_domain() -> None:
    rules = ("chase.com", "1password.com")
    assert match_blocked_domain("https://chase.com/dashboard", rules) == "chase.com"
    assert match_blocked_domain("https://secure.chase.com/login", rules) == "chase.com"
    assert match_blocked_domain("https://not-chase.com/", rules) is None
    assert match_blocked_domain("https://example.com/?next=chase.com", rules) is None
    assert match_blocked_domain("about:blank", rules) is None
    assert match_blocked_domain("", rules) is None


def test_load_screen_time_rules_and_live_reload(tmp_path: Path) -> None:
    plist_file = tmp_path / "com.apple.familycontrols.contentfilter.plist"
    plist_file.write_bytes(
        plistlib.dumps(
            {
                "filterDenyList": [
                    "https://blocked-site.example",
                    "https://social.example/restricted/",
                ],
                "filterBlacklist": [
                    "https://legacy-only.example",
                ],
            },
            fmt=plistlib.FMT_BINARY,
        )
    )

    env = {SCREEN_TIME_PLIST_ENV: str(plist_file)}
    rules = load_screen_time_rules(env=env)
    assert [(r.host, r.path_prefix, r.source) for r in rules] == [
        ("blocked-site.example", "", "screen_time"),
        ("social.example", "/restricted", "screen_time"),
        ("legacy-only.example", "", "screen_time"),
    ]

    # Updating the plist invalidates the mtime/size cache and reloads live.
    plist_file.write_bytes(
        plistlib.dumps(
            {"filterDenyList": ["https://updated.example"]},
            fmt=plistlib.FMT_XML,
        )
    )
    st = plist_file.stat()
    os.utime(plist_file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

    updated = load_screen_time_rules(env=env)
    assert [(r.host, r.path_prefix) for r in updated] == [("updated.example", "")]


def test_screen_time_toggle_and_merge(tmp_path: Path) -> None:
    plist_file = tmp_path / "contentfilter.plist"
    plist_file.write_bytes(
        plistlib.dumps({"filterDenyList": ["https://blocked.example/sub", "https://dup.example"]})
    )

    env_enabled = {
        BLOCKED_DOMAINS_ENV: "dup.example,bank.example",
        SCREEN_TIME_PLIST_ENV: str(plist_file),
    }
    merged = get_block_rules(env_enabled)
    assert [(r.host, r.path_prefix, r.source) for r in merged] == [
        ("dup.example", "", "env"),
        ("bank.example", "", "env"),
        ("blocked.example", "/sub", "screen_time"),
    ]
    assert match_block_rule("https://blocked.example/sub/item", env=env_enabled) is not None
    assert match_block_rule("https://blocked.example/public", env=env_enabled) is None

    env_disabled = {
        **env_enabled,
        RESPECT_SCREEN_TIME_ENV: "false",
    }
    assert is_screen_time_enabled(env_disabled) is False
    assert match_block_rule("https://blocked.example/sub/item", env=env_disabled) is None
    assert match_block_rule("https://bank.example/", env=env_disabled) is not None


def test_missing_or_corrupt_screen_time_plist_is_ignored(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.plist"
    assert load_screen_time_rules([missing]) == ()

    corrupt = tmp_path / "corrupt.plist"
    corrupt.write_bytes(b"not a plist")
    assert load_screen_time_rules([corrupt]) == ()


def test_eval_js_policy() -> None:
    assert is_eval_js_allowed({}) is True
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "true"}) is True
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "1"}) is True
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "false"}) is False
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "0"}) is False
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "off"}) is False
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "NO"}) is False


def test_allowlist_and_blocklist_precedence() -> None:
    env = {
        ALLOWED_DOMAINS_ENV: "docs.python.org, *.example.com",
        BLOCKED_DOMAINS_ENV: "secret.example.com",
        RESPECT_SCREEN_TIME_ENV: "false",
    }
    assert get_allowed_domains(env) == ("docs.python.org", "example.com")
    assert is_url_blocked_by_allowlist("https://docs.python.org/3/", env=env) is False
    assert is_url_blocked_by_allowlist("https://app.example.com/", env=env) is False
    assert is_url_blocked_by_allowlist("about:blank", env=env) is False
    assert is_url_blocked_by_allowlist("https://evil.org/", env=env) is True
    assert is_url_blocked_by_allowlist("file:///etc/passwd", env=env) is True

    # Blocklist takes precedence over allowlist
    assert check_url_restriction("https://secret.example.com/vault", env=env) == (
        "env",
        "secret.example.com",
    )
    assert check_url_restriction("https://evil.org/", env=env) == (
        "allowlist",
        "docs.python.org, example.com",
    )
    assert check_url_restriction("https://app.example.com/", env=env) is None


def test_read_only_redact_and_size_limits() -> None:
    assert is_read_only({}) is False
    assert is_read_only({READ_ONLY_ENV: "true"}) is True
    assert is_read_only({READ_ONLY_ENV: "1"}) is True
    assert is_read_only({READ_ONLY_ENV: "false"}) is False

    assert should_redact_blocked_tabs({}) is False
    assert should_redact_blocked_tabs({REDACT_BLOCKED_TABS_ENV: "yes"}) is True

    assert get_max_upload_bytes({}) == 25 * 1024 * 1024
    assert get_max_upload_bytes({MAX_UPLOAD_MB_ENV: "5"}) == 5 * 1024 * 1024
    assert get_max_upload_bytes({MAX_UPLOAD_MB_ENV: "999"}) == 100 * 1024 * 1024
    assert get_max_upload_bytes({MAX_UPLOAD_MB_ENV: "invalid"}) == 25 * 1024 * 1024

    assert get_max_download_bytes({}) == 50 * 1024 * 1024
    assert get_max_download_bytes({MAX_DOWNLOAD_MB_ENV: "10"}) == 10 * 1024 * 1024
    assert get_max_download_bytes({MAX_DOWNLOAD_MB_ENV: "500"}) == 200 * 1024 * 1024
