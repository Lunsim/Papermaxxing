import io

import pytest
from PIL import Image

from app.services.ingest import parse_arxiv, render_svg

COMPLEX = b'''<svg xmlns="http://www.w3.org/2000/svg" width="240" height="100">
<foreignObject width="240" height="100"><div xmlns="http://www.w3.org/1999/xhtml"
style="background:yellow">A highlighted prompt.</div></foreignObject></svg>'''


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (240, 100), "yellow").save(buf, format="PNG")
    return buf.getvalue()


def test_foreignobject_renders_remotely_and_deduplicates(monkeypatch):
    calls = []
    def request(token, html, timeout):
        calls.append(html)
        assert token == "test-key"
        assert "foreignobject" in html.lower()
        assert "Content-Security-Policy" in html
        assert "script-src 'none'" in html
        return png_bytes()
    monkeypatch.setattr(render_svg, "_request_png", request)
    remote = render_svg.BrowserlessRenderer("test-key")
    assert parse_arxiv._render_panel(COMPLEX, remote).size == (240, 100)
    assert parse_arxiv._render_panel(COMPLEX, remote).size == (240, 100)
    assert len(calls) == 1


def test_local_png_does_not_call_browserless(monkeypatch):
    remote = render_svg.BrowserlessRenderer("test-key")
    def unexpected(*args):
        pytest.fail("PNG should not use Browserless")
    monkeypatch.setattr(render_svg, "_request_png", unexpected)
    assert parse_arxiv._render_panel(png_bytes(), remote).size == (240, 100)


@pytest.mark.parametrize("markup", [
    '<script>alert(1)</script>',
    '<image href="https://example.org/private.png"/>',
    '<foreignObject><iframe src="http://localhost/"/></foreignObject>',
    '<rect onclick="alert(1)"/>',
    '<style>@import "https://example.org/css";</style>',
])
def test_unsafe_svg_never_sent(monkeypatch, markup):
    def unexpected(*args):
        pytest.fail("Unsafe SVG should not be sent")
    monkeypatch.setattr(render_svg, "_request_png", unexpected)
    remote = render_svg.BrowserlessRenderer("test-key")
    with pytest.raises(ValueError):
        remote.render(("<svg>" + markup + "</svg>").encode())


def test_rate_limit_stops_further_requests(monkeypatch):
    def request(*args):
        raise render_svg.RemoteRenderError("Browserless HTTP 429", stop=True)
    monkeypatch.setattr(render_svg, "_request_png", request)
    remote = render_svg.BrowserlessRenderer("test-key")
    with pytest.raises(render_svg.RemoteRenderError):
        remote.render(COMPLEX)
    with pytest.raises(ValueError, match="budget"):
        remote.render(COMPLEX)
    assert remote.calls == 1


def test_no_key_keeps_local_only(monkeypatch):
    from app.core.config import Settings
    monkeypatch.setattr(parse_arxiv, "get_settings", lambda: Settings(browserless_api_key=None, _env_file=None))
    # Explicitly avoid relying on developer environment variables.
    monkeypatch.setenv("BROWSERLESS_API_KEY", "")
    assert parse_arxiv._remote_renderer() is None
    with pytest.raises(ValueError, match="foreignobject"):
        parse_arxiv._render_panel(COMPLEX)
