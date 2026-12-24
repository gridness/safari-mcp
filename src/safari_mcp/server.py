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
from pydantic import Field

from safari_mcp import __version__
from safari_mcp.safari import SafariClient, SafariError

INSTRUCTIONS = """\
Control the user's live macOS Safari browser.

Recommended loop:
1. Call `tabs` to inspect open windows/tabs (or `open_tab` / `navigate`).
2. Call `snapshot` to read compact page text and get short interactive refs (`e1`, `e2`, ...).
3. Use `click`, `fill`, or `interact` with those refs (re-run `snapshot` after DOM changes).
4. Use `wait` instead of blind sleeps when waiting for page loads or dynamic UI.
5. Use `screenshot` only when visual verification is needed.

Notes:
- Shares the user's live Safari sessions/logins. Respect blocked domains.
- Cross-origin iframes cannot be inspected via JXA (they are listed in `snapshot`).
"""


def create_server(client: SafariClient | None = None) -> FastMCP:
    """Create and configure the Safari FastMCP server instance."""
    safari = client or SafariClient()
    mcp = FastMCP(
        name="safari-mcp",
        instructions=INSTRUCTIONS,
        version=__version__,
    )

    @mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})
    async def tabs() -> dict[str, Any]:
        """List open Safari windows and tabs (window_id, tab_index, title, URL, active)."""
        try:
            return await safari.list_tabs()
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
            Field(description="Maximum characters of visible page text to include (0..100000)."),
        ] = 8000,
    ) -> str:
        """Capture compact page text and number interactive controls as e1, e2, ..."""
        try:
            return await safari.snapshot(
                window_id=window_id,
                tab_index=tab_index,
                interactive_only=interactive_only,
                max_elements=max_elements,
                max_text_chars=max_text_chars,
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
            Field(description="Also dispatch a dblclick event."),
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
        """Scroll to and click an element by snapshot ref or CSS selector."""
        try:
            return await safari.click(
                ref=ref,
                selector=selector,
                double_click=double_click,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def fill(
        value: Annotated[str, Field(description="Text to enter into the field.")],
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
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Fill an input, textarea, or contenteditable element (React/Vue/SPA-safe)."""
        try:
            return await safari.fill(
                value,
                ref=ref,
                selector=selector,
                clear=clear,
                submit=submit,
                window_id=window_id,
                tab_index=tab_index,
            )
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations={"readOnlyHint": False})
    async def interact(
        action: Annotated[
            Literal["select", "press_key", "hover", "scroll", "check", "uncheck"],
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
            Field(description="Option value or visible label (required for action='select')."),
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
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Run secondary interactions: select option, press_key, hover, scroll, check/uncheck."""
        try:
            return await safari.interact(
                action,
                ref=ref,
                selector=selector,
                value=value,
                key=key,
                modifiers=modifiers,
                direction=direction,
                amount=amount,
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
        """Wait for text, an element selector, or page load completion in a Safari tab."""
        try:
            return await safari.wait(
                text=text,
                text_gone=text_gone,
                selector=selector,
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
        """Capture a Safari window screenshot (requires macOS Screen Recording permission)."""
        try:
            data, fmt, _ = await safari.screenshot(
                window_id=window_id,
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
                    "Synchronous JS expression (e.g. 'document.title') or body with `return`."
                )
            ),
        ],
        window_id: Annotated[
            int | None,
            Field(description="Target Safari window_id (defaults to frontmost window)."),
        ] = None,
        tab_index: Annotated[
            int | None,
            Field(description="1-based tab index (defaults to active tab)."),
        ] = None,
    ) -> dict[str, Any]:
        """Execute synchronous JavaScript in a Safari tab and return the JSON result."""
        try:
            return await safari.eval_js(code, window_id=window_id, tab_index=tab_index)
        except SafariError as exc:
            raise ToolError(str(exc)) from exc

    return mcp


mcp = create_server()


def main() -> None:
    """Run the Safari MCP server over stdio."""
    mcp.run(show_banner=False)


if __name__ == "__main__":
    main()
