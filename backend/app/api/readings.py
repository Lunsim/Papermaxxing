"""Readings = User × Paper: the Library and the reader's state (PLAN.md §4, §6.11)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.me import latest_prefs
from app.api.papers import paper_out
from app.api.planning import user_prefs
from app.core.auth import current_user
from app.core.db import get_db
from app.models import Paper, Reading, ReadingPlan, User
from app.schemas.paper import Position, ReadingOut
from app.schemas.reading import Plan, PlanOut, ReadingSettings, SettingsUpdate, SettingsUpdateOut, StartReading
from app.services import planning, progress, rendering, storage
from app.services import settings as settings_svc

router = APIRouter(prefix="/readings", tags=["readings"])


def reading_out(db: Session, r: Reading, user: User) -> ReadingOut:
    source = storage.load_source(r.paper_id)
    section_title = None
    if source and r.last_position and (sid := r.last_position.get("section_id")):
        sec = next((s for s in source.sections if s.id == sid), None)
        if sec:
            section_title = f"§{sec.number} {sec.title}" if sec.number else sec.title
    settings = ReadingSettings.model_validate(r.settings or {})
    current_progress = progress.compute(db, r, source=source) if source else None
    label = current_progress.label if current_progress and settings.progress_measure != "hidden" else ""
    return ReadingOut(
        id=r.id, paper=paper_out(db, r.paper, user), status=r.status, progress=r.progress,
        goal_progress=current_progress.goal_progress if current_progress else None,
        last_position=Position(**r.last_position) if r.last_position else None,
        current_section_title=section_title, settings=settings, goal_text=settings_svc.goal_text(settings), progress_label=label,
        created_at=r.created_at, updated_at=r.updated_at,
    )


def latest_plan(db: Session, reading_id: int) -> ReadingPlan | None:
    return db.scalars(
        select(ReadingPlan).where(ReadingPlan.reading_id == reading_id).order_by(ReadingPlan.version.desc()).limit(1)
    ).first()


def save_plan(db: Session, r: Reading, plan: Plan, *, edited: bool) -> ReadingPlan:
    prev = latest_plan(db, r.id)
    row = ReadingPlan(
        reading_id=r.id, version=(prev.version + 1) if prev else 1, data=plan.model_dump(),
        settings_snapshot=r.settings or {}, edited_by_user=edited,
    )
    if prev and r.goal_checks:
        previous_items = prev.data.get("goal_items", [])
        if previous_items != plan.goal_items:
            completed = {previous_items[i] for i in r.goal_checks if 0 <= i < len(previous_items)}
            r.goal_checks = [i for i, item in enumerate(plan.goal_items) if item in completed]
    db.add(row)
    db.commit()
    return row


def plan_out(row: ReadingPlan) -> PlanOut:
    return PlanOut(**row.data, version=row.version, edited_by_user=row.edited_by_user)


def _get_reading(db: Session, reading_id: int, user: User) -> Reading:
    r = db.get(Reading, reading_id)
    if not r or r.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reading not found.")
    return r


@router.get("", response_model=list[ReadingOut])
def list_readings(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Reading).where(Reading.user_id == user.id).order_by(Reading.updated_at.desc())).all()
    return [reading_out(db, r, user) for r in rows]


@router.post("", response_model=ReadingOut, status_code=status.HTTP_201_CREATED)
def create_reading(body: StartReading, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """'Start reading': save this paper's settings and the (possibly user-edited) plan."""
    paper = db.get(Paper, body.paper_id)
    if not paper:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Paper not found.")
    existing = db.scalar(select(Reading).where(Reading.user_id == user.id, Reading.paper_id == paper.id))
    if existing:
        return reading_out(db, existing, user)
    prefs = user_prefs(db, user)
    settings = body.settings or settings_svc.defaults_from_prefs(prefs)
    r = Reading(user_id=user.id, paper_id=paper.id, prefs_version_id=latest_prefs(db, user.id).id, settings=settings.model_dump())
    db.add(r)
    db.commit()
    if body.plan is not None:
        save_plan(db, r, body.plan, edited=body.plan.source == "user")
    if storage.load_source(paper.id) is not None:
        rendering.create_render_version(db, r)
    return reading_out(db, r, user)


@router.get("/{reading_id}/plan", response_model=PlanOut | None)
def get_plan(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _get_reading(db, reading_id, user)
    row = latest_plan(db, r.id)
    return plan_out(row) if row else None


@router.put("/{reading_id}/plan", response_model=PlanOut)
def put_plan(reading_id: int, body: Plan, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Save a plan the user edited (actions, order, minutes)."""
    r = _get_reading(db, reading_id, user)
    body.total_minutes = sum(i.minutes for i in body.items if i.action in ("read", "skim"))
    out = plan_out(save_plan(db, r, body, edited=True))
    _sync_render_actions(db, r)
    return out


def _sync_render_actions(db: Session, r: Reading) -> None:
    """An edited plan changes which sections are skipped; re-render if that differs from the current version."""
    if not r.current_render_version_id:
        return
    from app.models import RenderVersion

    rv = db.get(RenderVersion, r.current_render_version_id)
    actions = {i.section_id: i.action for i in plan_out(latest_plan(db, r.id)).items}
    if rv and {k for k, v in actions.items() if v == "skip"} != {k for k, v in (rv.plan_snapshot or {}).items() if v == "skip"}:
        rendering.create_render_version(db, r)


@router.patch("/{reading_id}/settings", response_model=SettingsUpdateOut)
def update_settings(reading_id: int, body: SettingsUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Paper settings changed (PLAN.md §6.7). Plan-affecting changes recompute the plan; render-affecting
    changes will trigger a new render version once AI rendering exists (M3)."""
    r = _get_reading(db, reading_id, user)
    prefs = user_prefs(db, user)
    old = ReadingSettings.model_validate(r.settings or {})
    changed = settings_svc.diff(prefs, old, body.settings)
    r.settings = body.settings.model_dump()
    db.commit()

    plan = None
    current = latest_plan(db, r.id)
    if body.replan and (changed["plan"] or current is None) and not (body.keep_edited_plan and current and current.edited_by_user):
        source = storage.load_source(r.paper_id)
        if source:
            eff = settings_svc.resolve(prefs, body.settings)
            new_plan = planning.compute_plan(r.paper, source, eff, prefs, user_id=user.id, reading_id=r.id)
            plan = plan_out(save_plan(db, r, new_plan, edited=False))
    # Render-affecting change (or a new plan, which changes what's skipped): new render version, old one kept.
    render_version_id = None
    if (changed["render"] or plan is not None or rendering.is_stale(db, r)) and storage.load_source(r.paper_id) is not None:
        render_version_id = rendering.create_render_version(db, r).id
    if changed["plan"] or changed["render"]:
        from app.services import memory

        s = body.settings
        memory.log_event(db, user.id, r.id, "settings", f"changed paper settings: goal={settings_svc.goal_text(s)}, familiarity={s.familiarity}, time={s.time_budget} min")
    return SettingsUpdateOut(settings=body.settings, changed=changed, plan=plan, render_version_id=render_version_id)


@router.get("/{reading_id}", response_model=ReadingOut)
def get_reading(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return reading_out(db, _get_reading(db, reading_id, user), user)


@router.patch("/{reading_id}/position", response_model=ReadingOut)
def save_position(reading_id: int, body: Position, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = _get_reading(db, reading_id, user)
    r.last_position = body.model_dump()
    if r.status == "not_started":
        r.status = "in_progress"
    db.commit()  # progress itself comes from section visibility (services/progress.py)
    return reading_out(db, r, user)


@router.delete("/{reading_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_reading(reading_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Remove a paper from this user's library (the shared paper stays)."""
    db.delete(_get_reading(db, reading_id, user))
    db.commit()
