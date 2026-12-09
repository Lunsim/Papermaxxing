"""Reading interactions (PLAN.md §4.4): highlights, notes, AI threads/messages, cached
definitions, feedback, and review questions. Everything anchors to source sentence IDs."""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow


class Highlight(Base):
    __tablename__ = "highlights"

    id: Mapped[int] = mapped_column(primary_key=True)
    reading_id: Mapped[int] = mapped_column(ForeignKey("readings.id", ondelete="CASCADE"), index=True)
    anchor: Mapped[dict] = mapped_column(JSON)
    color: Mapped[str] = mapped_column(String(20), default="yellow")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Note(Base):
    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    reading_id: Mapped[int] = mapped_column(ForeignKey("readings.id", ondelete="CASCADE"), index=True)
    anchor: Mapped[dict | None] = mapped_column(JSON)
    label: Mapped[str] = mapped_column(String(30), default="key_idea")  # general | key_idea | question | method | from_ai
    body: Mapped[str] = mapped_column(Text, default="")
    origin: Mapped[str] = mapped_column(String(20), default="user")  # user | ai | definition
    previous_body: Mapped[str | None] = mapped_column(Text)  # before "Refine with AI" was accepted
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Thread(Base):
    """An Explain or Ask conversation, kept for continuity (PLAN.md §5.5)."""

    __tablename__ = "threads"

    id: Mapped[int] = mapped_column(primary_key=True)
    reading_id: Mapped[int] = mapped_column(ForeignKey("readings.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(20))  # explain | ask | definition
    title: Mapped[str] = mapped_column(String(200))
    anchor: Mapped[dict | None] = mapped_column(JSON)
    summary: Mapped[str | None] = mapped_column(Text)  # rolling ≤60-word summary, fed to later conversations
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("threads.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # user | assistant
    content: Mapped[str] = mapped_column(Text, default="")
    citations: Mapped[dict] = mapped_column(JSON, default=dict)  # {"paper": [ids], "web": [{title, url}]}
    controls: Mapped[dict] = mapped_column(JSON, default=dict)  # length / depth / style used
    status: Mapped[str] = mapped_column(String(20), default="done")  # streaming | done | error | aborted
    model: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Definition(Base):
    """Shared cache: the same term at the same level is explained once per paper (PLAN.md §6.6)."""

    __tablename__ = "definitions"
    __table_args__ = (UniqueConstraint("paper_id", "term_key", "level", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), index=True)
    term_key: Mapped[str] = mapped_column(String(120))
    level: Mapped[str] = mapped_column(String(20))  # new | some | expert
    kind: Mapped[str] = mapped_column(String(20), default="more")
    data: Mapped[dict] = mapped_column(JSON)  # {definition, example, in_paper, src}
    model: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    reading_id: Mapped[int | None] = mapped_column(Integer)
    target_type: Mapped[str] = mapped_column(String(30))  # definition | message
    target_id: Mapped[str] = mapped_column(String(120))
    value: Mapped[str] = mapped_column(String(20))  # helpful | not_helpful
    reason: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class QuizItem(Base):
    """Review questions (PLAN.md §6.9). M4 creates them from notes; the Review page arrives in M7."""

    __tablename__ = "quiz_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    reading_id: Mapped[int] = mapped_column(ForeignKey("readings.id", ondelete="CASCADE"), index=True)
    origin: Mapped[str] = mapped_column(String(20))  # notes | auto
    note_id: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20), default="mcq")
    question: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON, default=list)
    answer: Mapped[str] = mapped_column(Text, default="")
    explanation: Mapped[str] = mapped_column(Text, default="")
    sources: Mapped[list] = mapped_column(JSON, default=list)
    scope: Mapped[str] = mapped_column(String(120), default="paper")  # paper | section:<id> | concept:<term> | goal
    saved: Mapped[bool] = mapped_column(default=False, index=True)
    # Spaced repetition (SM-2-lite, PLAN.md §6.9)
    ease: Mapped[float] = mapped_column(Float, default=2.0)
    interval_days: Mapped[float] = mapped_column(Float, default=0.0)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # None = never answered
    times_answered: Mapped[int] = mapped_column(Integer, default=0)
    last_correct: Mapped[bool | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Event(Base):
    """Compact interaction log that feeds the memory updater (PLAN.md §6.4).
    One short line per event (never full AI answers); feedback is deliberately not logged here (§12.4)."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    reading_id: Mapped[int | None] = mapped_column(Integer, index=True)
    type: Mapped[str] = mapped_column(String(30))  # ask | explain | note | highlight | expand | section_read | settings
    summary: Mapped[str] = mapped_column(String(300))  # e.g. 'ask (§3.2.1): why divide by √dk'
    processed: Mapped[bool] = mapped_column(default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SectionProgress(Base):
    """Reading progress per top-level section (PLAN.md §6.8)."""

    __tablename__ = "section_progress"
    __table_args__ = (UniqueConstraint("reading_id", "section_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    reading_id: Mapped[int] = mapped_column(ForeignKey("readings.id", ondelete="CASCADE"), index=True)
    section_id: Mapped[str] = mapped_column(String(80))
    visible_ms: Mapped[int] = mapped_column(Integer, default=0)
    state: Mapped[str] = mapped_column(String(10), default="unread")  # unread | seen | read
    manual: Mapped[bool] = mapped_column(default=False)  # the reader ticked/unticked it
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SummaryAttempt(Base):
    """"Sum it up in your own words" + the AI comparison (PLAN.md §5.6)."""

    __tablename__ = "summaries"

    id: Mapped[int] = mapped_column(primary_key=True)
    reading_id: Mapped[int] = mapped_column(ForeignKey("readings.id", ondelete="CASCADE"), index=True)
    scope: Mapped[str] = mapped_column(String(120), default="paper")
    user_text: Mapped[str] = mapped_column(Text)
    result: Mapped[dict] = mapped_column(JSON, default=dict)  # {key_points: [{text, src, covered}], feedback}
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(primary_key=True)
    reading_id: Mapped[int] = mapped_column(ForeignKey("readings.id", ondelete="CASCADE"), index=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    done: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
