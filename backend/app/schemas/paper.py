from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.reading import ReadingSettings


class PaperOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_schema_serialization_defaults_required=True)

    id: int
    title: str | None
    authors: list[str]
    year: int | None
    venue: str | None
    doi: str | None
    arxiv_id: str | None
    abstract: str | None
    tldr: str | None
    tldr_source: str | None
    page_count: int | None
    status: str
    error: str | None
    has_thumb: bool = False
    job_id: int | None = None  # latest ingest job, for progress streaming
    reading_id: int | None = None  # the current user's reading of this paper, if any


class AddLink(BaseModel):
    link: str


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_schema_serialization_defaults_required=True)

    id: int
    kind: str
    status: str
    progress: float
    message: str | None
    error: str | None


class Position(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    section_id: str | None = None
    sentence_id: str | None = None


class ReadingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_schema_serialization_defaults_required=True)

    id: int
    paper: PaperOut
    status: str
    progress: float
    goal_progress: float | None = None
    last_position: Position | None
    current_section_title: str | None = None
    settings: ReadingSettings
    goal_text: str = ""
    progress_label: str = ""  # "Whole paper · 42%" / "Your goal · 3 of 5 plan sections"; "" when hidden
    created_at: datetime
    updated_at: datetime
