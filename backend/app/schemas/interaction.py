from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_schema_serialization_defaults_required=True)


class FigureRegion(BaseModel):
    """Bounds as fractions of the original image, measured from the top left."""

    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)
    right: float = Field(ge=0, le=1)
    bottom: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def check_area(self):
        if self.left >= self.right or self.top >= self.bottom:
            raise ValueError("The region must have positive width and height.")
        return self


class Anchor(_Out):
    """What an interaction is about (PLAN.md §4.2). Always resolvable to source sentences."""

    kind: Literal["sentences", "term", "section", "paper", "note", "figure"] = "sentences"
    sentence_ids: list[str] = Field(default_factory=list)
    quote: str = ""  # what the reader selected (may be AI text)
    section_id: str | None = None
    term: str | None = None
    note_id: int | None = None
    figure_id: str | None = None
    figure_region: FigureRegion | None = None

    @model_validator(mode="after")
    def check_figure_region(self):
        if self.figure_region is not None and (self.kind != "figure" or not self.figure_id):
            raise ValueError("A selected region must belong to a figure.")
        return self


class Controls(_Out):
    """Per-answer controls (PLAN.md §5.5). None = use the reader's preferences."""

    length: Literal["short", "medium", "long"] | None = None
    depth: Literal["intuitive", "standard", "technical"] | None = None
    style: list[Literal["plain", "examples", "math"]] | None = None
    style_custom: str | None = None
    external: bool | None = None  # allow web sources


# ---------- highlights & notes ----------

class HighlightIn(BaseModel):
    anchor: Anchor
    color: str = "yellow"


class HighlightOut(_Out):
    id: int
    anchor: Anchor
    color: str
    created_at: datetime


NoteLabel = Literal["general", "key_idea", "question", "method", "from_ai"]


class NoteIn(BaseModel):
    anchor: Anchor | None = None
    label: NoteLabel = "key_idea"
    body: str = ""
    origin: Literal["user", "ai", "definition"] = "user"


class NotePatch(BaseModel):
    label: NoteLabel | None = None
    body: str | None = None


class NoteOut(_Out):
    id: int
    anchor: Anchor | None
    label: str
    body: str
    origin: str
    previous_body: str | None
    created_at: datetime
    updated_at: datetime


class RefineCorrection(_Out):
    claim: str
    src: list[str]


class RefineOut(_Out):
    refined: str
    changes: list[str]
    corrections: list[RefineCorrection]


class QuestionsRequest(BaseModel):
    note_ids: list[int] | None = None  # None = all notes in this reading


class QuestionsOut(_Out):
    created: int


# ---------- threads ----------

class WebSource(_Out):
    title: str
    url: str


class ReplyCitations(_Out):
    paper: list[str] = Field(default_factory=list)
    web: list[WebSource] = Field(default_factory=list)
    web_status: Literal["cited", "results", "empty", "failed"] | None = None


class MessageOut(_Out):
    id: int
    role: str
    content: str
    citations: ReplyCitations
    controls: dict
    status: str
    created_at: datetime


class ThreadSummary(_Out):
    id: int
    kind: str
    title: str
    anchor: Anchor | None
    summary: str | None
    message_count: int = 0
    last_message: str | None = None
    updated_at: datetime


class ThreadOut(ThreadSummary):
    messages: list[MessageOut]


class ExplainRequest(BaseModel):
    anchor: Anchor
    controls: Controls = Field(default_factory=Controls)


class AskStart(BaseModel):
    anchor: Anchor | None = None  # None = the whole paper
    question: str
    controls: Controls = Field(default_factory=Controls)


class MessageIn(BaseModel):
    content: str
    controls: Controls = Field(default_factory=Controls)
    variant: Literal["simpler", "example", "technical", "rerun"] | None = None  # Explain quick actions


# ---------- definitions & feedback ----------

class DefinitionOut(_Out):
    """A short popup definition re-written at another level."""

    term: str
    level: str
    definition: str
    src: list[str]


class FeedbackIn(BaseModel):
    target_type: Literal["definition", "message"]
    target_id: str
    value: Literal["helpful", "not_helpful"]
    reason: str | None = None
    reading_id: int | None = None
