# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""HTML-to-Markdown conversion, HTML table extraction, and screenshot image processing."""

from __future__ import annotations

import csv
import io
import re
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from bs4 import BeautifulSoup, Tag

_NOISE_TAGS = ("script", "style", "noscript", "template", "svg", "iframe", "head", "meta", "link")
_READER_BOILERPLATE_TAGS = ("nav", "footer", "aside")


def html_to_markdown(
    html: str,
    *,
    reader_mode: bool = False,
    max_chars: int = 8000,
) -> tuple[str, bool]:
    """Convert HTML into clean Markdown, optionally focusing on main article content."""
    if max_chars <= 0 or not html or not html.strip():
        return "", False

    from bs4 import BeautifulSoup
    from markdownify import markdownify as _markdownify

    soup = BeautifulSoup(html, "html.parser")

    for tag_name in _NOISE_TAGS:
        for node in soup.find_all(tag_name):
            node.decompose()

    for hidden in soup.find_all(True, attrs={"hidden": True}):
        hidden.decompose()
    for aria_hidden in soup.find_all(True, attrs={"aria-hidden": "true"}):
        aria_hidden.decompose()

    root: Tag | BeautifulSoup = soup
    if reader_mode:
        articles = [a for a in soup.find_all("article") if len(a.get_text(" ", strip=True)) >= 80]
        if articles:
            root = max(articles, key=lambda a: len(a.get_text(" ", strip=True)))
        else:
            main = soup.find("main") or soup.find(True, attrs={"role": "main"})
            if main is not None:
                root = main
            elif soup.body is not None:
                root = soup.body

        for tag_name in _READER_BOILERPLATE_TAGS:
            for node in root.find_all(tag_name):
                if node is not root:
                    node.decompose()
        for header in root.find_all("header"):
            if header is not root and header.find("h1") is None:
                header.decompose()
    elif soup.body is not None:
        root = soup.body

    raw_md = _markdownify(
        str(root),
        heading_style="ATX",
        bullets="-",
        strip=["script", "style"],
    )
    lines = [line.rstrip() for line in raw_md.splitlines()]
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()

    if len(cleaned) > max_chars:
        if max_chars <= 1:
            return cleaned[:max_chars], True
        return cleaned[: max_chars - 1] + "…", True
    return cleaned, False


def _clean_cell_text(cell: Tag) -> str:
    return re.sub(r"\s+", " ", cell.get_text(" ", strip=True)).strip()


def _extract_tr_cells(tr: Tag) -> list[tuple[str, bool]]:
    cells: list[tuple[str, bool]] = []
    for child in tr.find_all(["th", "td"], recursive=False):
        text = _clean_cell_text(child)
        is_header = child.name == "th"
        raw_colspan = child.get("colspan")
        try:
            colspan = int(raw_colspan) if isinstance(raw_colspan, str) else 1
        except (TypeError, ValueError):
            colspan = 1
        colspan = max(1, min(colspan, 50))
        for _ in range(colspan):
            cells.append((text, is_header))
    return cells


def _unique_headers(raw_headers: list[str]) -> list[str]:
    counts: dict[str, int] = {}
    out: list[str] = []
    for idx, name in enumerate(raw_headers):
        base = name or f"col_{idx + 1}"
        seen = counts.get(base, 0) + 1
        counts[base] = seen
        out.append(base if seen == 1 else f"{base}_{seen}")
    return out


def extract_table(
    html: str,
    *,
    table_format: Literal["json", "csv"] = "json",
    max_rows: int = 500,
) -> dict[str, Any]:
    """Parse the first HTML <table> into structured JSON rows or CSV."""
    from bs4 import BeautifulSoup, Tag

    soup = BeautifulSoup(html or "", "html.parser")
    table = soup.find("table")
    if table is None:
        return {
            "found": False,
            "headers": [],
            "rows": [],
            "row_count": 0,
            "truncated": False,
        }

    # Collect rows belonging directly to this table (not nested inner tables).
    own_rows: list[tuple[str, Tag]] = []
    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not table:
            continue
        section = tr.parent.name if isinstance(tr.parent, Tag) else ""
        own_rows.append((section, tr))

    thead_rows = [tr for sec, tr in own_rows if sec == "thead"]
    body_rows = [tr for sec, tr in own_rows if sec != "thead"]

    raw_headers: list[str] = []
    data_trs: list[Tag] = body_rows

    if thead_rows:
        raw_headers = [text for text, _ in _extract_tr_cells(thead_rows[-1])]
    elif body_rows:
        first_cells = _extract_tr_cells(body_rows[0])
        if first_cells and all(is_th for _, is_th in first_cells):
            raw_headers = [text for text, _ in first_cells]
            data_trs = body_rows[1:]

    headers = _unique_headers(raw_headers) if raw_headers else []
    limit = max(1, min(max_rows, 5000))
    truncated = len(data_trs) > limit
    selected_trs = data_trs[:limit]

    matrix: list[list[str]] = []
    for tr in selected_trs:
        row_cells = [text for text, _ in _extract_tr_cells(tr)]
        if row_cells:
            matrix.append(row_cells)

    if table_format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        if headers:
            writer.writerow(headers)
        for row in matrix:
            writer.writerow(row)
        return {
            "found": True,
            "format": "csv",
            "headers": headers,
            "row_count": len(matrix),
            "truncated": truncated,
            "csv": buf.getvalue(),
        }

    if headers:
        json_rows: list[Any] = []
        for row in matrix:
            padded = row + [""] * max(0, len(headers) - len(row))
            item = {headers[i]: padded[i] for i in range(len(headers))}
            if len(row) > len(headers):
                for extra_idx in range(len(headers), len(row)):
                    item[f"col_{extra_idx + 1}"] = row[extra_idx]
            json_rows.append(item)
    else:
        json_rows = matrix

    return {
        "found": True,
        "format": "json",
        "headers": headers,
        "rows": json_rows,
        "row_count": len(json_rows),
        "truncated": truncated,
    }


def crop_window_image(
    png_bytes: bytes,
    *,
    win_bounds: dict[str, Any],
    viewport: dict[str, Any],
    element_rect: dict[str, Any] | None = None,
) -> bytes:
    """Crop a full Safari window PNG to the web viewport or a specific element rect."""
    from PIL import Image as PILImage

    with PILImage.open(io.BytesIO(png_bytes)) as img:
        win_w = max(1.0, float(win_bounds.get("width") or img.width))
        win_h = max(1.0, float(win_bounds.get("height") or img.height))
        scale_x = img.width / win_w
        scale_y = img.height / win_h

        vp_w = max(1.0, min(float(viewport.get("innerWidth") or win_w), win_w))
        vp_h = max(1.0, min(float(viewport.get("innerHeight") or win_h), win_h))

        chrome_left = max(0.0, win_w - vp_w)
        chrome_top = max(0.0, win_h - vp_h)

        if element_rect is not None:
            ex = float(element_rect.get("x", 0.0))
            ey = float(element_rect.get("y", 0.0))
            ew = float(element_rect.get("width", 0.0))
            eh = float(element_rect.get("height", 0.0))
            x0 = max(0.0, min(ex, vp_w))
            y0 = max(0.0, min(ey, vp_h))
            x1 = max(x0 + 1.0, min(ex + max(ew, 1.0), vp_w))
            y1 = max(y0 + 1.0, min(ey + max(eh, 1.0), vp_h))
            left = round((chrome_left + x0) * scale_x)
            top = round((chrome_top + y0) * scale_y)
            right = round((chrome_left + x1) * scale_x)
            bottom = round((chrome_top + y1) * scale_y)
        else:
            left = round(chrome_left * scale_x)
            top = round(chrome_top * scale_y)
            right = round((chrome_left + vp_w) * scale_x)
            bottom = round((chrome_top + vp_h) * scale_y)

        left = max(0, min(left, img.width - 1))
        top = max(0, min(top, img.height - 1))
        right = max(left + 1, min(right, img.width))
        bottom = max(top + 1, min(bottom, img.height))

        cropped = img.crop((left, top, right, bottom))
        out = io.BytesIO()
        cropped.save(out, format="PNG")
        return out.getvalue()


def stitch_vertical_images(slices: list[tuple[bytes, float, float]]) -> bytes:
    """Stitch (png_bytes, scroll_delta_logical, viewport_height_logical) slices vertically."""
    if not slices:
        raise ValueError("Cannot stitch an empty list of image slices.")

    from PIL import Image as PILImage

    prepared: list[Any] = []
    try:
        for idx, (raw_bytes, delta_y, viewport_h) in enumerate(slices):
            img = PILImage.open(io.BytesIO(raw_bytes))
            img.load()
            if idx > 0 and viewport_h > 0 and 0 < delta_y < viewport_h:
                keep_px = max(1, round(img.height * (delta_y / viewport_h)))
                trim_top = max(0, img.height - keep_px)
                if trim_top > 0:
                    img = img.crop((0, trim_top, img.width, img.height))
            prepared.append(img)

        width = max(im.width for im in prepared)
        total_height = sum(im.height for im in prepared)
        canvas = PILImage.new("RGBA", (width, total_height), (255, 255, 255, 255))
        y_offset = 0
        for im in prepared:
            rgba = im.convert("RGBA")
            canvas.paste(rgba, (0, y_offset))
            y_offset += im.height

        out = io.BytesIO()
        canvas.save(out, format="PNG")
        return out.getvalue()
    finally:
        for im in prepared:
            im.close()


def resize_image(
    png_bytes: bytes,
    *,
    max_width: int,
    image_format: Literal["jpeg", "png"],
    quality: int,
) -> bytes:
    """Resize PNG bytes to max_width and encode as JPEG or PNG."""
    from PIL import Image as PILImage

    with PILImage.open(io.BytesIO(png_bytes)) as img:
        if img.width > max_width:
            ratio = max_width / img.width
            new_size = (max_width, max(1, round(img.height * ratio)))
            img = img.resize(new_size, PILImage.Resampling.LANCZOS)

        buf = io.BytesIO()
        if image_format == "jpeg":
            if img.mode in ("RGBA", "LA", "P"):
                background = PILImage.new("RGB", img.size, (255, 255, 255))
                converted = img.convert("RGBA")
                background.paste(converted, mask=converted.split()[-1])
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")
            img.save(buf, format="JPEG", quality=quality, optimize=True)
        else:
            img.save(buf, format="PNG", optimize=True)
        return buf.getvalue()


def image_dimensions(image_bytes: bytes) -> tuple[int, int]:
    """Return (width, height) in pixels for encoded PNG/JPEG bytes."""
    from PIL import Image as PILImage

    with PILImage.open(io.BytesIO(image_bytes)) as img:
        return int(img.width), int(img.height)
