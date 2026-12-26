---
name: safari
description: Control live, logged-in macOS Safari via `safari` CLI: manage tabs, read DOM snapshots or Reader Markdown, automate forms/uploads, wait for SPAs, run JS, capture screenshots, inspect devtools/storage/dialogs, or download auth-gated URLs.
compatibility: macOS with Safari and the `safari` CLI installed (`uv tool install safari-cli`).
metadata:
  version: "0.2.2" # x-release-please-version
---

# safari CLI

AI-first CLI for controlling live, logged-in macOS Safari via JXA (`osascript`) and an injected DOM engine. Shares the user's real Safari sessions and respects macOS Screen Time plus `SAFARI_*` guardrails.

## Contract

- **Output:** compact JSON on `stdout` by default (pipe directly into `jq`/`python3`). Use `--text` for compact human/LLM text (`snap --text`, `tabs --text`), `--pretty` for indented JSON, and `-r`/`--raw` on `eval` and `get` for bare values without an envelope.
- **Errors:** structured JSON on `stderr` with semantic exit codes: `2` usage/validation (fix flags), `3` not found (re-run `tabs` or `snap` for fresh refs), `4` permission or policy blocked (stop and ask user), `5` timeout (focus tab or retry).
- **Targeting:** pass `-w ID` / `-t INDEX` on any page command, or export `SAFARI_WINDOW_ID` / `SAFARI_TAB_INDEX` for multi-command chains in one window.
- **Discovery:** run `safari <cmd> --help` for full flags or `safari schema [--command NAME]` for machine-readable command definitions.

## Routing

| Goal | Command |
| :--- | :--- |
| List open windows and tabs (optional filter) | `safari tabs [-w ID] [--query Q] [--domain D]` |
| Open a URL for the user (foreground) or background tab/window | `safari open [URL] [--no-activate] [--new-window]` |
| Switch active tab (or unthrottle background SPA tab silently) | `safari focus [-w ID] [-t IDX] [--no-front]` |
| Navigate or go back/forward/reload | `safari nav [URL] [--back\|--forward\|--reload]` |
| Wait for SPA text, selector, min text length, URL, load, or JS predicate | `safari wait [--has-text S] [--selector CSS] [--min-text N] [--url-contains S] [--js EXPR] [--load]` |
| Compact page text/Markdown + interactive refs (`e1`, `e2`) | `safari snap --text [--selector CSS] [--viewport] [--query Q] [--markdown\|--reader]` |
| Structured JSON snapshot for `jq` filtering | `safari snap [-i] [--selector CSS] \| jq ...` |
| Inspect element attributes, HTML, or extract `<table>` | `safari get [REF] [--selector CSS] [--table] [--table-format csv\|json]` |
| Click, fill, type, or batch-fill forms | `safari click e3`, `safari fill e2 "val" [--type] [--submit]`, `safari fill-form -` |
| Select, key press, scroll, hover, check, drag, upload | `safari select`, `press`, `scroll`, `hover`, `check`, `drag`, `upload` |
| Run sync or async/Promise JS (stdin `-` avoids escaping) | `safari eval -r - <<'JS'` (add `--await` for Promises) |
| Visual capture (returns saved file `{path, width, height}`) | `safari shot [OUT] [--target viewport\|element\|full_page] [--annotate]` |
| Capture console logs / fetch / XHR (configurable body cap & URL filter) | `safari devtools start [--max-body N] [--url-filter S]\|console\|network\|stop\|clear` |
| Inspect or modify `localStorage`, `sessionStorage`, cookies | `safari storage list\|get\|set\|remove\|clear local\|session\|cookie` |
| Stub `alert`/`confirm`/`prompt` before triggering sheets | `safari dialog install [--mode accept\|dismiss]`, `history`, `restore` |
| Download auth-gated URL or export page to disk | `safari download OUT [--url URL] [--source url\|page_markdown\|page_html\|page_text]` |
| Close one known tab or batch-close by filter | `safari close [-w ID] [-t IDX]`, `safari close-tabs --domain D [--dry-run]` |
| Diagnose setup, permissions, guardrails, or skill sync (on setup or exit `4`) | `safari status --text` |

## Operational Rules

1. **Direct open for the user; background + reuse for automation:** start directly with `safari tabs` or `safari open` (reserve `safari status --text` for setup or exit `4` diagnostics). When the user only asks to open a URL to view, run `safari open URL` once (brings Safari to front; skip `tabs` and `wait`). For background automation when Safari already has a window, open a background tab (`safari open URL --no-activate`) and target it via `-w WID -t TID` (or `SAFARI_WINDOW_ID`/`SAFARI_TAB_INDEX`). Use `--new-window --no-activate` only when Safari has 0 windows or you need multi-tab isolation. Reuse that same tab across follow-up turns, and close a known agent tab directly with `safari close -w WID -t TID` when done. Reserve `close-tabs --dry-run` for inspecting unknown matches before deciding.
2. **Wait for SPA hydration, and unthrottle silently:** on SPAs, wait for rendered content (`safari wait --min-text 50`, `--selector`, or `--has-text`) instead of bare `--load` or shell `sleep`. On exit `5` (`wait` timeout) or empty SPA results, activate the tab inside its window without raising it or stealing focus (`safari focus -w ID -t N --no-front`) before retrying.
3. **Use `eval -r -` with bounded output and explicit `return`:** pass multiline JS via stdin (`safari eval -r - <<'JS'`), project/cap fields in JS or pipe into `jq` so stdout stays compact (<4 KB), and include an explicit `return` (or an IIFE) for multi-statement scripts—an `undefined` result prints empty stdout and warns on stderr.
4. **Refresh tabs or refs on exit `3`:** tab indexes shift when tabs open or close—on a missing tab/window, re-run `safari tabs --text`. `e1`/`e2` refs live in the page DOM and go stale after navigation or re-renders—re-run `safari snap --text` (scoped with `--selector`, `--viewport`, or `--query`).
5. **Respect exit `4` immediately:** exit `4` means macOS Automation, Allow JavaScript from Apple Events, Screen Recording, Screen Time, domain policy, or read-only mode blocked the call. Stop and tell the user which permission or rule blocked it.
6. **Prevent native sheet hangs:** run `safari dialog install` before clicking anything that triggers `alert`/`confirm`/`prompt`. Cross-origin iframes (payment/OAuth frames) appear in `snap` output and are inaccessible via JXA.
7. **Visual checks on demand:** `safari shot` saves an image file and prints `{path, width, height, bytes}`; inspect the file only when visual verification is required (`--annotate` overlays temporary `[e1]` Set-of-Mark badges).

## Recipes

```sh
# 1. Open a URL for the user to view (foreground, 1 call)
safari open https://example.com

# 2. Work silently in a background tab and wait for SPA hydration
read -r WID TID < <(safari open https://example.com --no-activate | jq -r '"\(.window_id) \(.tab_index)"')
safari wait -w "$WID" -t "$TID" --load --min-text 50 && safari snap -w "$WID" -t "$TID" --text --viewport
# Reuse ($WID, $TID) across follow-up turns; close directly when done:
safari close -w "$WID" -t "$TID"

# 3. Extract structured JSON from a page and filter in-shell (explicit return for multi-statement JS)
safari eval -w "$WID" -t "$TID" -r - <<'JS' | jq 'sort_by(.price) | .[:5]'
const cards = Array.from(document.querySelectorAll('.product-card'));
return cards.map((el) => ({
  name: el.querySelector('.title')?.textContent?.trim(),
  price: Number(el.querySelector('.price')?.textContent?.replace(/[^\d.]/g, '')),
}));
JS

# 4. Batch-fill a form via stdin and submit
safari fill-form - --submit-ref e9 <<'JSON'
[
  {"ref": "e2", "value": "alice@example.com"},
  {"ref": "e3", "action": "select", "value": "Express"},
  {"ref": "e4", "action": "check"}
]
JSON

# 5. Annotated viewport screenshot for visual inspection
SHOT="$(safari shot --target viewport --annotate | jq -r .path)"
echo "$SHOT"
```
