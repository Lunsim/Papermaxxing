import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.auth import current_user
from app.core.db import SessionLocal, get_db
from app.models import Job, User
from app.schemas.paper import JobOut

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: int, _: User = Depends(current_user), db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found.")
    return job


@router.get("/{job_id}/stream")
async def stream_job(job_id: int, request: Request, _: User = Depends(current_user)):
    """Server-sent events: one `data:` line per progress change, ends when the job finishes."""

    def snapshot() -> dict | None:
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            return JobOut.model_validate(job).model_dump() if job else None

    async def events():
        last = None
        for _ in range(60 * 30 * 2):  # give up after ~30 min
            if await request.is_disconnected():
                return
            snap = snapshot()
            if snap is None:
                yield "event: error\ndata: {\"detail\": \"Job not found\"}\n\n"
                return
            if snap != last:
                yield f"data: {json.dumps(snap)}\n\n"
                last = snap
            if snap["status"] in ("done", "failed"):
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
