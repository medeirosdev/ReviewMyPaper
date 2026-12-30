"""Semantic module: is everything justified, and can a human read it?

Combines deterministic signals (readability metrics, LaTeX lint, strong claims
without citation/figure/table support) with two LLM audits: a claim-by-claim
justification check and a coherence/readability review.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from reviewmypaper.document import Document, find_quote
from reviewmypaper.ingest.locate import locate
from reviewmypaper.llm.base import Backend
from reviewmypaper.pipeline import prompts, schemas
from reviewmypaper.semantic import latex_lint, readability


def _ground(doc: Document, item: dict) -> dict:
    q = item.get("quote", "")
    m = find_quote(doc, q)
    loc = locate(q, doc.source_files) if (m.found and doc.source_files) else ""
    return {**item, "verified": m.found, "location": loc}


def run_semantic(doc: Document, backend: Backend | None, system: str, paper_text: str) -> dict:
    read = readability.analyze(doc)
    lint = latex_lint.lint(doc)
    out: dict = {"readability": read.to_dict(), "latex_lint": latex_lint.to_dicts(lint)}
    if backend is None:
        return out

    lint_hint = "\n".join(
        [f"- [{i.kind}] {i.detail}" for i in lint[:25]]
        + [f"- [strong claim w/o support] {f.text}" for f in read.unsupported_strong_claims[:15]]
        + [f"- [acronym] {f.detail}: {f.text}" for f in read.acronyms_undefined[:10]]
    ) or "- (none)"
    with ThreadPoolExecutor(max_workers=2) as ex:
        fc = ex.submit(backend.complete, system, prompts.claims_prompt(paper_text), schemas.CLAIMS, "semantic:claims")
        fh = ex.submit(backend.complete, system, prompts.coherence_prompt(paper_text, lint_hint), schemas.COHERENCE, "semantic:coherence")
        claims, coh = fc.result(), fh.result()

    cl = [_ground(doc, c) for c in claims.get("claims", [])]
    counts = {k: sum(1 for c in cl if c["status"] == k) for k in ("justified", "weak", "unjustified", "overclaim")}
    total = len(cl) or 1
    for key in ("promises_not_delivered", "logical_gaps", "undefined_terms", "hard_passages"):
        coh[key] = [_ground(doc, x) for x in coh.get(key, [])]

    errors = sum(1 for i in lint if i.severity == "error")
    out.update(
        {
            "claims": cl,
            "claim_counts": counts,
            "justification_rate": round(counts["justified"] / total, 3),
            "coherence": coh,
            "scores": {
                "justification": round(100 * counts["justified"] / total),
                "human_readability": _readability_score(read, coh["readability"], errors),
            },
        }
    )
    return out


def _readability_score(r: readability.ReadabilityReport, llm_1to5: int, lint_errors: int) -> int:
    """0-100 composite: LLM judgement (60%), sentence length (20%), lint errors (20%)."""
    llm = (llm_1to5 - 1) / 4
    asl = 1.0 if r.avg_sentence_words <= 22 else max(0.0, 1 - (r.avg_sentence_words - 22) / 20)
    lint = max(0.0, 1 - lint_errors / 10)
    return round(100 * (0.6 * llm + 0.2 * asl + 0.2 * lint))
