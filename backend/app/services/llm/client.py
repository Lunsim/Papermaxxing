"""llm.generate(): the single entry point for every LLM call (PLAN.md §6.2).

It resolves the task's model from config, tries an available fallback for authentication
or transient failures, and records usage and cost in llm_calls.
The full TaskSpec / ContextBuilder pipeline (run_task) is layered on top in M3.
"""

import logging
import time
from dataclasses import dataclass

from app.core.db import SessionLocal
from app.models import LlmCall
from app.services.llm import config as cfg
from app.services.llm.providers.base import LLMProvider, LLMResult, ProviderError
from app.services.llm.providers.deepseek_provider import DeepSeekProvider
from app.services.llm.providers.fake import FakeProvider
from app.services.llm.providers.gemini_provider import GeminiProvider
from app.services.llm.providers.openai_provider import OpenAIProvider

log = logging.getLogger(__name__)

PROVIDERS = {
    "gemini": GeminiProvider(),
    "openai": OpenAIProvider(),
    "deepseek": DeepSeekProvider(),
    "fake": FakeProvider(),
}


class LLMUnavailable(Exception):
    """AI isn't configured (no API key or placeholder model). Callers should degrade gracefully."""


@dataclass
class CallContext:
    trigger: str = "user_action"  # user_action | background | prefetch | ingest | dev_try
    user_id: int | None = None
    reading_id: int | None = None
    paper_id: int | None = None
    thread_id: int | None = None
    message_id: int | None = None
    experiment_group: str | None = None


def _unavailable_reason(m: cfg.ResolvedModel) -> str | None:
    provider = PROVIDERS.get(m.provider)
    if provider is None:
        return f"Provider '{m.provider}' is not implemented."
    if not m.configured:
        return "Model IDs not set in backend/config/models.yaml."
    if not provider.available():
        return "API key missing in backend/.env."
    return None


def _attempts(primary: cfg.ResolvedModel) -> list[tuple[cfg.ResolvedModel, LLMProvider]]:
    return [(m, PROVIDERS[m.provider]) for m in (primary, primary.fallback) if m and _unavailable_reason(m) is None]


def status(task: str = "explain") -> dict:
    """For the UI/dev page: is any configured provider available for this task?"""
    primary = cfg.resolve(task)
    attempts = _attempts(primary)
    if not attempts:
        return {"enabled": False, "reason": _unavailable_reason(primary)}
    m, _ = attempts[0]
    return {"enabled": True, "provider": m.provider, "model": m.model}


def generate(
    task: str,
    *,
    system: str,
    user: str | list[dict],
    ctx: CallContext | None = None,
    schema: dict | None = None,
    schema_name: str = "output",
    model_override: str | None = None,
    images: int = 0,
) -> LLMResult:
    ctx = ctx or CallContext()
    primary = cfg.resolve(task, override=model_override)
    attempts = _attempts(primary)
    if not attempts:
        raise LLMUnavailable(_unavailable_reason(primary))

    for i, (m, provider) in enumerate(attempts):
        start = time.perf_counter()
        try:
            result = provider.generate(
                m.model, system=system, user=user, max_tokens=m.max_tokens,
                temperature=m.temperature, schema=schema, schema_name=schema_name,
                reasoning_effort=m.reasoning_effort,
            )
        except ProviderError as e:
            can_fallback = i + 1 < len(attempts) and (e.retryable or e.authentication_failed)
            _record(m, ctx, start, status="retried" if can_fallback else "error",
                    error=str(e)[:2000], result=getattr(e, "result", None), was_fallback=m is not primary, images=images)
            if can_fallback:
                log.info("Using fallback for %s after a failure on %s", task, m.provider)
                continue
            raise
        _record(m, ctx, start, status="ok", result=result, was_fallback=m is not primary, images=images)
        return result

    raise LLMUnavailable("No usable model")


def stream(
    task: str,
    *,
    system: str,
    user: str | list[dict],
    ctx: CallContext | None = None,
    tools: list[dict] | None = None,
    model_override: str | None = None,
    images: int = 0,
):
    """Streaming text generation. Yields ("delta", str) / ("status", str) and finally ("done", LLMResult).
    Usage is recorded when the stream ends — also when the client disconnects (status "aborted")."""
    ctx = ctx or CallContext()
    primary = cfg.resolve(task, override=model_override)
    attempts = _attempts(primary)
    if not attempts:
        raise LLMUnavailable(_unavailable_reason(primary))
    for i, (m, provider) in enumerate(attempts):
        start = time.perf_counter()
        first: float | None = None
        result: LLMResult | None = None
        error = None
        state = "aborted"
        try:
            for kind, payload in provider.stream(
                m.model, system=system, user=user, max_tokens=m.max_tokens, temperature=m.temperature,
                reasoning_effort=m.reasoning_effort, tools=tools if "web_search" in provider.capabilities else None,
            ):
                if kind == "delta" and first is None:
                    first = time.perf_counter()
                if kind == "done":
                    result = payload
                    state = "ok"
                yield kind, payload
        except ProviderError as e:
            error = str(e)[:2000]
            result = getattr(e, "result", None)
            can_fallback = first is None and state != "ok" and i + 1 < len(attempts) and (e.retryable or e.authentication_failed)
            state = "retried" if can_fallback else "error"
            if not can_fallback:
                raise
            log.info("Using fallback for %s after a failure on %s", task, m.provider)
        finally:
            _record(m, ctx, start, status=state, result=result, error=error, was_fallback=m is not primary,
                    ttft=(first - start) if first else None, images=images)
        if state != "retried":
            return


def _record(m: cfg.ResolvedModel, ctx: CallContext, start: float, *, status: str, result: LLMResult | None = None,
            error: str | None = None, was_fallback: bool = False, images: int = 0, ttft: float | None = None) -> None:
    u = result.usage if result else None
    cost, price_version = (None, None)
    if u:
        cost, price_version = cfg.cost_usd(
            m.provider, m.model, input_tokens=u.input_tokens, cached_input_tokens=u.cached_input_tokens,
            output_tokens=u.output_tokens, web_searches=u.web_searches,
        )
    row = LlmCall(
        user_id=ctx.user_id, reading_id=ctx.reading_id, paper_id=ctx.paper_id, thread_id=ctx.thread_id,
        message_id=ctx.message_id, task=m.task, trigger=ctx.trigger, provider=m.provider, model=m.model,
        model_alias=m.alias, was_fallback=was_fallback, experiment_group=ctx.experiment_group,
        input_tokens=u.input_tokens if u else 0, output_tokens=u.output_tokens if u else 0,
        cached_input_tokens=u.cached_input_tokens if u else 0, reasoning_tokens=u.reasoning_tokens if u else None,
        cache_write_tokens=u.cache_write_tokens if u else None, images=images, web_searches=u.web_searches if u else 0,
        latency_ms=int((time.perf_counter() - start) * 1000), time_to_first_token_ms=int(ttft * 1000) if ttft else None,
        cost_usd=cost, price_version=price_version,
        status=status, error=error,
    )
    try:
        with SessionLocal() as db:
            db.add(row)
            db.commit()
    except Exception:  # noqa: BLE001 — never let accounting break a feature
        log.exception("Failed to record llm_call")
