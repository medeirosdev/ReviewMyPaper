"""Venue profiles: review criteria, score scales and checklists per conference.

Profiles are YAML files. Built-ins live in ``venues/data``; pass a path to use
your own (copy a built-in and edit it to match the call for papers).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

DATA = Path(__file__).parent / "data"
LENSES = {"soundness", "novelty", "significance", "clarity", "reproducibility", "ethics"}


@dataclass
class Scale:
    min: int
    max: int
    labels: dict[int, str] = field(default_factory=dict)

    def describe(self) -> str:
        if self.labels:
            return "; ".join(f"{k} = {v}" for k, v in sorted(self.labels.items(), reverse=True))
        return f"integer from {self.min} (worst) to {self.max} (best)"

    def clamp(self, v: float) -> float:
        return max(self.min, min(self.max, v))

    def normalized(self, v: float) -> float:
        return (v - self.min) / (self.max - self.min) if self.max > self.min else 0.0

    def allowed(self) -> list[int]:
        return sorted(self.labels) if self.labels else list(range(self.min, self.max + 1))


@dataclass
class Criterion:
    id: str
    name: str
    lens: str
    question: str
    scale: Scale


@dataclass
class Venue:
    id: str
    name: str
    source: str
    notes: str
    criteria: list[Criterion]
    overall: Scale
    overall_name: str
    accept_threshold: float
    confidence: Scale
    checklist: list[str]
    guidance: str = ""

    def criterion(self, cid: str) -> Criterion:
        return next(c for c in self.criteria if c.id == cid)


def _scale(d: dict) -> Scale:
    labels = {int(k): str(v) for k, v in (d.get("labels") or {}).items()}
    lo = d.get("min", min(labels) if labels else 1)
    hi = d.get("max", max(labels) if labels else 5)
    return Scale(int(lo), int(hi), labels)


def list_venues() -> list[tuple[str, str]]:
    out = []
    for p in sorted(DATA.glob("*.yaml")):
        d = yaml.safe_load(p.read_text())
        out.append((d["id"], d["name"]))
    return out


def load_venue(name_or_path: str) -> Venue:
    p = Path(name_or_path)
    if not p.exists():
        p = DATA / f"{name_or_path.lower()}.yaml"
    if not p.exists():
        ids = ", ".join(i for i, _ in list_venues())
        raise ValueError(f"Unknown venue '{name_or_path}'. Built-ins: {ids}. Or pass a YAML path.")
    d = yaml.safe_load(p.read_text())
    crits = []
    for c in d["criteria"]:
        lens = c.get("lens", "soundness")
        if lens not in LENSES:
            raise ValueError(f"{p.name}: criterion {c['id']} has unknown lens '{lens}' (use one of {sorted(LENSES)})")
        crits.append(Criterion(c["id"], c["name"], lens, c["question"].strip(), _scale(c["scale"])))
    ov = d["overall"]
    return Venue(
        id=d["id"],
        name=d["name"],
        source=d.get("source", ""),
        notes=(d.get("notes") or "").strip(),
        criteria=crits,
        overall=_scale(ov["scale"]),
        overall_name=ov.get("name", "Overall"),
        accept_threshold=float(ov.get("accept_threshold", 0)),
        confidence=_scale(d.get("confidence", {"min": 1, "max": 5})),
        checklist=[s.strip() for s in d.get("checklist", [])],
        guidance=(d.get("guidance") or "").strip(),
    )
