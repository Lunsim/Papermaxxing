from pathlib import Path

import pymupdf
import pytest

from app.services.ingest.builder import SourceBuilder, split_sentences
from app.services.ingest.identifiers import parse_identifier
from app.services.ingest.parse_pymupdf import parse_with_pymupdf


@pytest.mark.parametrize(
    "raw, arxiv, doi, url",
    [
        ("https://arxiv.org/abs/1706.03762v7", "1706.03762", None, None),
        ("https://arxiv.org/pdf/1706.03762", "1706.03762", None, None),
        ("arXiv:2401.01234", "2401.01234", None, None),
        ("1706.03762", "1706.03762", None, None),
        ("https://arxiv.org/abs/cs/0112017", "cs/0112017", None, None),
        ("https://doi.org/10.1038/nature14539", None, "10.1038/nature14539", None),
        ("10.1145/3292500.3330701.", None, "10.1145/3292500.3330701", None),
        ("10.48550/arXiv.1706.03762", "1706.03762", "10.48550/arxiv.1706.03762", None),
        ("https://example.org/paper.pdf", None, None, "https://example.org/paper.pdf"),
        ("hello world", None, None, None),
    ],
)
def test_parse_identifier(raw, arxiv, doi, url):
    ident = parse_identifier(raw)
    assert (ident.arxiv_id, ident.doi, ident.pdf_url) == (arxiv, doi, url)


def test_sentence_split_keeps_abbreviations():
    s = split_sentences("As shown in Fig. 2, we follow Vaswani et al. in using attention. It works well.")
    assert len(s) == 2


def make_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72

    def write(text, size=10, bold=False):
        nonlocal y
        page.insert_text((72, y), text, fontsize=size, fontname="hebo" if bold else "helv")
        y += size + 22  # paragraph-like spacing so lines form separate blocks

    write("A Tiny Test Paper", size=20)
    write("Abstract", size=12, bold=True)
    write("We study tiny papers. Results are small but clear.")
    write("1 Introduction", size=12, bold=True)
    write("Tiny papers are common. Figure 1 shows a box.")
    page.draw_rect(pymupdf.Rect(72, y + 10, 300, y + 120), color=(0, 0, 0), fill=(0.8, 0.8, 0.9))
    y += 140
    write("Figure 1: A box that represents the model.")
    write("2 Method", size=12, bold=True)
    write("We draw boxes. That is all.")
    write("References", size=12, bold=True)
    write("[1] Someone. A citation. 2020.")
    doc.save(path)


def test_pymupdf_parse_builds_ids_sections_and_figures(tmp_path):
    pdf = tmp_path / "tiny.pdf"
    make_pdf(pdf)
    figs = tmp_path / "figs"
    figs.mkdir()
    b = SourceBuilder(7, pdf, figs, "pymupdf")
    parse_with_pymupdf(pdf, b, lambda p, m: None)
    doc = b.build()

    assert doc.title == "A Tiny Test Paper"
    assert [s.title for s in doc.sections] == ["Abstract", "Introduction", "Method"]
    assert doc.sections[1].number == "1" and doc.sections[1].id == "sec-1"
    assert doc.abstract and doc.abstract.startswith("We study tiny papers.")
    # sentence ids are sequential and global
    assert [s.id for s in doc.sentences[:3]] == ["S0001", "S0002", "S0003"]
    # references are excluded
    assert not any("Someone" in s.text for s in doc.sentences)
    # figure found, labeled, cropped, linked to the sentence that mentions it
    fig = next(f for f in doc.figures if f.id == "fig-1")
    assert fig.label == "Figure 1" and fig.image and (figs / fig.image).exists()
    mention = next(s for s in doc.sentences if "Figure 1 shows" in s.text)
    assert mention.id in fig.referenced_by_sentence_ids
    assert fig.caption_sentence_ids  # captions have sentence ids too (citable)


def test_repair_split_words_keeps_real_compounds():
    from app.schemas.source import Paragraph, Section, Sentence, SourceDoc
    from app.services.ingest.builder import repair_split_words

    doc = SourceDoc(
        paper_id=1, parser="t", page_count=1,
        sections=[Section(id="sec-4", number="4", title="Experi-ments", paragraph_ids=["P1"])],
        paragraphs=[Paragraph(id="P1", section_id="sec-4", sentence_ids=["S1", "S2"])],
        sentences=[Sentence(id="S1", paragraph_id="P1", text="We use PDE-guided Diffu-sion sampling on English-to German data."),
                   Sentence(id="S2", paragraph_id="P1", text="English text goes to a PDE solver; it is guided.")],
    )
    assert repair_split_words(doc) == 2
    assert doc.sections[0].title == "Experiments"
    assert doc.sentences[0].text == "We use PDE-guided Diffusion sampling on English-to German data."
