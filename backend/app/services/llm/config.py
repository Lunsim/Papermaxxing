"""Load config/models.yaml + config/pricing.yaml and resolve a task to a model."""

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.core.config import BACKEND_DIR, get_settings

CONFIG_DIR = BACKEND_DIR / "config"
PLACEHOLDER = "REPLACE_WITH"


@dataclass(frozen=True)
class ResolvedModel:
    task: str
    provider: str  # e.g. "gemini" or "openai"
    model: str  # provider's model id
    alias: str | None  # "main" if it came from an alias
    max_tokens: int
    temperature: float | None
    reasoning_effort: str | None
    fallback: "ResolvedModel | None"

    @property
    def configured(self) -> bool:
        return PLACEHOLDER not in self.model


@lru_cache
def load_models_config(path: Path | None = None) -> dict[str, Any]:
    return yaml.safe_load((path or CONFIG_DIR / "models.yaml").read_text()) or {}


@lru_cache
def load_pricing(path: Path | None = None) -> dict[str, Any]:
    p = path or CONFIG_DIR / "pricing.yaml"
    return (yaml.safe_load(p.read_text()) or {}) if p.exists() else {}


def _overrides_path() -> Path:
    return get_settings().data_dir / "model_overrides.json"


def runtime_overrides() -> dict[str, str]:
    """Per-task model overrides saved from the /dev/models page."""
    p = _overrides_path()
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def set_runtime_override(task: str, ref: str | None) -> None:
    data = runtime_overrides()
    if ref:
        data[task] = ref
    else:
        data.pop(task, None)
    _overrides_path().write_text(json.dumps(data, indent=2))


def _expand(ref: str, aliases: dict[str, str]) -> tuple[str, str, str | None]:
    """'main' -> ('openai', 'gpt-x', 'main');  'openai/gpt-x' -> ('openai', 'gpt-x', None)."""
    alias = ref if ref in aliases else None
    full = aliases.get(ref, ref)
    if "/" not in full:
        raise ValueError(f"Model reference {ref!r} must be an alias or 'provider/model'")
    provider, model = full.split("/", 1)
    return provider, model, alias


def resolve(task: str, override: str | None = None, cfg: dict | None = None, _depth: int = 0) -> ResolvedModel:
    cfg = cfg or load_models_config()
    aliases = cfg.get("aliases", {})
    defaults = cfg.get("defaults", {})
    task_cfg = {**defaults, **(cfg.get("tasks", {}).get(task) or {})}

    if get_settings().llm_fake:
        ref = "fake/fake-model"
    else:
        ref = override or os.environ.get(f"PM_MODEL__{task.upper()}") or runtime_overrides().get(task) or task_cfg.get("model", "main")
    provider, model, alias = _expand(ref, aliases)

    fallback = None
    fb = (cfg.get("providers", {}).get(provider) or {}).get("fallback") or task_cfg.get("fallback")
    if fb and _depth == 0 and fb != ref and not get_settings().llm_fake:
        candidate = resolve(task, override=fb, cfg=cfg, _depth=1)
        if (candidate.provider, candidate.model) != (provider, model):
            fallback = candidate

    return ResolvedModel(
        task=task,
        provider=provider,
        model=model,
        alias=alias,
        max_tokens=int(task_cfg.get("max_tokens", 1024)),
        temperature=task_cfg.get("temperature"),
        reasoning_effort=task_cfg.get("reasoning_effort"),
        fallback=fallback,
    )


def cost_usd(provider: str, model: str, *, input_tokens: int, cached_input_tokens: int, output_tokens: int, web_searches: int = 0) -> tuple[float | None, str | None]:
    pricing = load_pricing()
    price = (pricing.get("models") or {}).get(f"{provider}/{model}")
    version = pricing.get("version")
    if not price:
        return None, version
    uncached = max(input_tokens - cached_input_tokens, 0)
    cost = (
        uncached * price.get("input", 0)
        + cached_input_tokens * price.get("cached_input", price.get("input", 0))
        + output_tokens * price.get("output", 0)
    ) / 1_000_000 + web_searches * float(pricing.get("web_search_per_call", 0) or 0)
    return round(cost, 6), version
