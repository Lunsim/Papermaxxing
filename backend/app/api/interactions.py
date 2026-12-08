"""Highlights, notes, Explain/Ask conversations, definitions, feedback (PLAN.md §6.6, §6.11)."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import current_user
from app.core.db import get_db
from app.models import Definition, Feedback, Highlight, Message, Note, Paper, Reading, Thread, User
from app.schemas.interaction import (
    AskStart, DefinitionOut, ExplainRequest, FeedbackIn, HighlightIn, HighlightOut, MessageIn, MessageOut, NoteIn, NoteOut,
    NotePatch, QuestionsOut, QuestionsRequest, RefineOut, ThreadOut, ThreadSummary,
)
from app.services import interactions as svc
from app.services import memory, storage
from app.services.llm import client as llm
from app.services.llm import config as llm_cfg

router = APIRouter(tags=["interactions"])

# Bump when the definition prompt changes so old cached answers aren't reused.
DEF_CACHE_KIND = "short-v1"

STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _reading(db: Session, reading_id: int, user: User) -> Reading:
    r = db.get(Reading, reading_id)
    if not r or r.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reading not found.")
    return r


def _owned(db: Session, model, obj_id: int, user: User):
    obj = db.get(model, obj_id)
    if not obj:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    _reading(db, obj.reading_id, user)
    return obj


def _log(db: Session, user: User, reading_id: int, type_: str, anchor, text: str) -> None:
    """One compact memory event, e.g. 'ask (§3.2.1): why divide by √dk'."""
    r = db.get(Reading, reading_id)
    where = ""
    if anchor is not None:
        if getattr(anchor, "figure_id", None):
            where = anchor.figure_id
        else:
            where = memory.where_label(storage.load_source(r.paper_id), anchor.sentence_ids)
    head, _, rest = text.partition(":")
    memory.log_event(db, user.id, reading_id, type_, f"{head} ({where}):{rest}" if where else text)


def _ai_error(e: Exception) -> HTTPException:
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"AI unavailable: {e}")


# ---------------- highlights ----------------

@router.get("/readings/{reading_id}/highlights", response_model=list[HighlightOut])
def list_highlights(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _reading(db, reading_id, user)
    return db.scalars(select(Highlight).where(Highlight.reading_id == reading_id).order_by(Highlight.id)).all()


@router.post("/readings/{reading_id}/highlights", response_model=HighlightOut, status_code=status.HTTP_201_CREATED)
def add_highlight(reading_id: int, body: HighlightIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _reading(db, reading_id, user)
    if not body.anchor.sentence_ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nothing to highlight.")
    h = Highlight(reading_id=reading_id, anchor=body.anchor.model_dump(), color=body.color)
    db.add(h)
    db.commit()
    _log(db, user, reading_id, "highlight", body.anchor, f"highlighted: {body.anchor.quote[:60]}")
    return h


@router.delete("/highlights/{hid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_highlight(hid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_owned(db, Highlight, hid, user))
    db.commit()


# ---------------- notes ----------------

@router.get("/readings/{reading_id}/notes", response_model=list[NoteOut])
def list_notes(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _reading(db, reading_id, user)
    return db.scalars(select(Note).where(Note.reading_id == reading_id).order_by(Note.created_at.desc())).all()


@router.post("/readings/{reading_id}/notes", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
def add_note(reading_id: int, body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _reading(db, reading_id, user)
    n = Note(reading_id=reading_id, anchor=body.anchor.model_dump() if body.anchor else None, label=body.label, body=body.body, origin=body.origin)
    db.add(n)
    db.commit()
    _log(db, user, reading_id, "note", body.anchor, f"note [{body.label}]: {(body.body or (body.anchor.quote if body.anchor else ''))[:80]}")
    return n


@router.patch("/notes/{nid}", response_model=NoteOut)
def patch_note(nid: int, body: NotePatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = _owned(db, Note, nid, user)
    if body.label is not None:
        n.label = body.label
    if body.body is not None:
        n.body = body.body
    db.commit()
    return n


@router.delete("/notes/{nid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(nid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_owned(db, Note, nid, user))
    db.commit()


@router.post("/notes/{nid}/refine", response_model=RefineOut)
def refine_note(nid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Suggest an improved version (nothing is saved until the reader accepts)."""
    n = _owned(db, Note, nid, user)
    if not n.body.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This note has no text to refine.")
    try:
        out = svc.refine_note(svc.load_ctx(db, db.get(Reading, n.reading_id), user.id), n)
    except llm.LLMUnavailable as e:
        raise _ai_error(e) from e
    return RefineOut(refined=out.refined, changes=out.changes, corrections=out.corrections)


@router.post("/notes/{nid}/accept-refine", response_model=NoteOut)
def accept_refine(nid: int, body: NotePatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = _owned(db, Note, nid, user)
    if body.body is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing refined text.")
    n.previous_body, n.body = n.body, body.body
    db.commit()
    return n


@router.post("/readings/{reading_id}/notes/questions", response_model=QuestionsOut)
def questions_from_notes(reading_id: int, body: QuestionsRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    q = select(Note).where(Note.reading_id == reading_id)
    if body.note_ids:
        q = q.where(Note.id.in_(body.note_ids))
    notes = db.scalars(q).all()
    if not notes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No notes to make questions from.")
    try:
        created = svc.questions_from_notes(db, svc.load_ctx(db, r, user.id), list(notes))
    except llm.LLMUnavailable as e:
        raise _ai_error(e) from e
    return QuestionsOut(created=created)


@router.get("/readings/{reading_id}/notes/export.md", response_class=PlainTextResponse)
def export_notes(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _reading(db, reading_id, user)
    notes = db.scalars(select(Note).where(Note.reading_id == reading_id).order_by(Note.created_at)).all()
    paper = db.get(Paper, r.paper_id)
    md = svc.notes_markdown(paper.title or "Untitled", list(notes), storage.load_source(r.paper_id))
    return PlainTextResponse(md, media_type="text/markdown", headers={"Content-Disposition": 'attachment; filename="notes.md"'})


# ---------------- threads (Explain / Ask) ----------------

def _summary(db: Session, t: Thread) -> ThreadSummary:
    n = db.scalar(select(func.count()).select_from(Message).where(Message.thread_id == t.id)) or 0
    last = db.scalars(select(Message.content).where(Message.thread_id == t.id).order_by(Message.id.desc()).limit(1)).first()
    return ThreadSummary(id=t.id, kind=t.kind, title=t.title, anchor=t.anchor, summary=t.summary, message_count=n,
                         last_message=(last or "")[:160] or None, updated_at=t.updated_at)


@router.get("/readings/{reading_id}/threads", response_model=list[ThreadSummary])
def list_threads(reading_id: int, q: str | None = Query(None), user: User = Depends(current_user), db: Session = Depends(get_db)):
    _reading(db, reading_id, user)
    stmt = select(Thread).where(Thread.reading_id == reading_id).order_by(Thread.updated_at.desc())
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Thread.title.ilike(like) | Thread.summary.ilike(like))
    return [_summary(db, t) for t in db.scalars(stmt)]


@router.get("/threads/{tid}", response_model=ThreadOut)
def get_thread(tid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = _owned(db, Thread, tid, user)
    msgs = db.scalars(select(Message).where(Message.thread_id == tid).order_by(Message.id)).all()
    return ThreadOut(**_summary(db, t).model_dump(), messages=[MessageOut.model_validate(m) for m in msgs])


@router.delete("/threads/{tid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_thread(tid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_owned(db, Thread, tid, user))
    db.commit()


def _check_ai(task: str) -> None:
    st = llm.status(task)
    if not st["enabled"]:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"AI unavailable: {st['reason']}")


def _start_stream(
    db: Session, r: Reading, user: User, thread: Thread, content: str, controls, kind: str,
    *, depth_override: str | None = None,
) -> StreamingResponse:
    ctx = svc.load_ctx(db, r, user.id)
    ctl = svc.resolve_controls(controls, ctx.eff)
    if depth_override:
        ctl["depth"] = depth_override
    db.add(Message(thread_id=thread.id, role="user", content=content, controls=ctl))
    db.commit()
    return StreamingResponse(svc.stream_reply(thread.id, ctl, kind, user.id), media_type="text/event-stream", headers=STREAM_HEADERS)


@router.post("/readings/{reading_id}/explain")
def explain(reading_id: int, body: ExplainRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Explain a selection: starts a new thread and streams the answer (SSE)."""
    r = _reading(db, reading_id, user)
    _check_ai("explain")
    quote = body.anchor.quote.strip() or (body.anchor.term or body.anchor.figure_id or "this part")
    t = Thread(reading_id=r.id, user_id=user.id, kind="explain", title=f"“{quote[:80]}{'…' if len(quote) > 80 else ''}”", anchor=body.anchor.model_dump())
    db.add(t)
    db.commit()
    what = f"term {body.anchor.term}" if body.anchor.kind == "term" else f"figure {body.anchor.figure_id}" if body.anchor.kind == "figure" else quote[:100]
    _log(db, user, r.id, "explain", body.anchor, f"asked to explain: {what}")
    return _start_stream(db, r, user, t, f"Explain: “{quote[:500]}”", body.controls, "explain")


@router.post("/readings/{reading_id}/ask")
def ask(reading_id: int, body: AskStart, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Start a new Ask conversation (optionally about a selection) and stream the answer (SSE)."""
    r = _reading(db, reading_id, user)
    _check_ai("ask")
    if not body.question.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Type a question.")
    t = Thread(reading_id=r.id, user_id=user.id, kind="ask", title=body.question.strip()[:120], anchor=body.anchor.model_dump() if body.anchor else None)
    db.add(t)
    db.commit()
    _log(db, user, r.id, "ask", body.anchor, f"asked: {body.question.strip()[:120]}")
    return _start_stream(db, r, user, t, body.question.strip(), body.controls, "ask")


@router.post("/threads/{tid}/messages")
def post_message(tid: int, body: MessageIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Follow-up, quick action (Simpler / Example / More technical) or re-run with new controls (SSE)."""
    t = _owned(db, Thread, tid, user)
    r = db.get(Reading, t.reading_id)
    _check_ai(t.kind if t.kind in ("explain", "ask") else "ask")
    content = svc.VARIANT_TEXT[body.variant] if body.variant else body.content.strip()
    if not content:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Type a message.")
    if body.variant in ("simpler", "example", "technical"):
        _log(db, user, r.id, "variant", None, f"wanted a {'simpler' if body.variant == 'simpler' else 'more technical' if body.variant == 'technical' else 'example-based'} explanation of: {t.title[:60]}")
    elif not body.variant:
        _log(db, user, r.id, "ask", None, f"follow-up on {t.title[:50]}: {content[:100]}")
    depth = {"simpler": "intuitive", "technical": "technical"}.get(body.variant)
    return _start_stream(db, r, user, t, content, body.controls, t.kind, depth_override=depth)


# ---------------- definitions & feedback ----------------

@router.get("/readings/{reading_id}/definitions", response_model=DefinitionOut)
def get_definition(reading_id: int, term: str, level: str, current: str = "", reason: str | None = None,
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Popup definition at another level (new = simpler, expert = more technical). Cached per paper × term × level
    and shared across readers. (The full explanation is an Explain conversation, not this.)"""
    r = _reading(db, reading_id, user)
    if level not in ("new", "some", "expert"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "level must be new, some or expert.")
    key = term.strip().lower()[:120]
    row = db.scalar(select(Definition).where(Definition.paper_id == r.paper_id, Definition.term_key == key, Definition.level == level, Definition.kind == DEF_CACHE_KIND))
    if row is None:
        ctx = svc.load_ctx(db, r, user.id)
        try:
            out = svc.define_short(ctx, term.strip(), level, current[:400], reason)
        except llm.LLMUnavailable as e:
            raise _ai_error(e) from e
        known = {s.id for s in ctx.source.sentences}
        m = llm_cfg.resolve("define_short")
        row = Definition(paper_id=r.paper_id, term_key=key, level=level, kind=DEF_CACHE_KIND,
                         data={"definition": out.definition, "src": [x for x in out.src if x in known]}, model=f"{m.provider}/{m.model}")
        db.add(row)
        db.commit()
    return DefinitionOut(term=term.strip(), level=level, **row.data)


@router.post("/feedback", status_code=status.HTTP_201_CREATED)
def feedback(body: FeedbackIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """"Was this explanation helpful to you?" (used for the reader's memory/concept model in M6)."""
    db.add(Feedback(user_id=user.id, reading_id=body.reading_id, target_type=body.target_type, target_id=body.target_id[:120], value=body.value, reason=body.reason))
    db.commit()
    return {"ok": True}
