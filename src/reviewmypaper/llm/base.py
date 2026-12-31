"""Backend abstraction over agentic CLIs used in headless (print) mode."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


class BackendError(RuntimeError):
    pass


class QuotaError(BackendError):
    """The CLI's account quota / rate limit is exhausted: retrying now is pointless."""


_QUOTA = re.compile(r"quota|rate.?limit|usage limit|limit reached|resets in|too many requests|429", re.I)


@dataclass
class Usage:
    calls: int = 0
    failures: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0
    by_label: dict[str, int] = field(default_factory=dict)


def validate(obj, schema: dict, path: str = "$") -> list[str]:
    """Tiny JSON-schema subset validator (type/required/properties/items/enum/min/max)."""
    errs: list[str] = []
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}
    if t and t in types:
        if t in ("integer", "number") and isinstance(obj, bool):
            return [f"{path}: expected {t}"]
        if t == "integer" and isinstance(obj, float) and obj.is_integer():
            obj = int(obj)
        if not isinstance(obj, types[t]):
            return [f"{path}: expected {t}, got {type(obj).__name__}"]
    if "enum" in schema and obj not in schema["enum"]:
        errs.append(f"{path}: {obj!r} not in {schema['enum']}")
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if "minimum" in schema and obj < schema["minimum"]:
            errs.append(f"{path}: {obj} < {schema['minimum']}")
        if "maximum" in schema and obj > schema["maximum"]:
            errs.append(f"{path}: {obj} > {schema['maximum']}")
    if isinstance(obj, dict):
        for k in schema.get("required", []):
            if k not in obj:
                errs.append(f"{path}: missing '{k}'")
        for k, sub in schema.get("properties", {}).items():
            if k in obj:
                errs += validate(obj[k], sub, f"{path}.{k}")
    if isinstance(obj, list) and "items" in schema:
        for i, it in enumerate(obj):
            errs += validate(it, schema["items"], f"{path}[{i}]")
    return errs


def extract_json(text: str):
    """Best-effort recovery of a JSON object from free text (fenced or bare)."""
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    cands = [m.group(1)] if m else []
    s = text.find("{")
    e = text.rfind("}")
    if s >= 0 and e > s:
        cands.append(text[s : e + 1])
    for c in cands:
        try:
            return json.loads(c)
        except json.JSONDecodeError:
            continue
    return None


class Backend(ABC):
    name = "base"

    def __init__(
        self,
        model: str | None = None,
        effort: str | None = None,
        timeout: int = 1200,
        retries: int = 2,
        trace_path: Path | None = None,
    ):
        self.model = model
        self.effort = effort
        self.timeout = timeout
        self.retries = retries
        self.trace_path = trace_path
        self.usage = Usage()
        self.cache: dict[str, dict] = {}  # label -> output, filled by --resume
        self.quota_exhausted = ""  # set on the first quota error; later calls fail fast
        self._lock = threading.Lock()
        self._workdir = tempfile.TemporaryDirectory(prefix=f"rmp-{self.name}-")

    @property
    def label(self) -> str:
        return f"{self.name}" + (f":{self.model}" if self.model else "")

    # ------------------------------------------------------------------ API
    def complete(self, system: str, prompt: str, schema: dict, label: str = "") -> dict:
        cached = self.cache.get(label) if label else None
        if cached is not None and not validate(cached, schema):
            with self._lock:
                self.usage.by_label["cached"] = self.usage.by_label.get("cached", 0) + 1
            self._trace(label, 0, 0.0, {"cached": True}, cached)
            return cached
        if self.quota_exhausted:
            raise QuotaError(f"[{self.label}] {label}: skipped, quota exhausted earlier ({self.quota_exhausted[:120]})")
        last_err = ""
        for attempt in range(self.retries + 1):
            t0 = time.time()
            p = prompt
            if attempt and last_err:
                p += (
                    "\n\nYOUR PREVIOUS ANSWER WAS INVALID: "
                    f"{last_err[:500]}\nReturn ONLY a JSON object matching the schema."
                )
            try:
                obj, raw, usage = self._run(system, p, schema)
            except subprocess.TimeoutExpired:
                obj, raw, usage, last_err = None, "", {}, f"timeout after {self.timeout}s"
            except BackendError as e:
                obj, raw, usage, last_err = None, "", {}, str(e)
            dt = time.time() - t0
            errs = validate(obj, schema) if obj is not None else [last_err or "no JSON in output"]
            self._account(label, usage, dt, ok=not errs)
            self._trace(label, attempt, dt, usage, obj if not errs else {"errors": errs, "raw": raw[:2000]})
            if not errs:
                return obj
            last_err = "; ".join(errs[:5])
            if _QUOTA.search(last_err):
                self.quota_exhausted = last_err
                raise QuotaError(f"[{self.label}] {label}: {last_err}")
        raise BackendError(f"[{self.label}] {label}: failed after {self.retries + 1} attempts: {last_err}")

    @abstractmethod
    def _run(self, system: str, prompt: str, schema: dict) -> tuple[dict | None, str, dict]:
        """Return (parsed_object_or_None, raw_text, usage_dict)."""

    def check(self) -> str:
        """Return the CLI version string or raise BackendError."""
        return "ok"

    def run_agent(self, system: str, prompt: str, schema: dict, cwd: str, label: str = "agent") -> dict:
        """Agentic call that may READ and EDIT files under ``cwd`` (no shell).

        Used by the revise loop. Returns the structured final answer.
        """
        t0 = time.time()
        try:
            obj, raw, usage = self._run_agent(system, prompt, schema, cwd)
        except subprocess.TimeoutExpired as e:
            raise BackendError(f"[{self.label}] {label}: timeout") from e
        dt = time.time() - t0
        errs = validate(obj, schema) if obj is not None else ["no JSON in output"]
        self._account(label, usage, dt, ok=not errs)
        self._trace(label, 0, dt, usage, obj if not errs else {"errors": errs, "raw": raw[:2000]})
        if errs:
            # the edits are already on disk; a malformed final report is not fatal
            return {"applied": [], "skipped": [], "todos": [], "notes": f"unstructured agent output: {raw[:1500]}"}
        return obj

    def _run_agent(self, system: str, prompt: str, schema: dict, cwd: str):
        raise BackendError(f"{self.name} backend cannot edit files")

    # -------------------------------------------------------------- helpers
    def _exec(self, cmd: list[str], stdin: str, cwd: str | None = None, timeout: int | None = None) -> str:
        try:
            out = subprocess.run(
                cmd, input=stdin, capture_output=True, text=True,
                timeout=timeout or self.timeout, cwd=cwd or self._workdir.name, check=False,
            )
        except FileNotFoundError as e:
            raise BackendError(f"CLI not found: {cmd[0]}") from e
        if out.returncode != 0 and not out.stdout.strip():
            raise BackendError(f"{cmd[0]} exited {out.returncode}: {out.stderr.strip()[:800]}")
        return out.stdout

    def _account(self, label: str, usage: dict, dt: float, ok: bool) -> None:
        with self._lock:
            u = self.usage
            u.calls += 1
            u.failures += 0 if ok else 1
            u.input_tokens += int(usage.get("input_tokens", 0) or 0)
            u.output_tokens += int(usage.get("output_tokens", 0) or 0)
            u.cost_usd += float(usage.get("cost_usd", 0.0) or 0.0)
            u.seconds += dt
            key = label.split(":")[0] if label else "?"
            u.by_label[key] = u.by_label.get(key, 0) + 1

    def _trace(self, label: str, attempt: int, dt: float, usage: dict, payload) -> None:
        if not self.trace_path:
            return
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "backend": self.label, "label": label, "attempt": attempt,
            "seconds": round(dt, 2), "usage": usage, "output": payload,
        }
        with self._lock, open(self.trace_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
