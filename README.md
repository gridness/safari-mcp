# safari-cli

[![PyPI](https://img.shields.io/pypi/v/safari-cli.svg)](https://pypi.org/project/safari-cli/)
[![License: KPLNC-1.0](https://img.shields.io/badge/License-KPLNC--1.0-red.svg)](https://github.com/gridness/kplnc/blob/main/LICENSE)

AI-first CLI for controlling your **live, logged-in macOS Safari** browser via JXA (`osascript`), an injected DOM engine, **Typer**, and **uv**.

```
Agent / Human ──(JSON / --text / stdin)──▶ safari (Typer + Python/uv) ──(JXA + JS)──▶ Live macOS Safari
```

No Xcode, no browser extension signing, no background daemon (`0 MB` idle), zero MCP schema overhead.

## Highlights

- **AI-first contract:** compact JSON on `stdout` by default (pipe directly into `jq`/`python3`), `--text` for compact human/LLM output (`safari snap --text`), `--pretty` for indented JSON, `-r`/`--raw` on `eval` and `get`, stdin `-` for escaping-free JS/JSON payloads, structured JSON errors on `stderr` with semantic exit codes (`2` usage, `3` not found, `4` permission/policy, `5` timeout), and `safari schema` introspection.
- **Bundled Agent Skill:** ships `skills/safari/SKILL.md` inside the wheel — install into Antigravity (`~/.agents/skills`), Claude (`~/.claude/skills`), or Codex (`~/.codex/skills`) via `safari skill install`.
- **Live Safari sessions:** reuses your existing macOS Safari logins and cookies, with ambient `SAFARI_WINDOW_ID` / `SAFARI_TAB_INDEX` targeting for isolated multi-tab agent runs.
- **Full DOM + capture engine:** numbered `e1`/`e2` refs, Reader Markdown, SPA/rich-text-safe `fill` and `fill-form`, `DataTransfer` uploads, async/Promise `eval`, `wait` polling, cropped viewport/element and stitched full-page screenshots with optional Set-of-Mark badges, console/network capture, storage, dialogs, and authenticated downloads.
- **Guardrails by default:** live-reads macOS Screen Time blocked websites plus `SAFARI_*` domain allow/blocklists, read-only mode, and automatic password/OTP/card field masking.

## Install

### Ask your agent

Paste this into Antigravity, Claude Code, Codex, or any coding agent:

> Install the `safari` CLI and its bundled Agent Skill (`uv tool install safari-cli && safari skill install --text`), verify with `safari status --text`, and walk me through enabling Safari's "Allow JavaScript from Apple Events" or macOS Automation permission if needed.

### Manual (`uv`)

Requires macOS with Safari and [`uv`](https://docs.astral.sh/uv/) (`brew install uv`, Python 3.11.5+).

```bash
# 1. Install the CLI (or from main: uv tool install git+https://github.com/gridness/safari-cli)
uv tool install safari-cli

# 2. Install the bundled Agent Skill (~/.agents/skills/safari; or --target claude|codex|all)
safari skill install --text

# 3. Verify CLI, skill, and Safari permissions
safari --version && safari skill status --text && safari status --text
```

> **Agent install notes:** Run steps 1–3 non-interactively. If `safari status --text` reports `Automation: denied` or `Apple Events JS: disabled`, do not retry in a loop — guide the user through the one-time Safari & macOS setup steps below and re-run `safari status --text` after they confirm.

Upgrade later:

```bash
uv tool upgrade safari-cli && safari skill install --text
```

### One-time Safari & macOS setup

1. **Enable Apple Event JS in Safari:**
   - Open Safari → **Settings → Advanced** → enable **Show features for web developers**
   - Menu bar → **Develop → Allow JavaScript from Apple Events**
2. **macOS Automation permission:**
   - Approve the macOS prompt allowing your terminal to control Safari (or manage in **System Settings → Privacy & Security → Automation**).
3. **Optional — Screen Recording permission** *(only needed for `safari shot`)*:
   - Grant permission to your terminal in **System Settings → Privacy & Security → Screen & System Audio Recording**.

## Commands

All page commands accept `-w`/`--window` and `-t`/`--tab` (falling back to `SAFARI_WINDOW_ID` / `SAFARI_TAB_INDEX`), plus `--text` and `--pretty`.

| Command | Purpose |
| :--- | :--- |
| `safari status` | Check Safari state, Automation / Apple Events JS readiness, active guardrails, and installed skill sync |
| `safari tabs [-w ID] [--query Q] [--domain D]` | List open Safari windows & tabs with optional filtering |
| `safari open [URL] [--new-window] [--no-activate]` | Open a tab or window (`--no-activate` keeps it in the background without stealing focus) |
| `safari focus [-w ID] [-t IDX] [--no-front]` | Switch active tab (`--no-front` unthrottles a background tab without raising its window or Safari) |
| `safari close` / `safari close-tabs [--dry-run]` | Close one tab or preview/batch-close tabs by `--query`, `--domain`, or `-w` |
| `safari window [get\|set] [--preset mobile\|tablet\|desktop]` | Inspect or resize/reposition a Safari window |
| `safari nav [URL] [--back\|--forward\|--reload]` | Navigate or trigger history/reload (waits for load by default) |
| `safari wait [--focus] [--has-text S] [--selector CSS] [--min-text N] [--js EXPR] [--load]` | Poll until text, selector, URL, JS predicate, min body text length, or load holds (`--focus` unthrottles silently) |
| `safari snap [-i] [--selector CSS] [--viewport] [--markdown\|--reader]` | Structured JSON snapshot (or compact `[e1]`/`[e2]` + Markdown with `--text`) |
| `safari get [REF] [--selector CSS] [--html] [--table] [-r]` | Inspect element text, attributes, bounds, `outerHTML`, or extract `<table>` to JSON/CSV |
| `safari click [REF] [--double] [--button left\|right\|middle]` | Scroll to and click an element (supports `--mod meta\|ctrl\|alt\|shift`) |
| `safari fill [REF] VALUE [--type] [--submit] [--stdin]` | SPA & rich-text-safe fill (ProseMirror/Lexical/Slate) or char-by-char `--type` |
| `safari fill-form [- \| --file PATH] [--submit-ref REF]` | Batch fill/type/select/check multiple form fields in one round trip |
| `safari select \| press \| scroll \| hover \| check \| drag` | Direct interaction verbs (dropdowns, keys, scrolling, hover, checkboxes, sliders/drag) |
| `safari upload PATH... [--ref REF] [--dropzone]` | Upload local file(s) via `DataTransfer` without opening an OS file picker |
| `safari shot [OUT] [--target viewport\|element\|full_page] [--annotate]` | Capture screenshot to file (returns `{path, width, height, bytes}`) or `--stdout` |
| `safari eval [CODE \| - \| --file PATH] [--focus] [--await] [-r]` | Run sync or async/Promise JS (CSP-safe; `--focus` unthrottles silently; `-r` prints bare result for `jq`) |
| `safari devtools start [--max-body N] [--url-filter S] \| stop \| console \| network \| clear` | Capture `console.*`, uncaught errors, `fetch`/`XHR` (configurable body cap & URL filter), and `Performance` timings |
| `safari storage list\|get\|set\|remove\|clear local\|session\|cookie` | Inspect or edit `localStorage`, `sessionStorage`, and non-HttpOnly cookies |
| `safari dialog install\|history\|clear\|restore` | Stub `alert`/`confirm`/`prompt` so native Safari sheets don't hang JS |
| `safari download PATH [--url URL] [--source url\|page_markdown\|...]` | Fetch auth-gated URL with Safari cookies or export current page to disk |
| `safari skill status\|install\|uninstall\|print` | Manage the bundled `SKILL.md` across agent homes |
| `safari schema [--command NAME]` | Emit machine-readable CLI command & parameter schema plus exit codes |

## Exit Codes

| Code | Meaning |
| :--- | :--- |
| `0` | Success |
| `1` | General Safari, JXA, or JavaScript execution error |
| `2` | Invalid arguments or validation error (fix flags; do not retry) |
| `3` | Window, tab, element ref, selector, or file not found (refresh with `tabs`/`snap`) |
| `4` | Blocked by macOS permission, Screen Time, domain policy, or read-only mode |
| `5` | Timed out waiting for Safari, page load, condition, or async JS |

## Guardrails (Environment Variables)

- **macOS Screen Time (enabled by default):** live-reads blocked websites from `/Library/Managed Preferences/<user>/com.apple.familycontrols.contentfilter.plist` (`filterDenyList` / `filterBlacklist`) with zero extra permissions. Whole-domain entries block subdomains too; path-specific entries (`host/path`) match only that path prefix. Set `SAFARI_RESPECT_SCREEN_TIME=false` to disable.
- **`SAFARI_BLOCKED_DOMAINS`**: additional comma/space-separated domains (merged with Screen Time rules, matches subdomains too, e.g. `chase.com` blocks `secure.chase.com`).
- **`SAFARI_ALLOWED_DOMAINS`**: optional allowlist mode (comma/space-separated domains). When set, only matching domains (and `about:blank`) are accessible; blocklist & Screen Time rules still take precedence.
- **`SAFARI_READ_ONLY`**: set to `true` (`1`, `yes`, `on`) to disable all browser/page mutations (`open`, `focus`, `close`, `close-tabs`, `nav`, `click`, `fill`, `fill-form`, `select`, `press`, `scroll`, `hover`, `check`, `drag`, `upload`, `eval`, `window set`, and storage/devtools/dialog writes).
- **`SAFARI_REDACT_BLOCKED_TABS`**: set to `true` to replace blocked tab titles/URLs with `[Blocked]` in `tabs`, `focus`, `close`, and `close-tabs` output.
- **`SAFARI_ALLOW_EVAL_JS`**: set to `false` (`0`, `no`, `off`) to disable `eval` and `wait --js`.
- **`SAFARI_MAX_UPLOAD_MB`** / **`SAFARI_MAX_DOWNLOAD_MB`**: transfer size limits (defaults: `25` MB upload, `50` MB download).
- **`SAFARI_WINDOW_ID`** / **`SAFARI_TAB_INDEX`**: optional ambient default window and tab index when `-w` / `-t` flags are omitted.
- **`SAFARI_DEBUG_TIMING`**: set to `1` (`true`) to log per-bridge-call `osascript` timing and totals to `stderr` without affecting `stdout` JSON.
- Sensitive fields (`<input type="password">`, `autocomplete="cc-number"`/`cc-csc`/`one-time-code`, and common CVV/SSN/OTP/token field names) are automatically masked as `••••` in `snap`, `fill`, `fill-form`, and `get`.

> **Security note:** Environment-variable guardrails protect against accidental agent navigation/mutations in your shell environment, whereas an unrestricted shell agent could override env vars. macOS Screen Time rules live outside env vars in `/Library/Managed Preferences`.

## Known Safari / JXA Limits

- Cannot inspect or act inside **cross-origin iframes** (e.g. Stripe card inputs, embedded OAuth frames); `snap` lists them explicitly.
- Cannot drive native OS sheets (Touch ID, Keychain, or already-open native alert sheets — install `safari dialog install` beforehand; use `safari upload` to bypass file pickers).
- `devtools` network/console hooks are page-scoped and reset on full-page navigation (retroactive `Performance` resource timings always work without prior setup).
- Rare widgets requiring hardware `isTrusted: true` clicks may ignore synthetic JS click events.

## Development

```bash
just sync
just install-hooks  # enable .githooks/pre-commit
just check          # JS syntax, lockfile, ruff lint/format, ty typecheck, pytest
just fmt            # format with ruff
just build          # build wheel & sdist
```

## License

Licensed under the [King Public License No Claude Version 1.0 (`KPLNC-1.0`)](https://github.com/gridness/safari-cli/blob/main/LICENSE).
