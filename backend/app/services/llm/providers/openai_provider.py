"""OpenAI adapter (Responses API). Streaming is added in M3 with Explain/Ask."""

import json

from app.core.config import get_settings
from app.services.llm.providers.base import LLMResult, ProviderError, Usage


class OpenAIProvider:
    name = "openai"
    capabilities = {"vision", "structured", "web_search", "prompt_cache", "streaming"}

    def __init__(self) -> None:
        self._client = None

    def available(self) -> bool:
        return bool(get_settings().openai_api_key)

    @property
    def client(self):
        if self._client is None:
            from openai import OpenAI

            self._client = OpenAI(api_key=get_settings().openai_api_key, max_retries=1, timeout=120)
        return self._client

    def generate(self, model, *, system, user, max_tokens, temperature=None, schema=None, schema_name="output", reasoning_effort=None) -> LLMResult:
        import openai

        content = user if isinstance(user, list) else [{"type": "input_text", "text": user}]
        kwargs: dict = {
            "model": model,
            "instructions": system,  # kept identical across calls -> prompt-cache friendly
            "input": [{"role": "user", "content": content}],
            "max_output_tokens": max_tokens,
        }
        if temperature is not None:
            kwargs["temperature"] = temperature
        if reasoning_effort:
            kwargs["reasoning"] = {"effort": reasoning_effort}
        if schema is not None:
            kwargs["text"] = {"format": {"type": "json_schema", "name": schema_name, "schema": schema, "strict": True}}

        try:
            resp = self.client.responses.create(**kwargs)
        except (openai.AuthenticationError, openai.PermissionDeniedError) as e:
            raise ProviderError("OpenAI rejected the configured API key.", authentication_failed=True) from e
        except (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError) as e:
            raise ProviderError(str(e), retryable=True) from e
        except openai.APIError as e:
            raise ProviderError(str(e), retryable=False) from e

        u = resp.usage
        usage = Usage(
            input_tokens=getattr(u, "input_tokens", 0) or 0,
            output_tokens=getattr(u, "output_tokens", 0) or 0,
            cached_input_tokens=getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0,
            reasoning_tokens=getattr(getattr(u, "output_tokens_details", None), "reasoning_tokens", None),
        )
        text = resp.output_text or ""
        data = None
        if schema is not None:
            try:
                data = json.loads(text)
            except json.JSONDecodeError as e:
                raise ProviderError(f"Model returned invalid JSON: {e}") from e
        return LLMResult(text=text, usage=usage, data=data)

    def stream(self, model, *, system, user, max_tokens, temperature=None, reasoning_effort=None, tools=None):
        """Yields ("delta", text) … then ("done", LLMResult) with usage and web sources."""
        import openai

        content = user if isinstance(user, list) else [{"type": "input_text", "text": user}]
        kwargs: dict = {"model": model, "instructions": system, "input": [{"role": "user", "content": content}], "max_output_tokens": max_tokens}
        if temperature is not None:
            kwargs["temperature"] = temperature
        if reasoning_effort:
            kwargs["reasoning"] = {"effort": reasoning_effort}
        if tools:
            kwargs["tools"] = [{k: v for k, v in tool.items() if k != "query"} for tool in tools]
        try:
            with self.client.responses.stream(**kwargs) as s:
                text = ""
                for ev in s:
                    if ev.type == "response.output_text.delta":
                        text += ev.delta
                        yield ("delta", ev.delta)
                    elif ev.type == "response.web_search_call.searching":
                        yield ("status", "Searching the web…")
                final = s.get_final_response()
        except (openai.AuthenticationError, openai.PermissionDeniedError) as e:
            raise ProviderError("OpenAI rejected the configured API key.", authentication_failed=True) from e
        except (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError) as e:
            raise ProviderError(str(e), retryable=True) from e
        except openai.APIError as e:
            raise ProviderError(str(e), retryable=False) from e

        u = final.usage
        web = []
        for o in final.output:
            if o.type == "message":
                for ct in o.content:
                    for a in getattr(ct, "annotations", None) or []:
                        if getattr(a, "type", "") == "url_citation" and a.url not in {w["url"] for w in web}:
                            web.append({"title": getattr(a, "title", "") or a.url, "url": a.url})
        usage = Usage(
            input_tokens=getattr(u, "input_tokens", 0) or 0,
            output_tokens=getattr(u, "output_tokens", 0) or 0,
            cached_input_tokens=getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0,
            reasoning_tokens=getattr(getattr(u, "output_tokens_details", None), "reasoning_tokens", None),
            web_searches=sum(1 for o in final.output if o.type == "web_search_call"),
        )
        yield ("done", LLMResult(text=final.output_text or text, usage=usage, data={"web": web}))
