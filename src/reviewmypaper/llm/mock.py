"""Offline backend that fabricates schema-valid answers. For tests and dry runs only."""

from __future__ import annotations

import hashlib

from reviewmypaper.llm.base import Backend


def _instance(schema: dict, seed: str):
    t = schema.get("type")
    if "enum" in schema:
        opts = schema["enum"]
        return opts[int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(opts)]
    if t == "object":
        return {k: _instance(v, seed + k) for k, v in schema.get("properties", {}).items()}
    if t == "array":
        n = max(schema.get("minItems", 0), 1)
        return [_instance(schema.get("items", {}), f"{seed}{i}") for i in range(n)]
    if t == "integer":
        lo, hi = schema.get("minimum", 1), schema.get("maximum", 5)
        return lo + int(hashlib.md5(seed.encode()).hexdigest(), 16) % (hi - lo + 1)
    if t == "number":
        lo, hi = schema.get("minimum", 0.0), schema.get("maximum", 1.0)
        return round(lo + (hi - lo) * 0.5, 2)
    if t == "boolean":
        return False
    return f"[mock {seed[-12:]}]"


class MockBackend(Backend):
    name = "mock"

    def __init__(self, *a, quote_source: str = "", **kw):
        self.quote_source = quote_source
        super().__init__(*a, **kw)

    def _run(self, system: str, prompt: str, schema: dict):
        obj = _instance(schema, prompt[-64:])
        self._fill_quotes(obj, prompt)
        return obj, "", {"input_tokens": len(prompt) // 4, "output_tokens": 50}

    def _run_agent(self, system: str, prompt: str, schema: dict, cwd: str):
        return _instance(schema, "agent"), "", {}

    def _fill_quotes(self, obj, prompt: str) -> None:
        """Make 'quote' fields real substrings so evidence checks pass in tests."""
        start = prompt.find("<paper>")
        body = prompt[start + 7 : start + 4000] if start >= 0 else prompt
        words = body.split()
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == "quote" and len(words) > 40:
                    obj[k] = " ".join(words[20:32])
                else:
                    self._fill_quotes(v, prompt)
        elif isinstance(obj, list):
            for it in obj:
                self._fill_quotes(it, prompt)
