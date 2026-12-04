"""Local, sandboxed Chromium rendering of complex SVG figures. No external service."""
import hashlib
import io
import logging
import os
import tempfile
import re
import time

from bs4 import BeautifulSoup
from PIL import Image

log = logging.getLogger(__name__)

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
h1 h2 h3 h4 h5 h6 section article dl dt dd a mark wbr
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
        raise ValueError("SVG exceeds Chromium rendering size limit")
    # HTML parsing does not load external XML entities or DTDs. We serialize
    # just the SVG element, never declarations or surrounding author markup.
    soup = BeautifulSoup(data.decode("utf-8"), "html.parser")
    svg = soup.find("svg")
    if svg is None:
        raise ValueError("Expected SVG")
    for tag in [svg, *svg.find_all(True)]:
        if tag.name.lower() not in _ALLOWED:
            raise ValueError(f"Unsafe or unsupported SVG element: {tag.name}")
        if tag.name == "style":
            _check_css(tag.decode_contents())
        for attr, raw in list(tag.attrs.items()):
            name = attr.lower().rsplit(":", 1)[-1]
            value = " ".join(raw) if isinstance(raw, list) else str(raw)
            if name.startswith("on") or name in ("base", "srcset", "ping", "action", "formaction", "background", "poster", "data", "srcdoc", "autofocus", "is"):
                raise ValueError("Unsafe SVG attribute")
            if name in ("href", "src"):
                if not _FRAGMENT.fullmatch(value) and not _RASTER.fullmatch(value):
                    raise ValueError("External SVG reference")
            elif name == "style" or "url" in value.lower():
                _check_css(value)
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" content="' + _CSP + '">'
        '<style>html,body{margin:0;background:white}body>svg{display:block;'
        'max-width:1600px;max-height:2400px}</style></head><body>'
        + str(svg) + '</body></html>'
    )


class ChromiumRenderer:
    """Lazy, reusable browser per import; a new offline context per SVG."""

    def __init__(self, max_calls: int = 100):
        self.max_calls = max_calls
        self.calls = 0
        self.deadline = None
        self.unavailable = None
        self.cache: dict[str, bytes] = {}
        self._playwright = None
        self._browser = None
        self._profile = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                log.debug("Chromium close failed", exc_info=True)
            self._browser = None
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:
                log.debug("Playwright close failed", exc_info=True)
            self._playwright = None
        if self._profile is not None:
            self._profile.cleanup()
            self._profile = None

    def _start(self, timeout_ms):
        if self._browser is not None:
            return
        try:
            from playwright.sync_api import sync_playwright

            self._playwright = sync_playwright().start()
            self._profile = tempfile.TemporaryDirectory(prefix="papermaxxing-chromium-")
            # Do not pass backend API keys or other secrets into Chromium.
            env = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR") if k in os.environ}
            env["HOME"] = self._profile.name
            env["USERPROFILE"] = self._profile.name
            self._browser = self._playwright.chromium.launch(
                headless=True, chromium_sandbox=True, timeout=timeout_ms,
                env=env, args=["--disable-background-networking", "--no-first-run"],
            )
        except Exception as exc:
            self.close()
            self.unavailable = "Chromium launch failed; run uv run playwright install chromium and ensure the OS sandbox is available"
            log.warning("%s: %s", self.unavailable, exc)
            raise RuntimeError(self.unavailable) from None

    def _capture(self, html: str, timeout_ms: int) -> bytes:
        self._start(timeout_ms)
        context = self._browser.new_context(
            java_script_enabled=False, offline=True, service_workers="block",
            accept_downloads=False, viewport={"width": 1600, "height": 2400},
            device_scale_factor=1,
        )
        try:
            # Defense in depth: never load external resources or navigate to
            # a paper-supplied URL; the static HTML also has a restrictive CSP.
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.set_default_timeout(timeout_ms)
            page.set_content(html, wait_until="domcontentloaded", timeout=timeout_ms)
            svg = page.locator("body > svg").first
            bounds = svg.bounding_box(timeout=timeout_ms)
            if not bounds or bounds["width"] < 1 or bounds["height"] < 1:
                raise ValueError("SVG has no visible bounds")
            if bounds["width"] > 1600 or bounds["height"] > 2400:
                raise ValueError("SVG exceeds Chromium viewport limits")
            return svg.screenshot(type="png", animations="disabled", timeout=timeout_ms)
        finally:
            context.close()

    def render(self, data: bytes) -> Image.Image:
        html = _safe_html(data)
        key = hashlib.sha256(html.encode()).hexdigest()
        if key not in self.cache:
            if self.unavailable:
                raise RuntimeError(self.unavailable)
            if self.deadline is None:
                self.deadline = time.monotonic() + 180
            remaining = self.deadline - time.monotonic()
            if self.calls >= self.max_calls:
                raise ValueError("Chromium SVG panel limit reached")
            if remaining < 1:
                raise TimeoutError("Chromium SVG rendering time budget exhausted")
            self.calls += 1
            png = self._capture(html, int(min(15, remaining) * 1000))
            if len(png) > MAX_PNG_BYTES or not png.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("Invalid or oversized Chromium PNG")
            with Image.open(io.BytesIO(png)) as im:
                if im.format != "PNG" or im.width * im.height > MAX_PIXELS:
                    raise ValueError("Invalid or oversized Chromium PNG")
                im.load()
            if len(png) <= 2 * 1024 * 1024 and sum(map(len, self.cache.values())) + len(png) <= 16 * 1024 * 1024:
                self.cache[key] = png
            log.info("Rendered complex SVG with local Chromium (panel %s/%s)", self.calls, self.max_calls)
        else:
            png = self.cache[key]
        with Image.open(io.BytesIO(png)) as im:
            rgba = im.convert("RGBA")
            rgb = Image.new("RGB", rgba.size, "white")
            rgb.paste(rgba, mask=rgba.getchannel("A"))
            return rgb
