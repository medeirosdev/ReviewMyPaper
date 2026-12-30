"""Grounding check: every quoted piece of evidence must exist in the paper.

Comments whose quotes cannot be found are flagged as unverified (likely
hallucinated or paraphrased) and kept out of the meta-review.
"""

from __future__ import annotations

from reviewmypaper.document import Document, find_quote
from reviewmypaper.ingest.locate import locate


def verify_point(doc: Document, point: dict) -> dict:
    ev_out = []
    for ev in point.get("evidence", []):
        m = find_quote(doc, ev.get("quote", ""))
        loc = locate(ev["quote"], doc.source_files) if (m.found and doc.source_files) else ""
        ev_out.append({**ev, "verified": m.found, "match": round(m.score, 3), "section": m.section or ev.get("section", ""), "location": loc})
    return {**point, "evidence": ev_out, "verified": any(e["verified"] for e in ev_out)}


def verify_review(doc: Document, review: dict) -> dict:
    return {
        **review,
        "strengths": [verify_point(doc, p) for p in review.get("strengths", [])],
        "weaknesses": [verify_point(doc, p) for p in review.get("weaknesses", [])],
    }


def grounding_stats(points: list[dict]) -> dict:
    total = len(points)
    ok = sum(1 for p in points if p.get("verified"))
    return {"total": total, "verified": ok, "rate": round(ok / total, 3) if total else 1.0}
