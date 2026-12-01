from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class Credentials(BaseModel):
    # Demo-grade rules (PLAN.md §6.0). Username format is checked in core/auth.py
    # so the error message can be friendly.
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_schema_serialization_defaults_required=True)

    id: int
    username: str
    display_name: str | None
    onboarded: bool
    created_at: datetime
