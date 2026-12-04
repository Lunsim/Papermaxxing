"""Locate a failed HTML table in the retained PDF without changing source IDs."""
import re

import pymupdf as fitz

TABLE_UNAVAILABLE = "| Table unavailable - see original PDF |\n| --- |"


def _normalized(text: str) -> str:
    return re.sub(r"[^\w]", "", text).casefold()


def locate_table(pdf, caption: str):
    """Return (1-based page, crop). Use the full page if bounds are uncertain.

    A unique caption match is required; body references must not select a page.
    This also handles code boxes presented as tables, which find_tables misses.
    """
    label = re.match(r"^(?:Table|Tab\.?)\s+([A-Z]?\d+)\b[\s:|.]*", caption, re.I)
    if not label:
        return None
    title = _normalized(caption[label.end():])[:48]
    if len(title) < 8:
        return None
    pattern = re.compile(r"^\s*(?:Table|Tab\.?)\s+" + re.escape(label[1]) + r"\b[\s:|.]*", re.I)
    matches = []
    for page in pdf:
        for block in page.get_text("blocks"):
            text = block[4]
            match = pattern.match(text)
            if match and _normalized(text[match.end():]).startswith(title):
                matches.append((page.number, fitz.Rect(block[:4])))
    if len(matches) != 1:
        return None
    page_index, caption_rect = matches[0]
    page = pdf[page_index]
    candidates = []

    def consider(rect):
        rect = fitz.Rect(rect) & page.rect
        if rect.width < 80 or rect.height < 30 or rect.height > page.rect.height * .8:
            return
        overlap = min(rect.x1, caption_rect.x1) - max(rect.x0, caption_rect.x0)
        gap = max(rect.y0 - caption_rect.y1, caption_rect.y0 - rect.y1)
        if overlap > 0 and -4 <= gap <= 40:
            candidates.append((max(0, gap), -rect.get_area(), rect))

    try:
        for drawing in page.get_drawings():
            consider(drawing["rect"])
        if not candidates:
            for table in page.find_tables().tables:
                consider(table.bbox)
    except Exception:
        # A page image remains useful if table geometry cannot be extracted.
        pass
    crop = min(candidates, key=lambda item: item[:2])[2] if candidates else page.rect
    return page_index + 1, tuple(crop)
