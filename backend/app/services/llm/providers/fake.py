"""Deterministic fake LLM for tests and offline demos (PM_LLM_FAKE=1).

With a schema it returns the smallest valid object (empty lists, empty strings, zeros),
so every structured task can run end to end without an API key.
"""

import json

from app.services.llm.providers.base import LLMResult, Usage


def minimal(schema: dict, defs: dict | None = None):
    defs = defs if defs is not None else schema.get("$defs", {})
    if "$ref" in schema:
        return minimal(defs[schema["$ref"].split("/")[-1]], defs)
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return minimal(schema[key][0], defs)
    if "enum" in schema:
        return schema["enum"][0]
    t = schema.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), "null")
    if t == "object":
        return {k: minimal(v, defs) for k, v in (schema.get("properties") or {}).items()}
    return {"array": [], "string": "", "integer": 0, "number": 0, "boolean": False, "null": None}.get(t, None)


class FakeProvider:
    name = "fake"
    capabilities = {"vision", "structured", "web_search", "prompt_cache", "streaming"}

    def available(self) -> bool:
        return True

    def generate(self, model, *, system, user, max_tokens, temperature=None, schema=None, schema_name="output", reasoning_effort=None) -> LLMResult:
        text_in = user if isinstance(user, str) else " ".join(p.get("text", "") for p in user)
        words = len((system + " " + text_in).split())
        if schema is not None:
            data = minimal(schema)
            return LLMResult(text=json.dumps(data), data=data, usage=Usage(input_tokens=words, output_tokens=5))
        return LLMResult(text="[fake] " + text_in[:80], usage=Usage(input_tokens=words, output_tokens=12))

    def stream(self, model, *, system, user, max_tokens, temperature=None, reasoning_effort=None, tools=None):
        text_in = user if isinstance(user, str) else " ".join(p.get("text", "") for p in user)
        import re

        ids = re.findall(r"» \[(S\d{4})\]", text_in)  # the selected sentences in the local-context layer
        answer = f"[fake] This passage explains the idea [{ids[0]}]." if ids else "[fake] Here is an explanation."
        for word in answer.split(" "):
            yield ("delta", word + " ")
        yield ("done", LLMResult(text=answer, usage=Usage(input_tokens=len(text_in.split()), output_tokens=len(answer.split())), data={"web": []}))
