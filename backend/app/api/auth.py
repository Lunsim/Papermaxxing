from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.core import auth
from app.core.db import get_db
from app.schemas.auth import Credentials, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/signup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def signup(body: Credentials, request: Request, db: Session = Depends(get_db)):
    user = auth.create_user(db, body.username, body.password)
    auth.login_session(request, user)
    return user


@router.post("/login", response_model=UserOut)
def login(body: Credentials, request: Request, db: Session = Depends(get_db)):
    user = auth.authenticate(db, body.username, body.password)
    auth.login_session(request, user)
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request):
    auth.logout_session(request)
