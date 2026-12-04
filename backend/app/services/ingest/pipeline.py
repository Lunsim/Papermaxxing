"""ingest_paper job (PLAN.md §6.1).

1. metadata fast path (title, abstract, TLDR) — shown in the UI before parsing finishes
2. download the PDF (links only)
3. parse arXiv HTML → LaTeXML → PDF layout (docling, falling back to pymupdf)
4. if the upload had no identifiers, match the parsed title on Semantic Scholar
5. TLDR fallback: ask the LLM if no TLDR came from Semantic Scholar (skipped if AI isn't configured)

Terms + digest (steps 6–7 in the plan) are added in M3 when something uses them.
"""

import hashlib
import logging
import time
from pathlib import Path

import pymupdf as fitz
import httpx

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import Paper
from app.services import storage
from app.services.ingest import metadata as md
from app.services.ingest.builder import SourceBuilder
from app.services.jobs import JobReporter
from app.services.llm import client as llm

log = logging.getLogger(__name__)

MAX_PDF_BYTES = 60 * 1024 * 1024


class IngestError(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_pdf(url: str, dest: Path) -> None:
    with httpx.Client(timeout=httpx.Timeout(60, connect=10), headers={"User-Agent": md.USER_AGENT}, follow_redirects=True) as c:
        with c.stream("GET", url) as r:
            if r.status_code != 200:
                raise IngestError(f"Couldn't download the PDF (HTTP {r.status_code}).")
            size = 0
            with dest.open("wb") as f:
                for chunk in r.iter_bytes():
                    size += len(chunk)
                    if size > MAX_PDF_BYTES:
                        raise IngestError("PDF is larger than 60 MB.")
                    f.write(chunk)
    with dest.open("rb") as f:
        if f.read(5) != b"%PDF-":
            dest.unlink(missing_ok=True)
            raise IngestError("That link didn't return a PDF. Try uploading the file instead.")


def quick_title(pdf: Path) -> str | None:
    """Cheap title guess for uploads: PDF metadata, else the largest text on page 1."""
    with fitz.open(pdf) as doc:
        meta_title = (doc.metadata or {}).get("title", "").strip()
        if 10 <= len(meta_title) <= 300 and not meta_title.lower().endswith((".pdf", ".dvi", ".tex")):
            return meta_title
        best, best_size = None, 0.0
        for b in doc[0].get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                for s in line["spans"]:
                    if s["size"] > best_size and len(s["text"].strip()) > 3:
                        best_size = s["size"]
                        best = " ".join(sp["text"] for sp in line["spans"]).strip()
        return best


def apply_metadata(paper: Paper, meta: md.Metadata | None) -> None:
    if not meta:
        return
    paper.title = meta.title or paper.title
    paper.authors = meta.authors or paper.authors or []
    paper.year = meta.year or paper.year
    paper.venue = meta.venue or paper.venue
    paper.abstract = meta.abstract or paper.abstract
    if meta.tldr:
        paper.tldr, paper.tldr_source = meta.tldr, "semantic_scholar"
    paper.doi = paper.doi or meta.doi
    paper.arxiv_id = paper.arxiv_id or meta.arxiv_id
    paper.s2_id = paper.s2_id or meta.s2_id


def _update(paper_id: int, **values) -> Paper:
    with SessionLocal() as db:
        paper = db.get(Paper, paper_id)
        for k, v in values.items():
            setattr(paper, k, v)
        db.commit()
        return paper


def ingest_paper(paper_id: int, report: JobReporter, *, pdf_url: str | None = None) -> None:
    try:
        _ingest(paper_id, report, pdf_url)
    except Exception as e:
        msg = str(e) if isinstance(e, IngestError) else "Something went wrong while reading this paper."
        _update(paper_id, status="failed", error=msg)
        raise


def _ingest(paper_id: int, report: JobReporter, pdf_url: str | None) -> None:
    pdf = storage.pdf_path(paper_id)

    # 1. metadata fast path
    with SessionLocal() as db:
        paper = db.get(Paper, paper_id)
        arxiv_id, doi = paper.arxiv_id, paper.doi
    if arxiv_id or doi:
        report(0.05, "Looking up the paper…")
        meta = md.lookup(arxiv_id=arxiv_id, doi=doi)
        with SessionLocal() as db:
            paper = db.get(Paper, paper_id)
            apply_metadata(paper, meta)
            db.commit()
        if not pdf_url and not pdf.exists():
            if arxiv_id or (meta and meta.arxiv_id):
                pdf_url = md.arxiv_pdf_url(arxiv_id or meta.arxiv_id)  # type: ignore[union-attr]
            elif meta and meta.open_pdf_url:
                pdf_url = meta.open_pdf_url
            else:
                raise IngestError("Couldn't find a free PDF for this DOI. Please upload the PDF file instead.")

    # 2. download
    if not pdf.exists():
        report(0.12, "Downloading the PDF…")
        _update(paper_id, status="fetching")
        download_pdf(pdf_url, pdf)  # type: ignore[arg-type]
        sha = sha256_file(pdf)
        _update(paper_id, pdf_sha256=sha)

    # Uploads: guess the title now so the metadata card + TLDR appear before parsing finishes.
    with SessionLocal() as db:
        paper = db.get(Paper, paper_id)
        needs_match = not paper.s2_id and not paper.title
    if needs_match:
        report(0.15, "Looking up the paper…")
        if title := quick_title(pdf):
            meta = md.lookup(title=title)
            with SessionLocal() as db:
                paper = db.get(Paper, paper_id)
                paper.title = paper.title or title
                apply_metadata(paper, meta)
                db.commit()

    # 3. parse
    _update(paper_id, status="parsing")
    with SessionLocal() as db:
        arxiv_id = db.get(Paper, paper_id).arxiv_id
    source = parse_paper(paper_id, pdf, lambda p, m: report(0.2 + 0.7 * p, m), arxiv_id=arxiv_id)

    # 4. fill gaps from the parsed document
    with SessionLocal() as db:
        paper = db.get(Paper, paper_id)
        paper.page_count = source.page_count
        paper.parser = source.parser
        paper.title = paper.title or source.title
        paper.abstract = paper.abstract or source.abstract
        db.commit()
        title, abstract, has_tldr = paper.title, paper.abstract, bool(paper.tldr)
        arxiv_id, doi, s2_id = paper.arxiv_id, paper.doi, paper.s2_id

    # 4b. Semantic Scholar's keyless pool rate-limits often; parsing took a while, so try once more for the TLDR.
    if not has_tldr and (arxiv_id or doi or title):
        report(0.93, "Looking for a TLDR…")
        meta = md.s2_lookup(arxiv_id=arxiv_id, doi=doi) if (arxiv_id or doi) else md.s2_match_title(title)  # type: ignore[arg-type]
        if meta and meta.tldr:
            with SessionLocal() as db:
                paper = db.get(Paper, paper_id)
                if not s2_id:
                    apply_metadata(paper, meta)
                paper.tldr, paper.tldr_source = meta.tldr, "semantic_scholar"
                paper.s2_id = paper.s2_id or meta.s2_id
                db.commit()
            has_tldr = True

    # 5. TLDR fallback via LLM
    if not has_tldr and (abstract or title):
        report(0.95, "Writing a TLDR…")
        generate_tldr(paper_id, title, abstract, trigger="ingest")

    _update(paper_id, status="ready", error=None)


def generate_tldr(paper_id: int, title: str | None, abstract: str | None, *, trigger: str, user_id: int | None = None) -> str | None:
    """AI-written TLDR when Semantic Scholar has none. Returns None if AI is unavailable or fails."""
    try:
        res = llm.generate(
            "tldr",
            system="You write one-sentence TLDRs of research papers for students. Plain English, at most 30 words, no preamble.",
            user=f"Title: {title or 'unknown'}\n\nAbstract: {abstract or '(not available)'}",
            ctx=llm.CallContext(trigger=trigger, paper_id=paper_id, user_id=user_id),
        )
    except llm.LLMUnavailable as e:
        log.info("TLDR fallback skipped: %s", e)
        return None
    except Exception:  # noqa: BLE001
        log.exception("TLDR fallback failed")
        return None
    text = res.text.strip()
    if text:
        _update(paper_id, tldr=text, tldr_source="ai")
    return text or None


class ParseTimeout(Exception):
    pass


def run_docling_subprocess(paper_id: int, pdf: Path, figs: Path, progress, *, timeout: float) -> "storage.SourceDoc":
    import multiprocessing as mp
    import queue as queue_mod

    from app.schemas.source import SourceDoc
    from app.services.ingest.parse_docling import docling_worker

    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    proc = ctx.Process(target=docling_worker, args=(paper_id, str(pdf), str(figs), str(storage.thumb_path(paper_id)), q), daemon=True)
    proc.start()
    deadline = time.monotonic() + timeout
    try:
        while True:
            if time.monotonic() > deadline:
                raise ParseTimeout(f"Docling took longer than {int(timeout)} s")
            try:
                kind, *payload = q.get(timeout=1.0)
            except queue_mod.Empty:
                if not proc.is_alive():
                    raise RuntimeError(f"Docling worker exited (code {proc.exitcode})") from None
                continue
            if kind == "progress":
                progress(*payload)
            elif kind == "done":
                return SourceDoc.model_validate_json(payload[0])
            elif kind == "import_error":
                raise ImportError(payload[0])
            else:
                raise RuntimeError(payload[0])
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join(timeout=5)


def parse_paper(paper_id: int, pdf: Path, progress, *, arxiv_id: str | None = None) -> "storage.SourceDoc":
    """Prefer structured arXiv content; retain the original PDF fallback."""
    if arxiv_id:
        from app.services.ingest.parse_arxiv import parse_arxiv_html, parse_arxiv_tex

        for name, parser in (("arxiv-html", parse_arxiv_html), ("arxiv-latexml", parse_arxiv_tex)):
            figs = storage.figures_dir(paper_id)
            for old in figs.glob("*.png"):
                old.unlink()
            builder = SourceBuilder(paper_id, pdf, figs, name)
            try:
                progress(0.0, f"Trying {name}…")
                parser(arxiv_id, builder)
                source = builder.build()
                if not source.sentences or not source.sections:
                    raise ValueError("Empty structured document")
                with fitz.open(pdf) as original:
                    original[0].get_pixmap(dpi=40).save(storage.thumb_path(paper_id))
                storage.save_source(source)
                log.info("Paper %s parsed with %s (%s figures/tables)", paper_id, source.parser, len(source.figures))
                return source
            except Exception as exc:
                log.warning("%s unavailable for %s; trying next parser: %s", name, arxiv_id, exc)
            finally:
                if not builder.pdf.is_closed:
                    builder.pdf.close()
    return parse_pdf(paper_id, pdf, progress)


def parse_pdf(paper_id: int, pdf: Path, progress) -> "storage.SourceDoc":
    """Docling first (unless configured otherwise); PyMuPDF if docling is missing or fails."""
    preferred = get_settings().parser
    order = ["docling", "pymupdf"] if preferred == "docling" else ["pymupdf"]
    last: Exception | None = None
    for name in order:
        figs = storage.figures_dir(paper_id)
        for old in figs.glob("*.png"):
            old.unlink()
        try:
            if name == "docling":
                # Separate process with a time limit: Docling occasionally stalls inside its ML models,
                # and a stalled ingest must never hang forever (falls back to PyMuPDF below).
                source = run_docling_subprocess(paper_id, pdf, figs, progress, timeout=get_settings().parse_timeout)
                if not source.sentences:
                    raise IngestError("No text found in this PDF (is it a scanned image?).")
                storage.save_source(source)
                return source
            else:
                from app.services.ingest.parse_pymupdf import parse_with_pymupdf

                builder = SourceBuilder(paper_id, pdf, figs, "pymupdf")
                parse_with_pymupdf(pdf, builder, progress)
            builder.save_thumbnail(storage.thumb_path(paper_id))
            source = builder.build()
            if not source.sentences:
                raise IngestError("No text found in this PDF (is it a scanned image?).")
            storage.save_source(source)
            return source
        except ParseTimeout as e:
            log.warning("%s; falling back to PyMuPDF", e)
            progress(0.0, "Layout model was slow; using the fast parser instead…")
            last = e
        except ImportError as e:
            log.warning("Parser %s not installed (%s); falling back", name, e)
            last = e
        except IngestError:
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("Parser %s failed; falling back", name)
            last = e
    raise IngestError(f"Couldn't read this PDF ({type(last).__name__}).")
