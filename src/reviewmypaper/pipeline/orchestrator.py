"""End-to-end review pipeline.

1. ingest (done by the caller)          5. reflection rounds + ensemble
2. venue profile                         6. area-chair meta-review
3. per-criterion agents (+novelty search) 7. quality filter
4. evidence grounding                    + semantic module, security scan
"""

from __future__ import annotations

import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Callable

from reviewmypaper.document import Document
from reviewmypaper.ingest import security
from reviewmypaper.llm.base import Backend, BackendError
from reviewmypaper.pipeline import evidence, prompts, quality, schemas
from reviewmypaper.related.search import find_related, to_dicts
from reviewmypaper.semantic import run_semantic
from reviewmypaper.venues import Venue

PERSONAS = [
    "a meticulous methods expert who checks every number, baseline and statistical claim",
    "a senior researcher in the field who knows the literature well and cares about positioning and impact",
    "a skeptical reviewer who looks for overclaiming, confounders and missing comparisons",
    "a practitioner who cares about reproducibility and whether the method works outside the paper",
    "a reviewer from an adjacent field who values clarity and checks if the paper is understandable",
]


@dataclass
class RunConfig:
    ensemble: int = 2
    reflections: int = 1
    workers: int = 4
    novelty_search: bool = True
    quality_filter: bool = True
    semantic: bool = True
    lang: str = "auto"
    max_paper_chars: int = 400_000


def _log(cb: Callable[[str], None] | None, msg: str) -> None:
    if cb:
        cb(msg)


def run_review(
    doc: Document,
    venue: Venue,
    backends: list[Backend],
    cfg: RunConfig,
    progress: Callable[[str], None] | None = None,
) -> dict:
    t0 = time.time()
    primary = backends[0]
    lang = doc.language if cfg.lang == "auto" else cfg.lang
    system = prompts.SYSTEM.format(language=prompts.LANG_NAMES.get(lang, lang))
    paper = doc.to_prompt_text(cfg.max_paper_chars)

    sec = security.scan(doc)
    if sec:
        _log(progress, f"⚠ {len(sec)} possible prompt-injection / hidden-text finding(s)")

    # -- step 1b: understand the paper -------------------------------------
    _log(progress, "Extracting contributions…")
    contrib = primary.complete(system, prompts.contributions_prompt(paper, venue), schemas.CONTRIBUTIONS, "contributions")

    # -- step 3a: related work retrieval for novelty -----------------------
    related, rel_errors = [], []
    if cfg.novelty_search and any(c.lens == "novelty" for c in venue.criteria):
        _log(progress, "Searching arXiv / Semantic Scholar for related work…")
        related, rel_errors = find_related(contrib.get("search_queries", [])[:5], own_title=doc.title)
        _log(progress, f"  {len(related)} candidate papers" + (f" ({len(rel_errors)} search errors)" if rel_errors else ""))
    related_txt = "\n\n".join(r.to_prompt(i + 1) for i, r in enumerate(related))

    # -- steps 3-5: criterion agents × ensemble, each with reflection -------
    jobs = [(k, c) for k in range(cfg.ensemble) for c in venue.criteria]
    _log(progress, f"Running {len(jobs)} criterion reviews ({cfg.ensemble} reviewer(s) × {len(venue.criteria)} criteria, {cfg.reflections} reflection round(s))…")

    def one(k: int, c):
        be = backends[k % len(backends)]
        persona = PERSONAS[k % len(PERSONAS)]
        draft = be.complete(system, prompts.criterion_prompt(paper, venue, c, contrib, related_txt, persona), schemas.criterion_review(c.scale), f"criterion:{c.id}:r{k}")
        history = []
        for r in range(cfg.reflections):
            try:
                rev = be.complete(system, prompts.reflection_prompt(paper, venue, c, json.dumps(draft, ensure_ascii=False, indent=1), r + 1), schemas.reflection(c.scale), f"reflect:{c.id}:r{k}:{r + 1}")
            except BackendError as e:  # keep the draft rather than losing the whole review
                history.append({"error": str(e)[:300]})
                break
            history.append({"score_before": draft["score"], "score_after": rev["score"], "changes": rev.get("changes", "")})
            draft = {kk: rev[kk] for kk in ("score", "justification", "strengths", "weaknesses", "questions")}
        return {"reviewer": k, "backend": be.label, "persona": persona, "criterion": c.id, **evidence.verify_review(doc, draft), "reflection": history}

    reviews, failures = [], []
    with ThreadPoolExecutor(max_workers=cfg.workers) as ex:
        futs = {ex.submit(one, k, c): (k, c.id) for k, c in jobs}
        for i, f in enumerate(as_completed(futs), 1):
            k, cid = futs[f]
            try:
                reviews.append(f.result())
                _log(progress, f"  [{i}/{len(jobs)}] reviewer {k + 1} · {cid} done")
            except BackendError as e:
                failures.append({"reviewer": k, "criterion": cid, "error": str(e)})
                _log(progress, f"  [{i}/{len(jobs)}] reviewer {k + 1} · {cid} FAILED: {e}")
    if not reviews:
        raise BackendError("All criterion reviews failed; see trace.jsonl")

    # -- aggregate scores ---------------------------------------------------
    scores = {}
    for c in venue.criteria:
        vals = [r["score"] for r in reviews if r["criterion"] == c.id]
        if vals:
            scores[c.id] = {
                "name": c.name, "values": vals, "median": statistics.median(vals),
                "mean": round(statistics.mean(vals), 2),
                "stdev": round(statistics.pstdev(vals), 2), "scale": [c.scale.min, c.scale.max],
            }

    # -- step 4: keep grounded comments; number them for the meta-review ----
    items, by_id, unverified = [], {}, []
    s_n = w_n = 0
    for r in sorted(reviews, key=lambda x: (x["criterion"], x["reviewer"])):
        for p in r["strengths"]:
            if not p["verified"]:
                unverified.append({**p, "kind": "strength", "criterion": r["criterion"]})
                continue
            s_n += 1
            by_id[f"S{s_n}"] = {**p, "criterion": r["criterion"], "reviewer": r["reviewer"]}
            items.append(f"[S{s_n}] ({r['criterion']}) {p['point']}")
        for p in r["weaknesses"]:
            if not p["verified"]:
                unverified.append({**p, "kind": "weakness", "criterion": r["criterion"]})
                continue
            w_n += 1
            by_id[f"W{w_n}"] = {**p, "criterion": r["criterion"], "reviewer": r["reviewer"]}
            q = p["evidence"][0]["quote"] if p["evidence"] else ""
            items.append(f"[W{w_n}] ({r['criterion']}, {p['severity']}) {p['point']}\n    evidence: \"{q[:200]}\"\n    suggestion: {p['suggestion']}")
    all_points = [p for r in reviews for p in r["strengths"] + r["weaknesses"]]
    grounding = evidence.grounding_stats(all_points)
    _log(progress, f"Evidence grounding: {grounding['verified']}/{grounding['total']} comments have verbatim quotes found in the paper")

    # -- step 6: meta-review -------------------------------------------------
    _log(progress, "Writing area-chair meta-review…")
    table = "\n".join(f"- {v['name']}: values {v['values']} (median {v['median']}, scale {v['scale'][0]}-{v['scale'][1]})" for v in scores.values())
    questions = [q for r in reviews for q in r.get("questions", [])]
    items_txt = "\n".join(items) + ("\n\nQuestions raised:\n" + "\n".join(f"- {q}" for q in questions[:40]) if questions else "")
    meta = primary.complete(system, prompts.meta_prompt(paper, venue, contrib, table, items_txt, venue.checklist), schemas.meta_review(venue.overall, venue.confidence), "meta")
    meta["overall"] = _snap(meta["overall"], venue.overall.allowed())

    def attach(points: list[dict]) -> list[dict]:
        out = []
        for p in points:
            ev, crits = [], set()
            for sid in p.get("source_ids", []):
                src = by_id.get(sid.strip("[] "))
                if src:
                    crits.add(src["criterion"])
                    ev += [e for e in src.get("evidence", []) if e.get("verified")]
            seen, uniq = set(), []
            for e in ev:
                if e["quote"] not in seen:
                    seen.add(e["quote"])
                    uniq.append(e)
            out.append({**p, "criteria": sorted(crits), "evidence": uniq[:3], "support": len(p.get("source_ids", []))})
        return out

    meta["strengths"] = attach(meta["strengths"])
    meta["weaknesses"] = attach(meta["weaknesses"])

    # -- step 7: quality filter ---------------------------------------------
    audit_log = []
    if cfg.quality_filter:
        _log(progress, "Auditing review quality (vague / unsupported / misunderstanding)…")
        try:
            meta["weaknesses"], meta["questions_for_authors"], audit_log = quality.audit(primary, system, paper, meta["weaknesses"], meta["questions_for_authors"])
        except BackendError as e:
            failures.append({"step": "quality", "error": str(e)})

    # -- semantic module ------------------------------------------------------
    sem = None
    if cfg.semantic:
        _log(progress, "Semantic module: claim justification + human readability…")
        try:
            sem = run_semantic(doc, primary, system, paper)
        except BackendError as e:
            failures.append({"step": "semantic", "error": str(e)})
            sem = run_semantic(doc, None, system, paper)

    implied = _criteria_implied(scores, venue)
    usage, seen = {}, set()
    for b in backends:
        for inner in (getattr(b, "primary", None), getattr(b, "secondary", None)) if hasattr(b, "primary") else (b,):
            if id(inner) not in seen:
                seen.add(id(inner))
                usage[inner.label] = vars(inner.usage)
    _log(progress, f"Done in {time.time() - t0:.0f}s")
    return {
        "tool": "ReviewMyPaper",
        "output_language": lang,
        "paper": {"title": doc.title, "source": doc.source_path, "format": doc.source_format, "language": doc.language, "sections": doc.section_names()},
        "venue": {"id": venue.id, "name": venue.name, "overall_name": venue.overall_name, "overall_scale": [venue.overall.min, venue.overall.max], "overall_labels": venue.overall.labels, "accept_threshold": venue.accept_threshold},
        "config": vars(cfg) | {"backends": [b.label for b in backends]},
        "contributions": contrib,
        "related_work": to_dicts(related),
        "related_errors": rel_errors,
        "scores": scores,
        "criteria_implied_overall": implied,
        "meta": meta,
        "grounding": grounding,
        "unverified_comments": unverified,
        "quality_audit": audit_log,
        "semantic": sem,
        "security": security.to_dicts(sec),
        "reviews": reviews,
        "failures": failures,
        "usage": usage,
        "seconds": round(time.time() - t0, 1),
    }


def _snap(v: int, allowed: list[int]) -> int:
    return min(allowed, key=lambda a: (abs(a - v), -a))


def _criteria_implied(scores: dict, venue: Venue) -> int | None:
    """Map the mean normalized criterion median onto the overall scale (a sanity check on the AC)."""
    if not scores:
        return None
    norm = [(v["median"] - v["scale"][0]) / (v["scale"][1] - v["scale"][0]) for v in scores.values() if v["scale"][1] > v["scale"][0]]
    x = statistics.mean(norm)
    raw = venue.overall.min + x * (venue.overall.max - venue.overall.min)
    return _snap(round(raw), venue.overall.allowed())
