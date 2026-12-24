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
| `tabs` | List open Safari windows & tabs (`window_id`, `tab_index`, title, URL, active, blocked) |
| `open_tab` | Open a new tab or window at a URL |
| `focus_tab` | Switch to a tab and optionally bring Safari to the foreground |
| `close_tab` | Close a tab |
| `navigate` | Go to a URL or trigger `back` / `forward` / `reload` (with optional load wait) |
| `snapshot` | Return compact page text + numbered interactive elements (`e1`, `e2`, ...) |
| `click` | Scroll to and click an element by snapshot `ref` or CSS `selector` |
| `fill` | SPA-safe (React/Vue/Next.js) fill for inputs, textareas, and `contenteditable` (+ optional submit) |
| `interact` | `select` dropdown option, `press_key`, `hover`, `scroll`, `check` / `uncheck` |
| `wait` | Wait for text, text disappearance, visible selector, or `readyState == "complete"` |
| `screenshot` | Capture a Safari window via `screencapture`, downscaled via Pillow |
| `eval_js` | Run synchronous JS expression or function body in a tab (CSP-safe) |

## Guardrails (Environment Variables)

- **macOS Screen Time (enabled by default):** live-reads blocked websites from `/Library/Managed Preferences/<user>/com.apple.familycontrols.contentfilter.plist` (`filterDenyList` / `filterBlacklist`) with zero extra permissions. Whole-domain entries block subdomains too; path-specific entries (`host/path`) match only that path prefix. Set `SAFARI_MCP_RESPECT_SCREEN_TIME=false` to disable.
- **`SAFARI_MCP_BLOCKED_DOMAINS`**: additional comma/space-separated domains (merged with Screen Time rules, matches subdomains too, e.g. `chase.com` blocks `secure.chase.com`). Refuses opening, navigating, reading, clicking, screenshotting, or evaluating JS on matching URLs.
- **`SAFARI_MCP_ALLOW_EVAL_JS`**: set to `false` (`0`, `no`, `off`) to disable `eval_js`.
- Password inputs (`<input type="password">`) are always masked as `••••` in `snapshot` and `fill` responses.

## Known Safari / JXA Limits

- Cannot inspect or act inside **cross-origin iframes** (e.g. Stripe card inputs, embedded OAuth frames); `snapshot` lists them explicitly.
- Cannot drive native OS sheets (file upload pickers, Touch ID, Keychain dialogs).
- No passive network interception or console log streaming.
- Rare widgets requiring hardware `isTrusted: true` clicks may ignore synthetic JS click events.

## Development

```bash
just check   # ruff lint + pytest
just fmt     # format with ruff
just build   # build wheel & sdist
```

## License

Licensed under the [King Public License No Claude Version 1.0 (`KPLNC-1.0`)](LICENSE).
