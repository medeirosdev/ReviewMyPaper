"""Review → act loop: review the paper, let an agent fix the LaTeX, re-review, repeat.

Safety model
  * Works on a COPY of the project (``<out>/work``); the original is never touched.
  * The copy is a local git repo: one commit per round, so every change is
    reviewable (``changes.diff``) and a regressing round is rolled back.
  * The editing agent may only read/edit files in the copy, with no shell.
  * It must never fabricate results, data, numbers or references. Problems
    that need new experiments or citations become ``% RMP-TODO`` comments
    (and the claim is softened to match the existing evidence).

Stops when: the overall score reaches the target and no major weakness is
left, the score regresses (round reverted), nothing could be applied, or
``max_rounds`` is reached.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from reviewmypaper.ingest import find_main_tex, load_document
from reviewmypaper.llm.base import Backend, BackendError
from reviewmypaper.pipeline.orchestrator import RunConfig, run_review
from reviewmypaper.report.markdown import render_review
from reviewmypaper.venues import Venue

EDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "applied": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "files": {"type": "array", "items": {"type": "string"}}, "summary": {"type": "string"}},
                "required": ["id", "files", "summary"],
            },
        },
        "skipped": {
            "type": "array",
            "items": {"type": "object", "properties": {"id": {"type": "string"}, "reason": {"type": "string"}}, "required": ["id", "reason"]},
        },
        "todos": {"type": "array", "items": {"type": "string"}, "description": "RMP-TODO comments inserted for the authors."},
        "notes": {"type": "string"},
    },
    "required": ["applied", "skipped", "todos", "notes"],
}

EDITOR_SYSTEM = """You are the revision agent of ReviewMyPaper. You edit the LaTeX \
sources of a research paper to address reviewer feedback, working like a careful \
co-author.

Hard rules (never break them):
1. NEVER invent experimental results, numbers, datasets, proofs, quotes or \
bibliography entries. Do not add \\cite keys that are not already in the .bib files.
2. If an action needs a new experiment, analysis or citation, do NOT fake it: \
soften the affected claim so it matches the evidence that exists, and insert a \
LaTeX comment on its own line right above it: \
`% RMP-TODO(round {round}): <what the authors must do>`.
3. Only edit .tex files (and .bib only to fix formatting) inside the current \
directory. Keep the document compilable: balanced braces, existing macros, \
existing labels.
4. Preserve the authors' voice, terminology and the paper's language. Make \
minimal, surgical edits; do not rewrite sections wholesale. Keep the total \
length roughly the same (page limits!): if you add text, tighten elsewhere.
5. Do not touch the hidden-text / formatting of other people's templates \
(.cls, .sty, .bst).
When finished, report what you applied, what you skipped and why, and the \
RMP-TODO comments you inserted."""


def _git(cwd: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {out.stderr.strip()}")
    return out.stdout


def prepare_workspace(src: Path, out: Path, max_mb: int = 300) -> Path:
    """Copy the LaTeX project into ``out/work`` and init a local git repo there."""
    work = out / "work"
    if work.exists():
        shutil.rmtree(work)
    if src.is_dir():
        root = src
    elif src.suffix == ".zip":
        import zipfile

        work.mkdir(parents=True)
        with zipfile.ZipFile(src) as z:
            for m in z.namelist():
                if not (work / m).resolve().is_relative_to(work.resolve()):
                    raise RuntimeError(f"Unsafe path in zip: {m}")
            z.extractall(work)
        root = None
    elif src.suffix == ".tex":
        root = src.parent
    else:
        raise RuntimeError("revise needs LaTeX sources (.tex, project folder or .zip)")
    if root is not None:
        size = sum(f.stat().st_size for f in root.rglob("*") if f.is_file() and ".git" not in f.parts)
        if size > max_mb * 1024 * 1024:
            raise RuntimeError(f"{root} is {size // 2**20} MB; point to the LaTeX project folder itself")
        ignore = shutil.ignore_patterns(".git", "*.aux", "*.log", "*.out", "*.synctex.gz", "*.fdb_latexmk", "*.fls", "*.bbl", "*.blg", "_minted*", "rmp-out*", "reviews")
        shutil.copytree(root, work, ignore=ignore)
    _git(work, "init", "-q")
    _git(work, "add", "-A")
    _git(work, "-c", "user.name=rmp", "-c", "user.email=rmp@localhost", "commit", "-q", "-m", "round 0: original")
    return work


def _main_tex(work: Path, src: Path) -> Path:
    if src.suffix == ".tex":
        cand = work / src.name
        if cand.exists():
            return cand
    return find_main_tex(work)


def build_actions(res: dict, max_actions: int) -> list[dict]:
    """Turn a review into an ordered, de-duplicated list of concrete edit actions."""
    acts: list[dict] = []

    def loc(evs):
        return [e.get("location") or e.get("section", "") for e in evs if e.get("quote")][:2]

    for w in res["meta"]["weaknesses"]:
        acts.append({"kind": "weakness", "priority": 0 if w["severity"] == "major" else 2, "what": w["point"], "how": w.get("suggestion", ""), "where": loc(w.get("evidence", [])), "quotes": [e["quote"] for e in w.get("evidence", [])][:2]})
    for a in res["meta"].get("revision_plan", []):
        acts.append({"kind": "plan", "priority": {"must": 1, "should": 3, "could": 5}[a["priority"]], "what": a["action"], "how": "", "where": [], "quotes": []})
    sem = res.get("semantic") or {}
    for c in sem.get("claims", []):
        if c["status"] in ("unjustified", "overclaim", "weak"):
            acts.append({"kind": f"claim:{c['status']}", "priority": 1 if c["status"] != "weak" else 3, "what": f"Claim not justified ({c['status']}): {c['claim']}", "how": c["suggestion"], "where": [c.get("location") or c["section"]], "quotes": [c["quote"]]})
    coh = sem.get("coherence") or {}
    for g in coh.get("logical_gaps", []):
        acts.append({"kind": "logic", "priority": 2, "what": g["issue"], "how": g["suggestion"], "where": [g.get("location") or g["section"]], "quotes": [g["quote"]]})
    for p in coh.get("promises_not_delivered", []):
        acts.append({"kind": "promise", "priority": 2, "what": f"Promise not delivered: {p['promise']} — {p['issue']}", "how": "Deliver it or remove/soften the promise.", "where": [p.get("location") or p["section"]], "quotes": [p["quote"]]})
    for u in coh.get("undefined_terms", []):
        acts.append({"kind": "define", "priority": 4, "what": f"Define '{u['term']}' at first use", "how": "", "where": [u.get("location") or u["section"]], "quotes": [u["quote"]]})
    for h in coh.get("hard_passages", []):
        acts.append({"kind": "readability", "priority": 4, "what": h["problem"], "how": f"Possible rewrite: {h['rewrite']}", "where": [h.get("location") or h["section"]], "quotes": [h["quote"]]})
    for i in sem.get("latex_lint", []):
        if i["severity"] == "error" or i["kind"] in ("float_never_referenced", "leftover"):
            acts.append({"kind": f"lint:{i['kind']}", "priority": 2 if i["severity"] == "error" else 4, "what": i["detail"], "how": "", "where": [i.get("location", "")], "quotes": []})

    acts.sort(key=lambda a: a["priority"])
    seen, out = set(), []
    for a in acts:
        key = re.sub(r"\W+", " ", a["what"].lower())[:80]
        if key in seen:
            continue
        seen.add(key)
        out.append(a)
    for i, a in enumerate(out[:max_actions], 1):
        a["id"] = f"A{i}"
    return out[:max_actions]


def _actions_prompt(actions: list[dict], main: str, round_no: int) -> str:
    lines = [f"Main file: {main}", "", "Address these review actions, in order of priority:", ""]
    for a in actions:
        lines.append(f"[{a['id']}] ({a['kind']}) {a['what']}")
        if a["how"]:
            lines.append(f"    how: {a['how']}")
        where = [w for w in a["where"] if w]
        if where:
            lines.append(f"    where: {', '.join(where)}")
        for q in a["quotes"]:
            lines.append(f'    text: "{q[:300]}"')
    lines += ["", f"Remember: never fabricate results or citations; use `% RMP-TODO(round {round_no}): ...` instead."]
    return "\n".join(lines)


def _compile(work: Path, main: Path) -> tuple[bool, str]:
    if not shutil.which("latexmk"):
        return True, "latexmk not installed; compile check skipped"
    out = subprocess.run(
        ["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", main.name],
        cwd=main.parent, capture_output=True, text=True, timeout=600, check=False,
    )
    return out.returncode == 0, out.stdout[-3000:]


def run_revise(
    src: Path,
    venue: Venue,
    backends: list[Backend],
    editor: Backend,
    cfg: RunConfig,
    out: Path,
    max_rounds: int = 3,
    target: float | None = None,
    max_actions: int = 15,
    compile_check: bool = False,
    grobid_url: str | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict:
    log = progress or (lambda m: None)
    out.mkdir(parents=True, exist_ok=True)
    work = prepare_workspace(src, out)
    main = _main_tex(work, src)
    target = venue.accept_threshold if target is None else target
    history: list[dict] = []
    prev_overall = None
    final_res = None

    for rnd in range(max_rounds + 1):
        log(f"\n=== Round {rnd}: review ===")
        rdir = out / f"round{rnd}"
        rdir.mkdir(exist_ok=True)
        for b in backends:
            b.trace_path = rdir / "trace.jsonl"
        doc = load_document(main, grobid_url)
        res = run_review(doc, venue, backends, cfg, progress=log)
        (rdir / "review.json").write_text(json.dumps(res, ensure_ascii=False, indent=2))
        (rdir / "review.md").write_text(render_review(res))
        ov = res["meta"]["overall"]
        majors = sum(1 for w in res["meta"]["weaknesses"] if w["severity"] == "major")
        sem = res.get("semantic") or {}
        entry = {"round": rnd, "overall": ov, "majors": majors, "weaknesses": len(res["meta"]["weaknesses"]),
                 "justification": (sem.get("scores") or {}).get("justification"),
                 "readability": (sem.get("scores") or {}).get("human_readability")}
        log(f"Round {rnd}: overall={ov} majors={majors} justification={entry['justification']} readability={entry['readability']}")

        if prev_overall is not None and ov < prev_overall:
            log(f"Score regressed ({prev_overall} → {ov}); reverting round {rnd - 1} edits and stopping.")
            _git(work, "reset", "-q", "--hard", "HEAD~1")
            entry["reverted"] = True
            history.append(entry)
            break
        final_res = res
        history.append(entry)
        if ov >= target and majors == 0:
            log(f"Target reached (overall {ov} ≥ {target:g}, no major weaknesses).")
            break
        if rnd == max_rounds:
            log("Max rounds reached.")
            break

        actions = build_actions(res, max_actions)
        if not actions:
            log("No actionable items left.")
            break
        log(f"=== Round {rnd}: act — {len(actions)} actions via {editor.label} ===")
        (rdir / "actions.json").write_text(json.dumps(actions, ensure_ascii=False, indent=2))
        editor.trace_path = rdir / "trace.jsonl"
        try:
            report = editor.run_agent(EDITOR_SYSTEM.replace("{round}", str(rnd + 1)), _actions_prompt(actions, str(main.relative_to(work)), rnd + 1), EDIT_SCHEMA, str(work), label=f"edit:round{rnd + 1}")
        except BackendError as e:
            log(f"Editor failed: {e}")
            entry["edit_error"] = str(e)
            break
        (rdir / "edits.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))

        if compile_check:
            ok, tail = _compile(work, main)
            if not ok:
                log("LaTeX no longer compiles; asking the editor to fix it…")
                editor.run_agent(EDITOR_SYSTEM.replace("{round}", str(rnd + 1)), f"The document no longer compiles. Fix ONLY the compilation error, nothing else.\nlatexmk output tail:\n{tail}", EDIT_SCHEMA, str(work), label=f"fixcompile:round{rnd + 1}")
                ok, tail = _compile(work, main)
                if not ok:
                    log("Still broken; reverting this round's edits.")
                    _git(work, "checkout", "-q", "--", ".")
                    entry["compile_failed"] = True
                    break
        _git(work, "add", "-A")
        diff = _git(work, "diff", "--cached", "--stat")
        if not diff.strip():
            log("The editor made no changes; stopping.")
            break
        _git(work, "-c", "user.name=rmp", "-c", "user.email=rmp@localhost", "commit", "-q", "-m", f"round {rnd + 1}: {len(report.get('applied', []))} actions applied")
        (rdir / "changes.diff").write_text(_git(work, "diff", "HEAD~1", "HEAD"))
        entry.update({"applied": len(report.get("applied", [])), "skipped": len(report.get("skipped", [])), "todos": len(report.get("todos", []))})
        log(f"Applied {entry['applied']}, skipped {entry['skipped']}, TODOs {entry['todos']}\n{diff.strip()}")
        prev_overall = ov

    (out / "changes.diff").write_text(_git(work, "diff", _first_commit(work), "HEAD"))
    todos = []
    for f in work.rglob("*.tex"):
        for i, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
            if "RMP-TODO" in line:
                todos.append(f"{f.relative_to(work)}:{i}: {line.strip()}")
    summary = {"history": history, "target": target, "work_dir": str(work), "todos": todos}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    (out / "summary.md").write_text(_summary_md(summary, venue, final_res))
    return summary


def _first_commit(work: Path) -> str:
    return _git(work, "rev-list", "--max-parents=0", "HEAD").split()[0]


def _summary_md(s: dict, venue: Venue, res: dict | None) -> str:
    L = ["# ReviewMyPaper — revise loop", "", f"Venue: {venue.name} · target: {s['target']:g}", "",
         "| Round | Overall | Major | Weaknesses | Justification | Readability | Applied | TODOs |", "|---|---|---|---|---|---|---|---|"]
    for h in s["history"]:
        L.append(f"| {h['round']}{' (reverted)' if h.get('reverted') else ''} | {h['overall']} | {h['majors']} | {h['weaknesses']} | {h.get('justification', '')} | {h.get('readability', '')} | {h.get('applied', '')} | {h.get('todos', '')} |")
    L += ["", f"Revised sources: `{s['work_dir']}` (git repo, one commit per round)", "Full diff: `changes.diff`", ""]
    if s["todos"]:
        L += ["## RMP-TODO left for the authors", ""] + [f"- `{t}`" for t in s["todos"]] + [""]
    L += ["To apply to your original project: review `changes.diff`, then `cd <your-project> && git apply <out>/changes.diff`."]
    return "\n".join(L)
