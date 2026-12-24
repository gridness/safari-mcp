# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""Unit tests for domain blocklist and eval_js policy."""

from safari_mcp.policy import (
    ALLOW_EVAL_JS_ENV,
    BLOCKED_DOMAINS_ENV,
    get_blocked_domains,
    is_eval_js_allowed,
    match_blocked_domain,
    normalize_domain,
)


def test_normalize_domain() -> None:
    assert normalize_domain("Chase.com") == "chase.com"
    assert normalize_domain("*.bank.example.com") == "bank.example.com"
    assert normalize_domain("https://Secure.PayPal.com:443/login") == "secure.paypal.com"
    assert normalize_domain("  .example.org.  ") == "example.org"
    assert normalize_domain("") == ""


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


def test_eval_js_policy() -> None:
    assert is_eval_js_allowed({}) is True
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "true"}) is True
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "1"}) is True
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "false"}) is False
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "0"}) is False
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "off"}) is False
    assert is_eval_js_allowed({ALLOW_EVAL_JS_ENV: "NO"}) is False
