"""Developer tools (PLAN.md §6.2.1, §6.2.2) — only mounted when PM_DEV_MODE is on.

/dev/models: which model each task uses, change it live, try a task on two models side by side.
/dev/usage : LLM cost/usage summaries and raw CSV export for analysis.
"""

import csv
import io
import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import current_user
from app.core.db import get_db
from app.models import LlmCall, User
from app.services.llm import client as llm
from app.services.llm import config as cfg

router = APIRouter(prefix="/dev", tags=["dev"])


class TaskModel(BaseModel):
    task: str
    model: str  # configured provider/model
    last_used_model: str | None
    alias: str | None
    source: str  # "yaml" | "override" | "env"
    max_tokens: int
    reasoning_effort: str | None
    calls: int
    avg_latency_ms: float | None
    input_tokens: int
    output_tokens: int
    cost_usd: float | None


class DevModels(BaseModel):
    aliases: dict[str, str]
    tasks: list[TaskModel]
    ai: dict


@router.get("/models", response_model=DevModels)
def models(_: User = Depends(current_user), db: Session = Depends(get_db)):
    conf = cfg.load_models_config()
    overrides = cfg.runtime_overrides()
    stats = {
        row.task: row
        for row in db.execute(
            select(LlmCall.task, func.count().label("n"), func.avg(LlmCall.latency_ms).label("lat"), func.sum(LlmCall.input_tokens).label("inp"),
                   func.sum(LlmCall.output_tokens).label("out"), func.sum(LlmCall.cost_usd).label("cost")).group_by(LlmCall.task)
        )
    }
    last_success_ids = select(func.max(LlmCall.id)).where(LlmCall.status == "ok").group_by(LlmCall.task)
    last_used = {
        row.task: f"{row.provider}/{row.model}"
        for row in db.scalars(select(LlmCall).where(LlmCall.id.in_(last_success_ids)))
    }
    import os

    tasks = []
    for name in sorted(conf.get("tasks", {})):
        m = cfg.resolve(name)
        src = "env" if os.environ.get(f"PM_MODEL__{name.upper()}") else "override" if name in overrides else "yaml"
        s = stats.get(name)
        tasks.append(TaskModel(
            task=name, model=f"{m.provider}/{m.model}", last_used_model=last_used.get(name), alias=m.alias, source=src, max_tokens=m.max_tokens, reasoning_effort=m.reasoning_effort,
            calls=s.n if s else 0, avg_latency_ms=round(s.lat) if s and s.lat else None, input_tokens=(s.inp or 0) if s else 0,
            output_tokens=(s.out or 0) if s else 0, cost_usd=s.cost if s else None,
        ))
    return DevModels(aliases=conf.get("aliases", {}), tasks=tasks, ai=llm.status())


class OverrideBody(BaseModel):
    model: str | None  # alias ("fast") or "provider/model"; null = back to models.yaml


@router.put("/models/{task}", response_model=DevModels)
def set_model(task: str, body: OverrideBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if task not in cfg.load_models_config().get("tasks", {}):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown task.")
    if body.model:
        try:
            cfg.resolve(task, override=body.model)
        except ValueError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    cfg.set_runtime_override(task, body.model)
    return models(user, db)


class TryBody(BaseModel):
    models: list[str]  # 1–3 model refs
    prompt: str = "Explain in two sentences what self-attention is, for a first-year student."


class TryResult(BaseModel):
    model: str
    text: str
    latency_ms: int
    error: str | None = None


@router.post("/models/{task}/try", response_model=list[TryResult])
def try_models(task: str, body: TryBody, _: User = Depends(current_user)):
    out = []
    for ref in body.models[:3]:
        t = time.perf_counter()
        try:
            res = llm.generate(task, system="You are a helpful assistant for students reading research papers.", user=body.prompt,
                               model_override=ref, ctx=llm.CallContext(trigger="dev_try"))
            out.append(TryResult(model=ref, text=res.text, latency_ms=int((time.perf_counter() - t) * 1000)))
        except Exception as e:  # noqa: BLE001
            out.append(TryResult(model=ref, text="", latency_ms=int((time.perf_counter() - t) * 1000), error=str(e)[:300]))
    return out


@router.get("/usage/export.csv")
def export_usage(frm: datetime | None = Query(None, alias="from"), to: datetime | None = None, _: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(LlmCall).order_by(LlmCall.id)
    if frm:
        q = q.where(LlmCall.created_at >= frm)
    if to:
        q = q.where(LlmCall.created_at <= to)
    cols = [c.name for c in LlmCall.__table__.columns]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for row in db.scalars(q):
        w.writerow([getattr(row, c) for c in cols])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=llm_calls.csv"})
