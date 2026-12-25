# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""FastMCP server exposing live macOS Safari automation tools."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.utilities.types import Image
from pydantic import BaseModel, Field

from safari_mcp import __version__
from safari_mcp.safari import SafariClient, SafariError

INSTRUCTIONS = """\
Control the user's live macOS Safari browser.

Recommended loop:
1. Call `tabs` (with optional `query`/`domain` filter) to inspect open windows/tabs.
2. Call `snapshot` for compact page text/Markdown and short interactive refs (`e1`, `e2`, ...).
   Use `selector`, `viewport_only`, `query`, `format="markdown"`, or `reader_mode=True`
   on large pages.
3. Use `click`, `fill` (`mode="type"` for autocompletes), `fill_form` (batch),
   `interact` (incl. `drag`), or `upload_file` with refs (re-run `snapshot` after DOM changes).
4. Use `wait` (text, selector, url_contains, url_changed, js_condition, load) instead of sleeps.
5. Use `screenshot` (`window`, `viewport`, `element`, `full_page`, optional `annotate=True`)
   only when visual verification is needed.
6. Use `devtools` (console/network), `storage`, `dialog` (stub alert/confirm/prompt),
   `get_element`, `window` (resize/presets), `close_tabs`, and `download` as needed.

Notes:
- Shares the user's live Safari sessions/logins. Respects blocked/allowed domains,
  Screen Time, and read-only mode.
- Cross-origin iframes cannot be inspected via JXA (they are listed in `snapshot`).
"""


class FormField(BaseModel):
    """One field action inside a batch `fill_form` call."""

    ref: str | None = Field(default=None, description="Element ref from the latest snapshot.")
    selector: str | None = Field(default=None, description="Fallback CSS selector.")
    action: Literal["fill", "type", "select", "check", "uncheck"] = Field(
        default="fill",
        description="Action for this field (default: fill).",
    )
    value: str | None = Field(default=None, description="Text or single option value/label.")
    values: list[str] | None = Field(
        default=None,
        description="List of option values/labels for multi-select when action='select'.",
    )
    clear: bool = Field(default=True, description="Clear existing field text before filling.")


def create_server(client: SafariClient | None = None) -> FastMCP:
    """Create and configure the Safari FastMCP server instance."""
    safari = client or SafariClient()
    mcp = FastMCP(
        name="safari-mcp",
        instructions=INSTRUCTIONS,
        version=__version__,
    )

    @mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
    async def tabs(
        query: Annotated[
            str | None,
            Field(description="Optional case-insensitive filter matching tab title or URL."),
        ] = None,
        domain: Annotated[
            str | None,
            Field(description="Optional domain filter (matches subdomains, e.g. 'github.com')."),
        ] = None,
    ) -> dict[str, Any]:
        """List open Safari windows and tabs, optionally filtered by query or domain."""
        try:
            return await safari.list_tabs(query=query, domain=domain)
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False, "openWorldHint": True})
    async def open_tab(
        url: Annotated[
            str,
            Field(description="URL to open (default: about:blank)."),
        ] = "about:blank",
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost browser window)."),
        ] = None,
        activate: Annotated[
            bool,
            Field(description="Switch to the newly opened tab."),
        ] = True,
        new_window: Annotated[
            bool,
            Field(description="Open in a brand-new Safari window instead of a tab."),
        ] = False,
    ) -> dict[str, Any]:
        """Open a new Safari tab (or window) at the given URL."""
        try:
            return await safari.open_tab(
                url,
                window_id=window_id,
                activate=activate,
                new_window=new_window,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False, "idempotentHint": True})
    async def focus_tab(
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index within the window (defaults to active tab)."),
        ] = None,
        bring_to_front: Annotated[
            bool,
            Field(description="Activate Safari and bring the window to the foreground."),
        ] = True,
    ) -> dict[str, Any]:
        """Switch to a specific Safari tab and optionally bring Safari to the foreground."""
        try:
            return await safari.focus_tab(
                window_id=window_id,
                tab_index=tab_index,
                bring_to_front=bring_to_front,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})
    async def close_tab(
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index to close (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Close a Safari tab."""
        try:
            return await safari.close_tab(window_id=window_id, tab_index=tab_index)
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": True})
    async def close_tabs(
        query: Annotated[
            str | None,
            Field(description="Close tabs whose title or URL contains this substring."),
        ] = None,
        domain: Annotated[
            str | None,
            Field(description="Close tabs matching this domain (including subdomains)."),
        ] = None,
        window_id: Annotated[
            int | None,
            Field(description="Restrict batch close to a specific Safari window_id."),
        ] = None,
        exclude_active: Annotated[
            bool,
            Field(description="Keep each window's currently active tab open."),
        ] = False,
    ) -> dict[str, Any]:
        """Batch-close Safari tabs matching query, domain, and/or window_id."""
        try:
            return await safari.close_tabs(
                query=query,
                domain=domain,
                window_id=window_id,
                exclude_active=exclude_active,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False, "idempotentHint": True})
    async def window(
        action: Annotated[
            Literal["get", "set"],
            Field(description="Get or set Safari window bounds."),
        ] = "get",
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        x: Annotated[int | None, Field(description="Window left coordinate (points).")] = None,
        y: Annotated[int | None, Field(description="Window top coordinate (points).")] = None,
        width: Annotated[int | None, Field(description="Window width in points (>=200).")] = None,
        height: Annotated[int | None, Field(description="Window height in points (>=200).")] = None,
        preset: Annotated[
            Literal["mobile", "tablet", "desktop"] | None,
            Field(
                description=(
                    "Viewport preset: mobile (390x844), tablet (768x1024), desktop (1440x900)."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Inspect or resize/reposition a Safari window (useful for responsive testing)."""
        try:
            return await safari.window_bounds(
                action=action,
                window_id=window_id,
                x=x,
                y=y,
                width=width,
                height=height,
                preset=preset,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False, "openWorldHint": True})
    async def navigate(
        url: Annotated[
            str | None,
            Field(description="Destination URL to navigate to (mutually exclusive with action)."),
        ] = None,
        action: Annotated[
            Literal["back", "forward", "reload"] | None,
            Field(
                description=(
                    "History/page action: back, forward, or reload (mutually exclusive with url)."
                )
            ),
        ] = None,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
        wait_until_loaded: Annotated[
            bool,
            Field(description="Wait for document.readyState == 'complete' before returning."),
        ] = True,
        timeout_seconds: Annotated[
            float,
            Field(description="Max seconds to wait for load completion (1..60)."),
        ] = 15.0,
    ) -> dict[str, Any]:
        """Navigate a Safari tab to a URL or trigger back, forward, or reload."""
        try:
            return await safari.navigate(
                url=url,
                action=action,
                window_id=window_id,
                tab_index=tab_index,
                wait_until_loaded=wait_until_loaded,
                timeout_seconds=timeout_seconds,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": True})
    async def snapshot(
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
        interactive_only: Annotated[
            bool,
            Field(description="Skip page text and return only interactive elements with refs."),
        ] = False,
        max_elements: Annotated[
            int,
            Field(description="Maximum interactive elements to list (1..1000)."),
        ] = 200,
        max_text_chars: Annotated[
            int,
            Field(description="Maximum characters of visible page text/Markdown (0..100000)."),
        ] = 8000,
        selector: Annotated[
            str | None,
            Field(
                description="Scope snapshot to a container CSS selector (e.g. 'main', '.modal')."
            ),
        ] = None,
        viewport_only: Annotated[
            bool,
            Field(description="Only list interactive elements currently visible in the viewport."),
        ] = False,
        query: Annotated[
            str | None,
            Field(description="Filter interactive elements by case-insensitive text/label/href."),
        ] = None,
        format: Annotated[
            Literal["text", "markdown"],
            Field(description="Content format: plain 'text' or clean 'markdown'."),
        ] = "text",
        reader_mode: Annotated[
            bool,
            Field(description="Focus on main article/content and output clean Markdown."),
        ] = False,
    ) -> str:
        """Capture compact page text/Markdown and number interactive controls as e1, e2, ..."""
        try:
            return await safari.snapshot(
                window_id=window_id,
                tab_index=tab_index,
                interactive_only=interactive_only,
                max_elements=max_elements,
                max_text_chars=max_text_chars,
                selector=selector,
                viewport_only=viewport_only,
                query=query,
                content_format=format,
                reader_mode=reader_mode,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": True})
    async def get_element(
        ref: Annotated[
            str | None,
            Field(description="Element ref from the latest snapshot (e.g. 'e4')."),
        ] = None,
        selector: Annotated[
            str | None,
            Field(description="Fallback CSS selector if ref is not provided."),
        ] = None,
        include_html: Annotated[
            bool,
            Field(description="Include element outerHTML in the response."),
        ] = False,
        extract_table: Annotated[
            bool,
            Field(description="Parse an HTML <table> (element or descendant) into JSON or CSV."),
        ] = False,
        table_format: Annotated[
            Literal["json", "csv"],
            Field(description="Output format when extract_table=True ('json' or 'csv')."),
        ] = "json",
        max_chars: Annotated[
            int,
            Field(description="Maximum text characters to return (0..200000)."),
        ] = 20000,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Inspect an element's full text, attributes, bounding box, HTML, or table data."""
        try:
            return await safari.get_element(
                ref=ref,
                selector=selector,
                include_html=include_html,
                extract_table_data=extract_table,
                table_format=table_format,
                max_chars=max_chars,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def click(
        ref: Annotated[
            str | None,
            Field(description="Element ref from the latest snapshot (e.g. 'e3')."),
        ] = None,
        selector: Annotated[
            str | None,
            Field(description="Fallback CSS selector if ref is not provided."),
        ] = None,
        double_click: Annotated[
            bool,
            Field(description="Also dispatch a dblclick event (when button='left')."),
        ] = False,
        button: Annotated[
            Literal["left", "right", "middle"],
            Field(
                description="Mouse button: 'left', 'right' (contextmenu), or 'middle' (auxclick)."
            ),
        ] = "left",
        modifiers: Annotated[
            list[str] | None,
            Field(description="Optional click modifiers: 'meta', 'ctrl', 'alt', 'shift'."),
        ] = None,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Scroll to and click an element (supports right/middle click and modifier keys)."""
        try:
            return await safari.click(
                ref=ref,
                selector=selector,
                double_click=double_click,
                button=button,
                modifiers=modifiers,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def fill(
        value: Annotated[str, Field(description="Text or value to enter into the field.")],
        ref: Annotated[
            str | None,
            Field(description="Element ref from the latest snapshot (e.g. 'e2')."),
        ] = None,
        selector: Annotated[
            str | None,
            Field(description="Fallback CSS selector if ref is not provided."),
        ] = None,
        clear: Annotated[
            bool,
            Field(description="Replace existing text (True) or append to it (False)."),
        ] = True,
        submit: Annotated[
            bool,
            Field(description="Press Enter / submit enclosing form after filling."),
        ] = False,
        mode: Annotated[
            Literal["fill", "type"],
            Field(
                description=(
                    "'fill' sets value at once (rich-text/SPA-safe); 'type' fires keystrokes "
                    "character-by-character for autocompletes."
                )
            ),
        ] = "fill",
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Fill or type into an input, textarea, range/date field, or rich-text contenteditable."""
        try:
            return await safari.fill(
                value,
                ref=ref,
                selector=selector,
                clear=clear,
                submit=submit,
                mode=mode,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def fill_form(
        fields: Annotated[
            list[FormField],
            Field(description="Ordered list of form field operations to apply in one round trip."),
        ],
        submit_ref: Annotated[
            str | None,
            Field(description="Optional submit button ref to click after filling all fields."),
        ] = None,
        submit_selector: Annotated[
            str | None,
            Field(description="Optional submit button CSS selector to click after filling."),
        ] = None,
        stop_on_error: Annotated[
            bool,
            Field(
                description=(
                    "Abort on first field error (True) or continue and report all results."
                )
            ),
        ] = True,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Batch fill/type/select/check multiple form fields in a single Safari round trip."""
        try:
            return await safari.fill_form(
                [f.model_dump(exclude_none=True) for f in fields],
                submit_ref=submit_ref,
                submit_selector=submit_selector,
                stop_on_error=stop_on_error,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def interact(
        action: Annotated[
            Literal["select", "press_key", "hover", "scroll", "check", "uncheck", "drag"],
            Field(description="Interaction to perform."),
        ],
        ref: Annotated[
            str | None,
            Field(description="Element ref from the latest snapshot."),
        ] = None,
        selector: Annotated[
            str | None,
            Field(description="Fallback CSS selector if ref is not provided."),
        ] = None,
        value: Annotated[
            str | None,
            Field(description="Option value or label (for action='select')."),
        ] = None,
        values: Annotated[
            list[str] | None,
            Field(
                description="List of option values/labels for <select multiple> (action='select')."
            ),
        ] = None,
        key: Annotated[
            str | None,
            Field(
                description=(
                    "Key like 'Enter', 'Escape', 'Tab', 'ArrowDown' (required for press_key)."
                )
            ),
        ] = None,
        modifiers: Annotated[
            list[str] | None,
            Field(description="Optional key modifiers: 'meta', 'ctrl', 'alt', 'shift'."),
        ] = None,
        direction: Annotated[
            Literal["up", "down", "left", "right", "top", "bottom"] | None,
            Field(
                description=(
                    "Scroll direction (for action='scroll'). Omit with ref to scroll into view."
                )
            ),
        ] = None,
        amount: Annotated[
            int | None,
            Field(description="Scroll distance in pixels (defaults to 80% of viewport height)."),
        ] = None,
        target_ref: Annotated[
            str | None,
            Field(description="Drop target element ref (for action='drag')."),
        ] = None,
        target_selector: Annotated[
            str | None,
            Field(description="Drop target CSS selector (for action='drag')."),
        ] = None,
        delta_x: Annotated[
            int | None,
            Field(
                description="Horizontal drag offset in pixels (for action='drag', e.g. sliders)."
            ),
        ] = None,
        delta_y: Annotated[
            int | None,
            Field(description="Vertical drag offset in pixels (for action='drag')."),
        ] = None,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Run secondary interactions: select, press_key, hover, scroll, check/uncheck, drag."""
        try:
            return await safari.interact(
                action,
                ref=ref,
                selector=selector,
                value=value,
                values=values,
                key=key,
                modifiers=modifiers,
                direction=direction,
                amount=amount,
                target_ref=target_ref,
                target_selector=target_selector,
                delta_x=delta_x,
                delta_y=delta_y,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def upload_file(
        paths: Annotated[
            str | list[str],
            Field(description="Local file path or list of file paths to upload."),
        ],
        ref: Annotated[
            str | None,
            Field(description="Target <input type='file'> or dropzone ref from snapshot."),
        ] = None,
        selector: Annotated[
            str | None,
            Field(description="Fallback CSS selector for the file input or dropzone."),
        ] = None,
        dropzone: Annotated[
            bool,
            Field(
                description=(
                    "Force drag-and-drop DataTransfer upload even if element wraps a file input."
                )
            ),
        ] = False,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Upload local file(s) to an <input type='file'> or dropzone via DataTransfer."""
        try:
            return await safari.upload_file(
                paths,
                ref=ref,
                selector=selector,
                dropzone=dropzone,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": True})
    async def wait(
        text: Annotated[
            str | None,
            Field(description="Wait until this text appears on the page (case-insensitive)."),
        ] = None,
        text_gone: Annotated[
            str | None,
            Field(description="Wait until this text disappears from the page (case-insensitive)."),
        ] = None,
        selector: Annotated[
            str | None,
            Field(description="Wait until an element matching this CSS selector is visible."),
        ] = None,
        selector_gone: Annotated[
            str | None,
            Field(description="Wait until no visible element matches this CSS selector."),
        ] = None,
        url_contains: Annotated[
            str | None,
            Field(
                description="Wait until location.href contains this substring (case-insensitive)."
            ),
        ] = None,
        url_changed: Annotated[
            bool,
            Field(description="Wait until location.href changes from its current value."),
        ] = False,
        js_condition: Annotated[
            str | None,
            Field(description="Wait until this synchronous JS expression returns a truthy value."),
        ] = None,
        load: Annotated[
            bool,
            Field(description="Wait until document.readyState == 'complete'."),
        ] = False,
        timeout_seconds: Annotated[
            float,
            Field(description="Maximum seconds to wait (0.5..60)."),
        ] = 10.0,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Wait for text, selector, URL change, JS predicate, or page load completion."""
        try:
            return await safari.wait(
                text=text,
                text_gone=text_gone,
                selector=selector,
                selector_gone=selector_gone,
                url_contains=url_contains,
                url_changed=url_changed,
                js_condition=js_condition,
                load=load,
                timeout_seconds=timeout_seconds,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": True})
    async def screenshot(
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost browser window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(
                description="Optional 1-based tab index (briefly switches and restores active tab)."
            ),
        ] = None,
        target: Annotated[
            Literal["window", "viewport", "element", "full_page"],
            Field(
                description=(
                    "Capture scope: full Safari 'window', web 'viewport' (chrome cropped), "
                    "single 'element' (requires ref/selector), or stitched 'full_page'."
                )
            ),
        ] = "window",
        ref: Annotated[
            str | None,
            Field(description="Element ref to capture when target='element'."),
        ] = None,
        selector: Annotated[
            str | None,
            Field(description="Element CSS selector to capture when target='element'."),
        ] = None,
        annotate: Annotated[
            bool,
            Field(description="Overlay temporary Set-of-Mark [e1], [e2] badges before capture."),
        ] = False,
        max_width: Annotated[
            int,
            Field(description="Downscale screenshot width to at most N pixels (200..4096)."),
        ] = 1280,
        image_format: Annotated[
            Literal["jpeg", "png"],
            Field(description="Output image format ('jpeg' is smaller for LLM vision)."),
        ] = "jpeg",
        quality: Annotated[
            int,
            Field(description="JPEG quality 20..95 (ignored for png)."),
        ] = 80,
    ) -> Image:
        """Capture a Safari window, viewport, element, or full-page screenshot."""
        try:
            data, fmt, _ = await safari.screenshot(
                window_id=window_id,
                tab_index=tab_index,
                target=target,
                ref=ref,
                selector=selector,
                annotate=annotate,
                max_width=max_width,
                image_format=image_format,
                quality=quality,
            )
            return Image(data=data, format=fmt)
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def eval_js(
        code: Annotated[
            str,
            Field(
                description=(
                    "JS expression (e.g. 'document.title') or function body with `return`. "
                    "Supports top-level `await` when await_promise=True."
                )
            ),
        ],
        await_promise: Annotated[
            bool,
            Field(description="Run inside an async IIFE and poll until the Promise resolves."),
        ] = False,
        timeout_seconds: Annotated[
            float,
            Field(description="Max seconds to wait when await_promise=True (0.5..120)."),
        ] = 15.0,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Execute synchronous or async/Promise JavaScript in a Safari tab and return JSON."""
        try:
            return await safari.eval_js(
                code,
                await_promise=await_promise,
                timeout_seconds=timeout_seconds,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def devtools(
        action: Annotated[
            Literal["start", "stop", "console", "network", "clear"],
            Field(
                description=(
                    "'start'/'stop' capture console/errors/fetch/XHR; 'console' reads logs; "
                    "'network' reads hooked requests + retroactive Performance resource entries; "
                    "'clear' empties buffers."
                )
            ),
        ],
        level: Annotated[
            Literal["log", "info", "warn", "error", "debug"] | None,
            Field(description="Optional console level filter when action='console'."),
        ] = None,
        url_filter: Annotated[
            str | None,
            Field(
                description="Optional case-insensitive URL substring filter when action='network'."
            ),
        ] = None,
        limit: Annotated[
            int,
            Field(description="Maximum entries to return (1..500)."),
        ] = 100,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Capture and inspect in-page console logs, uncaught errors, and network requests."""
        try:
            return await safari.devtools(
                action,
                level=level,
                url_filter=url_filter,
                limit=limit,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def storage(
        kind: Annotated[
            Literal["local", "session", "cookie"],
            Field(
                description="Storage target: localStorage, sessionStorage, or non-HttpOnly cookies."
            ),
        ],
        action: Annotated[
            Literal["list", "get", "set", "remove", "clear"],
            Field(description="Storage operation to perform."),
        ],
        key: Annotated[
            str | None,
            Field(description="Key/cookie name (required for get, set, remove)."),
        ] = None,
        value: Annotated[
            str | None,
            Field(description="Value to store (for action='set')."),
        ] = None,
        max_chars: Annotated[
            int,
            Field(description="Truncate returned values to at most N chars (50..50000)."),
        ] = 4000,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Read, set, remove, or clear localStorage, sessionStorage, or non-HttpOnly cookies."""
        try:
            return await safari.storage(
                kind,
                action,
                key=key,
                value=value,
                max_chars=max_chars,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def dialog(
        action: Annotated[
            Literal["install", "history", "clear", "restore"],
            Field(
                description=(
                    "'install' stubs alert/confirm/prompt so native Safari sheets don't hang JS; "
                    "'history' reads intercepted dialogs; 'clear' resets history; "
                    "'restore' removes stubs."
                )
            ),
        ],
        mode: Annotated[
            Literal["accept", "dismiss"],
            Field(description="Response mode for confirm/prompt when action='install'."),
        ] = "accept",
        prompt_text: Annotated[
            str,
            Field(description="Text returned to window.prompt() when mode='accept'."),
        ] = "",
        once: Annotated[
            bool,
            Field(description="Auto-restore original dialogs after intercepting one dialog."),
        ] = False,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Stub and inspect JS alert/confirm/prompt dialogs to prevent Safari hangs."""
        try:
            return await safari.dialog(
                action,
                mode=mode,
                prompt_text=prompt_text,
                once=once,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False, "openWorldHint": True})
    async def download(
        save_path: Annotated[
            str,
            Field(
                description="Local file path where downloaded bytes or page export will be saved."
            ),
        ],
        url: Annotated[
            str | None,
            Field(
                description="URL to fetch using live Safari session cookies (when source='url')."
            ),
        ] = None,
        source: Annotated[
            Literal["url", "page_html", "page_markdown", "page_text"],
            Field(
                description=(
                    "'url' fetches via in-tab authenticated fetch(); "
                    "'page_html'/'page_markdown'/'page_text' exports the current tab."
                )
            ),
        ] = "url",
        reader_mode: Annotated[
            bool,
            Field(
                description=(
                    "Use Reader-style main-content extraction when source='page_markdown'."
                )
            ),
        ] = False,
        timeout_seconds: Annotated[
            float,
            Field(description="Max seconds to wait for authenticated fetch (1..120)."),
        ] = 30.0,
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Download an auth-gated URL via Safari's session or export the current page."""
        try:
            return await safari.download(
                save_path,
                url=url,
                source=source,
                reader_mode=reader_mode,
                timeout_seconds=timeout_seconds,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    return mcp


mcp = create_server()


def main() -> None:
    """Run the Safari MCP server over stdio."""
    mcp.run(show_banner=False)


if __name__ == "__main__":
    main()
