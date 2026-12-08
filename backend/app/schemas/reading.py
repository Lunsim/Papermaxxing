"""Per-paper reading settings and reading plans (PLAN.md §4.3, §5.4, §6.5)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.prefs import CitationDetail, Level

Goal = Literal["main_idea", "how_it_works", "ideas_for_my_work", "worth_reading", "full_paper", "custom"]
PresentationMode = Literal["original", "expanded", "summarized"]
ExplainWith = Literal["plain", "examples", "math"]


class _Out(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class ReadingOverrides(_Out):
    """Only used when use_my_preferences is False. None = take the default."""

    presentation: PresentationMode | None = None
    mark_hard_words: bool | None = None
    answer_length: Literal["short", "medium", "long"] | None = None
    explain_with: list[ExplainWith] | None = None
    explain_with_custom: str | None = None


class ReadingSettings(_Out):
    goal: Goal = "main_idea"
    goal_custom: str = ""  # free text when goal == "custom"
    familiarity: Level = "some"
    time_budget: int = 30  # minutes; 60 means "1 hour+"
    find_out: str = ""  # "Anything you want to find out?"
    use_my_preferences: bool = True
    overrides: ReadingOverrides = Field(default_factory=ReadingOverrides)
    citation_detail: CitationDetail | None = None  # None uses the current account default
    progress_measure: Literal["goal", "paper", "hidden"] = "paper"


class EffectiveSettings(_Out):
    """User defaults merged with this paper's settings. What prompts and rendering actually use."""

    goal: Goal
    goal_text: str  # human-readable goal ("Get the main idea" or the custom text)
    familiarity: Level
    time_budget: int
    find_out: str
    presentation: PresentationMode
    mark_hard_words: bool
    ai_mode: str
    answer_length: str
    technical_depth: str
    explain_with: list[str]
    explain_with_custom: str
    progress_measure: str


# ---------- plans ----------

PlanAction = Literal["read", "skim", "optional", "skip"]


class PlanItem(_Out):
    section_id: str
    title: str  # "3 Model Architecture"
    action: PlanAction
    minutes: int  # estimated minutes if read/skimmed as suggested
    full_minutes: int = 0  # full-read estimate, so the UI can re-estimate when the action changes
    why: str = ""


class Prereq(_Out):
    concept: str
    why: str = ""


class GoalFit(_Out):
    score: float = 1.0  # 0..1, how well the paper serves the goal
    addressed: list[str] = Field(default_factory=list)
    not_addressed: list[str] = Field(default_factory=list)
    message: str = ""  # warning to show when score is low; "" otherwise


class Plan(_Out):
    items: list[PlanItem]
    prereqs: list[Prereq] = Field(default_factory=list)
    goal_items: list[str] = Field(default_factory=list)  # checkable outcomes for goal progress
    goal_fit: GoalFit = Field(default_factory=GoalFit)
    source: Literal["ai", "heuristic", "user"] = "heuristic"
    total_minutes: int = 0  # read + skim minutes
    note: str = ""  # e.g. why AI wasn't used


class PlanOut(Plan):
    version: int = 0
    edited_by_user: bool = False


class PlanPreviewRequest(BaseModel):
    settings: ReadingSettings


class StartReading(BaseModel):
    paper_id: int
    settings: ReadingSettings | None = None
    plan: Plan | None = None


class SettingsUpdate(BaseModel):
    settings: ReadingSettings
    replan: bool = True  # recompute the plan if a plan-affecting field changed
    keep_edited_plan: bool = False  # don't overwrite a plan the user edited


class SettingsUpdateOut(_Out):
    settings: ReadingSettings
    changed: dict[str, bool]  # {"render": .., "plan": .., "interaction": ..}
    plan: PlanOut | None = None
    render_version_id: int | None = None  # set when a new render version was created


# ---------- previews & Ask Me ----------

class PreviewRequest(BaseModel):
    presentation: PresentationMode = "expanded"
    familiarity: Level = "some"
    explain_with: list[ExplainWith] = Field(default_factory=lambda: ["plain"])
    explain_with_custom: str = ""


class PreviewSegment(_Out):
    kind: Literal["original", "added", "summary"]
    text: str


class PreviewOut(_Out):
    segments: list[PreviewSegment]
    source: Literal["ai", "original", "unavailable"]
    note: str = ""


class ProbeQuestion(_Out):
    concept: str
    question: str
    options: list[str]
    answer_index: int
    explanation: str


class ProbeOut(_Out):
    questions: list[ProbeQuestion]
