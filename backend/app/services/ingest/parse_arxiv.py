"""Read arXiv HTML or convert original TeX with isolated LaTeXML.

Both use the same SourceBuilder adapter. PDF parsing remains the fallback.
"""
import base64
import gzip
import io
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urljoin, urlsplit

import httpx
import pymupdf as fitz
from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from PIL import Image, ImageDraw, ImageFont

from app.core.config import get_settings
from app.services.ingest.builder import SourceBuilder
from app.services.ingest.pdf_tables import TABLE_UNAVAILABLE, locate_table
from app.services.ingest.render_svg import ChromiumRenderer
from app.services.ingest.metadata import USER_AGENT

log = logging.getLogger(__name__)
LATEXML_IMAGE = "papermaxxing-latexml:local"
MAX_DOWNLOAD = 60 * 1024 * 1024
MAX_UNPACKED = 180 * 1024 * 1024
MAX_FILES = 3000
MAX_PIXELS = 16_000_000
_ID = re.compile(r"(?:\d{4}\.\d{4,5}|[a-zA-Z-]+(?:\.[a-zA-Z]{2})?/\d{7})(?:v\d+)?\Z")
_LABEL = re.compile(r"^(?:Figure|Fig\.?|Table|Tab\.?)\s+[A-Z]?\d", re.I)


def _url(arxiv_id: str, route: str) -> str:
    if not _ID.fullmatch(arxiv_id):
        raise ValueError("Invalid arXiv ID")
    return f"https://arxiv.org/{route}/{arxiv_id}"


def _fetch(client, url, limit=MAX_DOWNLOAD, deadline=None):
    """Bound downloads and validate every redirect."""
    deadline = deadline or time.monotonic() + 60
    for _ in range(5):
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in ("arxiv.org", "export.arxiv.org", "www.arxiv.org"):
            raise ValueError("Non-arXiv asset or redirect")
        if time.monotonic() > deadline:
            raise TimeoutError("arXiv fetch exceeded time budget")
        with client.stream("GET", url, follow_redirects=False) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["location"])
                continue
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > limit or time.monotonic() > deadline:
                    raise ValueError("arXiv response exceeded size/time budget")
            return bytes(data), str(response.url)
    raise ValueError("Too many redirects")


def _pdf_image(doc):
    if doc.page_count != 1:
        raise ValueError("Expected single-page figure asset")
    page = doc[0]
    scale = min(300 / 72, (MAX_PIXELS / max(1, page.rect.width * page.rect.height)) ** 0.5)
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _image(data):
    if data.startswith(b"%PDF-"):
        with fitz.open(stream=data, filetype="pdf") as doc:
            return _pdf_image(doc)
    if b"<svg" in data[:4096].lower():
        # Accept the ordinary SVG 1.0/1.1 public declaration without loading a DTD.
        # Never resolve entities, external resources, scripts or arbitrary SVG CSS imports.
        data = re.sub(
            rb'<!DOCTYPE\s+svg\s+PUBLIC\s+["\x27]-//W3C//DTD SVG 1\.[01]//EN["\x27]\s+["\x27]https?://www\.w3\.org/Graphics/SVG/1\.[01]/DTD/svg1[01]\.dtd["\x27]\s*>',
            b"", data, count=1, flags=re.I,
        )
        if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
            raise ValueError("Unsupported SVG declaration")
        root = ET.fromstring(data)
        local = lambda name: name.rsplit("}", 1)[-1].lower()
        if local(root.tag) != "svg":
            raise ValueError("Expected an SVG root")
        def check_css(value):
            if "\\" in value or "@" in value or re.search(r"(?:https?:|file:|javascript:)", value, re.I):
                raise ValueError("Unsupported SVG CSS")
            for target in re.findall(r"url\s*\((.*?)\)", value, re.I | re.S):
                if not re.fullmatch(r"#[\w.:-]+", target.strip(" \t\r\n'\"")):
                    raise ValueError("External SVG CSS reference")
        for tag in root.iter():
            name = local(tag.tag)
            if name in ("script", "foreignobject", "iframe", "object", "embed", "link", "animate", "set", "animatetransform", "animatemotion"):
                raise ValueError(f"Unsupported SVG element: {name}")
            if name == "style":
                check_css(tag.text or "")
            for attr, value in tag.attrib.items():
                key = local(attr)
                if key.startswith("on") or key == "base":
                    raise ValueError("Unsupported SVG attribute")
                if key in ("href", "src"):
                    if not re.fullmatch(r"#[\w.:-]+", value) and not re.fullmatch(r"data:image/(?:png|jpeg|gif);base64,[A-Za-z0-9+/=\s]+", value):
                        raise ValueError("External SVG reference")
                elif key == "style" or "url" in value.lower():
                    check_css(value)
        with fitz.open(stream=data, filetype="svg") as doc:
            with fitz.open(stream=doc.convert_to_pdf(), filetype="pdf") as pdf:
                return _pdf_image(pdf)
    with Image.open(io.BytesIO(data)) as im:
        if im.width * im.height > MAX_PIXELS:
            raise ValueError("Figure asset too large")
        rgba = im.convert("RGBA")
        rgb = Image.new("RGB", rgba.size, "white")
        rgb.paste(rgba, mask=rgba.getchannel("A"))
        return rgb


def _render_panel(data, chromium_renderer=None):
    try:
        return _image(data)
    except Exception as exc:
        if chromium_renderer is None or b"<svg" not in data[:4096].lower():
            raise
        log.info("Local SVG conversion failed (%s); trying Chromium", exc)
        return chromium_renderer.render(data)


def _chromium_renderer():
    return ChromiumRenderer(get_settings().chromium_svg_max_panels)


def _missing_panel():
    image = Image.new("RGB", (640, 100), "#f0f0f0")
    draw = ImageDraw.Draw(image)
    draw.text((18, 40), "Figure panel unavailable - see original PDF", fill="#333333")
    return image


def _embedded_image(src):
    if not src.startswith("data:"):
        return None
    match = re.fullmatch(r"data:image/(?:png|jpeg|gif|svg\+xml);base64,([A-Za-z0-9+/=\s]+)", src)
    if not match or len(src) > MAX_DOWNLOAD:
        raise ValueError("Unsupported embedded image")
    return base64.b64decode(re.sub(r"\s+", "", match[1]), validate=True)


def _combine(images, columns=1):
    if not images:
        raise ValueError("Figure has no supported assets")
    columns = max(1, min(columns, len(images)))
    def geometry():
        rows = [images[i:i + columns] for i in range(0, len(images), columns)]
        widths = [max(row[j].width for row in rows if j < len(row)) for j in range(columns)]
        return rows, sum(widths), sum(max(im.height for im in row) for row in rows)
    rows, width, height = geometry()
    if width * height > MAX_PIXELS:
        ratio = (MAX_PIXELS / (width * height)) ** 0.5
        images = [i.resize((max(1, int(i.width * ratio)), max(1, int(i.height * ratio))), Image.Resampling.LANCZOS) for i in images]
        rows, width, height = geometry()
    canvas = Image.new("RGB", (width, height), "white")
    widths = [max(row[j].width for row in rows if j < len(row)) for j in range(columns)]
    y = 0
    for row in rows:
        x = 0
        for j, image in enumerate(row):
            canvas.paste(image, (x + (widths[j] - image.width) // 2, y))
            x += widths[j]
        y += max(im.height for im in row)
    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()


def _math_tex(node):
    ann = node.find("annotation", attrs={"encoding": "application/x-tex"})
    tex = (node.get("alttext") or (ann.get_text() if ann else "")).strip()
    # Some sources already delimit the annotation.
    for start, end in ((r"\(", r"\)"), (r"\[", r"\]"), ("$$", "$$"), ("$", "$")):
        if tex.startswith(start) and tex.endswith(end) and len(tex) > len(start) + len(end):
            return tex[len(start):-len(end)].strip()
    return tex


def _text(node, *, display_math=False):
    """Preserve word adjacency; avoid duplicated MathML annotations."""
    def visit(n):
        if isinstance(n, Comment):
            return ""
        if isinstance(n, NavigableString):
            return str(n)
        if not isinstance(n, Tag):
            return ""
        if n.name == "math":
            tex = _math_tex(n)
            if not tex:
                # No TeX annotation: preserve readable MathML text rather than invent TeX.
                return "".join(c.get_text(" ", strip=True) for c in n.children if isinstance(c, Tag) and c.name != "annotation") or n.get_text(" ", strip=True)
            if display_math or n.get("display") == "block":
                return r"\[" + tex + r"\]"
            return r"\(" + tex + r"\)"
        if n.name in ("script", "style", "annotation", "img"):
            return n.get("alt", "") if n.name == "img" else ""
        if n.name == "br":
            return " "
        return "".join(visit(c) for c in n.children)
    return re.sub(r"\s+", " ", visit(node)).strip()


def _equation_text(node):
    """Keep a standalone equation intact, including its original number."""
    maths = [node] if node.name == "math" else node.find_all("math")
    text = _text(node, display_math=True)
    if len(maths) == 1:
        tex = _math_tex(maths[0])
        # Match only a simple, existing equation label. Other equation groups
        # retain all their original text and separately delimited math.
        if tex:
            match = re.fullmatch(r"\s*(?:\(([A-Za-z0-9.]+)\)\s*)?\\\[(.*?)\\\]\s*(?:\(([A-Za-z0-9.]+)\))?\s*([.,;]?)\s*", text, re.S)
            if match and (match[1] or match[3]) and r"\tag" not in tex:
                return r"\[" + tex + r"\tag{" + (match[1] or match[3]) + "}" + r"\]" + match[4]
    return text


def _table(node):
    """Expand row/col spans into a rectangular pipe table."""
    rows = [row for row in node.find_all("tr") if row.find_parent("table") is node]
    if not rows or len(rows) > 500:
        raise ValueError("Missing or oversized table")
    grid = []
    def slot(y, x):
        while len(grid) <= y:
            grid.append([])
        while len(grid[y]) <= x:
            grid[y].append(None)
    for y, row in enumerate(rows):
        x = 0
        for cell in row.find_all(["td", "th"], recursive=False):
            slot(y, x)
            while grid[y][x] is not None:
                x += 1
                slot(y, x)
            rs, cs = int(cell.get("rowspan", 1)), int(cell.get("colspan", 1))
            if not (1 <= rs <= 100 and 1 <= cs <= 100 and x + cs <= 100):
                raise ValueError("Unsupported table spans")
            value = _text(cell).replace("|", "¦")
            for dy in range(rs):
                for dx in range(cs):
                    slot(y + dy, x + dx)
                    if grid[y + dy][x + dx] is not None:
                        raise ValueError("Overlapping table cells")
                    grid[y + dy][x + dx] = value if dx == dy == 0 else ""
            x += cs
    width = max(map(len, grid), default=0)
    if not width:
        raise ValueError("Empty table")
    def line(row):
        return "| " + " | ".join((v or "") for v in row + [""] * (width - len(row))) + " |"
    return "\n".join([line(grid[0]), line(["---"] * width)] + [line(r) for r in grid[1:]])


_IMAGE_OBJECT_TYPES = {"image/svg+xml", "image/png", "image/jpeg", "image/gif", "image/webp"}


def _figure_caption(node):
    # A nested panel's '(a)' caption is not the enclosing figure's caption.
    return next((cap for cap in node.select('figcaption, caption, .ltx_caption')
                 if cap.find_parent(['figure', 'table']) is node), None)


def _figure_columns(node, panels):
    cells = [panel.find_parent(class_='ltx_flex_cell') for panel in panels]
    for columns in (2, 3, 4):
        if cells and all(cell is not None and f'ltx_flex_size_{columns}' in cell.get('class', [])
                         and node in cell.parents for cell in cells):
            return columns
    return 1


def _panel_caption(panel, figure):
    owner = panel.find_parent('figure')
    if owner is None or owner is figure:
        return ''
    caption = _figure_caption(owner)
    return _text(caption) if caption else ''


def _captioned_panel(image, caption):
    """Keep the original subfigure label/description with its own pixels."""
    if not caption:
        return image
    size = max(14, min(100, image.width // 20))
    font = None
    for name in ('arial.ttf', 'DejaVuSans.ttf'):
        try:
            font = ImageFont.truetype(name, size)
            break
        except OSError:
            pass
    font = font or ImageFont.load_default(size=size)
    draw = ImageDraw.Draw(image)
    lines, line = [], ''
    # Measure actual glyphs so descriptive subcaptions wrap without clipping.
    for word in caption.split():
        candidate = (line + ' ' + word).strip()
        if line and draw.textlength(candidate, font=font) > max(1, image.width - 16):
            lines.append(line)
            line = word
        else:
            line = candidate
    if line:
        lines.append(line)
    step = int(size * 1.4)
    result = Image.new('RGB', (image.width, image.height + step * len(lines) + 12), 'white')
    result.paste(image, (0, 0))
    draw = ImageDraw.Draw(result)
    for i, line in enumerate(lines):
        draw.text((image.width / 2, image.height + 6 + i * step), line, fill='black', font=font, anchor='mt')
    return result


def _compose_figure(images, node, panels):
    columns = _figure_columns(node, panels)
    if columns > 1:
        # Asset pixel sizes do not encode their intended size on the page.
        # Give all panels equal-width cells and one shared caption baseline.
        width = max(image.width for image in images)
        images = [image.resize((width, max(1, round(image.height * width / image.width))),
                               Image.Resampling.LANCZOS) for image in images]
        height = max(image.height for image in images)
        aligned = []
        for image in images:
            cell = Image.new('RGB', (width, height), 'white')
            cell.paste(image, (0, (height - image.height) // 2))
            aligned.append(cell)
        images = aligned
    images = [_captioned_panel(image, _panel_caption(panels[i], node) if i < len(panels) else '')
              for i, image in enumerate(images)]
    return _combine(images, columns)


def _image_object(node):
    # Only fetch explicitly image-typed objects, never HTML documents, plugins,
    # iframes or arbitrary embedded resources. The normal asset resolver still
    # enforces allowed hosts, paths and download limits.
    return (
        node.name == "object"
        and node.get("type", "").split(";", 1)[0].strip().lower() in _IMAGE_OBJECT_TYPES
        and bool(node.get("data", "").strip())
    )


def parse_html_document(html, builder: SourceBuilder, resolve_asset, *, chromium_renderer=None):
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one("article.ltx_document, article, main") or soup.body
    if root is None:
        raise ValueError("Not an article")
    title = root.select_one(".ltx_title_document, h1.title") or soup.select_one("h1.title")
    if title:
        builder.doc.title = _text(title)
    counts = {"figure": 0, "table": 0}
    body_paragraphs = 0

    def visual(node, kind):
        cap = _figure_caption(node)
        caption = _text(cap) if cap else ""
        counts[kind] += 1
        if not _LABEL.match(caption):
            caption = f"{kind.title()} {counts[kind]}: {caption}".rstrip(": ")
        if kind == "table":
            table = node if node.name == "table" else node.find("table")
            try:
                if table is None:
                    raise ValueError("Missing table structure")
                builder.visual("table", None, None, caption=caption, table_markdown=_table(table))
            except Exception as exc:
                log.warning("Could not extract %s: %s", caption[:100], exc)
                try:
                    location = locate_table(builder.pdf, caption)
                except Exception:
                    log.warning("PDF table fallback failed for %s", caption[:100], exc_info=True)
                    location = None
                if location:
                    page, rect = location
                    builder.visual("table", page, rect, caption=caption, table_markdown=TABLE_UNAVAILABLE)
                    # Only remove the placeholder if the PDF crop succeeded.
                    if builder.doc.figures[-1].image:
                        builder.doc.figures[-1].table_markdown = None
                else:
                    builder.visual("table", None, None, caption=caption, table_markdown=TABLE_UNAVAILABLE)
            return

        # Preserve document order. Do not double-count fallback images inside
        # an image object, or SVGs used in captions/math.
        panels = [
            panel for panel in node.find_all(["img", "svg", "object"])
            if not panel.find_parent(["figcaption", "caption", "math", "svg"])
            and not (cap and cap in panel.parents)
            and not any(_image_object(parent) for parent in panel.parents if parent is not node)
            and (panel.name == "svg" or (panel.name == "img" and panel.get("src")) or _image_object(panel))
        ]
        images = []
        # Bound memory per figure; keep partial results and clearly mark failed panels.
        for panel in panels[:20]:
            try:
                if panel.name in ("img", "object"):
                    src = panel["data" if panel.name == "object" else "src"]
                    data = _embedded_image(src)
                    image = _render_panel(data if data is not None else resolve_asset(src), chromium_renderer)
                else:
                    if not panel.get("xmlns"):
                        panel["xmlns"] = "http://www.w3.org/2000/svg"
                    image = _render_panel(str(panel).encode("utf-8"), chromium_renderer)
                if image.width * image.height > 2_000_000:
                    ratio = (2_000_000 / (image.width * image.height)) ** 0.5
                    image.thumbnail((max(1, int(image.width * ratio)), max(1, int(image.height * ratio))), Image.Resampling.LANCZOS)
                images.append(image)
            except Exception as exc:
                log.warning("Could not extract panel of %s: %s", caption[:100], exc)
                images.append(_missing_panel())
        if len(panels) > 20:
            log.warning("Panel limit exceeded for %s", caption[:100])
            images.append(_missing_panel())
        if images:
            builder.visual("figure", None, None, caption=caption, asset_png=_compose_figure(images, node, panels))
        else:
            # LaTeXML can represent figures as text boxes or layout tables rather
            # than external images. Keep the content and its original figure label.
            if cap:
                cap.extract()
            table = node.find("table")
            markdown = None
            if table:
                try:
                    markdown = _table(table)
                except Exception as exc:
                    log.warning("Could not extract layout table in %s: %s", caption[:100], exc)
            text = _text(node)
            if not markdown and not text:
                log.warning("No recognized visual assets for %s", caption[:100])
            builder.visual("figure", None, None, caption=caption,
                           table_markdown=markdown or ("| Content |\n| --- |\n| " + text.replace("|", "¦") + " |" if text else "| Figure unavailable - see original PDF |\n| --- |"))

    def walk(node):
        nonlocal body_paragraphs
        if not isinstance(node, Tag):
            return
        classes = set(node.get("class", []))
        if classes & {"ltx_bibliography", "ltx_TOC", "ltx_authors", "ltx_dates", "ltx_page_footer", "ltx_page_header", "ltx_title_document", "ltx_caption", "ltx_tag_abstract", "title", "abstract-title", "author", "date"} or node.name in ("nav", "script", "style", "header", "footer", "figcaption", "caption") or node.get("id") == "refs":
            return
        if classes & {"ltx_abstract", "abstract"}:
            builder.heading("Abstract")
            for child in node.children:
                walk(child)
            return
        if "ltx_keywords" in classes:
            # LaTeXML puts keyword text directly after the heading, without a
            # paragraph wrapper. The generic walker ignores bare text nodes.
            keywords = BeautifulSoup(str(node), "html.parser")
            title = keywords.find(["h1", "h2", "h3", "h4", "h5", "h6"])
            label = _text(title) if title else "Index Terms"
            if title:
                title.decompose()
            builder.heading(label, level_hint=5)
            text = _text(keywords)
            if text:
                builder.text(text)
                body_paragraphs += 1
            return
        if node.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = _text(node)
            if text and text.lower() != "abstract":
                level = int(node.name[1]) - (1 if any(c.startswith("ltx_title") for c in classes) else 0)
                builder.heading(text, level_hint=max(1, level))
            return
        if builder._stopped:
            for child in node.children:
                walk(child)
            return
        if node.name == "figure" or classes & {"ltx_figure", "ltx_table"}:
            cap = _figure_caption(node)
            caption = _text(cap) if cap else ""
            kind = "table" if "ltx_table" in classes or re.match(r"^(?:Table|Tab\.?)\s", caption, re.I) else "figure"
            visual(node, kind)
            return
        if node.name == "math" or classes & {"ltx_equation", "ltx_equationgroup", "ltx_eqn_table"}:
            text = _equation_text(node)
            if text:
                builder.text(text, kind="equation")
            return
        if node.name == "table":
            visual(node, "table")
            return
        if node.name in ("p", "li") or "ltx_para" in classes and not node.find(["p", "figure", "table", "div"]):
            if node.find(["figure", "table", "ul", "ol"]):
                # Preserve inline text preceding/following nested structures.
                buf = []
                def flush():
                    if buf:
                        builder.text("".join(buf), kind="list_item" if node.name == "li" else "text")
                        buf.clear()
                for child in node.children:
                    if isinstance(child, Comment):
                        continue
                    if isinstance(child, NavigableString):
                        buf.append(str(child))
                    elif child.name in ("span", "a", "strong", "em", "b", "i", "math", "code"):
                        buf.append(_text(child))
                    else:
                        flush()
                        walk(child)
                flush()
                return
            text = _text(node)
            if text:
                builder.text(text, kind="list_item" if node.name == "li" else "text")
                body_paragraphs += 1
            return
        for child in node.children:
            walk(child)

    walk(root)
    if not builder.doc.title or body_paragraphs < 2 or not any(s.level > 0 and s.title.lower() != "abstract" for s in builder.doc.sections):
        raise ValueError("HTML does not contain a structured paper")


def parse_arxiv_html(arxiv_id: str, builder: SourceBuilder):
    chromium = _chromium_renderer()
    # Allow time for Chromium without exhausting the asset download budget.
    deadline = time.monotonic() + (270 if chromium.max_calls else 90)
    with httpx.Client(timeout=httpx.Timeout(20, connect=8), headers={"User-Agent": USER_AGENT}) as client:
        html, base = _fetch(client, _url(arxiv_id, "html"), 15 * 1024 * 1024, deadline)
        total = 0
        cache = {}
        def asset(src):
            nonlocal total
            url = urljoin(base, src)
            if not urlsplit(url).path.startswith("/html/"):
                raise ValueError("Unexpected HTML asset path")
            if url not in cache:
                data, _ = _fetch(client, url, min(MAX_DOWNLOAD, MAX_UNPACKED - total), deadline)
                total += len(data)
                cache[url] = data
            return cache[url]
        with chromium:
            parse_html_document(html, builder, asset, chromium_renderer=chromium if chromium.max_calls else None)


def _safe_path(root, name):
    posix = PurePosixPath(unquote(name))
    if posix.is_absolute() or ".." in posix.parts or "\\" in name:
        raise ValueError("Unsafe source path")
    path = (root / str(posix)).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Unsafe source path")
    return path


def extract_source(data, root):
    """Reject traversal, links, special files, and oversized archives."""
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
    except tarfile.ReadError:
        if data.startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
                data = gz.read(MAX_UNPACKED + 1)
        if len(data) > MAX_UNPACKED or b"\\documentclass" not in data:
            raise ValueError("Not a TeX source archive")
        (root / "main.tex").write_bytes(data)
        return
    total = 0
    with archive:
        for count, member in enumerate(archive, 1):
            if count > MAX_FILES:
                raise ValueError("Too many source files")
            target = _safe_path(root, member.name)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise ValueError("Non-regular archive entry")
            total += member.size
            if total > MAX_UNPACKED:
                raise ValueError("Source archive too large")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, target.open("xb") as dest:
                shutil.copyfileobj(source, dest)


def _convert_latexml(root: Path, main: Path, output: Path):
    """Run LaTeXML against untrusted author sources in an isolated container.

    No host credentials, network, Docker socket, or writable source mount are
    exposed. The image is explicitly built by the developer, never auto-pulled.
    """
    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("LaTeXML requires Docker and the local papermaxxing-latexml image")
    name = f"papermaxxing-latexml-{uuid.uuid4().hex}"
    workdir = "/source/" + main.parent.relative_to(root).as_posix()
    cmd = [
        docker, "run", "--rm", "--pull=never", "--name", name,
        "--network=none", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--pids-limit=128",
        "--memory=2g", "--cpus=2", "--ulimit", "fsize=67108864:67108864",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m",
        "--user", f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else "65534:65534",
        "--mount", f"type=bind,src={root},dst=/source,readonly",
        "--mount", f"type=bind,src={output},dst=/output",
        "--workdir", workdir, "-e", "HOME=/tmp",
        LATEXML_IMAGE, "latexmlc", "--format=html5", "--pmml", "--mathtex", "--timeout=120",
        "--destination=/output/paper.html", "./" + main.name,
    ]
    try:
        with tempfile.TemporaryFile() as errors:
            result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=errors,
                                    timeout=150, check=False)
            errors.seek(max(0, errors.seek(0, os.SEEK_END) - 6000))
            detail = errors.read().decode(errors="replace").strip()
        if result.returncode:
            raise RuntimeError(f"LaTeXML exit {result.returncode}: {detail}")
        if detail:
            log.debug("LaTeXML diagnostics: %s", detail)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("LaTeXML conversion exceeded 150 seconds") from exc
    finally:
        # A timed-out Docker CLI does not necessarily terminate its container.
        try:
            subprocess.run([docker, "rm", "-f", name], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            log.warning("Could not clean up LaTeXML container %s", name)


def parse_arxiv_tex(arxiv_id: str, builder: SourceBuilder):
    if not shutil.which("docker"):
        raise RuntimeError("Docker not installed; skipping isolated LaTeXML fallback")
    with httpx.Client(timeout=httpx.Timeout(30, connect=8), headers={"User-Agent": USER_AGENT}) as client:
        data, _ = _fetch(client, _url(arxiv_id, "src"))
    with tempfile.TemporaryDirectory(prefix="papermaxxing-tex-") as temp:
        root = Path(temp) / "source"
        output = Path(temp) / "output"
        root.mkdir()
        output.mkdir()
        extract_source(data, root)
        mains = []
        for path in root.rglob("*.tex"):
            raw = path.read_bytes()
            if b"\\documentclass" in raw and b"\\begin{document}" in raw:
                mains.append(path)
        if len(mains) != 1:
            raise ValueError("Could not identify a unique main TeX file")
        main = mains[0]
        _convert_latexml(root, main, output)
        html = _safe_path(output, "paper.html")
        if not html.is_file() or html.stat().st_size > MAX_DOWNLOAD:
            raise ValueError("Missing or oversized LaTeXML HTML")
        def asset(src):
            parts = urlsplit(src)
            if parts.scheme or parts.netloc:
                raise ValueError("External TeX asset")
            name = unquote(parts.path)
            for directory in (output, main.parent, root):
                path = _safe_path(directory, name)
                candidates = [path]
                if not path.suffix:
                    candidates.extend(path.with_suffix(ext) for ext in (".pdf", ".png", ".jpg", ".jpeg", ".svg"))
                for candidate in candidates:
                    if candidate.is_file() and candidate.resolve().is_relative_to(directory.resolve()) and candidate.stat().st_size <= MAX_DOWNLOAD:
                        return candidate.read_bytes()
            raise ValueError("Missing or oversized TeX asset")
        with _chromium_renderer() as chromium:
            parse_html_document(html.read_bytes(), builder, asset, chromium_renderer=chromium if chromium.max_calls else None)
