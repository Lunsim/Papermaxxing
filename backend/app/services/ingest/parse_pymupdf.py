"""PyMuPDF parser (fast fallback, no ML). Heuristics:

- body font size = most common size by characters; headings = short blocks that
  are bigger or bold, or match "3.2 Title" / known section names;
- page headers/footers/page numbers dropped by position;
- figures: a "Figure N:" / "Table N:" caption block; the image is the region
  above (figures) or below (tables) the caption up to the nearest body text.
"""

import re
from collections import Counter
from pathlib import Path
from typing import Callable

import pymupdf as fitz

from app.services.ingest.builder import SourceBuilder, clean_text

_KNOWN_HEADINGS = re.compile(
    r"^((\d+(\.\d+)*\.?|[A-Z]\.)\s+)?(abstract|introduction|background|related work|method(s|ology)?|approach|"
    r"experiments?|results|discussion|conclusions?|limitations|acknowledg(e)?ments?|references|appendix.*)$",
    re.I,
)
_NUMBERED_HEADING = re.compile(r"^(\d+(\.\d+)*\.?|[A-Z](\.\d+)+)\s+[A-Z]")
_CAPTION = re.compile(r"^\s*(Figure|Fig\.|Table)\s*\d+", re.I)


def _blocks(page: fitz.Page):
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        # Skip rotated text (e.g. the arXiv ID printed sideways in the margin).
        b["lines"] = [ln for ln in b["lines"] if abs(ln.get("dir", (1, 0))[1]) < 0.1]
        spans = [s for line in b["lines"] for s in line["spans"] if s["text"].strip()]
        if not spans:
            continue
        text = "\n".join("".join(s["text"] for s in line["spans"]) for line in b["lines"])
        size = max(Counter({round(s["size"], 1): len(s["text"]) for s in spans}).items(), key=lambda kv: kv[1])[0]
        bold = all(("Bold" in s["font"]) or (s["flags"] & 16) for s in spans)
        yield fitz.Rect(b["bbox"]), text, size, bold


def parse_with_pymupdf(pdf: Path, builder: SourceBuilder, progress: Callable[[float, str], None]) -> None:
    doc = fitz.open(pdf)
    sizes: Counter[float] = Counter()
    for page in doc:
        for _, text, size, _ in _blocks(page):
            sizes[size] += len(text)
    body = sizes.most_common(1)[0][0] if sizes else 10.0

    # Title = the largest text on page 1 (decided up front so stray lines above it aren't mistaken for it).
    first = list(_blocks(doc[0])) if doc.page_count else []
    title_block = max(first, key=lambda b: b[2], default=None)
    if title_block and title_block[2] >= body * 1.3:
        builder.doc.title = clean_text(title_block[1])

    for pno, page in enumerate(doc, start=1):
        progress(pno / max(doc.page_count, 1), f"Reading page {pno} of {doc.page_count}…")
        h = page.rect.height
        blocks = [b for b in _blocks(page) if not (b[0].y1 < h * 0.06 or b[0].y0 > h * 0.94)]
        body_blocks = [b for b in blocks if not _CAPTION.match(b[1])]
        for rect, raw, size, bold in blocks:
            text = clean_text(raw)
            if not text or re.fullmatch(r"\d+", text):
                continue
            words = len(text.split())
            if pno == 1 and title_block and rect == title_block[0]:
                continue
            if _CAPTION.match(text):
                is_table = text.lower().startswith("tab")
                region = _visual_region(page, rect, body_blocks, above=not is_table)
                builder.visual("table" if is_table else "figure", pno, region, caption=text)
                continue
            is_heading = words <= 12 and (
                _KNOWN_HEADINGS.match(text)
                or ((size >= body * 1.08 or bold) and (_NUMBERED_HEADING.match(text) or size >= body * 1.15))
            )
            if is_heading:
                builder.heading(text, pno)
            else:
                builder.text(raw, pno)
    doc.close()


def _visual_region(page: fitz.Page, caption: fitz.Rect, body_blocks, above: bool) -> tuple[float, float, float, float] | None:
    """Region between the caption and the nearest body text in the same column."""
    col = [b[0] for b in body_blocks if b[0].x0 < caption.x1 and b[0].x1 > caption.x0 and b[0] != caption]
    x0, x1 = min(caption.x0, page.rect.width * 0.08), max(caption.x1, page.rect.width * 0.92)
    if caption.width < page.rect.width * 0.55:  # single column caption
        x0, x1 = caption.x0 - 4, caption.x1 + 4
    if above:
        prev = [r.y1 for r in col if r.y1 <= caption.y0 + 1]
        top = max(prev) if prev else page.rect.height * 0.06
        bottom = caption.y0
    else:
        nxt = [r.y0 for r in col if r.y0 >= caption.y1 - 1]
        top = caption.y1
        bottom = min(nxt) if nxt else page.rect.height * 0.94
    if bottom - top < 30:
        return None
    return (x0, top, x1, bottom)
