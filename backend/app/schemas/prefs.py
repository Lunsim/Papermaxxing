"""User default preferences (PLAN.md §4.3). Stored as JSON in user_prefs.data.

Every field has a default, so a brand-new account gets a complete, valid set
and older stored versions keep loading when new fields are added.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Level = Literal["new", "some", "expert"]


class _Model(BaseModel):
    # Responses always include every field -> required in generated TS response types.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class KnownTopic(_Model):
    topic: str
    level: Level = "some"


class AboutYou(_Model):
    role: Literal["undergrad", "masters", "phd", "researcher", "other"] | None = None
    field: str = ""
    known_topics: list[KnownTopic] = Field(default_factory=list)


class Goals(_Model):
    learn_topics: list[str] = Field(default_factory=list)
    default_goal: Literal["main_idea", "how_it_works", "ideas_for_my_work", "worth_reading", "full_paper"] = "main_idea"
    reading_style: Literal["start_to_finish", "skim_then_key_parts", "jump_to_parts"] = "skim_then_key_parts"


class Presentation(_Model):
    mode: Literal["original", "expanded", "summarized"] = "original"
    mark_hard_words: bool = True


class AIHelp(_Model):
    mode: Literal["on_request", "mark_words", "never"] = "mark_words"
    answer_length: Literal["short", "medium", "long"] = "short"
    technical_depth: Literal["intuitive", "standard", "technical"] = "standard"
    explain_with: list[Literal["plain", "examples", "math"]] = Field(default_factory=lambda: ["plain"])
    explain_with_custom: str = ""
    cite_external: bool = True
    # What a clicked reference in an AI answer highlights in the paper.
    citation_detail: Literal["sentence", "paragraph"] = "paragraph"


class AfterReading(_Model):
    quiz: bool = True
    reminders: bool = True


class Display(_Model):
    theme: Literal["light", "dark", "system"] = "system"
    show_progress: bool = True
    progress_measure: Literal["goal", "paper"] = "paper"


class Preferences(_Model):
    about: AboutYou = Field(default_factory=AboutYou)
    goals: Goals = Field(default_factory=Goals)
    presentation: Presentation = Field(default_factory=Presentation)
    ai: AIHelp = Field(default_factory=AIHelp)
    after_reading: AfterReading = Field(default_factory=AfterReading)
    display: Display = Field(default_factory=Display)


class PreferencesOut(_Model):
    version: int
    data: Preferences
