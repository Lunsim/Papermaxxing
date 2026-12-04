"""Review page API (PLAN.md §5.6, §6.9)."""

import json
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import current_user
from app.core.db import get_db
from app.models import Note, QuizItem, Reading, Reminder, SummaryAttempt, User
from app.services import interactions as isvc
from app.services import memory, review, storage
from app.services.llm import client as llm
from app.services.llm.providers.base import ProviderError
from app.services.rendering import _terms_path

router = APIRouter(tags=["review"])


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_schema_serialization_defaults_required=True)


class QuizQuestion(_Out):
    id: int
    question: str
    options: list[str]
    origin: str
    times_answered: int
    saved: bool


class AnswerIn(BaseModel):
    choice: int


class AnswerOut(_Out):
    correct: bool
    answer: str
    explanation: str
    sources: list[str]
    next_review_days: float


class NextRequest(BaseModel):
    scope: str = "paper"
    only_notes: bool = False


class SavedIn(BaseModel):
    saved: bool


class KeyPoint(_Out):
    text: str
    src: list[str]
    covered: bool


class CompareOut(_Out):
    key_points: list[KeyPoint]
    feedback: str


class CompareIn(BaseModel):
    scope: str = "paper"
    text: str


class Concept(_Out):
    term: str
    short_def: str
    first_sentence_id: str | None
    also_in: list[str]  # titles of the reader's other papers that use the same term


class ReviewOverview(_Out):
    reading_id: int
    paper_title: str
    status: str
    due_questions: int
    total_questions: int
    answered_questions: int
    correct_rate: float | None
    concepts: list[Concept]
    last_summary: CompareOut | None
    reminder_due: str | None


class DueReading(_Out):
    reading_id: int
    paper_title: str
    status: str
    due_questions: int
    reminder_due: str | None


def _reading(db: Session, reading_id: int, user: User) -> Reading:
    r = db.get(Reading, reading_id)
    if not r or r.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reading not found.")
    return r


def _terms(paper_id: int) -> list[dict]:
    p = _terms_path(paper_id)
    return json.loads(p.read_text()) if p.exists() else []


def _reminder(db: Session, reading_id: int) -> Reminder | None:
    return db.scalars(select(Reminder).where(Reminder.reading_id == reading_id, Reminder.done.is_(False)).order_by(Reminder.due_at)).first()


@router.get("/review/due", response_model=list[DueReading])
def due(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """All readings with what's due — the Review landing page / paper picker."""
    out = []
    for r in db.scalars(select(Reading).where(Reading.user_id == user.id).order_by(Reading.updated_at.desc())):
        rem = _reminder(db, r.id)
        out.append(DueReading(reading_id=r.id, paper_title=r.paper.title or "Untitled", status=r.status, due_questions=review.due_count(db, r.id),
                              reminder_due=rem.due_at.isoformat() if rem else None))
    return out


@router.get("/readings/{reading_id}/review", response_model=ReviewOverview)
def overview(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    items = db.scalars(select(QuizItem).where(QuizItem.reading_id == r.id)).all()
    answered = [i for i in items if i.times_answered]
    # Concepts: this paper's hard words, with the reader's other papers that share them.
    others = {o.id: (o.paper.title or "Untitled", {t["term"].lower() for t in _terms(o.paper_id)}) for o in db.scalars(select(Reading).where(Reading.user_id == user.id, Reading.id != r.id))}
    concepts = [
        Concept(term=t["term"], short_def=t["short_def"], first_sentence_id=t.get("first_sentence_id"),
                also_in=[title for title, terms in others.values() if t["term"].lower() in terms][:3])
        for t in sorted(_terms(r.paper_id), key=lambda t: -t.get("difficulty", 0))[:16]
    ]
    last = db.scalars(select(SummaryAttempt).where(SummaryAttempt.reading_id == r.id).order_by(SummaryAttempt.id.desc()).limit(1)).first()
    rem = _reminder(db, r.id)
    return ReviewOverview(
        reading_id=r.id, paper_title=r.paper.title or "Untitled", status=r.status, due_questions=review.due_count(db, r.id), total_questions=len(items),
        answered_questions=len(answered), correct_rate=(sum(1 for i in answered if i.last_correct) / len(answered)) if answered else None,
        concepts=concepts, last_summary=CompareOut(**last.result) if last and last.result else None, reminder_due=rem.due_at.isoformat() if rem else None,
    )


@router.post("/readings/{reading_id}/quiz/next", response_model=list[QuizQuestion])
def next_questions(reading_id: int, body: NextRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Up to 3 questions for this scope: due first, then new; generates more if needed (AI)."""
    r = _reading(db, reading_id, user)
    ctx = isvc.load_ctx(db, r, user.id)
    try:
        items = review.next_questions(db, ctx, r, body.scope, body.only_notes, generate=llm.status("quiz_generate")["enabled"])
    except llm.LLMUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"AI unavailable: {e}") from e
    except ProviderError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, e.user_message) from e
    return items


@router.get("/readings/{reading_id}/quiz/saved", response_model=list[QuizQuestion])
def saved_questions(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Questions the reader explicitly bookmarked for later."""
    r = _reading(db, reading_id, user)
    return db.scalars(select(QuizItem).where(QuizItem.reading_id == r.id, QuizItem.saved.is_(True)).order_by(QuizItem.created_at.desc())).all()


@router.put("/quiz/{item_id}/saved", response_model=QuizQuestion)
def set_saved(item_id: int, body: SavedIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    item = db.get(QuizItem, item_id)
    if not item:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Question not found.")
    _reading(db, item.reading_id, user)
    item.saved = body.saved
    db.commit()
    db.refresh(item)
    return item


@router.post("/quiz/{item_id}/answer", response_model=AnswerOut)
def answer(item_id: int, body: AnswerIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    item = db.get(QuizItem, item_id)
    if not item:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Question not found.")
    r = _reading(db, item.reading_id, user)
    correct = review.answer(db, item, body.choice)
    if not item.sources:
        item.sources = review.cite_existing_question(item, storage.load_source(r.paper_id))
        db.commit()
    memory.log_event(db, user.id, r.id, "quiz", f"quiz {'right' if correct else 'wrong'}: {' '.join(item.question.split()[:14])}")
    return AnswerOut(correct=correct, answer=item.answer, explanation=item.explanation, sources=item.sources, next_review_days=item.interval_days)


@router.post("/readings/{reading_id}/summary/compare", response_model=CompareOut)
def compare(reading_id: int, body: CompareIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    if len(body.text.strip()) < 10:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Write a sentence or two first.")
    try:
        out = review.compare_summary(db, isvc.load_ctx(db, r, user.id), r, body.scope, body.text)
    except llm.LLMUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"AI unavailable: {e}") from e
    result = CompareOut(key_points=[KeyPoint(**k.model_dump()) for k in out.key_points], feedback=out.feedback)
    db.add(SummaryAttempt(reading_id=r.id, scope=body.scope, user_text=body.text, result=result.model_dump()))
    db.commit()
    missed = [k.text for k in out.key_points if not k.covered]
    memory.log_event(db, user.id, r.id, "summary", f"summed up {body.scope}; missed: {'; '.join(' '.join(m.split()[:8]) for m in missed[:2]) or 'nothing'}")
    return result


class ReminderIn(BaseModel):
    days: int = 3


@router.post("/readings/{reading_id}/reminders", response_model=ReviewOverview)
def remind(reading_id: int, body: ReminderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    for old in db.scalars(select(Reminder).where(Reminder.reading_id == r.id, Reminder.done.is_(False))):
        old.done = True
    db.add(Reminder(reading_id=r.id, due_at=review.now() + timedelta(days=max(1, min(body.days, 60)))))
    db.commit()
    return overview(reading_id, user, db)


@router.get("/readings/{reading_id}/review/notes", response_model=list[dict])
def review_notes(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Notes with a short location label (§3.2) for the Review list."""
    r = _reading(db, reading_id, user)
    src = storage.load_source(r.paper_id)
    out = []
    for n in db.scalars(select(Note).where(Note.reading_id == r.id).order_by(Note.created_at)):
        a = n.anchor or {}
        out.append({"id": n.id, "label": n.label, "body": n.body, "quote": a.get("quote", ""), "anchor": a,
                    "where": a.get("figure_id") or memory.where_label(src, a.get("sentence_ids") or [])})
    return out
