"""Turn a Pydantic model into a JSON schema that OpenAI strict structured output accepts:
every property required, additionalProperties false, no defaults/titles."""

from typing import Any

from pydantic import BaseModel


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema()

    def fix(node: Any, mapping: bool = False) -> Any:
        """mapping=True: node is a {name: schema} dict (properties / $defs) — its keys are names, not keywords."""
        if isinstance(node, dict):
            if mapping:
                for v in node.values():
                    fix(v)
                return node
            node.pop("default", None)
            node.pop("title", None)
            if node.get("type") == "object" and "properties" in node:
                node["required"] = list(node["properties"].keys())
                node["additionalProperties"] = False
            for k, v in list(node.items()):
                fix(v, mapping=k in ("properties", "$defs"))
        elif isinstance(node, list):
            for v in node:
                fix(v)
        return node

    return fix(schema)
