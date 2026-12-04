from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    reasoning_tokens: int | None = None
    cache_write_tokens: int | None = None
    web_searches: int = 0


@dataclass
class LLMResult:
    text: str
    usage: Usage = field(default_factory=Usage)
    data: Any = None  # parsed JSON when a schema was requested


class ProviderError(Exception):
    def __init__(self, message: str, retryable: bool = False, *, authentication_failed: bool = False):
        super().__init__(message)
        self.retryable = retryable
        self.authentication_failed = authentication_failed

    @property
    def user_message(self) -> str:
        """Plain-language version for readers (raw provider text stays in logs / llm_calls)."""
        text = str(self).lower()
        if self.authentication_failed or "incorrect api key" in text or "invalid_api_key" in text or "api key not valid" in text:
            return "The AI provider rejected the API key. Update the key to generate new questions or answers."
        if "credit" in text or "quota" in text or "billing" in text:
            return "The AI service is out of credits right now. Please ask the team to add credits, then try again."
        if "rate limit" in text or "429" in text:
            return "The AI service is busy right now. Please try again in a minute."
        return "The AI service had a problem answering. Please try again."


class LLMProvider(Protocol):
    name: str
    capabilities: set[str]  # vision, structured, web_search, prompt_cache, streaming

    def available(self) -> bool: ...

    def generate(
        self,
        model: str,
        *,
        system: str,
        user: str | list[dict],  # text, or content parts (text / image)
        max_tokens: int,
        temperature: float | None = None,
        schema: dict | None = None,  # JSON schema for structured output
        schema_name: str = "output",
        reasoning_effort: str | None = None,
    ) -> LLMResult: ...
