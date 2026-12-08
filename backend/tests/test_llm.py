import pytest

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import LlmCall
from app.services.llm import client as llm
from app.services.llm import config as cfg
from app.services.llm.providers.base import LLMResult, ProviderError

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


@pytest.fixture
def fallback_providers(monkeypatch):
    monkeypatch.setattr(get_settings(), "openai_api_key", "test-key")
    monkeypatch.setattr(get_settings(), "deepseek_api_key", "fallback-test-key")
    monkeypatch.setenv("PM_MODEL__EXPLAIN", "openai/test")
    return llm.PROVIDERS["openai"], llm.PROVIDERS["deepseek"]


def test_missing_openai_key_uses_deepseek_directly(monkeypatch, fallback_providers):
    _, deepseek = fallback_providers
    monkeypatch.setattr(get_settings(), "openai_api_key", "")
    monkeypatch.setattr(deepseek, "generate", lambda model, **kw: LLMResult(text=model))

    assert llm.status("explain")["provider"] == "deepseek"
    assert llm.generate("explain", system="s", user="u").text == "deepseek-flash"
    with SessionLocal() as db:
        call = db.query(LlmCall).one()
        assert (call.provider, call.status, call.was_fallback) == ("deepseek", "ok", True)


@pytest.mark.parametrize("streaming", [False, True])
def test_openai_authentication_error_falls_back(monkeypatch, fallback_providers, streaming):
    primary, deepseek = fallback_providers

    def reject_key(*args, **kwargs):
        raise ProviderError("Rejected key", authentication_failed=True)

    method = "stream" if streaming else "generate"
    answer = LLMResult(text="from fallback", data={"result": "from fallback"})
    monkeypatch.setattr(primary, method, reject_key)
    monkeypatch.setattr(deepseek, method, lambda model, **kw: iter([("delta", answer.text), ("done", answer)]) if streaming else answer)

    if streaming:
        assert list(llm.stream("explain", system="s", user="u")) == [("delta", answer.text), ("done", answer)]
    else:
        assert llm.generate("explain", system="s", user="u", schema={"type": "object"}).data == answer.data

    with SessionLocal() as db:
        calls = db.query(LlmCall).order_by(LlmCall.id).all()
        assert [(c.provider, c.status, c.was_fallback) for c in calls] == [
            ("openai", "retried", False), ("deepseek", "ok", True),
        ]


def test_fallback_does_not_mix_streamed_answers(monkeypatch, fallback_providers):
    primary, deepseek = fallback_providers

    def interrupted(*args, **kwargs):
        yield "delta", "partial answer"
        raise ProviderError("Connection interrupted", retryable=True)

    def unexpected_fallback(*args, **kwargs):
        pytest.fail("A partial answer must not switch providers.")

    monkeypatch.setattr(primary, "stream", interrupted)
    monkeypatch.setattr(deepseek, "stream", unexpected_fallback)
    stream = llm.stream("explain", system="s", user="u")
    assert next(stream) == ("delta", "partial answer")
    with pytest.raises(ProviderError):
        next(stream)


def test_cost_from_pricing(monkeypatch):
    monkeypatch.setattr(cfg, "load_pricing", lambda: {"version": "v1", "models": {"openai/x": {"input": 1.0, "cached_input": 0.1, "output": 4.0}}})
    cost, version = cfg.cost_usd("openai", "x", input_tokens=1_000_000, cached_input_tokens=500_000, output_tokens=250_000)
    assert version == "v1"
    assert cost == pytest.approx(0.5 * 1.0 + 0.5 * 0.1 + 0.25 * 4.0)
    assert cfg.cost_usd("openai", "unknown", input_tokens=1, cached_input_tokens=0, output_tokens=1)[0] is None


def test_deepseek_flash_is_the_default_for_all_tasks():
    config = cfg.load_models_config()
    for task in config["tasks"]:
        model = cfg.resolve(task, override=config["tasks"][task]["model"], cfg=config)
        assert (model.provider, model.model) == ("deepseek", "deepseek-flash")


@pytest.mark.parametrize("has_citation", [True, False])
def test_deepseek_returns_citations_or_retrieved_results(has_citation):
    from app.services.llm.providers.deepseek_provider import _response_result

    retrieved = {"url": "https://www.nist.gov/example", "title": "Search result"}
    cited = {"url": "https://www.nist.gov/actual", "title": "Cited page"}
    annotations = [{"type": "url_citation", **cited}] if has_citation else []
    result = _response_result({
        "status": "completed",
        "output": [
            {"type": "web_search_call", "kind": "search", "status": "completed",
             "action": {"type": "search", "sources": [retrieved, {"url": "javascript:void(0)"}]}},
            {"type": "message", "content": [{"type": "output_text", "text": "Answer", "annotations": annotations}]},
        ],
    })
    assert result.usage.web_searches == 1
    assert result.data["web"] == [cited if has_citation else retrieved]
    assert result.data["web_results_only"] is not has_citation


def test_deepseek_searches_before_generating_and_only_keeps_retrieved_links(monkeypatch):
    import json
    import httpx
    from app.services.llm.providers.deepseek_provider import DeepSeekProvider

    monkeypatch.setattr(get_settings(), "deepseek_api_key", "test-key")
    a = {"url": "https://example.com/one", "title": "First result"}
    b = {"url": "https://example.com/two", "title": "Second result"}
    requests = []

    def respond(request):
        requests.append(request.url.path)
        body = json.loads(request.content)
        if request.url.path.endswith("/search"):
            assert body["query"] == "paper concept"
            return httpx.Response(200, json={"results": [a, {**b, "summary": "Supporting text"}]})
        assert "tools" not in body
        assert "Supporting text" in body["input"][0]["content"][0]["text"]
        answer = {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": "Supported statement [W2]. [W20]"},
        ]}]}
        event = {"type": "response.completed", "response": answer}
        return httpx.Response(200, text=f"data: {json.dumps(event)}\n\n")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        events = list(DeepSeekProvider(client).stream(
            "deepseek-flash", system="System", user="Question", max_tokens=150,
            tools=[{"type": "web_search", "query": "paper concept"}],
        ))
    assert requests == ["/v1/tools/search", "/responses"]
    assert events[0] == ("status", "Searching the web…")
    kind, answer = events[-1]
    assert kind == "done"
    assert answer.text == "Supported statement."
    assert answer.data["web"] == [b]
    assert answer.usage.web_searches == 1
