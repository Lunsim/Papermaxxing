"""Simple search across the reader's papers, notes and conversations (case-insensitive substring)."""

import re

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import String, cast, or_, select
from sqlalchemy.orm import Session

from app.core.auth import current_user
from app.core.db import get_db
from app.models import Message, Note, Paper, Reading, Thread, User

router = APIRouter(tags=["search"])
LIMIT = 8


class PaperHit(BaseModel):
    reading_id: int
    title: str
    snippet: str


class NoteHit(BaseModel):
    note_id: int
    reading_id: int
    paper_title: str
    label: str
    snippet: str
    sentence_ids: list[str]
    figure_id: str | None


class ThreadHit(BaseModel):
    thread_id: int
    reading_id: int
    paper_title: str
    title: str
    snippet: str


class SearchOut(BaseModel):
    papers: list[PaperHit]
    notes: list[NoteHit]
    conversations: list[ThreadHit]


def snippet(text: str, q: str, width: int = 70) -> str:
    """The matching part of `text` with a little context on each side."""
    text = re.sub(r"\s+", " ", text or "").strip()
    i = text.lower().find(q.lower())
    if i < 0:
        return text[: width * 2] + ("…" if len(text) > width * 2 else "")
    start, end = max(0, i - width), min(len(text), i + len(q) + width)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


@router.get("/search", response_model=SearchOut)
def search(q: str = Query(min_length=2, max_length=100), user: User = Depends(current_user), db: Session = Depends(get_db)):
    like = f"%{q.strip()}%"
    readings = {r.id: r for r in db.scalars(select(Reading).where(Reading.user_id == user.id))}
    titles = {rid: (r.paper.title or "Untitled") for rid, r in readings.items()}
    rids = list(readings)

    papers = db.execute(
        select(Reading.id, Paper.title, Paper.abstract, cast(Paper.authors, String))
        .join(Paper, Paper.id == Reading.paper_id)
        .where(Reading.user_id == user.id, or_(Paper.title.ilike(like), Paper.abstract.ilike(like), cast(Paper.authors, String).ilike(like)))
        .limit(LIMIT)
    ).all()
    paper_hits = [
        PaperHit(reading_id=rid, title=title or "Untitled",
                 # the title is shown anyway: the snippet comes from the abstract (or authors), never the title again
                 snippet=snippet(abstract or "", q) if q.lower() in (abstract or "").lower() else (snippet(authors.strip('[]').replace('"', ''), q) if authors and q.lower() in authors.lower() else snippet(abstract or "", q, width=60)))
        for rid, title, abstract, authors in papers
    ]

    notes = db.scalars(
        select(Note).where(Note.reading_id.in_(rids), or_(Note.body.ilike(like), cast(Note.anchor, String).ilike(like))).order_by(Note.updated_at.desc()).limit(LIMIT)
    ).all()
    note_hits = []
    for n in notes:
        a = n.anchor or {}
        text = n.body if q.lower() in (n.body or "").lower() else a.get("quote", "")
        note_hits.append(NoteHit(note_id=n.id, reading_id=n.reading_id, paper_title=titles[n.reading_id], label=n.label, snippet=snippet(text, q),
                                 sentence_ids=a.get("sentence_ids") or [], figure_id=a.get("figure_id")))

    threads = db.scalars(
        select(Thread).where(Thread.reading_id.in_(rids), or_(Thread.title.ilike(like), Thread.summary.ilike(like))).order_by(Thread.updated_at.desc()).limit(LIMIT)
    ).all()
    seen = {t.id for t in threads}
    msg_rows = db.execute(
        select(Message.thread_id, Message.content).join(Thread, Thread.id == Message.thread_id)
        .where(Thread.reading_id.in_(rids), Message.content.ilike(like)).order_by(Message.id.desc()).limit(LIMIT * 3)
    ).all()
    by_thread: dict[int, str] = {}
    for tid, content in msg_rows:
        if tid not in seen:
            by_thread.setdefault(tid, content)
    extra = db.scalars(select(Thread).where(Thread.id.in_(list(by_thread)))).all() if by_thread else []
    thread_hits = [ThreadHit(thread_id=t.id, reading_id=t.reading_id, paper_title=titles[t.reading_id], title=t.title,
                             snippet=snippet(t.title if q.lower() in t.title.lower() else (t.summary or ""), q)) for t in threads]
    thread_hits += [ThreadHit(thread_id=t.id, reading_id=t.reading_id, paper_title=titles[t.reading_id], title=t.title, snippet=snippet(by_thread[t.id], q))
                    for t in extra][: max(0, LIMIT - len(thread_hits))]
    return SearchOut(papers=paper_hits, notes=note_hits, conversations=thread_hits)
