import io
import tarfile

import pymupdf
import pytest
from PIL import Image

from app.services.ingest.builder import SourceBuilder
from app.services.ingest.parse_arxiv import extract_source, parse_html_document, _flatten_tex
from app.services.ingest.identifiers import parse_identifier


HTML = """
<article class="ltx_document">
<h1 class="ltx_title_document">A structured paper</h1>
<div class="ltx_abstract"><p>We study structured papers.</p></div>
<section><h2 class="ltx_title_section">1 Introduction</h2>
<p>Figure 1 shows a result.</p>
<figure><img src="result.png"><figcaption>Figure 1: Result.</figcaption></figure>
<figure class="ltx_table"><figcaption>Table 1: Scores.</figcaption>
<table><tr><th>Method</th><th>Accuracy</th></tr><tr><td>HoT</td><td>90.91</td></tr></table></figure>
<p>Results are clear.</p></section>
</article>
"""


def _builder(tmp_path, name="arxiv-html"):
    pdf = tmp_path / "paper.pdf"
    if not pdf.exists():
        with pymupdf.open() as doc:
            doc.new_page()
            doc.save(pdf)
    figs = tmp_path / "figs"
    figs.mkdir(exist_ok=True)
    return SourceBuilder(1, pdf, figs, name)


def test_html_preserves_figures_tables_and_sentence_ids(tmp_path):
    b = _builder(tmp_path)
    image = io.BytesIO()
    Image.new("RGB", (32, 20), "white").save(image, format="PNG")
    parse_html_document(HTML, b, lambda _: image.getvalue())
    doc = b.build()
    assert doc.parser == "arxiv-html"
    assert doc.title == "A structured paper"
    assert [s.title for s in doc.sections] == ["Abstract", "Introduction"]
    assert doc.figures[0].image == "fig-1.png"
    assert (tmp_path / "figs" / "fig-1.png").exists()
    assert doc.figures[0].referenced_by_sentence_ids
    assert "| HoT | 90.91 |" in doc.figures[1].table_markdown
    assert not any("90.91" in s.text for s in doc.sentences)
    assert doc.sentences[0].id == "S0001"
    assert doc.sentences[0].page is None


def test_failed_asset_rejects_html(tmp_path):
    b = _builder(tmp_path)
    def missing(_):
        raise ValueError("missing asset")
    try:
        with pytest.raises(ValueError, match="missing asset"):
            parse_html_document(HTML, b, missing)
    finally:
        b.pdf.close()


def test_archive_rejects_traversal(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        member = tarfile.TarInfo("../escape.tex")
        member.size = 1
        tar.addfile(member, io.BytesIO(b"x"))
    with pytest.raises(ValueError, match="Unsafe"):
        extract_source(buf.getvalue(), tmp_path)


def test_tex_expands_local_includes(tmp_path):
    (tmp_path / "main.tex").write_text(r"\documentclass{article}\input{body}")
    (tmp_path / "body.tex").write_text(r"\section{Introduction}")
    assert r"\section{Introduction}" in _flatten_tex(tmp_path / "main.tex", tmp_path)


def test_src_link():
    assert parse_identifier("https://arxiv.org/src/2503.02003").arxiv_id == "2503.02003"


@pytest.mark.parametrize("succeed_at, expected", [
    ("html", ["html"]),
    ("tex", ["html", "tex"]),
    ("pdf", ["html", "tex", "pdf"]),
])
def test_parser_priority(tmp_path, monkeypatch, succeed_at, expected):
    from app.services.ingest import parse_arxiv, pipeline
    b = _builder(tmp_path)
    b.pdf.close()
    calls = []
    monkeypatch.setattr(pipeline.storage, "figures_dir", lambda _: tmp_path / "figs")
    monkeypatch.setattr(pipeline.storage, "thumb_path", lambda _: tmp_path / "thumb.png")
    monkeypatch.setattr(pipeline.storage, "save_source", lambda _: None)

    def parser(name):
        def run(arxiv_id, builder):
            calls.append(name)
            if succeed_at != name:
                raise ValueError("unavailable")
            builder.doc.title = "Paper"
            builder.heading("Introduction")
            builder.text("A test sentence.")
        return run

    monkeypatch.setattr(parse_arxiv, "parse_arxiv_html", parser("html"))
    monkeypatch.setattr(parse_arxiv, "parse_arxiv_tex", parser("tex"))
    monkeypatch.setattr(pipeline, "parse_pdf", lambda *args: calls.append("pdf") or "pdf")
    result = pipeline.parse_paper(1, tmp_path / "paper.pdf", lambda *args: None, arxiv_id="2503.02003")
    assert calls == expected
    assert (result == "pdf") if succeed_at == "pdf" else (result.parser == f"arxiv-{succeed_at}")


def test_non_arxiv_goes_directly_to_pdf(tmp_path, monkeypatch):
    from app.services.ingest import pipeline
    monkeypatch.setattr(pipeline, "parse_pdf", lambda *args: "pdf")
    assert pipeline.parse_paper(1, tmp_path / "paper.pdf", lambda *args: None) == "pdf"
