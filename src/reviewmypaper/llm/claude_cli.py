"""Claude Code CLI backend (``claude -p``).

The prompt goes through stdin (papers are long), the system prompt replaces
Claude Code's default one, and all tools are disabled: reviewing is pure
reasoning over the text we provide, which keeps runs cheap and deterministic.
"""

from __future__ import annotations

import json
import subprocess

from reviewmypaper.llm.base import Backend, BackendError, extract_json


class ClaudeCLI(Backend):
    name = "claude"

    def __init__(self, *a, binary: str = "claude", **kw):
        self.binary = binary
        super().__init__(*a, **kw)

    def check(self) -> str:
        try:
            out = subprocess.run([self.binary, "--version"], capture_output=True, text=True, timeout=30)
        except FileNotFoundError as e:
            raise BackendError("Claude Code CLI not found. Install: https://docs.claude.com/claude-code") from e
        return out.stdout.strip()

    EDIT_TOOLS = "Read,Edit,Write,Glob,Grep"

    def _run_agent(self, system: str, prompt: str, schema: dict, cwd: str):
        cmd = [
            self.binary, "-p",
            "--output-format", "json",
            "--json-schema", json.dumps(schema),
            "--append-system-prompt", system,
            "--tools", self.EDIT_TOOLS,
            "--allowedTools", self.EDIT_TOOLS,
            "--permission-mode", "acceptEdits",
            "--no-session-persistence",
            "--strict-mcp-config",
        ]
        if self.model:
            cmd += ["--model", self.model]
        if self.effort:
            cmd += ["--effort", self.effort]
        raw = self._exec(cmd, prompt, cwd=cwd, timeout=max(self.timeout, 2400))
        return self._parse(raw)

    def _run(self, system: str, prompt: str, schema: dict):
        cmd = [
            self.binary, "-p",
            "--output-format", "json",
            "--json-schema", json.dumps(schema),
            "--system-prompt", system,
            "--tools", "",
            "--no-session-persistence",
            "--strict-mcp-config",
            "--disable-slash-commands",
        ]
        if self.model:
            cmd += ["--model", self.model]
        if self.effort:
            cmd += ["--effort", self.effort]
        return self._parse(self._exec(cmd, prompt))

    def _parse(self, raw: str):
        try:
            env = json.loads(raw)
        except json.JSONDecodeError:
            return extract_json(raw), raw, {}
        u = env.get("usage") or {}
        usage = {
            "input_tokens": (u.get("input_tokens") or 0)
            + (u.get("cache_read_input_tokens") or 0)
            + (u.get("cache_creation_input_tokens") or 0),
            "output_tokens": u.get("output_tokens") or 0,
            "cost_usd": env.get("total_cost_usd") or 0.0,
        }
        if env.get("is_error"):
            raise BackendError(f"claude error: {str(env.get('result'))[:500]}")
        obj = env.get("structured_output")
        if obj is None:
            obj = extract_json(str(env.get("result", "")))
        return obj, str(env.get("result", "")), usage
