"""Reading progress (PLAN.md §6.8) — all deterministic, no LLM.

- The reader reports how long each top-level section was on screen (batched).
- A section is "seen" after 5 s and "read" after max(20 s, 40% of its estimated reading time);
  the reader can also tick / untick a section by hand.
- Whole paper = words in read sections / all words.  Plan = read ★/◐ sections / ★/◐ sections.
- Goal checklist items (from the plan) are ticked by the reader.
"""

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Reading, ReadingPlan, SectionProgress
from app.schemas.reading import ReadingSettings
from app.schemas.source import SourceDoc
from app.services import storage
from app.services.planning import outline

SEEN_MS = 5_000
MIN_READ_MS = 20_000
READ_FRACTION = 0.4
_RANK = {"unread": 0, "seen": 1, "read": 2}


class _Out(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class SectionState(_Out):
    section_id: str
    title: str
    state: str  # unread | seen | read
    manual: bool
    in_plan: bool


class GoalItem(_Out):
    text: str
    done: bool


class ProgressOut(_Out):
    measure: str  # paper | goal | hidden
    paper: float  # 0..1
    goal_progress: float | None  # 0..1, or None when there are no planned steps
    plan_read: int
    plan_total: int
    goal_items: list[GoalItem]
    sections: list[SectionState]
    value: float  # the number for the chosen measure (0..1)
    label: str  # "Whole paper · 42%" / "Your plan · 3 of 5 sections"


def _plan(db: Session, reading_id: int) -> dict:
    row = db.scalars(select(ReadingPlan).where(ReadingPlan.reading_id == reading_id).order_by(ReadingPlan.version.desc()).limit(1)).first()
    return row.data if row else {}


def _rows(db: Session, reading_id: int) -> dict[str, SectionProgress]:
    return {r.section_id: r for r in db.scalars(select(SectionProgress).where(SectionProgress.reading_id == reading_id))}


def record_visibility(db: Session, reading: Reading, visible_ms: dict[str, int]) -> list[str]:
    """Add on-screen time; returns the titles of sections that just became 'read'."""
    source = storage.load_source(reading.paper_id)
    if not source:
        return []
    settings = ReadingSettings.model_validate(reading.settings or {})
    secs = {s.id: s for s in outline(source)}
    rows = _rows(db, reading.id)
    newly_read = []
    for sid, ms in visible_ms.items():
        if sid not in secs or ms <= 0:
            continue
        row = rows.get(sid) or SectionProgress(reading_id=reading.id, section_id=sid, visible_ms=0, state="unread")
        if row.id is None:
            db.add(row)
        row.visible_ms += min(int(ms), 120_000)  # one report covers at most 2 minutes
        if not row.manual:  # a hand-ticked state is never overridden
            need = max(MIN_READ_MS, READ_FRACTION * secs[sid].minutes(settings.familiarity) * 60_000)
            new_state = "read" if row.visible_ms >= need else "seen" if row.visible_ms >= SEEN_MS else "unread"
            if _RANK[new_state] > _RANK.get(row.state or "unread", 0):  # never goes backwards
                if new_state == "read":
                    newly_read.append(secs[sid].title)
                row.state = new_state
    if reading.status == "not_started":
        reading.status = "in_progress"
    db.commit()
    refresh_cached_progress(db, reading)
    return newly_read


def set_section(db: Session, reading: Reading, section_id: str, read: bool) -> None:
    rows = _rows(db, reading.id)
    row = rows.get(section_id) or SectionProgress(reading_id=reading.id, section_id=section_id, visible_ms=0)
    if row.id is None:
        db.add(row)
    row.state, row.manual = ("read" if read else "unread"), True
    db.commit()
    refresh_cached_progress(db, reading)


def compute(db: Session, reading: Reading, *, source: SourceDoc | None = None) -> ProgressOut:
    if source is None:
        source = storage.load_source(reading.paper_id)
    settings = ReadingSettings.model_validate(reading.settings or {})
    secs = outline(source) if source else []
    rows = _rows(db, reading.id)
    plan = _plan(db, reading.id)
    in_plan = {i["section_id"] for i in plan.get("items", []) if i.get("action") in ("read", "skim")}
    state = {s.id: (rows[s.id].state if s.id in rows else "unread") for s in secs}

    total_words = sum(s.words for s in secs) or 1
    paper = sum(s.words for s in secs if state[s.id] == "read") / total_words
    plan_total = len([s for s in secs if s.id in in_plan])
    plan_read = len([s for s in secs if s.id in in_plan and state[s.id] == "read"])
    checks = set(reading.goal_checks or [])
    goal_items = [GoalItem(text=t, done=i in checks) for i, t in enumerate(plan.get("goal_items", []))]

    # Planned Read/Skim sections and checklist items count equally.
    completed_goals = sum(g.done for g in goal_items)
    steps = plan_total + len(goal_items)
    goal_progress = (plan_read + completed_goals) / steps if steps else None

    value = paper
    label = f"Whole paper · {round(paper * 100)}%"
    if settings.progress_measure == "goal" and plan_total and goal_progress is not None:
        value = goal_progress
        label = f"Your goal · {plan_read} of {plan_total} plan sections"
        if goal_items:
            label += f", {completed_goals} of {len(goal_items)} goals"
    return ProgressOut(
        measure=settings.progress_measure, paper=round(paper, 3), plan_read=plan_read, plan_total=plan_total, goal_items=goal_items,
        sections=[SectionState(section_id=s.id, title=s.title, state=state[s.id], manual=rows[s.id].manual if s.id in rows else False, in_plan=s.id in in_plan) for s in secs],
        value=round(value, 3), label=label, goal_progress=goal_progress,
    )


def refresh_cached_progress(db: Session, reading: Reading) -> None:
    """Keep the legacy readings.progress field in sync with the chosen measure."""
    p = compute(db, reading)
    reading.progress = p.value
    db.commit()


def progress_line(db: Session, reading: Reading) -> str:
    """For prompts: 'Progress: read §1, §3; now in §3.2.' — cheap context computed by code."""
    p = compute(db, reading)
    read = [s.title.split(" ")[0] if s.title[:1].isdigit() else s.title for s in p.sections if s.state == "read"]
    where = ""
    if reading.last_position and (sid := reading.last_position.get("section_id")):
        source = storage.load_source(reading.paper_id)
        sec = next((s for s in source.sections if s.id == sid), None) if source else None
        if sec:
            where = f" Now reading §{sec.number}." if sec.number else f" Now reading {sec.title}."
    if not read and not where:
        return ""
    return f"Progress: read {', '.join(read[:12]) or 'nothing yet'}.{where}"
