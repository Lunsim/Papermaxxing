"""Demo-grade accounts and sessions (PLAN.md §6.0).

- Passwords are hashed with bcrypt (never stored in plain text).
- The logged-in user's id lives in a signed session cookie (Starlette SessionMiddleware).
- Every protected route depends on `current_user`; that is the single place to harden later.
"""

import re

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db, utcnow
from app.models import User, UserPrefs
from app.schemas.prefs import Preferences
from app.services import memory

USERNAME_RE = re.compile(r"^[a-z0-9_]{3,32}$")
MIN_PASSWORD_LEN = 4
SESSION_KEY = "user_id"


class AuthError(HTTPException):
    def __init__(self, detail: str, code: int = status.HTTP_400_BAD_REQUEST):
        super().__init__(status_code=code, detail=detail)


def normalize_username(raw: str) -> str:
    return raw.strip().lower()


def hash_password(password: str) -> str:
    # bcrypt only uses the first 72 bytes; truncate explicitly so long passwords don't error.
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode()[:72], password_hash.encode())
    except ValueError:
        return False


def create_user(db: Session, username: str, password: str) -> User:
    username = normalize_username(username)
    if not USERNAME_RE.match(username):
        raise AuthError("Username must be 3–32 characters: letters, numbers or _.")
    if len(password) < MIN_PASSWORD_LEN:
        raise AuthError(f"Password must be at least {MIN_PASSWORD_LEN} characters.")
    if db.scalar(select(User).where(User.username == username)):
        raise AuthError("That username is taken.", status.HTTP_409_CONFLICT)

    user = User(username=username, password_hash=hash_password(password))
    user.prefs.append(UserPrefs(version=1, data=Preferences().model_dump()))
    db.add(user)
    db.commit()
    memory.ensure_user_memory(user.id)
    return user


def authenticate(db: Session, username: str, password: str) -> User:
    user = db.scalar(select(User).where(User.username == normalize_username(username)))
    if not user or not verify_password(password, user.password_hash):
        raise AuthError("Wrong username or password.", status.HTTP_401_UNAUTHORIZED)
    user.last_login_at = utcnow()
    db.commit()
    return user


def login_session(request: Request, user: User) -> None:
    request.session.clear()
    request.session[SESSION_KEY] = user.id


def logout_session(request: Request) -> None:
    request.session.clear()


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user_id = request.session.get(SESSION_KEY)
    user = db.get(User, user_id) if user_id else None

    if user is None:
        auto = get_settings().dev_auto_login
        if auto:
            user = db.scalar(select(User).where(User.username == normalize_username(auto)))
            if user:
                login_session(request, user)

    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not logged in.")
    return user
