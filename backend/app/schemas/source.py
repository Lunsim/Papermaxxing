"""The parsed paper (PLAN.md §4.1). Built once per paper at ingest and stored as source.json.

Sentence IDs ("S0001", ...) are global, sequential and never change. Everything
else in the app (blocks, notes, citations, …) anchors to them.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Out(BaseModel):
    # Fields with defaults are still always present in responses -> required in generated TS types.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class Section(_Out):
    id: str  # "sec-3.2" or "sec-12" when unnumbered
    number: str | None = None  # "3.2"
    title: str
    level: int = 1  # 1 = top level
    paragraph_ids: list[str] = Field(default_factory=list)
    page_start: int | None = None


class Paragraph(_Out):
    id: str  # "P0087"
    section_id: str
    kind: Literal["text", "list_item", "caption", "equation", "footnote"] = "text"
    sentence_ids: list[str] = Field(default_factory=list)
    figure_id: str | None = None  # for kind=equation (rendered as an image) or caption


class Sentence(_Out):
    id: str  # "S0412"
    paragraph_id: str
    text: str
    page: int | None = None


class Figure(_Out):
    id: str  # "fig-2", "tab-1", "eq-3", or "fig-p5-1" when unlabeled
    kind: Literal["figure", "table", "equation"]
    label: str | None = None  # "Figure 2"
    section_id: str | None = None
    page: int | None = None
    image: str | None = None  # file name inside the paper's figures/ dir
    width: int | None = None
    height: int | None = None
    caption: str | None = None
    caption_sentence_ids: list[str] = Field(default_factory=list)
    referenced_by_sentence_ids: list[str] = Field(default_factory=list)
    table_markdown: str | None = None


class OrderItem(_Out):
    kind: Literal["section", "paragraph", "figure"]
    id: str


class SourceDoc(_Out):
    paper_id: int
    parser: str
    page_count: int
    title: str | None = None
    abstract: str | None = None  # as found in the PDF (metadata APIs may give a cleaner one)
    sections: list[Section] = Field(default_factory=list)
    paragraphs: list[Paragraph] = Field(default_factory=list)
    sentences: list[Sentence] = Field(default_factory=list)
    figures: list[Figure] = Field(default_factory=list)
    # Body order for rendering.
    order: list[OrderItem] = Field(default_factory=list)
    word_count: int = 0
