# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""Security policy helpers: domain blocklist, macOS Screen Time, and eval_js controls."""

from __future__ import annotations

import getpass
import os
import plistlib
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

BLOCKED_DOMAINS_ENV = "SAFARI_MCP_BLOCKED_DOMAINS"
ALLOW_EVAL_JS_ENV = "SAFARI_MCP_ALLOW_EVAL_JS"
RESPECT_SCREEN_TIME_ENV = "SAFARI_MCP_RESPECT_SCREEN_TIME"
SCREEN_TIME_PLIST_ENV = "SAFARI_MCP_SCREEN_TIME_PLIST"

_FALSY_VALUES = frozenset({"0", "false", "no", "off"})

# Cache keyed by resolved plist path -> ((mtime_ns, size), parsed rules)
_PLIST_CACHE: dict[Path, tuple[tuple[int, int], tuple[BlockRule, ...]]] = {}


@dataclass(frozen=True, slots=True)
class BlockRule:
    """A normalized URL blocking rule matching a host (and optional path prefix)."""

    host: str
    path_prefix: str = ""
    source: str = "env"

    @property
    def display(self) -> str:
        return f"{self.host}{self.path_prefix}" if self.path_prefix else self.host

    def matches(self, url: str) -> bool:
        if not url or not self.host:
            return False
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").lower().rstrip(".")
        if not hostname:
            return False
        if hostname != self.host and not hostname.endswith(f".{self.host}"):
            return False
        if not self.path_prefix:
            return True
        url_path = (parsed.path or "/").lower()
        return url_path == self.path_prefix or url_path.startswith(f"{self.path_prefix}/")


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


def parse_block_rule(
    raw: str,
    *,
    source: str = "env",
    preserve_path: bool = False,
) -> BlockRule | None:
    """Parse a domain or URL entry into a BlockRule."""
    value = raw.strip()
    if not value:
        return None

    host = normalize_domain(value)
    if not host:
        return None

    path_prefix = ""
    if preserve_path:
        candidate = value if "://" in value else f"https://{value}"
        parsed = urlparse(candidate)
        cleaned_path = parsed.path.rstrip("/").lower()
        if cleaned_path and cleaned_path != "/":
            path_prefix = cleaned_path if cleaned_path.startswith("/") else f"/{cleaned_path}"

    return BlockRule(host=host, path_prefix=path_prefix, source=source)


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


def is_screen_time_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Return True unless SAFARI_MCP_RESPECT_SCREEN_TIME is explicitly disabled."""
    source = os.environ if env is None else env
    raw = source.get(RESPECT_SCREEN_TIME_ENV, "true").strip().lower()
    return raw not in _FALSY_VALUES


def _default_screen_time_plist_paths(env: Mapping[str, str] | None = None) -> tuple[Path, ...]:
    source = os.environ if env is None else env
    override = source.get(SCREEN_TIME_PLIST_ENV, "").strip()
    if override:
        return (Path(override).expanduser(),)
    if sys.platform != "darwin":
        return ()
    try:
        username = getpass.getuser()
    except Exception:
        username = source.get("USER", "")
    paths: list[Path] = []
    if username:
        paths.append(
            Path("/Library/Managed Preferences")
            / username
            / "com.apple.familycontrols.contentfilter.plist"
        )
    paths.append(Path("/Library/Managed Preferences/com.apple.familycontrols.contentfilter.plist"))
    return tuple(paths)


def load_screen_time_rules(
    plist_paths: Iterable[Path] | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> tuple[BlockRule, ...]:
    """Load blocked website rules live from macOS Screen Time Managed Preferences."""
    if plist_paths is None and not is_screen_time_enabled(env):
        return ()

    candidates = (
        tuple(plist_paths) if plist_paths is not None else _default_screen_time_plist_paths(env)
    )
    rules: list[BlockRule] = []
    seen: set[tuple[str, str]] = set()

    for path in candidates:
        try:
            st = path.stat()
        except OSError:
            continue

        sig = (st.st_mtime_ns, st.st_size)
        cached = _PLIST_CACHE.get(path)
        if cached is not None and cached[0] == sig:
            parsed_rules = cached[1]
        else:
            try:
                data = plistlib.loads(path.read_bytes())
            except (OSError, plistlib.InvalidFileException, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            extracted: list[BlockRule] = []
            for key in ("filterDenyList", "filterBlacklist"):
                entries = data.get(key)
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if not isinstance(entry, str):
                        continue
                    rule = parse_block_rule(entry, source="screen_time", preserve_path=True)
                    if rule is not None:
                        extracted.append(rule)
            parsed_rules = tuple(extracted)
            _PLIST_CACHE[path] = (sig, parsed_rules)

        for rule in parsed_rules:
            dedup_key = (rule.host, rule.path_prefix)
            if dedup_key not in seen:
                seen.add(dedup_key)
                rules.append(rule)

    return tuple(rules)


def get_block_rules(env: Mapping[str, str] | None = None) -> tuple[BlockRule, ...]:
    """Return merged block rules from SAFARI_MCP_BLOCKED_DOMAINS and macOS Screen Time."""
    rules: list[BlockRule] = []
    seen: set[tuple[str, str]] = set()

    for domain in get_blocked_domains(env):
        key = (domain, "")
        if key not in seen:
            seen.add(key)
            rules.append(BlockRule(host=domain, path_prefix="", source="env"))

    for rule in load_screen_time_rules(env=env):
        key = (rule.host, rule.path_prefix)
        if key not in seen:
            seen.add(key)
            rules.append(rule)

    return tuple(rules)


def match_block_rule(
    url: str,
    rules: Iterable[BlockRule] | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> BlockRule | None:
    """Return the first matching BlockRule for URL, or None."""
    if not url:
        return None
    active_rules = tuple(get_block_rules(env) if rules is None else rules)
    for rule in active_rules:
        if rule.matches(url):
            return rule
    return None


def match_blocked_domain(
    url: str,
    blocked_domains: Iterable[str] | None = None,
) -> str | None:
    """Return the matching blocked rule string if URL is blocked, else None."""
    if not url:
        return None
    if blocked_domains is not None:
        rules = tuple(
            rule
            for raw in blocked_domains
            if (rule := parse_block_rule(raw, source="env", preserve_path=False)) is not None
        )
        matched = match_block_rule(url, rules)
        return matched.display if matched else None
    matched = match_block_rule(url)
    return matched.display if matched else None


def is_eval_js_allowed(env: Mapping[str, str] | None = None) -> bool:
    """Return False when SAFARI_MCP_ALLOW_EVAL_JS is explicitly disabled."""
    source = os.environ if env is None else env
    raw = source.get(ALLOW_EVAL_JS_ENV, "true").strip().lower()
    return raw not in _FALSY_VALUES
