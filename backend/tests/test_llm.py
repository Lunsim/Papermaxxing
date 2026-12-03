import pytest

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import LlmCall
from app.services.llm import client as llm
from app.services.llm import config as cfg

CFG = {
    "aliases": {"fast": "openai/small-x", "main": "openai/big-x"},
    "defaults": {"model": "main", "max_tokens": 500, "fallback": "fast"},
    "tasks": {"define_short": {"model": "fast", "max_tokens": 100}, "explain": {"temperature": 0.2}},
}


def test_gemini_model_reference_and_key_status(monkeypatch):
    gemini_cfg = {"aliases": {"main": "gemini/gemini-3.5-flash-lite"}, "defaults": {"model": "main"}}
    model = cfg.resolve("explain", cfg=gemini_cfg)
    assert (model.provider, model.model) == ("gemini", "gemini-3.5-flash-lite")

    monkeypatch.setattr(cfg, "load_models_config", lambda: gemini_cfg)
    monkeypatch.setattr(get_settings(), "gemini_api_key", None)
    assert llm.status("explain") == {"enabled": False, "reason": "API key missing in backend/.env."}
    monkeypatch.setattr(get_settings(), "gemini_api_key", "test-key")
    assert llm.status("explain") == {"enabled": True, "provider": "gemini", "model": "gemini-3.5-flash-lite"}


def test_resolve_task_alias_and_defaults():
    m = cfg.resolve("define_short", cfg=CFG)
    assert (m.provider, m.model, m.alias, m.max_tokens) == ("openai", "small-x", "fast", 100)
    m = cfg.resolve("explain", cfg=CFG)
    assert (m.model, m.alias, m.temperature, m.max_tokens) == ("big-x", "main", 0.2, 500)
    assert m.fallback and m.fallback.model == "small-x"


def test_env_override(monkeypatch):
    monkeypatch.setenv("PM_MODEL__EXPLAIN", "fast")
    assert cfg.resolve("explain", cfg=CFG).model == "small-x"
    monkeypatch.setenv("PM_MODEL__EXPLAIN", "openai/custom-1")
    m = cfg.resolve("explain", cfg=CFG)
    assert (m.model, m.alias) == ("custom-1", None)


def test_unconfigured_ai_is_unavailable(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", False)
    # 1. placeholder model ids
    placeholder = {**CFG, "aliases": {"fast": "openai/REPLACE_WITH_X", "main": "openai/REPLACE_WITH_Y"}}
    monkeypatch.setattr(cfg, "load_models_config", lambda: placeholder)
    with pytest.raises(llm.LLMUnavailable):
        llm.generate("tldr", system="s", user="u")
    assert "models.yaml" in llm.status("tldr")["reason"]
    # 2. real ids but no API key (conftest blanks OPENAI_API_KEY)
    monkeypatch.setattr(cfg, "load_models_config", lambda: CFG)
    with pytest.raises(llm.LLMUnavailable):
        llm.generate("tldr", system="s", user="u")
    assert "API key" in llm.status("tldr")["reason"]


def test_fake_llm_call_is_recorded(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_fake", True)
    res = llm.generate("tldr", system="sys", user="hello there", ctx=llm.CallContext(trigger="ingest", paper_id=3))
    assert res.text.startswith("[fake]")
    with SessionLocal() as db:
        row = db.query(LlmCall).one()
    assert (row.task, row.trigger, row.paper_id, row.provider, row.status) == ("tldr", "ingest", 3, "fake", "ok")
    assert row.input_tokens > 0 and row.latency_ms is not None


def test_cost_from_pricing(monkeypatch):
    monkeypatch.setattr(cfg, "load_pricing", lambda: {"version": "v1", "models": {"openai/x": {"input": 1.0, "cached_input": 0.1, "output": 4.0}}})
    cost, version = cfg.cost_usd("openai", "x", input_tokens=1_000_000, cached_input_tokens=500_000, output_tokens=250_000)
    assert version == "v1"
    assert cost == pytest.approx(0.5 * 1.0 + 0.5 * 0.1 + 0.25 * 4.0)
    assert cfg.cost_usd("openai", "unknown", input_tokens=1, cached_input_tokens=0, output_tokens=1)[0] is None
