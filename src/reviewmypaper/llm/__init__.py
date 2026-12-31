"""LLM backends: Claude Code CLI, Antigravity CLI, both, or an offline mock."""

from __future__ import annotations

from pathlib import Path

from reviewmypaper.llm.antigravity_cli import AntigravityCLI
from reviewmypaper.llm.base import Backend, BackendError, QuotaError, Usage
from reviewmypaper.llm.claude_cli import ClaudeCLI
from reviewmypaper.llm.mock import MockBackend

__all__ = ["Backend", "BackendError", "QuotaError", "Usage", "make_backends", "with_fallback", "load_resume_cache"]


class FallbackBackend(Backend):
    """Use ``primary``; once it reports an exhausted quota, switch to ``secondary`` for the rest of the run."""

    def __init__(self, primary: Backend, secondary: Backend):
        self.primary, self.secondary = primary, secondary
        self.name = primary.name
        self.exhausted = False
        super().__init__(model=primary.model, timeout=primary.timeout, trace_path=primary.trace_path)
        self.usage = primary.usage

    @property
    def label(self) -> str:
        return f"{self.primary.label}->{self.secondary.label}" if self.exhausted else self.primary.label

    def complete(self, system, prompt, schema, label=""):
        if not self.exhausted:
            try:
                return self.primary.complete(system, prompt, schema, label)
            except QuotaError:
                self.exhausted = True
        return self.secondary.complete(system, prompt, schema, label)

    def run_agent(self, system, prompt, schema, cwd, label="agent"):
        if not self.exhausted:
            try:
                return self.primary.run_agent(system, prompt, schema, cwd, label)
            except QuotaError:
                self.exhausted = True
        return self.secondary.run_agent(system, prompt, schema, cwd, label)

    def _run(self, system, prompt, schema):  # pragma: no cover - never called directly
        raise NotImplementedError

    def check(self) -> str:
        return f"{self.primary.check()} / fallback {self.secondary.check()}"


def with_fallback(backends: list[Backend], fallback: Backend | None) -> list[Backend]:
    return backends if fallback is None else [FallbackBackend(b, fallback) for b in backends]


def load_resume_cache(trace_path: Path) -> dict[str, dict]:
    """Successful outputs of a previous (interrupted) run, keyed by call label."""
    import json

    cache: dict[str, dict] = {}
    if not trace_path.exists():
        return cache
    for line in trace_path.read_text().splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        out = rec.get("output")
        if rec.get("label") and isinstance(out, dict) and "errors" not in out:
            cache[rec["label"]] = out
    return cache


def make_backends(
    spec: str,
    claude_model: str | None = None,
    agy_model: str | None = None,
    effort: str | None = None,
    timeout: int = 1200,
    trace_path: Path | None = None,
) -> list[Backend]:
    """``spec``: claude | antigravity | both | mock.

    With ``both``, ensemble members alternate between the two CLIs, which gives
    model diversity (different model families disagree in useful ways);
    utility steps use the first backend (Claude).
    """
    kw = dict(effort=effort, timeout=timeout, trace_path=trace_path)
    spec = spec.lower()
    if spec in ("claude", "claude-code"):
        return [ClaudeCLI(model=claude_model, **kw)]
    if spec in ("antigravity", "agy", "gemini"):
        return [AntigravityCLI(model=agy_model, **kw)]
    if spec == "both":
        return [ClaudeCLI(model=claude_model, **kw), AntigravityCLI(model=agy_model, **kw)]
    if spec == "mock":
        return [MockBackend(**kw)]
    raise ValueError(f"Unknown backend '{spec}' (use claude, antigravity, both or mock)")
