"""Docling parser (preferred): layout model → reading order, headings, figures,
tables with structure. Feeds a SourceBuilder.

Docling loads ML models on first use (slow once, then cached in-process).
OCR is off: we expect born-digital PDFs (arXiv, publisher PDFs).
"""

import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Callable

from app.services.ingest.builder import SourceBuilder

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _converter():
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    opts = PdfPipelineOptions()
    opts.do_ocr = False
    opts.do_table_structure = True
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})


def docling_version() -> str:
    try:
        from importlib.metadata import version

        return f"docling@{version('docling')}"
    except Exception:  # noqa: BLE001
        return "docling"


def parse_with_docling(pdf: Path, builder: SourceBuilder, progress: Callable[[float, str], None]) -> None:
    progress(0.0, "Reading the layout (first run downloads models, may take a minute)…")
    result = _converter().convert(str(pdf))
    doc = result.document
    progress(0.7, "Splitting into sentences…")
    fix = _hyphen_fixes(pdf)

    def rect_of(item):  # top-left-origin rect in PDF points, plus 1-based page
        if not item.prov:
            return None, None
        prov = item.prov[0]
        page_h = doc.pages[prov.page_no].size.height
        bb = prov.bbox.to_top_left_origin(page_height=page_h)
        return prov.page_no, (bb.l, bb.t, bb.r, bb.b)

    # Docling often splits one figure into several pictures (e.g. "(left) … (right) …").
    # Uncaptioned pictures are held back and merged into the next captioned picture on the same page.
    pending: list[tuple[int, tuple[float, float, float, float]]] = []

    def flush_pending() -> None:
        for pg, rc in pending:
            builder.visual("figure", pg, rc)
        pending.clear()

    # A short unnumbered "heading" right above a picture is usually a label printed on the figure.
    held: tuple[int | None, tuple[float, float, float, float] | None, str] | None = None

    for item, _level in doc.iterate_items():
        label = getattr(getattr(item, "label", None), "value", str(getattr(item, "label", "")))
        page, rect = rect_of(item)
        text = fix(getattr(item, "text", "") or "")

        if held is not None:
            h_page, h_rect, h_text = held
            held = None
            if label == "picture" and rect and h_rect and h_page == page and _just_above(h_rect, rect):
                pending.append((page or 1, h_rect))  # crop it with the figure, don't make it a section
            else:
                builder.heading(h_text, h_page)
        if label == "section_header" and len(text.split()) <= 6 and not re.match(r"^\s*(\d|[A-Z]\.)", text):
            held = (page, rect, text)
            continue

        if label == "picture":
            caption = item.caption_text(doc) or None
            if rect is None:
                continue
            if caption is None:
                if pending and pending[-1][0] != page:
                    flush_pending()
                pending.append((page or 1, rect))
                continue
            same_page = [rc for pg, rc in pending if pg == page]
            if same_page:
                xs0, ys0, xs1, ys1 = zip(*(same_page + [rect]))
                rect = (min(xs0), min(ys0), max(xs1), max(ys1))
                pending[:] = [(pg, rc) for pg, rc in pending if pg != page]
            flush_pending()
            builder.visual("figure", page or 1, rect, caption=caption)
            continue
        if label == "section_header" and rect and _touches_pending(page, rect, pending):
            # A label printed on the figure (e.g. a panel title) misread as a heading: crop it with the figure.
            pending.append((page or 1, rect))
        elif label in ("text", "paragraph", "section_header", "table"):
            flush_pending()

        if label in ("title",):
            builder.doc.title = builder.doc.title or text.strip() or None
        elif label == "section_header":
            builder.heading(text, page)
        elif label in ("text", "paragraph"):
            builder.text(text, page)
        elif label == "list_item":
            builder.text(text, page, kind="list_item")
        elif label == "footnote":
            builder.text(text, page, kind="footnote")
        elif label == "formula":
            builder.visual("equation", page or 1, rect, equation_text=text or None)
        elif label == "table":
            try:
                md = item.export_to_markdown(doc=doc)
            except Exception:  # noqa: BLE001
                md = None
            builder.visual("table", page or 1, rect, caption=item.caption_text(doc) or None, table_markdown=md or None)
        # captions are attached to their picture/table above; page headers/footers are skipped.
    if held is not None:
        builder.heading(held[2], held[0])
    flush_pending()


def _touches_pending(page, rect, pending) -> bool:
    """True if rect sits on/just above/inside an uncaptioned picture on the same page."""
    l, t, r, b = rect
    for pg, (pl, pt, pr, pb) in pending:
        if pg == page and r > pl and l < pr and b >= pt - 25 and t <= pb:
            return True
    return False


def _just_above(top_rect, pic_rect) -> bool:
    l, t, r, b = top_rect
    pl, pt, pr, pb = pic_rect
    return b <= pt + 5 and pt - b <= 40 and r > pl - 60 and l < pr + 60


def _hyphen_fixes(pdf: Path):
    """Docling joins every line-end hyphen ("English-\nto" -> "Englishto"). Put the hyphen back only for real
    compounds: both halves appear as standalone words elsewhere in the paper ("English-to", "PDE-guided").
    Word fragments ("Experi-\nments", "Diffu-\nsion") stay joined."""
    import pymupdf

    with pymupdf.open(pdf) as doc:
        pages = [page.get_text() for page in doc]
    words = standalone_words(pages)
    fixes: dict[str, str] = {}
    for text in pages:
        for a, b in re.findall(r"([A-Za-z]+)-\n([A-Za-z]+)", text):
            if len(a) > 1 and a.lower() in words and b.lower() in words:
                fixes[a + b] = f"{a}-{b}"
    if not fixes:
        return lambda t: t
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, sorted(fixes, key=len, reverse=True))) + r")\b")
    return lambda t: pattern.sub(lambda m: fixes[m.group(1)], t) if t else t


def standalone_words(pages: list[str]) -> set[str]:
    """Lower-cased words that occur on their own (not as a line-broken fragment)."""
    joined = re.sub(r"[A-Za-z]+-\n[A-Za-z]+", " ", "\n".join(pages))
    return {w.lower() for w in re.findall(r"[A-Za-z]+", joined)}


def docling_worker(paper_id: int, pdf: str, figs: str, thumb: str, queue) -> None:
    """Spawn-safe entry point used by the parent process's timeout supervisor."""
    builder = None
    try:
        builder = SourceBuilder(paper_id, Path(pdf), Path(figs), docling_version())
        parse_with_docling(Path(pdf), builder, lambda p, m: queue.put(("progress", p, m)))
        builder.save_thumbnail(Path(thumb))
        source = builder.build()
        queue.put(("done", source.model_dump_json()))
    except ImportError as exc:
        queue.put(("import_error", str(exc)))
    except Exception as exc:
        log.exception("Docling worker failed")
        queue.put(("error", f"{type(exc).__name__}: {exc}"))
    finally:
        if builder is not None and not builder.pdf.is_closed:
            builder.pdf.close()
