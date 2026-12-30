"""LLM backends: Claude Code CLI, Antigravity CLI, both, or an offline mock."""

from __future__ import annotations

from pathlib import Path

from reviewmypaper.llm.antigravity_cli import AntigravityCLI
from reviewmypaper.llm.base import Backend, BackendError, Usage
from reviewmypaper.llm.claude_cli import ClaudeCLI
from reviewmypaper.llm.mock import MockBackend

__all__ = ["Backend", "BackendError", "Usage", "make_backends"]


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
