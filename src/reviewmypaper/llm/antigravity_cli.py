"""Google Antigravity CLI backend (``agy``).

``agy -p`` only accepts the prompt as an argument, which breaks on long papers
(Linux caps one argument at 128 KiB). We use the stream-json input format
instead, which reads the prompt from stdin, and keep the final ``result`` event.
agy has no system-prompt flag, so the system text is prepended.
"""

from __future__ import annotations

import json
import subprocess

from reviewmypaper.llm.base import Backend, BackendError, extract_json


class AntigravityCLI(Backend):
    name = "antigravity"

    def __init__(self, *a, binary: str = "agy", **kw):
        self.binary = binary
        super().__init__(*a, **kw)

    def check(self) -> str:
        try:
            out = subprocess.run([self.binary, "--version"], capture_output=True, text=True, timeout=30)
        except FileNotFoundError as e:
            raise BackendError("Antigravity CLI (agy) not found. See https://antigravity.google/docs/cli/") from e
        return out.stdout.strip() or out.stderr.strip()

    def _cmd(self, schema: dict) -> list[str]:
        cmd = [
            self.binary,
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--json-schema", json.dumps(schema),
            "--disable-slash-commands",
        ]
        if self.model:
            cmd += ["--model", self.model]
        if self.effort:
            cmd += ["--effort", self.effort]
        return cmd

    @staticmethod
    def _stdin(content: str) -> str:
        return json.dumps({"event": "user", "message": {"content": content}}, ensure_ascii=False) + "\n"

    def _run_agent(self, system: str, prompt: str, schema: dict, cwd: str):
        cmd = self._cmd(schema) + ["--mode", "accept-edits", "--sandbox", "--add-dir", cwd]
        content = (
            f"<system_instructions>\n{system}\n</system_instructions>\n\n{prompt}\n\n"
            "Only read and edit files inside the current working directory. Do not run shell commands."
        )
        return self._parse(self._exec(cmd, self._stdin(content), cwd=cwd, timeout=max(self.timeout, 2400)))

    def _run(self, system: str, prompt: str, schema: dict):
        content = (
            f"<system_instructions>\n{system}\n</system_instructions>\n\n{prompt}\n\n"
            "Answer directly with the JSON object. Do not use tools, do not edit files."
        )
        return self._parse(self._exec(self._cmd(schema), self._stdin(content)))

    def _parse(self, raw: str):
        result = None
        for line in reversed(raw.strip().splitlines()):
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("event") == "result":
                result = ev.get("result") or {}
                break
        if result is None:
            return extract_json(raw), raw, {}
        u = result.get("usage") or {}
        usage = {
            "input_tokens": u.get("input_tokens") or 0,
            "output_tokens": (u.get("output_tokens") or 0) + (u.get("thinking_tokens") or 0),
            "cost_usd": 0.0,  # agy reports quota usage, not dollars
        }
        if result.get("status") != "SUCCESS":
            raise BackendError(f"agy {result.get('status')}: {result.get('error', '')[:500]}")
        obj = result.get("structured_output")
        if obj is None:
            obj = extract_json(result.get("response", ""))
        return obj, result.get("response", ""), usage
