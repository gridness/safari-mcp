# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""Security policy helpers: domain blocklist and eval_js controls."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from urllib.parse import urlparse

BLOCKED_DOMAINS_ENV = "SAFARI_MCP_BLOCKED_DOMAINS"
ALLOW_EVAL_JS_ENV = "SAFARI_MCP_ALLOW_EVAL_JS"

_FALSY_VALUES = frozenset({"0", "false", "no", "off"})


def normalize_domain(raw: str) -> str:
    """Normalize a domain pattern (strip scheme, wildcards, paths, ports)."""
    value = raw.strip().lower()
    if not value:
        return ""
    if "://" in value:
        host = urlparse(value).hostname or ""
    else:
        host = value.split("/", 1)[0]
        if ":" in host and not host.startswith("["):
            host = host.split(":", 1)[0]
    if host.startswith("*."):
        host = host[2:]
    return host.strip(".")


def get_blocked_domains(env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Read blocked domain rules from SAFARI_MCP_BLOCKED_DOMAINS."""
    source = os.environ if env is None else env
    raw = source.get(BLOCKED_DOMAINS_ENV, "")
    if not raw.strip():
        return ()
    seen: list[str] = []
    for token in re.split(r"[,;\s]+", raw.strip()):
        domain = normalize_domain(token)
        if domain and domain not in seen:
            seen.append(domain)
    return tuple(seen)


def match_blocked_domain(
    url: str,
    blocked_domains: Iterable[str] | None = None,
) -> str | None:
    """Return the matching blocked domain rule if URL is blocked, else None."""
    if not url:
        return None
    rules = tuple(get_blocked_domains() if blocked_domains is None else blocked_domains)
    if not rules:
        return None
    hostname = (urlparse(url).hostname or "").lower().rstrip(".")
    if not hostname:
        return None
    for rule in rules:
        normalized = normalize_domain(rule)
        if not normalized:
            continue
        if hostname == normalized or hostname.endswith(f".{normalized}"):
            return normalized
    return None


def is_eval_js_allowed(env: Mapping[str, str] | None = None) -> bool:
    """Return False when SAFARI_MCP_ALLOW_EVAL_JS is explicitly disabled."""
    source = os.environ if env is None else env
    raw = source.get(ALLOW_EVAL_JS_ENV, "true").strip().lower()
    return raw not in _FALSY_VALUES
