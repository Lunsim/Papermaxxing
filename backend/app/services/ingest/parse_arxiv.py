"""Read arXiv HTML or convert original TeX with Pandoc, without compiling TeX.

Both use the same SourceBuilder adapter. PDF parsing remains the fallback.
"""
import gzip
import io
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urljoin, urlsplit

import httpx
import pymupdf as fitz
from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from PIL import Image

from app.services.ingest.builder import SourceBuilder
from app.services.ingest.metadata import USER_AGENT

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
    if b"<svg" in data[:4096]:
        # Reject SVGs with external resources, scripts, or DTDs.
        soup = BeautifulSoup(data, "html.parser")
        svg = soup.find("svg")
        if not svg or b"<!DOCTYPE" in data.upper() or svg.find(["script", "foreignobject"]):
            raise ValueError("Unsupported SVG")
        for tag in svg.find_all(True):
            for attr, val in tag.attrs.items():
                if attr in ("href", "xlink:href") and not str(val).startswith(("#", "data:image/")):
                    raise ValueError("External SVG reference")
                if attr.startswith("on") or "url(" in str(val) and "url(#" not in str(val):
                    raise ValueError("Unsupported SVG attribute")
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


def _combine(images):
    if not images:
        raise ValueError("Figure has no supported assets")
    width, height = max(i.width for i in images), sum(i.height for i in images)
    if width * height > MAX_PIXELS:
        ratio = (MAX_PIXELS / (width * height)) ** 0.5
        images = [i.resize((max(1, int(i.width * ratio)), max(1, int(i.height * ratio))), Image.Resampling.LANCZOS) for i in images]
        width, height = max(i.width for i in images), sum(i.height for i in images)
    canvas = Image.new("RGB", (width, height), "white")
    y = 0
    for image in images:
        canvas.paste(image, ((width - image.width) // 2, y))
        y += image.height
    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()


def _text(node):
    """Preserve word adjacency; avoid duplicated MathML annotations."""
    def visit(n):
        if isinstance(n, Comment):
            return ""
        if isinstance(n, NavigableString):
            return str(n)
        if not isinstance(n, Tag):
            return ""
        if n.name == "math":
            ann = n.find("annotation", attrs={"encoding": "application/x-tex"})
            return n.get("alttext") or (ann.get_text() if ann else n.get_text(" ", strip=True))
        if n.name in ("script", "style", "annotation", "img"):
            return n.get("alt", "") if n.name == "img" else ""
        if n.name == "br":
            return " "
        return "".join(visit(c) for c in n.children)
    return re.sub(r"\s+", " ", visit(node)).strip()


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


def parse_html_document(html, builder: SourceBuilder, resolve_asset):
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
        cap = node.select_one("figcaption, caption, .ltx_caption")
        caption = _text(cap) if cap else ""
        counts[kind] += 1
        if not _LABEL.match(caption):
            caption = f"{kind.title()} {counts[kind]}: {caption}".rstrip(": ")
        if kind == "table":
            table = node if node.name == "table" else node.find("table")
            if table is None:
                raise ValueError("Missing table structure")
            builder.visual("table", None, None, caption=caption, table_markdown=_table(table))
            return
        imgs = [im for im in node.find_all("img") if im.get("src") and not im.find_parent(["figcaption", "caption"])]
        svgs = [svg for svg in node.find_all("svg") if not svg.find_parent(["figcaption", "caption"])]
        if len(imgs) + len(svgs) > 20:
            raise ValueError("Too many figure panels")
        images = [_image(resolve_asset(im["src"])) for im in imgs]
        images.extend(_image(str(svg).encode("utf-8")) for svg in svgs)
        if images:
            builder.visual("figure", None, None, caption=caption, asset_png=_combine(images))
        else:
            # Some authors use text boxes, rather than image files, as figures.
            # Preserve the text as a structured block instead of dropping it.
            if cap:
                cap.extract()
            text = _text(node)
            if not text:
                raise ValueError("Figure has no supported assets or text")
            builder.visual("figure", None, None, caption=caption,
                           table_markdown="| Content |\n| --- |\n| " + text.replace("|", "¦") + " |")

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
            kind = "table" if "ltx_table" in classes or (node.find("table") and not node.find("img")) else "figure"
            visual(node, kind)
            return
        if node.name == "math" or classes & {"ltx_equation", "ltx_equationgroup", "ltx_eqn_table"}:
            text = _text(node)
            if text:
                builder.text(text)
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
    deadline = time.monotonic() + 90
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
        parse_html_document(html, builder, asset)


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


def _flatten_tex(path, root, stack=(), budget=None):
    if budget is None:
        budget = [MAX_DOWNLOAD]
    if path in stack or len(stack) >= 20:
        raise ValueError("Recursive TeX input")
    budget[0] -= path.stat().st_size
    if budget[0] < 0:
        raise ValueError("Expanded TeX too large")
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?<!\\)%[^\n]*", "", text)
    def include(match):
        name = match.group(1).strip()
        if not Path(name).suffix:
            name += ".tex"
        target = _safe_path(root, name)
        if not target.is_file():
            target = _safe_path(root, str(path.parent.relative_to(root) / name))
        return _flatten_tex(target, root, (*stack, path), budget)
    return re.sub(r"\\(?:input|include)\s*\{([^{}]+)\}", include, text)


def parse_arxiv_tex(arxiv_id: str, builder: SourceBuilder):
    pandoc = shutil.which("pandoc")
    if not pandoc:
        raise RuntimeError("Pandoc 3.x is not installed")
    with httpx.Client(timeout=httpx.Timeout(30, connect=8), headers={"User-Agent": USER_AGENT}) as client:
        data, _ = _fetch(client, _url(arxiv_id, "src"))
    with tempfile.TemporaryDirectory(prefix="papermaxxing-tex-") as temp:
        root = Path(temp)
        extract_source(data, root)
        mains = []
        for path in root.rglob("*.tex"):
            raw = path.read_bytes()
            if b"\\documentclass" in raw and b"\\begin{document}" in raw:
                mains.append(path)
        if len(mains) != 1:
            raise ValueError("Could not identify a unique main TeX file")
        main = mains[0]
        tex = _flatten_tex(main, root)
        # Parse only: do not execute TeX, filters, or arbitrary author commands.
        result = subprocess.run(
            [pandoc, "--sandbox", "--from=latex", "--to=html5", "--standalone", "--mathml", "--number-sections"],
            input=tex.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=main.parent, timeout=60, check=True,
        )
        if len(result.stdout) > MAX_DOWNLOAD:
            raise ValueError("Converted TeX too large")
        def asset(src):
            if urlsplit(src).scheme or urlsplit(src).netloc:
                raise ValueError("External TeX asset")
            path = _safe_path(root, str(main.parent.relative_to(root) / unquote(src)))
            if not path.is_file():
                for ext in (".pdf", ".png", ".jpg", ".jpeg", ".svg"):
                    candidate = path.with_suffix(ext)
                    if candidate.is_file():
                        path = candidate
                        break
            if not path.is_file() or path.stat().st_size > MAX_DOWNLOAD:
                raise ValueError("Missing or oversized TeX asset")
            return path.read_bytes()
        parse_html_document(result.stdout, builder, asset)
