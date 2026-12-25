# safari-mcp

[![License: KPLNC-1.0](https://img.shields.io/badge/License-KPLNC--1.0-red.svg)](https://github.com/gridness/kplnc/blob/main/LICENSE)

MCP server for controlling your **live, logged-in macOS Safari** browser via JXA (`osascript`), injected DOM helpers, and [FastMCP](https://github.com/jlowin/fastmcp).

```
Agent ──(MCP stdio)──▶ safari-mcp (FastMCP + Python/uv) ──(JXA + JS)──▶ Live macOS Safari
```

No Xcode, no browser extension signing, no background daemon (`0 MB` idle).

## Requirements

- macOS with Safari
- [`uv`](https://docs.astral.sh/uv/) (Python 3.11+, tested on Python 3.15)

### One-time Safari & macOS setup

1. **Enable Apple Event JS in Safari:**
   - Open Safari → **Settings → Advanced** → enable **Show features for web developers**
   - Menu bar → **Develop → Allow JavaScript from Apple Events**
2. **macOS Automation permission:**
   - Approve the macOS prompt allowing your terminal / MCP host to control Safari (or manage in **System Settings → Privacy & Security → Automation**).
3. **Optional — Screen Recording permission** *(only needed for `screenshot`)*:
   - Grant permission to your terminal / MCP host in **System Settings → Privacy & Security → Screen & System Audio Recording**.

## Install & Run

```bash
git clone https://github.com/gridness/safari-mcp.git
cd safari-mcp
uv sync
```

Run directly over stdio:

```bash
uv run safari-mcp
```

### Example MCP Client Config

```json
{
  "mcpServers": {
    "safari": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/safari-mcp", "safari-mcp"],
      "env": {
        "SAFARI_MCP_BLOCKED_DOMAINS": "chase.com,paypal.com,1password.com"
      }
    }
  }
}
```

## Tools

| Tool | Purpose |
| --- | --- |
| `tabs` | List open Safari windows & tabs with optional `query` / `domain` filtering |
| `open_tab` | Open a new tab or window at a URL |
| `focus_tab` | Switch to a tab and optionally bring Safari to the foreground |
| `close_tab` | Close a single tab |
| `close_tabs` | Batch-close tabs matching `query`, `domain`, and/or `window_id` |
| `window` | Get or set Safari window bounds (`x`, `y`, `width`, `height`, or `mobile`/`tablet`/`desktop` presets) |
| `navigate` | Go to a URL or trigger `back` / `forward` / `reload` (with optional load wait) |
| `snapshot` | Compact page text or clean Markdown (`format="markdown"`, `reader_mode=True`) + numbered refs (`e1`, `e2`, ...) with `selector`, `viewport_only`, and `query` filters |
| `get_element` | Inspect element text, attributes, bounding box, `outerHTML`, or extract `<table>` to JSON/CSV |
| `click` | Scroll to and click an element (`left` / `right` / `middle`, `double_click`, and modifier keys) |
| `fill` | SPA & rich-text-safe fill (ProseMirror/Lexical/Slate/range/date) + char-by-char `mode="type"` for autocompletes |
| `fill_form` | Batch fill/type/select/check/uncheck multiple form fields in a single round trip |
| `interact` | `select` (single or `<select multiple>`), `press_key`, `hover`, `scroll`, `check` / `uncheck`, `drag` (target or delta/slider) |
| `upload_file` | Upload local file(s) to `<input type="file">` or dropzones via `DataTransfer` (no OS picker) |
| `wait` | Wait for `text`, `text_gone`, `selector`, `selector_gone`, `url_contains`, `url_changed`, `js_condition`, or `load` |
| `screenshot` | Capture `window`, `viewport`, `element`, or stitched `full_page` (any `tab_index`, optional Set-of-Mark `annotate=True`) |
| `eval_js` | Run synchronous or async/Promise (`await_promise=True`) JavaScript in a tab (CSP-safe) |
| `devtools` | Opt-in capture of `console.*`, uncaught errors, `fetch`/`XHR`, plus retroactive `Performance` resource entries |
| `storage` | List, get, set, remove, or clear `localStorage`, `sessionStorage`, and non-HttpOnly cookies |
| `dialog` | Stub `alert`/`confirm`/`prompt` to prevent native Safari sheets from blocking JS, and read dialog history |
| `download` | Fetch an authenticated URL via live Safari session cookies or export the current page (`html`/`markdown`/`text`) to disk |

## Guardrails (Environment Variables)

- **macOS Screen Time (enabled by default):** live-reads blocked websites from `/Library/Managed Preferences/<user>/com.apple.familycontrols.contentfilter.plist` (`filterDenyList` / `filterBlacklist`) with zero extra permissions. Whole-domain entries block subdomains too; path-specific entries (`host/path`) match only that path prefix. Set `SAFARI_MCP_RESPECT_SCREEN_TIME=false` to disable.
- **`SAFARI_MCP_BLOCKED_DOMAINS`**: additional comma/space-separated domains (merged with Screen Time rules, matches subdomains too, e.g. `chase.com` blocks `secure.chase.com`). Refuses opening, navigating, reading, clicking, screenshotting, downloading, or evaluating JS on matching URLs.
- **`SAFARI_MCP_ALLOWED_DOMAINS`**: optional allowlist mode (comma/space-separated domains). When set, only matching domains (and `about:blank`) are accessible; blocklist & Screen Time rules still take precedence.
- **`SAFARI_MCP_READ_ONLY`**: set to `true` (`1`, `yes`, `on`) to disable all browser/page mutations (`open_tab`, `close_tab`, `close_tabs`, `navigate`, `click`, `fill`, `fill_form`, `interact`, `upload_file`, `eval_js`, window resize, storage/devtools/dialog writes).
- **`SAFARI_MCP_REDACT_BLOCKED_TABS`**: set to `true` to replace blocked tab titles/URLs with `[Blocked]` in `tabs` output.
- **`SAFARI_MCP_ALLOW_EVAL_JS`**: set to `false` (`0`, `no`, `off`) to disable `eval_js` and `wait(js_condition=...)`.
- **`SAFARI_MCP_MAX_UPLOAD_MB`** / **`SAFARI_MCP_MAX_DOWNLOAD_MB`**: transfer size limits (defaults: `25` MB upload, `50` MB download).
- Sensitive fields (`<input type="password">`, `autocomplete="cc-number"`/`cc-csc`/`one-time-code`, and common CVV/SSN/OTP/token field names) are automatically masked as `••••` in `snapshot`, `fill`, `fill_form`, and `get_element`.

## Known Safari / JXA Limits

- Cannot inspect or act inside **cross-origin iframes** (e.g. Stripe card inputs, embedded OAuth frames); `snapshot` lists them explicitly.
- Cannot drive native OS sheets (Touch ID, Keychain, or already-open native alert sheets — install `dialog` stubs beforehand; use `upload_file` to bypass file pickers).
- `devtools` network/console hooks are page-scoped and reset on full-page navigation (retroactive `Performance` resource timings always work without prior setup).
- Rare widgets requiring hardware `isTrusted: true` clicks may ignore synthetic JS click events.

## Development

```bash
just check   # ruff lint + pytest
just fmt     # format with ruff
just build   # build wheel & sdist
```

## License

Licensed under the [King Public License No Claude Version 1.0 (`KPLNC-1.0`)](LICENSE).
