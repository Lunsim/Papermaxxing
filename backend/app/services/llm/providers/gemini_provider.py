"""Gemini Developer API adapter (google-genai SDK)."""

import base64
import json

from app.core.config import get_settings
from app.services.llm.providers.base import LLMResult, ProviderError, Usage


class GeminiProvider:
    name = "gemini"
    capabilities = {"vision", "structured", "streaming"}

    def __init__(self) -> None:
        self._client = None

    def available(self) -> bool:
        return bool(get_settings().gemini_api_key)

    @property
    def client(self):
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=get_settings().gemini_api_key)
        return self._client

    @staticmethod
    def _contents(user: str | list[dict]):
        """Translate the app's provider-neutral text/data-URL image parts."""
        if isinstance(user, str):
            return user
        from google.genai import types

        contents = []
        for part in user:
            if part.get("type") == "input_text":
                contents.append(part.get("text", ""))
            elif part.get("type") == "input_image":
                url = part.get("image_url", "")
                header, sep, encoded = url.partition(",")
                if not sep or not header.startswith("data:") or ";base64" not in header:
                    raise ProviderError("Gemini requires images as base64 data URLs.")
                mime_type = header[5:].split(";", 1)[0]
                try:
                    contents.append(types.Part.from_bytes(data=base64.b64decode(encoded), mime_type=mime_type))
                except ValueError as e:
                    raise ProviderError("Invalid base64 image data.") from e
            else:
                raise ProviderError(f"Unsupported Gemini input part: {part.get('type')!r}")
        return contents

    @staticmethod
    def _usage(response) -> Usage:
        usage = getattr(response, "usage_metadata", None)
        return Usage(
            input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
            cached_input_tokens=getattr(usage, "cached_content_token_count", 0) or 0,
            reasoning_tokens=getattr(usage, "thoughts_token_count", None),
        )

    @staticmethod
    def _error(error: Exception) -> ProviderError:
        code = getattr(error, "code", None)
        message = getattr(error, "message", None) or str(error)
        return ProviderError(message, retryable=code in {408, 429, 500, 502, 503, 504})

    def _config(self, *, system, max_tokens, temperature, schema):
        config: dict = {"system_instruction": system, "max_output_tokens": max_tokens}
        if temperature is not None:
            config["temperature"] = temperature
        if schema is not None:
            config.update(response_mime_type="application/json", response_json_schema=schema)
        return config

    def generate(self, model, *, system, user, max_tokens, temperature=None, schema=None, schema_name="output", reasoning_effort=None) -> LLMResult:
        try:
            response = self.client.models.generate_content(
                model=model,
                contents=self._contents(user),
                config=self._config(system=system, max_tokens=max_tokens, temperature=temperature, schema=schema),
            )
        except Exception as e:  # SDK errors vary by transport/version; preserve their provider message.
            raise self._error(e) from e

        text = response.text or ""
        data = None
        if schema is not None:
            try:
                data = json.loads(text)
            except json.JSONDecodeError as e:
                raise ProviderError(f"Model returned invalid JSON: {e}") from e
        return LLMResult(text=text, usage=self._usage(response), data=data)

    def stream(self, model, *, system, user, max_tokens, temperature=None, reasoning_effort=None, tools=None):
        # Gemini's Google Search tool has a different declaration shape; application
        # search falls back to its existing non-provider path when unavailable.
        try:
            stream = self.client.models.generate_content_stream(
                model=model,
                contents=self._contents(user),
                config=self._config(system=system, max_tokens=max_tokens, temperature=temperature, schema=None),
            )
            text = ""
            last = None
            for chunk in stream:
                last = chunk
                delta = chunk.text or ""
                if delta:
                    text += delta
                    yield ("delta", delta)
        except Exception as e:  # SDK errors vary by transport/version; preserve their provider message.
            raise self._error(e) from e
        yield ("done", LLMResult(text=text, usage=self._usage(last), data={"web": []}))
