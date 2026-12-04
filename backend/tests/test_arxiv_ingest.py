import io
import os
import tarfile

import pymupdf
import pytest
from PIL import Image

from app.services.ingest.builder import SourceBuilder
from app.services.ingest.parse_arxiv import extract_source, parse_html_document, _image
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


def test_failed_asset_keeps_document_and_tables(tmp_path):
    b = _builder(tmp_path)
    def missing(_):
        raise ValueError("missing asset")
    parse_html_document(HTML, b, missing)
    doc = b.build()
    assert doc.parser == "arxiv-html"
    assert doc.figures[0].image == "fig-1.png"
    assert doc.figures[0].caption == "Figure 1: Result."
    assert "| HoT | 90.91 |" in doc.figures[1].table_markdown
    assert any("Results are clear" in s.text for s in doc.sentences)


def test_unsafe_svg_does_not_drop_other_panels(tmp_path):
    b = _builder(tmp_path)
    image = io.BytesIO()
    Image.new("RGB", (32, 20), "white").save(image, format="PNG")
    html = HTML.replace('<img src="result.png">', '<img src="result.png"><svg><script>bad</script></svg>')
    parse_html_document(html, b, lambda _: image.getvalue())
    doc = b.build()
    with Image.open(tmp_path / "figs" / doc.figures[0].image) as result:
        assert result.height == 120
    assert doc.figures[1].kind == "table"


def test_svg_public_declaration():
    svg = b'''<?xml version="1.0"?>
<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">
<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20">
<rect width="20" height="20" fill="red"/></svg>'''
    assert _image(svg).width > 0


def test_svg_rejects_external_reference():
    with pytest.raises(ValueError, match="External"):
        _image(b'<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><image href="https://example.org/secret.png"/></svg>')


def test_archive_rejects_traversal(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        member = tarfile.TarInfo("../escape.tex")
        member.size = 1
        tar.addfile(member, io.BytesIO(b"x"))
    with pytest.raises(ValueError, match="Unsafe"):
        extract_source(buf.getvalue(), tmp_path)


def test_latexml_conversion_uses_isolation(tmp_path, monkeypatch):
    from app.services.ingest import parse_arxiv
    from types import SimpleNamespace
    commands = []
    def run(cmd, **kwargs):
        commands.append(cmd)
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(parse_arxiv.shutil, "which", lambda _: "/usr/bin/docker")
    monkeypatch.setattr(parse_arxiv.subprocess, "run", run)
    source = tmp_path / "source"
    output = tmp_path / "output"
    source.mkdir()
    output.mkdir()
    main = source / "main.tex"
    main.write_text(r"\documentclass{article}\begin{document}Hello\end{document}")
    parse_arxiv._convert_latexml(source, main, output)
    cmd = commands[0]
    assert "--network=none" in cmd and "--read-only" in cmd
    assert "--pull=never" in cmd and "--cap-drop=ALL" in cmd
    assert f"type=bind,src={source},dst=/source,readonly" in cmd
    assert "latexmlc" in cmd and "--format=html5" in cmd and "--pmml" in cmd
    assert not any("pandoc" in arg for arg in cmd)
    assert commands[-1][1:3] == ["rm", "-f"]


def test_docling_worker_protocol(tmp_path, monkeypatch):
    from app.services.ingest import parse_docling
    from queue import Queue
    from app.schemas.source import SourceDoc
    b = _builder(tmp_path)
    b.pdf.close()
    def parse(pdf, builder, progress):
        progress(0.5, "Parsing")
        builder.heading("Introduction")
        builder.text("A test sentence.")
    monkeypatch.setattr(parse_docling, "parse_with_docling", parse)
    queue = Queue()
    parse_docling.docling_worker(1, str(tmp_path / "paper.pdf"), str(tmp_path / "figs"),
                                 str(tmp_path / "thumb.png"), queue)
    assert queue.get_nowait() == ("progress", 0.5, "Parsing")
    kind, data = queue.get_nowait()
    assert kind == "done"
    assert SourceDoc.model_validate_json(data).sentences[0].text == "A test sentence."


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
    if succeed_at == "pdf":
        assert result == "pdf"
    else:
        assert result.parser == {"html": "arxiv-html", "tex": "arxiv-latexml"}[succeed_at]


def test_non_arxiv_goes_directly_to_pdf(tmp_path, monkeypatch):
    from app.services.ingest import pipeline
    monkeypatch.setattr(pipeline, "parse_pdf", lambda *args: "pdf")
    assert pipeline.parse_paper(1, tmp_path / "paper.pdf", lambda *args: None) == "pdf"


@pytest.mark.skipif(os.getenv("PM_TEST_LATEXML") != "1", reason="requires locally built LaTeXML Docker image")
def test_latexml_end_to_end(tmp_path):
    """Exercise the real converter, not a mocked subprocess; opt in locally."""
    from app.services.ingest.parse_arxiv import _convert_latexml

    root = tmp_path / "source"
    output = tmp_path / "output"
    root.mkdir()
    output.mkdir()
    main = root / "main.tex"
    main.write_text(r"""
\documentclass{article}
\title{A small scientific paper}
\begin{document}
\maketitle
\begin{abstract}This is an abstract.\end{abstract}
\section{Introduction}
A sentence before a table. The expression $x^2$ appears here.

\begin{table}
\centering
\begin{tabular}{lc}
Method & Score \\
Example & 90 \\
\end{tabular}
\caption{Scores for the experiment.

A second paragraph in the caption.}
\end{table}

A second body paragraph.
\end{document}
""", encoding="utf-8")
    _convert_latexml(root, main, output)
    html = (output / "paper.html").read_bytes()
    b = _builder(tmp_path, "arxiv-latexml")
    try:
        parse_html_document(html, b, lambda name: (output / name).read_bytes())
        doc = b.build()
        assert doc.parser == "arxiv-latexml"
        assert doc.title and "A small scientific paper" in doc.title
        assert any("A second body paragraph" in s.text for s in doc.sentences)
        assert any(f.kind == "table" and "90" in (f.table_markdown or "") for f in doc.figures)
    finally:
        if not b.pdf.is_closed:
            b.pdf.close()


def test_image_object_svg_is_resolved(tmp_path):
    b = _builder(tmp_path)
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="30" height="20"><rect width="30" height="20" fill="red"/></svg>'
    calls = []
    def asset(src):
        calls.append(src)
        return svg
    html = HTML.replace('<img src="result.png">',
                        '<object type="image/svg+xml" data="2608.05475v1/rank_design_space.svg"></object>')
    parse_html_document(html, b, asset)
    doc = b.build()
    assert calls == ["2608.05475v1/rank_design_space.svg"]
    assert doc.figures[0].image == "fig-1.png"
    with Image.open(tmp_path / "figs" / doc.figures[0].image) as image:
        assert image.getpixel((image.width // 2, image.height // 2)) == (255, 0, 0)


def test_image_object_uses_chromium_without_duplicate_nested_image(tmp_path):
    b = _builder(tmp_path)
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="30" height="20"><foreignObject width="30" height="20"><div>Text</div></foreignObject></svg>'
    calls = []
    class Renderer:
        def render(self, data):
            assert data == svg
            return Image.new("RGB", (30, 20), "blue")
    def asset(src):
        calls.append(src)
        return svg
    html = HTML.replace('<img src="result.png">',
                        '<object type="image/svg+xml" data="complex.svg"><img src="fallback.png"></object>')
    parse_html_document(html, b, asset, chromium_renderer=Renderer())
    doc = b.build()
    assert calls == ["complex.svg"]
    with Image.open(tmp_path / "figs" / doc.figures[0].image) as image:
        assert image.size == (30, 20)
        assert image.getpixel((0, 0)) == (0, 0, 255)


def test_non_image_object_is_not_fetched(tmp_path):
    b = _builder(tmp_path)
    def unexpected(src):
        pytest.fail(f"Non-image object should not be fetched: {src}")
    html = HTML.replace('<img src="result.png">', '<object type="text/html" data="unsafe.html"></object>')
    parse_html_document(html, b, unexpected)
    doc = b.build()
    assert doc.figures[0].image is None
    assert "Figure unavailable" in doc.figures[0].table_markdown


@pytest.mark.parametrize("content", [
    "Human-Robot Interaction, AI-Enabled Robotics",
    '<span>Human-Robot Interaction</span>, <span>AI-Enabled Robotics</span>',
])
def test_keywords_without_paragraph_wrapper(tmp_path, content):
    html = HTML.replace('<section>', '<div class="ltx_keywords"><h6 class="ltx_title_keywords">Index Terms:</h6>' + content + '</div><section>', 1)
    b = _builder(tmp_path)
    try:
        parse_html_document(html, b, lambda _: b"")
        doc = b.build()
        section = next(s for s in doc.sections if s.title == "Index Terms:")
        paragraphs = [p for p in doc.paragraphs if p.id in section.paragraph_ids]
        ids = {sid for p in paragraphs for sid in p.sentence_ids}
        assert [s.text for s in doc.sentences if s.id in ids] == ["Human-Robot Interaction, AI-Enabled Robotics"]
        assert all(any(o.kind == "paragraph" and o.id == p.id for o in doc.order) for p in paragraphs)
    finally:
        if not b.pdf.is_closed:
            b.pdf.close()


def test_nested_panels_keep_outer_caption_and_two_column_layout(tmp_path):
    panels = ''.join('<div class="ltx_flex_cell ltx_flex_size_2"><figure class="ltx_figure_panel">'
                     f'<img src="{i}.png"><figcaption>({chr(97+i)})</figcaption></figure></div>'
                     for i in range(4))
    figure = '<figure><div class="ltx_flex_figure">' + panels + '</div><figcaption>Figure 1: Complete caption.</figcaption></figure>'
    html = HTML.replace('<figure><img src="result.png"><figcaption>Figure 1: Result.</figcaption></figure>', figure)
    def asset(src):
        data = io.BytesIO()
        Image.new('RGB', (32, 20), ['red', 'green', 'blue', 'yellow'][int(src[0])]).save(data, format='PNG')
        return data.getvalue()
    b = _builder(tmp_path)
    parse_html_document(html, b, asset)
    doc = b.build()
    fig = doc.figures[0]
    assert fig.caption == 'Figure 1: Complete caption.'
    with Image.open(tmp_path / 'figs' / fig.image) as image:
        assert image.width == 64 and image.height > 40
        assert image.getpixel((5, 5)) == (255, 0, 0)
        assert image.getpixel((40, 5)) == (0, 128, 0)
        assert image.getpixel((5, image.height // 2 + 5)) == (0, 0, 255)
        assert image.getpixel((40, image.height // 2 + 5)) == (255, 255, 0)
        # Both rows retain caption pixels in a white band below each panel.
        assert image.crop((0, 20, 32, image.height // 2)).convert('L').getextrema()[0] < 100


def test_four_panel_layout_preserves_descriptive_subcaptions():
    from bs4 import BeautifulSoup
    from app.services.ingest.parse_arxiv import _figure_columns, _panel_caption, _captioned_panel, _combine
    node = BeautifulSoup('<figure><div class="ltx_flex_figure">' + ''.join(
        '<div class="ltx_flex_cell ltx_flex_size_4"><figure>'
        f'<img src="{i}.png"><figcaption>({chr(97+i)}) Original panel description</figcaption>'
        '</figure></div>' for i in range(4)) + '</div><figcaption>Figure 3: Full caption</figcaption></figure>', 'html.parser').figure
    panels = node.select('img')
    assert _figure_columns(node, panels) == 4
    images = []
    for i, panel in enumerate(panels):
        caption = _panel_caption(panel, node)
        assert caption == f'({chr(97+i)}) Original panel description'
        images.append(_captioned_panel(Image.new('RGB', (300, 150), 'red'), caption))
    with Image.open(io.BytesIO(_combine(images, 4))) as image:
        assert image.width == 1200
        assert image.height == images[0].height


def test_mixed_resolution_panels_have_equal_cells_and_caption_baselines():
    from bs4 import BeautifulSoup
    from app.services.ingest.parse_arxiv import _compose_figure
    node = BeautifulSoup('<figure>' + ''.join(
        '<div class="ltx_flex_cell ltx_flex_size_2"><figure><img>'
        f'<figcaption>({label})</figcaption></figure></div>' for label in ('a', 'b')) + '</figure>', 'html.parser').figure
    content = _compose_figure([Image.new('RGB', (400, 200), 'red'),
                               Image.new('RGB', (200, 100), 'blue')], node, node.select('img'))
    with Image.open(io.BytesIO(content)) as result:
        assert result.width == 800
        assert result.getpixel((399, 199)) == (255, 0, 0)
        assert result.getpixel((799, 199)) == (0, 0, 255)
        assert result.height > 200


def test_inline_and_numbered_display_math(tmp_path):
    from app.services.ingest.builder import split_sentences
    from app.services.ingest.parse_arxiv import _text
    from bs4 import BeautifulSoup

    tex = r"\bar{H}_{s}^{(\ell)}\in\mathbb{R}^{d_{b}\times N_{s}}"
    inline = '<math alttext="x_{i}"><mi>x</mi></math>'
    equation = '<div class="ltx_equation"><math display="block" alttext="' + tex + '"></math><span class="ltx_tag_equation">(7)</span></div>'
    html = HTML.replace("Figure 1 shows a result.", "Let " + inline + " be a variable. Figure 1 shows a result.").replace("<p>Results are clear.</p>", equation + "<p>Results are clear.</p>")
    b = _builder(tmp_path)
    image = io.BytesIO()
    Image.new("RGB", (32, 20), "white").save(image, format="PNG")
    parse_html_document(html, b, lambda _: image.getvalue())
    doc = b.build()
    assert any(r"\(x_{i}\)" in sentence.text for sentence in doc.sentences)
    par = next(p for p in doc.paragraphs if p.kind == "equation")
    assert par.figure_id is None
    assert len(par.sentence_ids) == 1
    assert next(s.text for s in doc.sentences if s.id == par.sentence_ids[0]) == r"\[" + tex + r"\tag{7}\]"
    assert any(o.kind == "paragraph" and o.id == par.id for o in doc.order)
    formula = r"Let \(x=1.2,\text{ e.g. } y=3\) be fixed. Next sentence."
    assert split_sentences(formula) == [r"Let \(x=1.2,\text{ e.g. } y=3\) be fixed.", "Next sentence."]
    node = BeautifulSoup('<math><semantics><mi>x</mi><annotation encoding="application/x-tex">x^2</annotation></semantics></math>', "html.parser").math
    assert _text(node) == r"\(x^2\)"
