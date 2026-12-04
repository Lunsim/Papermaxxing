"""SourceBuilder: turns a stream of parsed elements (headings, text, figures)
into a SourceDoc with stable IDs (PLAN.md §4.1, §6.1 steps 4–5).

Parsers (docling / pymupdf) only have to call:
    heading(text, page)
    text(text, page, kind="text")
    visual(kind, page, rect, caption=None, table_markdown=None)
and the builder handles: section numbering, sentence splitting, IDs,
figure image crops, caption sentences and "Figure 2" cross-references.
"""

import re
from collections import Counter
from pathlib import Path

import pymupdf as fitz
import pysbd

from app.schemas.source import Figure, OrderItem, Paragraph, Section, Sentence, SourceDoc

_SECTION_NUM_RE = re.compile(r"^((?:\d+|[A-Z])(?:\.\d+)*)\.?\s+(\S.*)$")
_CAPTION_LABEL_RE = re.compile(r"^\s*(Figure|Fig\.?|Table|Tab\.?)\s*(\d+|[A-Z]\.?\d+)\s*[:.|]?\s*", re.I)
_FIG_REF_RE = re.compile(r"\b(?:Figures?|Figs?\.)\s*(\d+)", re.I)
_TAB_REF_RE = re.compile(r"\bTables?\s*(\d+)", re.I)
_STOP_SECTIONS = re.compile(r"^(references|bibliography|works cited)$", re.I)
_ABSTRACT_INLINE_RE = re.compile(r"^\s*abstract\s*[—:.\-–]\s*", re.I)
_NOISE_HEADING = re.compile(r"^(arxiv:\s*\d|preprint|under review)", re.I)
_KNOWN_SECTION = re.compile(
    r"^(abstract|introduction|background|related work|preliminaries|method(s|ology)?|approach|experiments?|evaluation|"
    r"results|discussion|conclusions?|limitations|future work|acknowledg(e)?ments?|appendix.*|supplementary.*|"
    r"broader impact.*|ethics.*|references|bibliography)$",
    re.I,
)

_segmenter = pysbd.Segmenter(language="en", clean=False)


def clean_text(text: str) -> str:
    text = text.replace("­", "")  # soft hyphens
    # De-hyphenate words split across lines ("trans-\nduction"), but keep real compounds ("English-\nto").
    text = re.sub(r"\b([a-z]+)-\s*\n\s*([a-z]+)\b", r"\1\2", text)
    text = re.sub(r"-\s*\n\s*", "-", text)
    return re.sub(r"\s+", " ", text).strip()


_MATH_SPAN = re.compile(r"\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]")


def split_sentences(text: str) -> list[str]:
    # Sentence segmentation must never split punctuation within a formula.
    # Use a collision-free temporary token; the original TeX is restored verbatim.
    prefix = "PMMATHSPAN"
    while prefix in text:
        prefix += "X"
    spans = []
    def mask(match):
        token = f"{prefix}{len(spans)}END"
        spans.append((token, match.group(0)))
        return token
    masked = _MATH_SPAN.sub(mask, text)
    sentences = []
    for sentence in _segmenter.segment(masked):
        for token, math in spans:
            sentence = sentence.replace(token, math)
        if sentence.strip():
            sentences.append(sentence.strip())
    return sentences


class SourceBuilder:
    def __init__(self, paper_id: int, pdf: Path, figures_dir: Path, parser: str):
        self.doc = SourceDoc(paper_id=paper_id, parser=parser, page_count=0)
        self.pdf = fitz.open(pdf)
        self.doc.page_count = self.pdf.page_count
        self.figures_dir = figures_dir
        self._section: Section | None = None
        self._stopped = False  # reached References
        self._ids: Counter[str] = Counter()
        self._n_par = 0
        self._n_sent = 0
        self._n_eq = 0
        self.structured = parser in ("arxiv-html", "arxiv-latexml", "arxiv-tex")  # retain legacy parser label
        self._last_text: Paragraph | None = None  # for joining paragraphs split by page breaks

    # ---------- ids ----------
    def _unique(self, base: str) -> str:
        self._ids[base] += 1
        n = self._ids[base]
        return base if n == 1 else f"{base}-{n}"

    # ---------- elements ----------
    def heading(self, text: str, page: int | None = None, *, level_hint: int | None = None) -> None:
        text = clean_text(text)
        if not text or _NOISE_HEADING.match(text):
            return
        # The paper title is often detected as a heading: on page 1, before any real section.
        in_front = self._section is None or self._section.id == "sec-front"
        if not self.structured and in_front and (page or 1) == 1 and not _SECTION_NUM_RE.match(text) and not _KNOWN_SECTION.match(text):
            if self.doc.title is None:
                self.doc.title = text
            return
        if _STOP_SECTIONS.match(text):
            self._stopped = True
            return
        # An appendix after References resumes the body.
        if self._stopped and not re.match(r"^(appendix|[A-Z](\.\d+)*\s)", text, re.I):
            return
        self._stopped = False

        number, title = None, text
        if m := _SECTION_NUM_RE.match(text):
            number, title = m.group(1), m.group(2)
        level = level_hint or (number.count(".") + 1 if number else 1)
        sid = self._unique(f"sec-{number}" if number else f"sec-{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:30] or 'x'}")
        self._last_text = None
        self._section = Section(id=sid, number=number, title=title, level=level, page_start=page)
        self.doc.sections.append(self._section)
        self.doc.order.append(OrderItem(kind="section", id=sid))

    def _ensure_section(self, page: int | None) -> Section:
        if self._section is None:
            # Text before the first heading: title block, authors… kept but marked as front matter.
            self._section = Section(id="sec-front", title="Front matter", level=0, page_start=page)
            self.doc.sections.append(self._section)
            self.doc.order.append(OrderItem(kind="section", id="sec-front"))
        return self._section

    def _add_paragraph(self, text: str, page: int | None, kind: str, figure_id: str | None = None, in_order: bool = True) -> Paragraph:
        section = self._ensure_section(page)
        self._n_par += 1
        par = Paragraph(id=f"P{self._n_par:04d}", section_id=section.id, kind=kind, figure_id=figure_id)  # type: ignore[arg-type]
        for s in split_sentences(text) if kind != "equation" else ([text] if text else []):
            self._n_sent += 1
            sent = Sentence(id=f"S{self._n_sent:04d}", paragraph_id=par.id, text=s, page=page)
            self.doc.sentences.append(sent)
            par.sentence_ids.append(sent.id)
            self.doc.word_count += len(s.split())
        self.doc.paragraphs.append(par)
        section.paragraph_ids.append(par.id)
        if in_order:
            self.doc.order.append(OrderItem(kind="paragraph", id=par.id))
        return par

    def text(self, text: str, page: int | None = None, kind: str = "text") -> None:
        if self._stopped:
            return
        text = clean_text(text)
        if not text:
            return
        # "Abstract— We propose…" written inline without a heading.
        if (self._section is None or self._section.id == "sec-front") and _ABSTRACT_INLINE_RE.match(text):
            self.heading("Abstract", page)
            text = _ABSTRACT_INLINE_RE.sub("", text)
        if not self.structured and kind == "text" and self._continue_paragraph(text, page):
            return
        self._last_text = self._add_paragraph(text, page, kind)

    def _continue_paragraph(self, text: str, page: int | None) -> bool:
        """A paragraph broken by a page or column break (often with a figure in between):
        the previous one doesn't end a sentence and this one starts lowercase -> join them."""
        prev = self._last_text
        if prev is None or prev.section_id != (self._section.id if self._section else None) or not prev.sentence_ids:
            return False
        last = next(s for s in reversed(self.doc.sentences) if s.id == prev.sentence_ids[-1])
        if re.search(r"[.!?:]['\")\]]?$", last.text) or not re.match(r"^[a-z(]", text):
            return False
        merged = split_sentences(f"{last.text} {text}")
        self.doc.word_count += len(text.split())
        last.text = merged[0]
        for s in merged[1:]:
            self._n_sent += 1
            sent = Sentence(id=f"S{self._n_sent:04d}", paragraph_id=prev.id, text=s, page=page)
            self.doc.sentences.append(sent)
            prev.sentence_ids.append(sent.id)
        return True

    def visual(
        self,
        kind: str,  # "figure" | "table" | "equation"
        page: int | None,  # 1-based; unknown for HTML/TeX
        rect: tuple[float, float, float, float] | None,  # PDF points, top-left origin
        caption: str | None = None,
        table_markdown: str | None = None,
        equation_text: str | None = None,
        asset_png: bytes | None = None,
    ) -> None:
        if self._stopped:
            return
        caption = clean_text(caption) if caption else None
        label = None
        if kind == "equation":
            self._n_eq += 1
            fid = self._unique(f"eq-{self._n_eq}")
        elif caption and (m := _CAPTION_LABEL_RE.match(caption)):
            word = "Table" if m.group(1).lower().startswith("tab") else "Figure"
            label = f"{word} {m.group(2)}"
            fid = self._unique(f"{'tab' if word == 'Table' else 'fig'}-{m.group(2).lower().replace('.', '')}")
            kind = "table" if word == "Table" else kind
        else:
            fid = self._unique(f"{'tab' if kind == 'table' else 'fig'}-p{page}")

        if asset_png is not None:
            pix = fitz.Pixmap(asset_png)
            image, w, h = f"{fid}.png", pix.width, pix.height
            (self.figures_dir / image).write_bytes(asset_png)
        else:
            image, w, h = self._crop(fid, page, rect) if rect and page is not None else (None, None, None)
        if image is None and not table_markdown and not equation_text:
            return  # nothing to show

        section = self._ensure_section(page)
        fig = Figure(
            id=fid, kind=kind, label=label, section_id=section.id, page=page,  # type: ignore[arg-type]
            image=image, width=w, height=h, caption=caption, table_markdown=table_markdown,
        )
        if caption:
            cap = self._add_paragraph(caption, page, "caption", figure_id=fid, in_order=False)
            fig.caption_sentence_ids = cap.sentence_ids
        if kind == "equation" and equation_text:
            self._add_paragraph(clean_text(equation_text), page, "equation", figure_id=fid, in_order=False)
        self.doc.figures.append(fig)
        self.doc.order.append(OrderItem(kind="figure", id=fid))

    def _crop(self, fid: str, page: int, rect: tuple[float, float, float, float]) -> tuple[str | None, int | None, int | None]:
        try:
            pg = self.pdf[page - 1]
            r = fitz.Rect(*rect) & pg.rect
            if r.is_empty or r.width < 8 or r.height < 8:
                return None, None, None
            r = fitz.Rect(r.x0 - 2, r.y0 - 2, r.x1 + 2, r.y1 + 2) & pg.rect
            pix = pg.get_pixmap(clip=r, dpi=200)
            name = f"{fid}.png"
            pix.save(self.figures_dir / name)
            return name, pix.width, pix.height
        except Exception:  # noqa: BLE001 — a bad crop should never fail the whole ingest
            return None, None, None

    def save_thumbnail(self, path: Path) -> None:
        pix = self.pdf[0].get_pixmap(dpi=40)
        pix.save(path)

    # ---------- finish ----------
    def build(self) -> SourceDoc:
        doc = self.doc
        # Drop empty front matter.
        front = next((s for s in doc.sections if s.id == "sec-front"), None)
        if front and not front.paragraph_ids and not any(f.section_id == "sec-front" for f in doc.figures):
            doc.sections.remove(front)
            doc.order = [o for o in doc.order if not (o.kind == "section" and o.id == "sec-front")]

        if not self.structured:
            self._drop_noise_sections()
            repair_split_words(doc)

        # Abstract text as found in the PDF.
        abstract = next((s for s in doc.sections if s.title.lower() == "abstract"), None)
        if abstract:
            sid = {p.id: p for p in doc.paragraphs}
            sents = {s.id: s.text for s in doc.sentences}
            doc.abstract = " ".join(sents[x] for pid in abstract.paragraph_ids for x in sid[pid].sentence_ids) or None

        # "Figure 2" / "Table 1" mentions in body text -> referenced_by.
        by_id = {f.id: f for f in doc.figures}
        caption_sids = {x for f in doc.figures for x in f.caption_sentence_ids}
        for s in doc.sentences:
            if s.id in caption_sids:
                continue
            for n in _FIG_REF_RE.findall(s.text):
                if f := by_id.get(f"fig-{n}"):
                    f.referenced_by_sentence_ids.append(s.id)
            for n in _TAB_REF_RE.findall(s.text):
                if f := by_id.get(f"tab-{n}"):
                    f.referenced_by_sentence_ids.append(s.id)
        self.pdf.close()
        return doc

    def _drop_noise_sections(self) -> None:
        """In papers with numbered sections, an unnumbered heading that isn't a known
        section name (or that duplicates another heading) is almost always text picked
        up from inside a figure. Merge it into the section before it."""
        doc = self.doc
        numbered = [s for s in doc.sections if s.number]
        if len(numbered) < 3:
            return
        titles = Counter(s.title.lower() for s in doc.sections)
        prev: Section | None = None
        for sec in list(doc.sections):
            noise = (
                not sec.number
                and sec.id != "sec-front"
                and not _KNOWN_SECTION.match(sec.title)
                and (titles[sec.title.lower()] > 1 or len(sec.title.split()) <= 6)
            )
            if noise and prev is not None:
                for pid in sec.paragraph_ids:
                    next(p for p in doc.paragraphs if p.id == pid).section_id = prev.id
                prev.paragraph_ids.extend(sec.paragraph_ids)
                for f in doc.figures:
                    if f.section_id == sec.id:
                        f.section_id = prev.id
                doc.sections.remove(sec)
                doc.order = [o for o in doc.order if not (o.kind == "section" and o.id == sec.id)]
                titles[sec.title.lower()] -= 1
            else:
                prev = sec


_SPLIT = re.compile(r"\b([A-Za-z]{2,})-([a-z]{2,})\b")


def repair_split_words(doc: SourceDoc) -> int:
    """Join words broken across a line ("Experi-ments", "Diffu-sion") when neither half is a word that
    appears on its own anywhere in the paper; real compounds ("English-to", "PDE-guided") are kept.
    Only text changes — sentence IDs stay the same. Returns how many words were joined."""
    texts = [s.text for s in doc.sentences] + [s.title for s in doc.sections] + [f.caption or "" for f in doc.figures]
    vocab = {w.lower() for t in texts for w in re.findall(r"[A-Za-z]+", _SPLIT.sub(" ", t))}

    count = 0

    def fix(m: re.Match) -> str:
        nonlocal count
        a, b2 = m.group(1), m.group(2)
        if a.lower() in vocab or b2.lower() in vocab:
            return m.group(0)
        count += 1
        return a + b2

    for s in doc.sentences:
        s.text = _SPLIT.sub(fix, s.text)
    for sec in doc.sections:
        sec.title = _SPLIT.sub(fix, sec.title)
    for f in doc.figures:
        if f.caption:
            f.caption = _SPLIT.sub(fix, f.caption)
    return count
