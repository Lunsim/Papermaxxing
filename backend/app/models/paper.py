"""Papers are shared across users; Readings are User × Paper (PLAN.md §4)."""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, utcnow


class Paper(Base):
    __tablename__ = "papers"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str | None] = mapped_column(Text)
    authors: Mapped[list] = mapped_column(JSON, default=list)  # ["Ashish Vaswani", ...]
    year: Mapped[int | None] = mapped_column(Integer)
    venue: Mapped[str | None] = mapped_column(String(300))
    doi: Mapped[str | None] = mapped_column(String(200), index=True)
    arxiv_id: Mapped[str | None] = mapped_column(String(40), index=True)
    s2_id: Mapped[str | None] = mapped_column(String(60))
    abstract: Mapped[str | None] = mapped_column(Text)
    tldr: Mapped[str | None] = mapped_column(Text)
    tldr_source: Mapped[str | None] = mapped_column(String(20))  # "semantic_scholar" | "ai"
    page_count: Mapped[int | None] = mapped_column(Integer)
    pdf_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    # pending -> fetching -> parsing -> ready | failed
    status: Mapped[str] = mapped_column(String(20), default="pending")
    error: Mapped[str | None] = mapped_column(Text)
    parser: Mapped[str | None] = mapped_column(String(40))  # "docling@2.x" / "pymupdf"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    added_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Reading(Base):
    __tablename__ = "readings"
    __table_args__ = (UniqueConstraint("user_id", "paper_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), index=True)
    # Per-paper settings (goal, familiarity, time, overrides). Filled in M2.
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    prefs_version_id: Mapped[int | None] = mapped_column(ForeignKey("user_prefs.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(20), default="not_started")  # not_started | in_progress | done
    # {"section_id": "sec-3", "sentence_id": "S0412"} — restore scroll on reopen.
    last_position: Mapped[dict | None] = mapped_column(JSON)
    progress: Mapped[float] = mapped_column(Float, default=0.0)  # 0..1, real tracking in M6
    current_render_version_id: Mapped[int | None] = mapped_column(Integer)  # RenderVersion.id (no FK: avoids a cycle)
    goal_checks: Mapped[list] = mapped_column(JSON, default=list)  # indexes of goal items the reader ticked
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    paper: Mapped[Paper] = relationship()


class Job(Base):
    """Background work with progress, shown to the client over SSE (PLAN.md §6.10)."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))  # "ingest"
    target_id: Mapped[int | None] = mapped_column(Integer, index=True)  # paper_id for ingest
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | running | done | failed
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str | None] = mapped_column(String(300))  # "Parsing layout…"
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class LlmCall(Base):
    """One row per LLM call, for cost analysis (PLAN.md §6.2.2). Append-only."""

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, index=True)
    reading_id: Mapped[int | None] = mapped_column(Integer)
    paper_id: Mapped[int | None] = mapped_column(Integer, index=True)
    thread_id: Mapped[int | None] = mapped_column(Integer)
    message_id: Mapped[int | None] = mapped_column(Integer)
    task: Mapped[str] = mapped_column(String(60), index=True)
    trigger: Mapped[str] = mapped_column(String(20))  # user_action | background | prefetch | ingest | dev_try
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(100))
    model_alias: Mapped[str | None] = mapped_column(String(30))
    was_fallback: Mapped[bool] = mapped_column(default=False)
    experiment_group: Mapped[str | None] = mapped_column(String(30))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer)
    cache_write_tokens: Mapped[int | None] = mapped_column(Integer)
    images: Mapped[int] = mapped_column(Integer, default=0)
    web_searches: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    time_to_first_token_ms: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Float)  # None if the model has no price entry
    price_version: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))  # ok | error | retried | aborted
    error: Mapped[str | None] = mapped_column(Text)


class ReadingPlan(Base):
    """Versioned reading plan for a Reading (PLAN.md §4.4 `plans`)."""

    __tablename__ = "plans"
    __table_args__ = (UniqueConstraint("reading_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    reading_id: Mapped[int] = mapped_column(ForeignKey("readings.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON)  # schemas.reading.Plan
    settings_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    edited_by_user: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RenderVersion(Base):
    """One presentation of a Reading (PLAN.md §4.4 render_versions). Old versions are kept for revert."""

    __tablename__ = "render_versions"
    __table_args__ = (UniqueConstraint("reading_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    reading_id: Mapped[int] = mapped_column(ForeignKey("readings.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    settings_snapshot: Mapped[dict] = mapped_column(JSON)  # EffectiveSettings that produced it
    plan_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)  # {section_id: action}
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RenderSectionRow(Base):
    """Blocks for one top-level section of a render version, generated lazily."""

    __tablename__ = "render_sections"
    __table_args__ = (UniqueConstraint("render_version_id", "section_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    render_version_id: Mapped[int] = mapped_column(ForeignKey("render_versions.id", ondelete="CASCADE"), index=True)
    section_id: Mapped[str] = mapped_column(String(80))
    ord: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    collapsed: Mapped[bool] = mapped_column(default=False)
    action: Mapped[str] = mapped_column(String(20), default="read")
    blocks: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
