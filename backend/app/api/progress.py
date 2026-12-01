"""Progress, goal checklist and memory endpoints (PLAN.md §6.4, §6.8)."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.auth import current_user
from app.core.db import get_db
from app.models import Reading, User
from app.services import memory, progress

router = APIRouter(tags=["progress"])


def _reading(db: Session, reading_id: int, user: User) -> Reading:
    r = db.get(Reading, reading_id)
    if not r or r.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reading not found.")
    return r


class Visibility(BaseModel):
    visible: dict[str, int]  # top-level section id -> ms on screen since the last report


class Toggle(BaseModel):
    done: bool


@router.get("/readings/{reading_id}/progress", response_model=progress.ProgressOut)
def get_progress(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return progress.compute(db, _reading(db, reading_id, user))


@router.post("/readings/{reading_id}/progress", response_model=progress.ProgressOut)
def report_visibility(reading_id: int, body: Visibility, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    progress.record_visibility(db, r, body.visible)  # progress is tracked by code, not sent to the memory model
    return progress.compute(db, r)


@router.put("/readings/{reading_id}/sections/{section_id}", response_model=progress.ProgressOut)
def tick_section(reading_id: int, section_id: str, body: Toggle, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    progress.set_section(db, r, section_id, body.done)
    return progress.compute(db, r)


@router.put("/readings/{reading_id}/goals/{index}", response_model=progress.ProgressOut)
def tick_goal(reading_id: int, index: int, body: Toggle, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    checks = set(r.goal_checks or [])
    checks.add(index) if body.done else checks.discard(index)
    r.goal_checks = sorted(checks)
    db.commit()
    progress.refresh_cached_progress(db, r)
    return progress.compute(db, r)


@router.post("/readings/{reading_id}/done", response_model=progress.ProgressOut)
def mark_done(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    r.status = "done"
    db.commit()
    memory.log_event(db, user.id, r.id, "done", "marked the paper as done")
    memory.maybe_update(db, user.id, min_events=1)
    return progress.compute(db, r)


@router.post("/readings/{reading_id}/session-end", status_code=status.HTTP_204_NO_CONTENT)
def session_end(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Sent when the reader leaves the page: update memory if a few events piled up."""
    _reading(db, reading_id, user)
    memory.maybe_update(db, user.id, min_events=3)


class MemoryDoc(BaseModel):
    text: str


@router.get("/readings/{reading_id}/memory", response_model=MemoryDoc)
def get_reading_memory(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    return MemoryDoc(text=memory.read_reading_memory(user.id, r.paper_id))


@router.put("/readings/{reading_id}/memory", response_model=MemoryDoc)
def put_reading_memory(reading_id: int, body: MemoryDoc, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    memory.write_reading_memory(user.id, r.paper_id, body.text)
    return body


@router.post("/me/memory/refresh", response_model=MemoryDoc)
def refresh_memory(user: User = Depends(current_user)):
    """Run the memory updater now (normally it runs in the background every few events)."""
    memory.update_memories(user.id)
    return MemoryDoc(text=memory.read_user_memory(user.id))
