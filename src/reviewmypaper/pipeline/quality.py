"""Review-quality filter: cheap heuristics first, then an LLM auditor."""

from __future__ import annotations

import re

from reviewmypaper.llm.base import Backend
from reviewmypaper.pipeline import prompts, schemas

# reviewing antipatterns (ACM SIGSOFT Empirical Standards + ICLR feedback agent)
VAGUE = [
    r"\bmore experiments\b(?! (on|with|using|comparing))",
    r"\bnot (very )?novel\b",
    r"\blacks? novelty\b",
    r"\bwriting (could|should) be improved\b",
    r"\bneeds? (more|further) (work|polish)\b",
    r"\bunclear\b$",
    r"\bincremental\b$",
    r"\bmais experimentos\b",
    r"\bfalta de novidade\b",
    r"\bpouco original\b",
]
NAMES_WORK = re.compile(r"\[(R?\d+|cite:[^\]]+)\]|\(\w+.*?\d{4}\)|et al\.", re.I)


def heuristic_flags(text: str, suggestion: str = "") -> list[str]:
    t = text.strip().lower()
    flags = []
    if len(t.split()) < 8:
        flags.append("too_short")
    if any(re.search(p, t) for p in VAGUE):
        flags.append("vague")
    if re.search(r"novel|novelty|original", t) and re.search(r"\bnot\b|\black|\bincremental", t) and not NAMES_WORK.search(text):
        flags.append("novelty_claim_without_reference")
    if suggestion is not None and len(suggestion.split()) < 4:
        flags.append("no_actionable_suggestion")
    return flags


def audit(backend: Backend, system: str, paper: str, weaknesses: list[dict], questions: list[str]) -> tuple[list[dict], list[str], list[dict]]:
    """Return (weaknesses, questions, audit_log) after keep/rewrite/drop."""
    entries = []
    for i, w in enumerate(weaknesses):
        flags = heuristic_flags(w["point"], w.get("suggestion", ""))
        entries.append(
            f"[W{i + 1}] ({w.get('severity', 'minor')}) {w['point']}\n  suggestion: {w.get('suggestion', '')}"
            + (f"\n  heuristic flags: {', '.join(flags)}" if flags else "")
        )
    for i, q in enumerate(questions):
        entries.append(f"[Q{i + 1}] {q}")
    if not entries:
        return weaknesses, questions, []
    res = backend.complete(system, prompts.quality_prompt(paper, "\n".join(entries)), schemas.QUALITY, "quality")
    verdicts = {it["id"].strip("[] "): it for it in res.get("items", [])}

    out_w, out_q, log = [], [], []
    for i, w in enumerate(weaknesses):
        v = verdicts.get(f"W{i + 1}", {"verdict": "keep", "problems": [], "rewritten": ""})
        log.append({"id": f"W{i + 1}", **v, "original": w["point"]})
        if v["verdict"] == "drop":
            continue
        if v["verdict"] == "rewrite" and v.get("rewritten"):
            w = {**w, "point": v["rewritten"], "rewritten": True}
        out_w.append(w)
    for i, q in enumerate(questions):
        v = verdicts.get(f"Q{i + 1}", {"verdict": "keep", "problems": [], "rewritten": ""})
        log.append({"id": f"Q{i + 1}", **v, "original": q})
        if v["verdict"] == "drop":
            continue
        out_q.append(v["rewritten"] if v["verdict"] == "rewrite" and v.get("rewritten") else q)
    return out_w, out_q, log
