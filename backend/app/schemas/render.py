"""Reading blocks (PLAN.md §5.5, §6.5). A render version = one presentation of one reading.

Blocks reference the parsed source (paragraph_id / figure_id) or carry generated
sentences, each linked to the source sentence IDs it came from (src).
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Out(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class GenSentence(_Out):
    id: str  # "G3-sec-3-0007" (stable within a render)
    text: str
    src: list[str] = Field(default_factory=list)  # source sentence ids
    flags: list[Literal["no_source", "check_numbers"]] = Field(default_factory=list)


BlockType = Literal["heading", "original", "figure", "expansion", "summary", "key_points", "skip_note"]


class Block(_Out):
    id: str
    type: BlockType
    section_id: str | None = None  # heading: which (sub)section
    paragraph_id: str | None = None  # original
    figure_id: str | None = None  # figure
    after_paragraph_id: str | None = None  # expansion: shown after this paragraph
    sentences: list[GenSentence] = Field(default_factory=list)  # expansion / summary / key_points / skip_note
    origin: Literal["render", "user"] = "render"  # user = "✦ Expand" on demand


class RenderSection(_Out):
    section_id: str  # top-level section (plan granularity)
    title: str
    action: Literal["read", "skim", "optional", "skip"] = "read"
    status: Literal["pending", "queued", "generating", "ready", "failed"]
    collapsed: bool = False  # skipped in the plan: show a note, original text on demand
    blocks: list[Block] = Field(default_factory=list)
    error: str | None = None


class Term(_Out):
    term: str
    surface_forms: list[str]
    short_def: str
    difficulty: int
    first_sentence_id: str | None = None


class RenderOut(_Out):
    id: int
    version: int
    presentation: Literal["original", "expanded", "summarized"]
    familiarity: str
    created_at: datetime
    stale: bool = False  # your defaults/settings now differ from what produced this version
    previous_id: int | None = None
    sections: list[RenderSection]
    terms: list[Term] = Field(default_factory=list)  # hard words to mark (already filtered for this reader)
    terms_status: Literal["off", "pending", "ready", "failed"] = "off"


class EnsureRequest(BaseModel):
    section_ids: list[str]
    force_ai: bool = False  # generate the AI version of a skipped section too


class ExpandRequest(BaseModel):
    paragraph_id: str
