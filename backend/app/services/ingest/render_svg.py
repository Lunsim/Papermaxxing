"""Optional, bounded external Chromium rendering for public arXiv SVG panels.

Only the standalone, validated figure markup is submitted, never the full paper,
reader data, cookies, or other API credentials. Browserless is opt-in.
"""
import hashlib
import io
import json
import logging
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, ProxyHandler, build_opener

from bs4 import BeautifulSoup
from PIL import Image

log = logging.getLogger(__name__)

ENDPOINT = "https://production-sfo.browserless.io/screenshot"
MAX_SVG_BYTES = 2 * 1024 * 1024
MAX_PNG_BYTES = 16 * 1024 * 1024
MAX_PIXELS = 16_000_000
# Static SVG, formatted XHTML and MathML (including LaTeXML foreignObject).
_ALLOWED = set("""
svg g defs symbol use path rect circle ellipse line polyline polygon text tspan
textpath image switch foreignobject clipPath mask pattern marker linearGradient
radialGradient stop filter feBlend feColorMatrix feComponentTransfer feComposite
feFlood feGaussianBlur feMerge feMergeNode feOffset feFuncR feFuncG feFuncB feFuncA
title desc style
div span p br b strong em i u s small big sub sup pre code blockquote ul ol li
table tbody thead tfoot tr td th col colgroup hr center font img
math mrow mi mn mo mtext mspace ms mfrac msqrt mroot msub msup msubsup
munder mover munderover mtable mtr mtd mfenced menclose mstyle mphantom
semantics annotation
""".lower().split())
_RASTER = re.compile(r"data:image/(?:png|jpeg|gif|webp);base64,[A-Za-z0-9+/=\s]+")
_FRAGMENT = re.compile(r"#[\w.:-]+")
_CSP = ("default-src 'none'; script-src 'none'; style-src 'unsafe-inline'; "
        "img-src data:; font-src 'none'; connect-src 'none'; object-src 'none'; "
        "frame-src 'none'; base-uri 'none'; form-action 'none'")


def _check_css(value):
    # No imports, CSS escapes, or external URLs. Internal SVG paint references
    # such as url(#gradient) remain usable.
    if "\\" in value or "@" in value or re.search(r"(?:https?:|file:|javascript:|data:)", value, re.I):
        raise ValueError("Unsafe SVG CSS")
    for target in re.findall(r"url\s*\((.*?)\)", value, re.I | re.S):
        if not _FRAGMENT.fullmatch(target.strip(" \t\r\n'\"")):
            raise ValueError("External SVG CSS reference")


def _safe_html(data: bytes) -> str:
    if len(data) > MAX_SVG_BYTES:
        raise ValueError("SVG exceeds remote rendering size limit")
    # HTML parsing does not load external XML entities or DTDs. We serialize
    # just the SVG element, never declarations or surrounding author markup.
    soup = BeautifulSoup(data.decode("utf-8"), "html.parser")
    svg = soup.find("svg")
    if svg is None:
        raise ValueError("Expected SVG")
    for tag in [svg, *svg.find_all(True)]:
        if tag.name.lower() not in _ALLOWED:
            raise ValueError(f"Unsafe or unsupported remote SVG element: {tag.name}")
        if tag.name == "style":
            _check_css(tag.get_text())
        for attr, raw in list(tag.attrs.items()):
            name = attr.lower().rsplit(":", 1)[-1]
            value = " ".join(raw) if isinstance(raw, list) else str(raw)
            if name.startswith("on") or name in ("base", "srcset", "ping", "action", "formaction", "background", "poster", "data", "srcdoc", "autofocus", "is"):
                raise ValueError("Unsafe remote SVG attribute")
            if name in ("href", "src"):
                if not _FRAGMENT.fullmatch(value) and not _RASTER.fullmatch(value):
                    raise ValueError("External remote SVG reference")
            elif name == "style" or "url" in value.lower():
                _check_css(value)
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" content="' + _CSP + '">'
        '<style>html,body{margin:0;background:white}body>svg{display:block;'
        'max-width:1600px;max-height:2400px}</style></head><body>'
        + str(svg) + '</body></html>'
    )


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _request_png(token: str, html: str, timeout: float) -> bytes:
    # urllib avoids httpx's INFO request logging, which would expose the token
    # in Browserless's query-string authentication. Never follow redirects.
    url = ENDPOINT + "?" + urlencode({"token": token, "timeout": int(timeout * 1000)})
    payload = {
        "html": html,
        "selector": "body > svg",
        "setJavaScriptEnabled": False,
        "rejectRequestPattern": ["^https?://", "^file:", "^ftp:", "^ws", "^blob:"],
        "rejectResourceTypes": ["script", "document", "stylesheet", "font", "xhr", "fetch", "websocket"],
        "options": {"type": "png", "omitBackground": False},
    }
    # Inline HTML is set on about:blank, so no network document navigation is needed.
    request = Request(url, data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json", "Accept": "image/png"},
                      method="POST")
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            if response.headers.get_content_type() != "image/png":
                raise ValueError("Browserless did not return a PNG")
            data = response.read(MAX_PNG_BYTES + 1)
    except HTTPError as exc:
        code = exc.code
        exc.close()
        # Do not propagate the request URL or response body (may contain secrets).
        raise RemoteRenderError(f"Browserless HTTP {code}", stop=code in (401, 402, 403, 429)) from None
    except (URLError, TimeoutError, OSError):
        raise RemoteRenderError("Browserless connection failed or timed out", stop=True) from None
    if len(data) > MAX_PNG_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid or oversized Browserless PNG")
    return data


class RemoteRenderError(RuntimeError):
    def __init__(self, message: str, *, stop=False):
        super().__init__(message)
        self.stop = stop


class BrowserlessRenderer:
    """One instance per import, with bounded calls/time and in-memory deduplication."""

    def __init__(self, token: str, max_calls: int = 24):
        self.token = token
        self.max_calls = max_calls
        self.calls = 0
        self.deadline = None
        self.disabled = False
        self.cache: dict[str, bytes] = {}

    def render(self, data: bytes) -> Image.Image:
        html = _safe_html(data)
        key = hashlib.sha256(html.encode()).hexdigest()
        if key not in self.cache:
            if self.deadline is None:
                self.deadline = time.monotonic() + 180
            remaining = self.deadline - time.monotonic()
            if self.disabled or self.calls >= self.max_calls or remaining < 1:
                raise ValueError("Browserless rendering budget exhausted or unavailable")
            self.calls += 1
            try:
                png = _request_png(self.token, html, min(25, remaining))
            except RemoteRenderError as exc:
                self.disabled = exc.stop
                raise
            # Validate before caching so invalid responses do not poison the cache.
            with Image.open(io.BytesIO(png)) as im:
                if im.format != "PNG" or im.width * im.height > MAX_PIXELS:
                    raise ValueError("Invalid or oversized Browserless PNG")
                im.load()
            # Cache is bounded separately from request count.
            if len(png) <= 2 * 1024 * 1024 and sum(map(len, self.cache.values())) + len(png) <= 16 * 1024 * 1024:
                self.cache[key] = png
            log.info("Rendered complex SVG with Browserless (request %s/%s)", self.calls, self.max_calls)
        else:
            png = self.cache[key]
        with Image.open(io.BytesIO(png)) as im:
            rgba = im.convert("RGBA")
            rgb = Image.new("RGB", rgba.size, "white")
            rgb.paste(rgba, mask=rgba.getchannel("A"))
            return rgb
