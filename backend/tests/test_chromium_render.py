import io
import os

import pytest
import pymupdf
from PIL import Image

from app.services.ingest import parse_arxiv, render_svg

COMPLEX = b'''<svg xmlns="http://www.w3.org/2000/svg" width="240" height="100">
<foreignObject width="240" height="100"><div xmlns="http://www.w3.org/1999/xhtml"
style="background:yellow">A highlighted prompt.</div></foreignObject></svg>'''


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (240, 100), "yellow").save(buf, format="PNG")
    return buf.getvalue()


def test_foreignobject_renders_in_chromium_and_deduplicates(monkeypatch):
    calls = []
    def capture(self, html, timeout_ms):
        calls.append(html)
        assert "foreignobject" in html.lower()
        assert "Content-Security-Policy" in html
        assert "script-src 'none'" in html
        return png_bytes()
    monkeypatch.setattr(render_svg.ChromiumRenderer, "_capture", capture)
    with render_svg.ChromiumRenderer() as renderer:
        assert parse_arxiv._render_panel(COMPLEX, renderer).size == (240, 100)
        assert parse_arxiv._render_panel(COMPLEX, renderer).size == (240, 100)
    assert len(calls) == 1


def test_local_png_does_not_start_browser(monkeypatch):
    def unexpected(*args):
        pytest.fail("PNG should not use Chromium")
    monkeypatch.setattr(render_svg.ChromiumRenderer, "_capture", unexpected)
    with render_svg.ChromiumRenderer() as renderer:
        assert parse_arxiv._render_panel(png_bytes(), renderer).size == (240, 100)


@pytest.mark.parametrize("markup", [
    '<script>alert(1)</script>',
    '<image href="https://example.org/private.png"/>',
    '<foreignObject><iframe src="http://localhost/"/></foreignObject>',
    '<rect onclick="alert(1)"/>',
    '<style>@import "https://example.org/css";</style>',
])
def test_unsafe_svg_never_rendered(monkeypatch, markup):
    def unexpected(*args):
        pytest.fail("Unsafe SVG should not reach Chromium")
    monkeypatch.setattr(render_svg.ChromiumRenderer, "_capture", unexpected)
    with render_svg.ChromiumRenderer() as renderer:
        with pytest.raises(ValueError):
            renderer.render(("<svg>" + markup + "</svg>").encode())


def test_panel_limit(monkeypatch):
    monkeypatch.setattr(render_svg.ChromiumRenderer, "_capture", lambda *args: png_bytes())
    with render_svg.ChromiumRenderer(max_calls=1) as renderer:
        renderer.render(COMPLEX)
        with pytest.raises(ValueError, match="limit"):
            renderer.render(COMPLEX.replace(b"highlighted", b"different"))
        assert renderer.calls == 1


def test_missing_browser_does_not_discard_document(monkeypatch, tmp_path):
    def missing(*args):
        raise RuntimeError("Chromium unavailable")
    monkeypatch.setattr(render_svg.ChromiumRenderer, "_capture", missing)
    from app.services.ingest.builder import SourceBuilder
    pdf = tmp_path / "paper.pdf"
    with pymupdf.open() as document:
        document.new_page()
        document.save(pdf)
    figures = tmp_path / "figs"
    figures.mkdir()
    b = SourceBuilder(1, pdf, figures, "arxiv-html")
    html = (
        '<article><h1 class="ltx_title_document">Test paper</h1>'
        '<h2>1 Introduction</h2><p>First paragraph.</p>'
        '<figure>' + COMPLEX.decode() + '<figcaption>Figure 1: Prompt.</figcaption></figure>'
        '<figure class="ltx_table"><figcaption>Table 1: Scores.</figcaption>'
        '<table><tr><th>Method</th><th>Accuracy</th></tr>'
        '<tr><td>HoT</td><td>90.91</td></tr></table></figure>'
        '<p>Second paragraph.</p></article>'
    )
    try:
        with render_svg.ChromiumRenderer() as renderer:
            parse_arxiv.parse_html_document(html, b, lambda _: png_bytes(), chromium_renderer=renderer)
        doc = b.build()
        assert doc.parser == "arxiv-html"
        assert doc.figures[0].image
        assert "| HoT | 90.91 |" in doc.figures[1].table_markdown
    finally:
        if not b.pdf.is_closed:
            b.pdf.close()


@pytest.mark.skipif(os.getenv("PM_TEST_CHROMIUM") != "1", reason="requires installed Chromium")
def test_real_chromium_renders_embedded_html():
    with render_svg.ChromiumRenderer() as renderer:
        image = parse_arxiv._render_panel(COMPLEX, renderer)
        assert image.size == (240, 100)
        # Verify the yellow XHTML background, not merely a blank screenshot.
        assert image.getpixel((220, 5)) == (255, 255, 0)
        browser = renderer._browser
        renderer.render(COMPLEX.replace(b"highlighted", b"different"))
        assert renderer._browser is browser
    assert renderer._browser is None
