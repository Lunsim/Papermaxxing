"""Memory (PLAN.md §6.4), designed to stay small and cheap:

- Two Markdown files the reader can see and edit:
    users/{uid}/memory.md                     — about the reader (across papers)
    users/{uid}/readings/{paper_id}/memory.md — about this reading
- Interactions log one-line events (never full AI answers, never feedback — §12.4).
- A background updater runs on the fast model when ≥ EVENTS_PER_UPDATE events have piled up
  (or when a reading session ends). It returns short capped lists (structured output, no
  examples in the prompt); the server formats them, so files can't grow.
- Prompts get one compact line per memory (empty sections dropped), plus a progress line
  computed by code (no LLM).
"""

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings

log = logging.getLogger(__name__)

USER_MEMORY_TEMPLATE = """## Knows

## Struggles with

## Interests

## Explanation style
"""
READING_MEMORY_TEMPLATE = """## Understood

## Open questions

## Struggles with
"""

EVENTS_PER_UPDATE = 10  # batch size before the updater runs
MAX_EVENTS_IN_PROMPT = 40
ITEM_WORDS = 12

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pm-memory")
_running: set[int] = set()
_lock = threading.Lock()


# ---------------------------------------------------------------- files

def user_dir(user_id: int) -> Path:
    return get_settings().data_dir / "users" / str(user_id)


def user_memory_path(user_id: int) -> Path:
    return user_dir(user_id) / "memory.md"


def reading_memory_path(user_id: int, paper_id: int) -> Path:
    return user_dir(user_id) / "readings" / str(paper_id) / "memory.md"


def _ensure(path: Path, template: str) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(template, encoding="utf-8")
    return path


def ensure_user_memory(user_id: int) -> Path:
    return _ensure(user_memory_path(user_id), USER_MEMORY_TEMPLATE)


def read_user_memory(user_id: int) -> str:
    return ensure_user_memory(user_id).read_text(encoding="utf-8")


def write_user_memory(user_id: int, text: str) -> None:
    ensure_user_memory(user_id).write_text(text, encoding="utf-8")


def read_reading_memory(user_id: int, paper_id: int) -> str:
    return _ensure(reading_memory_path(user_id, paper_id), READING_MEMORY_TEMPLATE).read_text(encoding="utf-8")


def write_reading_memory(user_id: int, paper_id: int, text: str) -> None:
    _ensure(reading_memory_path(user_id, paper_id), READING_MEMORY_TEMPLATE).write_text(text, encoding="utf-8")


def compact(md: str) -> str:
    """'## Knows\n- a\n- b\n## Interests\n' -> 'Knows: a; b.'  (empty sections dropped; fewer tokens than Markdown)."""
    parts, title, items = [], None, []

    def flush():
        if title and items:
            parts.append(f"{title}: {'; '.join(items)}.")

    for line in md.splitlines():
        line = line.strip()
        if line.startswith("#"):
            flush()
            title, items = line.lstrip("# ").strip(), []
        elif line:
            items.append(line.lstrip("-*• ").strip())
    flush()
    return " ".join(parts)


def _render(sections: list[tuple[str, list[str]]]) -> str:
    out = []
    for title, items in sections:
        out.append(f"## {title}")
        out.extend(f"- {i}" for i in items)
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- events

def where_label(source, sentence_ids: list[str] | None) -> str:
    """'§3.2.1' for the first sentence's section (cheap context for event lines)."""
    if not source or not sentence_ids:
        return ""
    sents = {s.id: s for s in source.sentences}
    pars = {p.id: p for p in source.paragraphs}
    secs = {s.id: s for s in source.sections}
    s = sents.get(sentence_ids[0])
    sec = secs.get(pars[s.paragraph_id].section_id) if s else None
    return (f"§{sec.number}" if sec.number else sec.title[:30]) if sec else ""


def log_event(db: Session, user_id: int, reading_id: int | None, type_: str, summary: str) -> None:
    from app.models import Event

    db.add(Event(user_id=user_id, reading_id=reading_id, type=type_, summary=re.sub(r"\s+", " ", summary).strip()[:300]))
    db.commit()
    maybe_update(db, user_id)


def maybe_update(db: Session, user_id: int, min_events: int = EVENTS_PER_UPDATE) -> bool:
    from app.models import Event

    n = db.query(Event).filter(Event.user_id == user_id, Event.processed.is_(False)).count()
    if n < min_events:
        return False
    with _lock:
        if user_id in _running:
            return False
        _running.add(user_id)
    _pool.submit(_update_safe, user_id)
    return True


# ---------------------------------------------------------------- updater

def _cap(items: list[str], n: int) -> list[str]:
    out = []
    for i in items:
        words = i.strip().rstrip(".").split()
        if words:
            out.append(" ".join(words[:ITEM_WORDS]))
    return list(dict.fromkeys(out))[:n]


class _UserMem(BaseModel):
    knows: list[str]
    struggles: list[str]
    interests: list[str]
    style: list[str]


class _ReadingMem(BaseModel):
    understood: list[str]
    open_questions: list[str]
    struggles: list[str]


RULES = (
    "Update the CURRENT MEMORY using the NEW EVENTS. Keep items that still hold, merge duplicates, drop stale or contradicted ones. "
    f"Each item at most {ITEM_WORDS} words. Infer only from the events. Never store personal or sensitive details."
)


def _update_safe(user_id: int) -> None:
    try:
        update_memories(user_id)
    except Exception:  # noqa: BLE001
        log.exception("memory update failed for user %s", user_id)
    finally:
        with _lock:
            _running.discard(user_id)


def update_memories(user_id: int) -> None:
    from app.core.db import SessionLocal
    from app.models import Event, Reading
    from app.services.llm import client as llm
    from app.services.llm.schema import strict_schema

    with SessionLocal() as db:
        events = list(db.scalars(select(Event).where(Event.user_id == user_id, Event.processed.is_(False)).order_by(Event.id.desc()).limit(MAX_EVENTS_IN_PROMPT)))[::-1]
        if not events:
            return
        by_reading: dict[int, list[Event]] = {}
        for e in events:
            if e.reading_id:
                by_reading.setdefault(e.reading_id, []).append(e)
        papers = {r.id: (r.paper_id, r.paper.title) for r in db.scalars(select(Reading).where(Reading.id.in_(list(by_reading))))}
        ids = [e.id for e in events]

    try:
        # 1) per-reading memories
        for rid, evs in by_reading.items():
            if rid not in papers:
                continue
            paper_id, title = papers[rid]
            res = llm.generate(
                "memory_update",
                system=f"You keep a short memory of one reader's understanding of the paper “{title}”. {RULES} "
                "understood ≤5: concepts from this paper they now grasp (not reading progress, not highlights). "
                "open_questions ≤4: questions they raised that may still be open. struggles ≤3: concepts from this paper they found hard.",
                user=f"CURRENT MEMORY:\n{read_reading_memory(user_id, paper_id)}\n\nNEW EVENTS:\n" + "\n".join(f"- {e.summary}" for e in evs),
                schema=strict_schema(_ReadingMem), schema_name="reading_memory",
                ctx=llm.CallContext(trigger="background", user_id=user_id, reading_id=rid, paper_id=paper_id),
            )
            m = _ReadingMem.model_validate(res.data)
            write_reading_memory(user_id, paper_id, _render([
                ("Understood", _cap(m.understood, 5)), ("Open questions", _cap(m.open_questions, 4)), ("Struggles with", _cap(m.struggles, 3)),
            ]))

        # 2) the reader's memory across papers
        res = llm.generate(
            "memory_update",
            system=f"You keep a short memory about a reader of research papers, used to personalize explanations across papers. {RULES} "
            "Keep it general and durable — no paper-specific questions, progress or highlights. "
            "knows ≤6: general concepts they clearly understand. struggles ≤5: general concepts they repeatedly need help with. "
            "interests ≤5: topics. style ≤3: how they like explanations.",
            user=f"CURRENT MEMORY:\n{read_user_memory(user_id)}\n\nNEW EVENTS:\n" + "\n".join(f"- {e.summary}" for e in events),
            schema=strict_schema(_UserMem), schema_name="user_memory",
            ctx=llm.CallContext(trigger="background", user_id=user_id),
        )
        m = _UserMem.model_validate(res.data)
        write_user_memory(user_id, _render([
            ("Knows", _cap(m.knows, 6)), ("Struggles with", _cap(m.struggles, 5)), ("Interests", _cap(m.interests, 5)), ("Explanation style", _cap(m.style, 3)),
        ]))
    except llm.LLMUnavailable:
        return  # leave events unprocessed; they'll be used when AI is configured

    with SessionLocal() as db:
        db.query(Event).filter(Event.id.in_(ids)).update({Event.processed: True}, synchronize_session=False)
        db.commit()


# ---------------------------------------------------------------- context for prompts

def context_text(user_id: int, paper_id: int | None, progress_line: str = "") -> str:
    """One compact block for the READER layer. Empty when there's nothing to say."""
    lines = []
    if um := compact(read_user_memory(user_id)):
        lines.append(f"What we know about the reader (background only; explicit settings win): {um}")
    if paper_id is not None and (rm := compact(read_reading_memory(user_id, paper_id))):
        lines.append(f"This reading so far: {rm}")
    if progress_line:
        lines.append(progress_line)
    return "\n".join(lines)
