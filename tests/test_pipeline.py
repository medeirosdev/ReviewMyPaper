import json
from pathlib import Path

import pytest

from reviewmypaper.eval import metrics, perturb, recall
from reviewmypaper.ingest import load_document
from reviewmypaper.llm import make_backends
from reviewmypaper.llm.base import extract_json, validate
from reviewmypaper.pipeline.orchestrator import RunConfig, _snap, run_review
from reviewmypaper.pipeline.quality import heuristic_flags
from reviewmypaper.pipeline.revise import build_actions, run_revise
from reviewmypaper.report.markdown import render_review
from reviewmypaper.venues import list_venues, load_venue

TOY = Path(__file__).parent.parent / "examples" / "toy-paper"


@pytest.mark.parametrize("vid", [v for v, _ in list_venues()])
def test_all_venues_load(vid):
    v = load_venue(vid)
    assert v.criteria and v.overall.min < v.overall.max
    assert v.overall.min <= v.accept_threshold <= v.overall.max


def test_validate_and_extract():
    schema = {"type": "object", "properties": {"n": {"type": "integer", "minimum": 1, "maximum": 4}}, "required": ["n"]}
    assert validate({"n": 3}, schema) == []
    assert validate({"n": 9}, schema)
    assert validate({}, schema)
    assert extract_json('blah ```json\n{"n": 2}\n``` blah') == {"n": 2}


def test_snap_to_allowed_scale():
    assert _snap(7, [1, 3, 5, 6, 8, 10]) in (6, 8)
    assert _snap(4, [1, 3, 5, 6, 8, 10]) == 5


def test_heuristic_quality_flags():
    assert "vague" in heuristic_flags("The paper needs more experiments.", "")
    assert "novelty_claim_without_reference" in heuristic_flags("The method is not novel at all, it is incremental work.", "Cite things properly please.")
    assert heuristic_flags("The ablation in Table 3 removes the router but keeps the auxiliary loss, so the effect of routing is confounded.", "Add an ablation removing both the router and the loss.") == []


def test_full_review_with_mock(tmp_path):
    doc = load_document(TOY)
    venue = load_venue("neurips")
    backends = make_backends("mock", trace_path=tmp_path / "trace.jsonl")
    res = run_review(doc, venue, backends, RunConfig(ensemble=2, reflections=1, novelty_search=False))
    assert res["meta"]["overall"] in venue.overall.allowed()
    assert set(res["scores"]) == {c.id for c in venue.criteria}
    assert res["grounding"]["rate"] == 1.0
    assert res["semantic"]["scores"]["justification"] >= 0
    md = render_review(res)
    assert "## Weaknesses" in md and "Semantic analysis" in md
    assert (tmp_path / "trace.jsonl").exists()
    json.dumps(res)  # serializable
    assert build_actions(res, 10)


def test_revise_loop_with_mock_never_touches_original(tmp_path):
    before = {p: p.read_bytes() for p in TOY.rglob("*") if p.is_file()}
    be = make_backends("mock")
    summary = run_revise(TOY, load_venue("generic"), be, be[0], RunConfig(ensemble=1, reflections=0, novelty_search=False), tmp_path / "out", max_rounds=1)
    assert summary["history"][0]["round"] == 0
    assert (tmp_path / "out" / "work" / "main.tex").exists()
    assert (tmp_path / "out" / "summary.md").exists()
    after = {p: p.read_bytes() for p in TOY.rglob("*") if p.is_file()}
    assert before == after


def test_spearman():
    assert metrics.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert metrics.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert metrics.spearman([1, 1, 2], [1, 2, 3]) == pytest.approx(0.866, abs=1e-3)


def test_perturb_and_span_recall():
    doc = load_document(TOY)
    pdoc, inj = perturb.perturb(doc, seed=1)
    kinds = {i.kind for i in inj}
    assert {"overclaim", "contradiction", "unsupported_fact", "remove_citation"} <= kinds
    assert pdoc.full_text != doc.full_text
    over = next(i for i in inj if i.kind == "overclaim")
    fake_review = {"meta": {"weaknesses": [{"point": "overclaim", "suggestion": "", "evidence": [{"quote": over.perturbed[:60]}]}]}, "semantic": None}
    sc = recall.score(fake_review, perturb.manifest(inj))
    assert sc["details"][over.id]["detected"] is True
    assert 0 < sc["recall"] < 1


def test_render_drops_weakness_and_records_correction(tmp_path):
    from reviewmypaper.cli import main

    res = run_review(load_document(TOY), load_venue("generic"), make_backends("mock"), RunConfig(ensemble=1, reflections=0, novelty_search=False))
    p = tmp_path / "review.json"
    p.write_text(json.dumps(res))
    n = len(res["meta"]["weaknesses"])
    assert main(["render", str(p), "--drop-weakness", "1", "--reason", "verified wrong"]) == 0
    out = json.loads(p.read_text())
    assert len(out["meta"]["weaknesses"]) == n - 1
    assert "verified wrong" in out["corrections"][0]["note"]
    md = (tmp_path / "review.md").read_text()
    assert "Corrections after verification" in md
    assert not any(ord(c) > 0x2600 and ord(c) < 0x1FAFF for c in md)  # no emoji


def test_quota_fallback_and_resume(tmp_path):
    from reviewmypaper.llm import QuotaError, load_resume_cache, with_fallback
    from reviewmypaper.llm.base import BackendError
    from reviewmypaper.llm.mock import MockBackend

    class QuotaAfter(MockBackend):
        """Answers n calls, then reports an exhausted quota like agy does."""

        def __init__(self, n, **kw):
            self.left = n
            super().__init__(**kw)

        def _run(self, system, prompt, schema):
            if self.left <= 0:
                raise BackendError("agy ERROR: Individual quota reached. Resets in 1h45m.")
            self.left -= 1
            return super()._run(system, prompt, schema)

    trace = tmp_path / "trace.jsonl"
    flaky = QuotaAfter(3, trace_path=trace)
    with pytest.raises(QuotaError):  # no fallback: quota is not retried, the run stops
        run_review(load_document(TOY), load_venue("generic"), [flaky], RunConfig(ensemble=1, reflections=1, novelty_search=False, workers=1))
    assert flaky.usage.calls == 4  # 3 successes + 1 quota failure, no pointless retries

    cache = load_resume_cache(trace)
    assert len(cache) == 3
    fb = MockBackend(trace_path=trace)
    bs = with_fallback([QuotaAfter(0, trace_path=trace)], fb)
    for b in (bs[0], bs[0].primary, fb):
        b.cache = cache
    res = run_review(load_document(TOY), load_venue("generic"), bs, RunConfig(ensemble=1, reflections=1, novelty_search=False, workers=1))
    assert res["meta"]["overall"] is not None
    assert bs[0].exhausted
    assert bs[0].primary.usage.by_label.get("cached") == 3  # the 3 earlier successes were reused
