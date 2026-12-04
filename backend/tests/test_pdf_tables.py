import pymupdf as fitz

from app.services.ingest.pdf_tables import locate_table, TABLE_UNAVAILABLE
from app.services.ingest.parse_arxiv import parse_html_document
from app.services.ingest.builder import SourceBuilder


def test_boxed_table_fallback_is_cropped_and_keeps_caption(tmp_path):
    path = tmp_path / "paper.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 80), "Table 4 | Tool-call schema for test models.")
        page.draw_rect(fitz.Rect(50, 95, 500, 350))
        page.insert_text((70, 120), "Tool Call Schema")
        pdf.save(path)
    figures = tmp_path / "figures"
    figures.mkdir()
    builder = SourceBuilder(1, path, figures, "arxiv-html")
    try:
        parse_html_document('<article><h1 class="ltx_title_document">Test paper</h1><section><h2>1 Introduction</h2><p>First paragraph.</p><p>Second paragraph.</p><figure class="ltx_table">'
                            '<figcaption>Table 4: Tool-call schema for test models.</figcaption>'
                            '</figure></section></article>', builder, lambda _: b"")
        figure = builder.doc.figures[0]
        assert figure.id == "tab-4"
        assert figure.page == 1 and figure.image == "tab-4.png"
        assert figure.table_markdown is None
        assert figure.height < 800  # bounded box, not the whole PDF page
        assert (figures / figure.image).exists()
        assert figure.caption_sentence_ids
    finally:
        builder.pdf.close()


def test_uncertain_bounds_keep_entire_page_and_missing_caption_is_not_guessed():
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 100), "Table 4 | Example table caption.")
        location = locate_table(pdf, "Table 4: Example table caption.")
        assert location == (1, tuple(page.rect))
        assert locate_table(pdf, "Table 5: Example table caption.") is None
        # Duplicate captions must not silently select the wrong page.
        page = pdf.new_page()
        page.insert_text((50, 100), "Table 4 | Example table caption.")
        assert locate_table(pdf, "Table 4: Example table caption.") is None


def test_unmatched_table_retains_placeholder(tmp_path):
    path = tmp_path / "paper.pdf"
    with fitz.open() as pdf:
        pdf.new_page()
        pdf.save(path)
    figures = tmp_path / "figures"
    figures.mkdir()
    builder = SourceBuilder(1, path, figures, "arxiv-html")
    try:
        parse_html_document('<article><h1 class="ltx_title_document">Test paper</h1><section><h2>1 Introduction</h2><p>First paragraph.</p><p>Second paragraph.</p><figure class="ltx_table">'
                            '<figcaption>Table 4: Missing caption.</figcaption>'
                            '</figure></section></article>', builder, lambda _: b"")
        assert builder.doc.figures[0].image is None
        assert builder.doc.figures[0].table_markdown == TABLE_UNAVAILABLE
    finally:
        builder.pdf.close()
