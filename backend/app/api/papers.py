"""Adding papers and serving their parsed content (PLAN.md §6.1, §6.11).
Papers are shared: adding a paper someone else already added reuses the parse.
"""

import re
import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.auth import current_user
from app.core.config import get_settings
from app.core.db import get_db
from app.models import Job, Paper, Reading, User
from app.schemas.paper import AddLink, PaperOut
from app.schemas.source import SourceDoc
from app.services import jobs, storage
from app.services.ingest.identifiers import parse_identifier
from app.services.ingest.pipeline import MAX_PDF_BYTES, generate_tldr, ingest_paper, sha256_file

router = APIRouter(prefix="/papers", tags=["papers"])

_FIGURE_NAME = re.compile(r"^[a-z0-9.\-]+\.png$")


def paper_out(db: Session, paper: Paper, user: User) -> PaperOut:
    out = PaperOut.model_validate(paper)
    out.has_thumb = storage.thumb_path(paper.id).exists()
    out.job_id = db.scalar(
        select(Job.id).where(Job.kind == "ingest", Job.target_id == paper.id).order_by(Job.id.desc()).limit(1)
    )
    out.reading_id = db.scalar(select(Reading.id).where(Reading.paper_id == paper.id, Reading.user_id == user.id))
    return out


def _start_ingest(paper_id: int, pdf_url: str | None = None) -> None:
    job = jobs.create_job("ingest", paper_id)
    jobs.submit(job, lambda report: ingest_paper(paper_id, report, pdf_url=pdf_url))


def _get_paper(db: Session, paper_id: int) -> Paper:
    paper = db.get(Paper, paper_id)
    if not paper:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Paper not found.")
    return paper


ARXIV_ONLY_MSG = "For now only arXiv papers are supported. Paste an arXiv link or ID, e.g. arxiv.org/abs/1706.03762."


@router.get("/sources")
def sources(_: User = Depends(current_user)) -> dict:
    """Which ways of adding a paper are enabled (arxiv | doi | pdf_url | upload)."""
    return {"allowed": get_settings().allowed_sources}


@router.post("/link", response_model=PaperOut, status_code=status.HTTP_201_CREATED)
def add_by_link(body: AddLink, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ident = parse_identifier(body.link)
    allowed = set(get_settings().allowed_sources)
    if ident.is_empty:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, ARXIV_ONLY_MSG if allowed == {"arxiv"} else "Paste an arXiv link or ID, a DOI, or a link to a PDF.")
    if not ident.arxiv_id and not ((ident.doi and "doi" in allowed) or (ident.pdf_url and "pdf_url" in allowed)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, ARXIV_ONLY_MSG)

    conds = []
    if ident.arxiv_id:
        conds.append(Paper.arxiv_id == ident.arxiv_id)
    if ident.doi:
        conds.append(Paper.doi == ident.doi)
    existing = db.scalar(select(Paper).where(or_(*conds)).limit(1)) if conds else None
    if existing and existing.status != "failed":
        return paper_out(db, existing, user)

    paper = existing or Paper(arxiv_id=ident.arxiv_id, doi=ident.doi, added_by=user.id)
    paper.status, paper.error = "pending", None
    db.add(paper)
    db.commit()
    _start_ingest(paper.id, pdf_url=ident.pdf_url)
    return paper_out(db, paper, user)


@router.post("/upload", response_model=PaperOut, status_code=status.HTTP_201_CREATED)
def add_by_upload(file: UploadFile, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if "upload" not in get_settings().allowed_sources:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Uploading PDFs isn't enabled yet. " + ARXIV_ONLY_MSG)
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        size = 0
        while chunk := file.file.read(1 << 20):
            size += len(chunk)
            if size > MAX_PDF_BYTES:
                Path(tmp.name).unlink(missing_ok=True)
                raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "PDF is larger than 60 MB.")
            tmp.write(chunk)
    tmp_path = Path(tmp.name)
    with tmp_path.open("rb") as f:
        if f.read(5) != b"%PDF-":
            tmp_path.unlink(missing_ok=True)
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "That file isn't a PDF.")

    sha = sha256_file(tmp_path)
    existing = db.scalar(select(Paper).where(Paper.pdf_sha256 == sha).limit(1))
    if existing and existing.status != "failed":
        tmp_path.unlink(missing_ok=True)
        return paper_out(db, existing, user)

    paper = existing or Paper(pdf_sha256=sha, added_by=user.id)
    paper.status, paper.error = "pending", None
    db.add(paper)
    db.commit()
    shutil.move(str(tmp_path), storage.pdf_path(paper.id))
    _start_ingest(paper.id)
    return paper_out(db, paper, user)


@router.get("/{paper_id}", response_model=PaperOut)
def get_paper(paper_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return paper_out(db, _get_paper(db, paper_id), user)


@router.post("/{paper_id}/retry", response_model=PaperOut)
def retry(paper_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    paper = _get_paper(db, paper_id)
    if paper.status not in ("failed",):
        raise HTTPException(status.HTTP_409_CONFLICT, "This paper isn't in a failed state.")
    paper.status, paper.error = "pending", None
    db.commit()
    _start_ingest(paper.id)
    return paper_out(db, paper, user)


@router.post("/{paper_id}/tldr", response_model=PaperOut)
def ensure_tldr(paper_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Write a TLDR for a paper that has none (e.g. added before AI was configured)."""
    paper = _get_paper(db, paper_id)
    if not paper.tldr and paper.status == "ready":
        generate_tldr(paper.id, paper.title, paper.abstract, trigger="user_action", user_id=user.id)
        db.refresh(paper)
    return paper_out(db, paper, user)


@router.get("/{paper_id}/source", response_model=SourceDoc)
def get_source(paper_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    paper = _get_paper(db, paper_id)
    source = storage.load_source(paper.id) if paper.status == "ready" else None
    if source is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This paper is still being processed.")
    return source


@router.get("/{paper_id}/figures/{name}", response_class=FileResponse)
def get_figure(paper_id: int, name: str, _: User = Depends(current_user)):
    if not _FIGURE_NAME.match(name):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Bad figure name.")
    path = storage.figures_dir(paper_id) / name
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Figure not found.")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/{paper_id}/thumb.png", response_class=FileResponse)
def get_thumb(paper_id: int, _: User = Depends(current_user)):
    path = storage.thumb_path(paper_id)
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No thumbnail yet.")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})
