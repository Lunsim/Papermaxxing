"""Rendered reading blocks (PLAN.md §5.5, §6.11)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.auth import current_user
from app.core.db import get_db
from app.models import Reading, RenderVersion, User
from app.schemas.render import Block, EnsureRequest, ExpandRequest, RenderOut
from app.services import rendering
from app.services.llm import client as llm

router = APIRouter(tags=["render"])


def _reading(db: Session, reading_id: int, user: User) -> Reading:
    r = db.get(Reading, reading_id)
    if not r or r.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reading not found.")
    return r


def _rv(db: Session, rv_id: int, user: User) -> tuple[RenderVersion, Reading]:
    rv = db.get(RenderVersion, rv_id)
    if not rv:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Render not found.")
    return rv, _reading(db, rv.reading_id, user)


@router.get("/readings/{reading_id}/render", response_model=RenderOut)
def get_render(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The current render version (created on first open). Poll while sections are generating."""
    r = _reading(db, reading_id, user)
    try:
        rv = rendering.current_render(db, r)
    except ValueError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, "This paper is still being processed.") from e
    return rendering.render_out(db, r, rv)


@router.post("/readings/{reading_id}/render", response_model=RenderOut)
def rerender(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """New render version from the current settings (e.g. 'Re-render with my new defaults')."""
    r = _reading(db, reading_id, user)
    rv = rendering.create_render_version(db, r)
    return rendering.render_out(db, r, rv)


@router.post("/renders/{rv_id}/ensure", response_model=RenderOut)
def ensure(rv_id: int, body: EnsureRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Generate these sections if they aren't ready (called as the reader scrolls near them)."""
    rv, r = _rv(db, rv_id, user)
    rendering.ensure_sections(rv.id, body.section_ids, force_ai=body.force_ai)
    db.expire_all()
    return rendering.render_out(db, r, rv)


@router.post("/renders/{rv_id}/activate", response_model=RenderOut)
def activate(rv_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Switch back to an earlier version — and to the paper settings that produced it, so settings match what's shown."""
    rv, r = _rv(db, rv_id, user)
    r.current_render_version_id = rv.id
    if saved := (rv.settings_snapshot or {}).get("reading_settings"):
        # The highlight preference applies to all versions of this paper.
        r.settings = {**saved, "citation_detail": (r.settings or {}).get("citation_detail")}
    db.commit()
    return rendering.render_out(db, r, rv)


@router.post("/renders/{rv_id}/expand", response_model=Block)
def expand(rv_id: int, body: ExpandRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """✦ Expand a paragraph: an AI aside saved under it (works in any presentation)."""
    rv, r = _rv(db, rv_id, user)
    try:
        block = rendering.expand_paragraph(db, rv, body.paragraph_id, user)
        from app.services import memory, storage

        src = storage.load_source(r.paper_id)
        par = next((p for p in src.paragraphs if p.id == body.paragraph_id), None) if src else None
        memory.log_event(db, user.id, r.id, "expand", f"needed help with a paragraph in {memory.where_label(src, par.sentence_ids if par else [])}")
        return block
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    except llm.LLMUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"AI unavailable: {e}") from e


@router.delete("/renders/{rv_id}/blocks/{block_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_block(rv_id: int, block_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rv, _ = _rv(db, rv_id, user)
    rendering.remove_user_block(db, rv, block_id)
