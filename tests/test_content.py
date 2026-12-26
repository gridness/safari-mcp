# This Source Code Form is subject to the terms of the King Public
# License No Claude, v. 1.0 (KPLNC-1.0), including Exhibit B (No Claude
# Exclusion and Reservation of Rights), and is "Incompatible With
# Secondary Licenses" as defined therein. If a copy of KPLNC-1.0 was not
# distributed with this file, You can obtain one at
# https://github.com/gridness/kplnc/blob/main/LICENSE.

"""Unit tests for HTML->Markdown, table extraction, and screenshot crop/stitch helpers."""

from __future__ import annotations

import io

from PIL import Image as PILImage

from safari_cli.content import (
    crop_window_image,
    extract_table,
    html_to_markdown,
    resize_image,
    stitch_vertical_images,
)


def _make_png(width: int, height: int, color: tuple[int, int, int, int]) -> bytes:
    img = PILImage.new("RGBA", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _rgb(img: PILImage.Image, xy: tuple[int, int]) -> tuple[int, int, int]:
    px = img.getpixel(xy)
    assert isinstance(px, tuple) and len(px) >= 3
    return (int(px[0]), int(px[1]), int(px[2]))


def test_html_to_markdown_and_reader_mode() -> None:
    html = """
    <html><body>
      <nav><a href="/home">Home</a><a href="/pricing">Pricing</a></nav>
      <main>
        <article>
          <h1>Main Article</h1>
          <p>Hello <a href="https://example.com">world</a>.</p>
          <p>This article has enough body text to be chosen in reader mode over boilerplate.</p>
          <aside>Related ads</aside>
          <div hidden>Secret hidden</div>
          <script>alert(1)</script>
        </article>
      </main>
      <footer>Copyright 2026</footer>
    </body></html>
    """
    full_md, truncated = html_to_markdown(html, reader_mode=False, max_chars=8000)
    assert truncated is False
    assert "# Main Article" in full_md
    assert "[world](https://example.com)" in full_md
    assert "Secret hidden" not in full_md
    assert "alert(1)" not in full_md
    assert "Pricing" in full_md

    reader_md, truncated_r = html_to_markdown(html, reader_mode=True, max_chars=8000)
    assert truncated_r is False
    assert "# Main Article" in reader_md
    assert "Pricing" not in reader_md
    assert "Related ads" not in reader_md
    assert "Copyright 2026" not in reader_md

    short_md, was_truncated = html_to_markdown(html, reader_mode=True, max_chars=25)
    assert was_truncated is True
    assert len(short_md) == 25
    assert short_md.endswith("…")


def test_extract_table_json_and_csv() -> None:
    html = """
    <div>
      <table>
        <thead>
          <tr><th>Name</th><th>Score</th><th>Score</th></tr>
        </thead>
        <tbody>
          <tr><td>Alice</td><td>10</td><td>20</td></tr>
          <tr><td>Bob</td><td colspan="2">30</td></tr>
        </tbody>
      </table>
    </div>
    """
    res_json = extract_table(html, table_format="json")
    assert res_json["found"] is True
    assert res_json["headers"] == ["Name", "Score", "Score_2"]
    assert res_json["rows"] == [
        {"Name": "Alice", "Score": "10", "Score_2": "20"},
        {"Name": "Bob", "Score": "30", "Score_2": "30"},
    ]
    assert res_json["truncated"] is False

    res_csv = extract_table(html, table_format="csv")
    assert res_csv["found"] is True
    assert "Name,Score,Score_2" in res_csv["csv"]
    assert "Alice,10,20" in res_csv["csv"]
    assert "Bob,30,30" in res_csv["csv"]

    # Headerless table returns matrix rows
    headerless = extract_table("<table><tr><td>A</td><td>B</td></tr></table>")
    assert headerless["headers"] == []
    assert headerless["rows"] == [["A", "B"]]

    # Missing table
    none_res = extract_table("<div>No table here</div>")
    assert none_res["found"] is False


def test_crop_window_image_viewport_and_element() -> None:
    # Simulate 2x Retina window: 1000x800 logical -> 2000x1600 physical.
    # Toolbar top = 100pt (200px), left sidebar = 200pt (400px), viewport = 800x700pt.
    img = PILImage.new("RGBA", (2000, 1600), (10, 10, 10, 255))
    # Paint viewport green
    for x in range(400, 2000):
        for y in range(200, 1600):
            img.putpixel((x, y), (0, 200, 0, 255))
    # Paint element at viewport (50, 40, 100, 60) -> physical (500..700, 280..400) red
    for x in range(500, 700):
        for y in range(280, 400):
            img.putpixel((x, y), (255, 0, 0, 255))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw = buf.getvalue()

    win_bounds = {"x": 0, "y": 0, "width": 1000, "height": 800}
    viewport = {"innerWidth": 800, "innerHeight": 700}

    vp_bytes = crop_window_image(raw, win_bounds=win_bounds, viewport=viewport)
    with PILImage.open(io.BytesIO(vp_bytes)) as vp_img:
        assert vp_img.size == (1600, 1400)
        assert _rgb(vp_img, (0, 0)) == (0, 200, 0)

    el_bytes = crop_window_image(
        raw,
        win_bounds=win_bounds,
        viewport=viewport,
        element_rect={"x": 50, "y": 40, "width": 100, "height": 60},
    )
    with PILImage.open(io.BytesIO(el_bytes)) as el_img:
        assert el_img.size == (200, 120)
        assert _rgb(el_img, (10, 10)) == (255, 0, 0)


def test_stitch_vertical_images_trims_partial_last_slice() -> None:
    s1 = _make_png(400, 800, (255, 0, 0, 255))
    s2 = _make_png(400, 800, (0, 255, 0, 255))
    # Last scroll only moved 200pt out of 400pt viewport -> keep bottom half (400px)
    s3 = _make_png(400, 800, (0, 0, 255, 255))

    stitched = stitch_vertical_images([(s1, 400.0, 400.0), (s2, 400.0, 400.0), (s3, 200.0, 400.0)])
    with PILImage.open(io.BytesIO(stitched)) as out:
        assert out.size == (400, 2000)
        assert _rgb(out, (10, 10)) == (255, 0, 0)
        assert _rgb(out, (10, 900)) == (0, 255, 0)
        assert _rgb(out, (10, 1900)) == (0, 0, 255)


def test_resize_image_keeps_small_images() -> None:
    small = _make_png(300, 200, (50, 60, 70, 255))
    out_bytes = resize_image(small, max_width=1280, image_format="png", quality=80)
    with PILImage.open(io.BytesIO(out_bytes)) as out:
        assert out.size == (300, 200)
