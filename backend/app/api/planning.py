"""Before-reading endpoints (PLAN.md §5.2, §5.4): defaults, plan preview, presentation
preview, the ✦ Ask Me check, the topic list and the Preferences live preview."""

from functools import lru_cache

import yaml
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.me import latest_prefs
from app.core.auth import current_user
from app.core.db import get_db
from app.models import Paper, User
from app.schemas.prefs import Preferences
from app.schemas.reading import Plan, PlanPreviewRequest, PreviewOut, PreviewRequest, ProbeOut, ReadingSettings
from app.services import planning, preview, storage
from app.services import settings as settings_svc
from app.services.llm import client as llm
from app.services.llm.config import CONFIG_DIR

router = APIRouter(tags=["planning"])


def user_prefs(db: Session, user: User) -> Preferences:
    return Preferences.model_validate(latest_prefs(db, user.id).data)


def _ready_paper(db: Session, paper_id: int):
    paper = db.get(Paper, paper_id)
    if not paper:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Paper not found.")
    source = storage.load_source(paper_id) if paper.status == "ready" else None
    if source is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This paper is still being processed.")
    return paper, source


@router.get("/papers/{paper_id}/reading-defaults", response_model=ReadingSettings)
def reading_defaults(paper_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Step-2 prefill from the user's preferences ("Set from your preferences")."""
    return settings_svc.defaults_from_prefs(user_prefs(db, user))


@router.post("/papers/{paper_id}/plan-preview", response_model=Plan)
def plan_preview(paper_id: int, body: PlanPreviewRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    paper, source = _ready_paper(db, paper_id)
    prefs = user_prefs(db, user)
    eff = settings_svc.resolve(prefs, body.settings)
    return planning.compute_plan(paper, source, eff, prefs, user_id=user.id)


@router.post("/papers/{paper_id}/preview", response_model=PreviewOut)
def paper_preview(paper_id: int, body: PreviewRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """'How this paper will read': the abstract in the chosen presentation."""
    paper = db.get(Paper, paper_id)
    if not paper:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Paper not found.")
    source = storage.load_source(paper_id)
    passage = paper.abstract or (source.abstract if source else None) or ""
    return preview.render_preview(passage, body, title=paper.title or "", paper_id=paper.id, user_id=user.id)


@router.get("/papers/{paper_id}/familiarity-check", response_model=ProbeOut)
def familiarity_check(paper_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    paper, source = _ready_paper(db, paper_id)
    outline = "; ".join(s.title for s in planning.outline(source))
    try:
        return preview.familiarity_probe(paper.title or "", paper.abstract or source.abstract or "", outline, paper_id=paper.id, user_id=user.id)
    except llm.LLMUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Ask Me needs AI: {e}") from e


class ProbeResult(BaseModel):
    correct: int
    total: int


class ProbeVerdict(BaseModel):
    level: str


@router.post("/papers/{paper_id}/familiarity-check/score", response_model=ProbeVerdict)
def familiarity_score(paper_id: int, body: ProbeResult, _: User = Depends(current_user)):
    # (M6: also update the user's concept model from which questions were missed.)
    return ProbeVerdict(level=preview.level_from_score(body.correct, body.total))


# ---------- topics + Preferences live preview ----------

@lru_cache
def _topics() -> list:
    return yaml.safe_load((CONFIG_DIR / "topics.yaml").read_text()) or []


def _normalize(node) -> dict:
    if isinstance(node, str):
        return {"name": node, "children": []}
    return {"name": node["name"], "children": [_normalize(c) for c in node.get("children") or []]}


class Topic(BaseModel):
    name: str
    children: list["Topic"]


@router.get("/topics", response_model=list[Topic])
def topics(_: User = Depends(current_user)):
    return [_normalize(t) for t in _topics()]


class SampleOut(BaseModel):
    title: str
    passage: str
    selection: str


@router.get("/preview/sample", response_model=SampleOut)
def preview_sample(_: User = Depends(current_user)):
    return SampleOut(title=preview.SAMPLE_TITLE, passage=preview.SAMPLE_PASSAGE, selection=preview.SAMPLE_SELECTION)


@router.post("/preview/sample/render", response_model=PreviewOut)
def preview_sample_render(body: PreviewRequest, user: User = Depends(current_user)):
    """Live preview for options the static grid doesn't cover (e.g. a custom 'Explain with…')."""
    return preview.render_preview(preview.SAMPLE_PASSAGE, body, title=preview.SAMPLE_TITLE, user_id=user.id)


class ExplainPreviewRequest(PreviewRequest):
    length: str = "short"


class ExplainPreviewOut(BaseModel):
    text: str


@router.post("/preview/sample/explain", response_model=ExplainPreviewOut)
def preview_sample_explain(body: ExplainPreviewRequest, _: User = Depends(current_user)):
    try:
        return ExplainPreviewOut(text=preview.explain_preview(body.length, body))
    except llm.LLMUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from e
