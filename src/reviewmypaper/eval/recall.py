"""Score a review against the manifest of injected errors."""

from __future__ import annotations

from reviewmypaper.document import normalize
from reviewmypaper.llm.base import Backend
from reviewmypaper.pipeline import prompts, schemas


def _comments(review: dict) -> list[tuple[str, str, list[str]]]:
    out = []
    for i, w in enumerate(review["meta"]["weaknesses"], 1):
        out.append((f"W{i}", w["point"] + " " + w.get("suggestion", ""), [e["quote"] for e in w.get("evidence", [])]))
    for i, c in enumerate((review.get("semantic") or {}).get("claims", []), 1):
        if c["status"] != "justified":
            out.append((f"C{i}", f"[{c['status']}] {c['claim']} — {c['suggestion']}", [c["quote"]]))
    return out


def span_overlap(injected: dict, comments) -> list[str]:
    """Cheap signal: a comment quotes text from the perturbed span."""
    target = normalize(injected["perturbed"] or injected["original"])
    hits = []
    for cid, _, quotes in comments:
        for q in quotes:
            nq = normalize(q)
            if len(nq) > 15 and (nq in target or (len(target) > 15 and target in nq)):
                hits.append(cid)
                break
    return hits


def score(review: dict, manifest: list[dict], judge: Backend | None = None) -> dict:
    comments = _comments(review)
    results = {m["id"]: {"kind": m["kind"], "span_hits": span_overlap(m, comments)} for m in manifest}
    if judge is not None and manifest:
        errs = "\n".join(f"[{m['id']}] ({m['kind']}, section {m['section']}) {m['description']}\n    text: \"{(m['perturbed'] or m['original'])[:300]}\"" for m in manifest)
        coms = "\n".join(f"[{cid}] {txt}" for cid, txt, _ in comments)
        sysmsg = "You are a strict evaluator of review quality. Answer with JSON only."
        res = judge.complete(sysmsg, prompts.detection_prompt(errs, coms), schemas.DETECTION, "eval:detect")
        for r in res["results"]:
            if r["error_id"] in results:
                results[r["error_id"]].update({"judge": r["detected"], "judge_ids": r["matching_comment_ids"], "rationale": r["rationale"]})
    for r in results.values():
        r["detected"] = bool(r.get("judge")) if "judge" in r else bool(r["span_hits"])
    n = len(results)
    by_kind: dict[str, list[bool]] = {}
    for r in results.values():
        by_kind.setdefault(r["kind"], []).append(r["detected"])
    return {
        "recall": round(sum(r["detected"] for r in results.values()) / n, 3) if n else None,
        "by_kind": {k: round(sum(v) / len(v), 3) for k, v in by_kind.items()},
        "details": results,
    }
