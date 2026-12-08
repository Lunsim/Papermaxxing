"""FastAPI entry point.

Run from backend/:   uv run uvicorn app.main:app --reload --port 8000
API docs:            http://localhost:8000/docs
"""

import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.api import auth, dev, interactions, jobs, me, papers, planning, progress, readings, renders, review, search
from app.core.auth import current_user
from app.core.config import get_settings
from app.services import jobs as job_runner
from app.services.llm import client as llm

settings = get_settings()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    job_runner.recover_after_restart()
    yield


app = FastAPI(title="Papermaxxing API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="pm_session",
    max_age=settings.session_max_age_days * 24 * 3600,
    same_site="lax",
    https_only=False,  # demo / localhost
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api = APIRouter(prefix="/api")
api.include_router(auth.router)
api.include_router(me.router)
api.include_router(papers.router)
api.include_router(readings.router)
api.include_router(jobs.router)
api.include_router(planning.router)
api.include_router(renders.router)
api.include_router(interactions.router)
api.include_router(progress.router)
api.include_router(review.router)
api.include_router(search.router)
if settings.dev_mode:
    api.include_router(dev.router)


@api.get("/health", tags=["meta"])
def health():
    return {"ok": True}


@api.get("/ai/status", tags=["meta"], dependencies=[Depends(current_user)])
def ai_status() -> dict:
    """Whether AI features are usable (model IDs + API key configured)."""
    return {**llm.status(), "dev_mode": settings.dev_mode, "study_feedback": settings.study_feedback}


app.include_router(api)
