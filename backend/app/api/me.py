from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import current_user
from app.core.db import get_db
from app.models import User, UserPrefs
from app.schemas.auth import UserOut
from app.schemas.prefs import Preferences, PreferencesOut
from app.services import memory

router = APIRouter(prefix="/me", tags=["me"])


@router.get("", response_model=UserOut)
def get_me(user: User = Depends(current_user)):
    return user


@router.post("/onboarded", response_model=UserOut)
def mark_onboarded(user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.onboarded = True
    db.commit()
    return user


def latest_prefs(db: Session, user_id: int) -> UserPrefs:
    return db.scalars(
        select(UserPrefs).where(UserPrefs.user_id == user_id).order_by(UserPrefs.version.desc()).limit(1)
    ).one()


@router.get("/prefs", response_model=PreferencesOut)
def get_prefs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = latest_prefs(db, user.id)
    # Validate through the schema so stored older versions gain any new default fields.
    return PreferencesOut(version=row.version, data=Preferences.model_validate(row.data))


@router.put("/prefs", response_model=PreferencesOut)
def save_prefs(body: Preferences, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Append a new version (PLAN.md §4.3 / §6.7). Never edits old versions."""
    current = db.scalar(select(func.max(UserPrefs.version)).where(UserPrefs.user_id == user.id)) or 0
    row = UserPrefs(user_id=user.id, version=current + 1, data=body.model_dump())
    db.add(row)
    db.commit()
    return PreferencesOut(version=row.version, data=body)


class MemoryDoc(BaseModel):
    text: str


@router.get("/memory", response_model=MemoryDoc)
def get_memory(user: User = Depends(current_user)):
    return MemoryDoc(text=memory.read_user_memory(user.id))


@router.put("/memory", response_model=MemoryDoc)
def put_memory(body: MemoryDoc, user: User = Depends(current_user)):
    memory.write_user_memory(user.id, body.text)
    return body


@router.delete("/memory", status_code=status.HTTP_204_NO_CONTENT)
def clear_memory(user: User = Depends(current_user)):
    memory.write_user_memory(user.id, memory.USER_MEMORY_TEMPLATE)
