"""Command-line interface: ``rmp review | semantic | revise | ingest | venues | doctor | eval``."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from reviewmypaper import __version__
from reviewmypaper.ingest import IngestError, load_document
from reviewmypaper.llm import BackendError, make_backends
from reviewmypaper.pipeline.orchestrator import RunConfig, run_review
from reviewmypaper.report.markdown import render_review, render_semantic
from reviewmypaper.venues import list_venues, load_venue


def _err(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _progress(msg: str) -> None:
    _err(f"[rmp] {msg}")


def _out_dir(args, stem: str, tag: str) -> Path:
    if args.out:
        p = Path(args.out)
    else:
        p = Path("reviews") / f"{stem}-{tag}-{time.strftime('%Y%m%d-%H%M%S')}"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _add_backend_args(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("LLM backend")
    g.add_argument("--backend", "-b", default="claude", choices=["claude", "antigravity", "both", "mock"],
                   help="CLI used for the LLM calls; 'both' alternates ensemble members between Claude and Antigravity (default: claude)")
    g.add_argument("--claude-model", default=None, help="model for the Claude CLI (e.g. claude-opus-5-5, claude-sonnet-5-6)")
    g.add_argument("--agy-model", default=None, help="model for the Antigravity CLI (see `agy models`)")
    g.add_argument("--effort", default=None, help="reasoning effort passed to the CLI (low|medium|high|xhigh|max)")
    g.add_argument("--timeout", type=int, default=1200, help="seconds per CLI call (default 1200)")
    g.add_argument("--fallback", default=None, choices=["claude", "antigravity"],
                   help="switch to this CLI for the rest of the run if the main one hits its quota")


def _add_review_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--venue", "-v", default="generic", help="venue profile id or YAML path (see `rmp venues`)")
    p.add_argument("--ensemble", "-k", type=int, default=2, help="independent reviewers per criterion (default 2)")
    p.add_argument("--reflections", "-r", type=int, default=1, help="self-reflection rounds per criterion review (default 1)")
    p.add_argument("--workers", "-j", type=int, default=4, help="parallel CLI calls (default 4)")
    p.add_argument("--fast", action="store_true", help="1 reviewer, 0 reflections, no quality filter (cheap smoke test)")
    p.add_argument("--thorough", action="store_true", help="3 reviewers, 2 reflection rounds")
    p.add_argument("--no-novelty-search", action="store_true", help="skip arXiv / Semantic Scholar retrieval")
    p.add_argument("--no-semantic", action="store_true", help="skip the semantic module")
    p.add_argument("--no-quality-filter", action="store_true", help="skip the review-quality auditor")
    p.add_argument("--lang", default="auto", choices=["auto", "en", "pt"], help="language of the review text (default: paper's language)")
    p.add_argument("--grobid-url", default=None, help="GROBID server for PDF input, e.g. http://localhost:8070")
    p.add_argument("--max-chars", type=int, default=400_000, help="truncate the paper text sent to the model")


def _cfg(args) -> RunConfig:
    cfg = RunConfig(
        ensemble=args.ensemble, reflections=args.reflections, workers=args.workers,
        novelty_search=not args.no_novelty_search, quality_filter=not args.no_quality_filter,
        semantic=not args.no_semantic, lang=args.lang, max_paper_chars=args.max_chars,
    )
    if args.fast:
        cfg.ensemble, cfg.reflections, cfg.quality_filter = 1, 0, False
    if args.thorough:
        cfg.ensemble, cfg.reflections = 3, 2
    return cfg


def _backends(args, trace: Path | None):
    from reviewmypaper.llm import load_resume_cache, with_fallback

    bs = make_backends(args.backend, args.claude_model, args.agy_model, args.effort, args.timeout, trace)
    fb = None
    if getattr(args, "fallback", None) and args.fallback != args.backend:
        fb = make_backends(args.fallback, args.claude_model, args.agy_model, args.effort, args.timeout, trace)[0]
    bs = with_fallback(bs, fb)
    if getattr(args, "resume", False) and trace is not None:
        cache = load_resume_cache(trace)
        for b in bs + ([fb] if fb else []):
            b.cache = cache
            for inner in (getattr(b, "primary", None), getattr(b, "secondary", None)):
                if inner is not None:
                    inner.cache = cache
        _progress(f"Resuming: {len(cache)} successful call(s) reused from {trace}")
    return bs


# ---------------------------------------------------------------- commands
def cmd_review(args) -> int:
    venue = load_venue(args.venue)
    doc = load_document(args.input, args.grobid_url)
    out = _out_dir(args, Path(args.input).stem, venue.id)
    backends = _backends(args, out / "trace.jsonl")
    _progress(f"Paper: {doc.title or args.input} ({doc.source_format}, {len(doc.sections)} sections, lang={doc.language})")
    _progress(f"Venue: {venue.name} · backend(s): {', '.join(b.label for b in backends)} · output: {out}")
    res = run_review(doc, venue, backends, _cfg(args), progress=_progress)
    (out / "review.json").write_text(json.dumps(res, ensure_ascii=False, indent=2))
    md = render_review(res)
    (out / "review.md").write_text(md)
    if not args.quiet:
        print(md)
    _progress(f"Saved {out / 'review.md'} and review.json")
    return 0


def cmd_semantic(args) -> int:
    from reviewmypaper.pipeline import prompts
    from reviewmypaper.semantic import run_semantic

    doc = load_document(args.input, args.grobid_url)
    out = _out_dir(args, Path(args.input).stem, "semantic")
    backend = None if args.offline else _backends(args, out / "trace.jsonl")[0]
    lang = doc.language if args.lang == "auto" else args.lang
    system = prompts.SYSTEM.format(language=prompts.LANG_NAMES.get(lang, lang))
    _progress(f"Semantic analysis of {doc.title or args.input} ({'offline metrics only' if backend is None else backend.label})")
    sem = run_semantic(doc, backend, system, doc.to_prompt_text(args.max_chars))
    (out / "semantic.json").write_text(json.dumps(sem, ensure_ascii=False, indent=2))
    md = render_semantic(sem, lang)
    (out / "semantic.md").write_text(md)
    if not args.quiet:
        print(md)
    _progress(f"Saved {out / 'semantic.md'}")
    return 0


def cmd_revise(args) -> int:
    from reviewmypaper.llm import make_backends as mk
    from reviewmypaper.pipeline.revise import run_revise

    venue = load_venue(args.venue)
    src = Path(args.input).expanduser().resolve()
    out = _out_dir(args, src.stem, f"revise-{venue.id}")
    backends = _backends(args, None)
    editor_spec = args.editor or ("claude" if args.backend in ("both", "claude") else args.backend)
    editor = mk(editor_spec, args.claude_model, args.agy_model, args.effort, args.timeout, None)[0]
    _progress(f"Revise loop · venue {venue.name} · reviewers: {', '.join(b.label for b in backends)} · editor: {editor.label}")
    _progress(f"Original stays untouched; working copy: {out / 'work'}")
    summary = run_revise(
        src, venue, backends, editor, _cfg(args), out,
        max_rounds=args.rounds, target=args.target, max_actions=args.max_actions,
        compile_check=args.compile, grobid_url=args.grobid_url, progress=_progress,
    )
    print((out / "summary.md").read_text())
    _progress(f"Done. {len(summary['todos'])} RMP-TODO left. See {out / 'summary.md'}")
    return 0


def cmd_render(args) -> int:
    """Re-render review.md from review.json, optionally removing comments proven wrong."""
    src = Path(args.review_json)
    res = json.loads(src.read_text())
    if args.drop_weakness:
        drop = sorted(set(args.drop_weakness), reverse=True)
        ws = res["meta"]["weaknesses"]
        for n in drop:
            if not 1 <= n <= len(ws):
                raise ValueError(f"--drop-weakness {n}: the review has {len(ws)} weaknesses")
        for n in drop:
            w = ws.pop(n - 1)
            res.setdefault("corrections", []).append({
                "kind": "dropped_weakness",
                "note": f"Weakness \"{w['point'][:90]}…\" was removed after verification: {args.reason or 'shown to be incorrect'}.",
                "removed": w["point"],
            })
        src.write_text(json.dumps(res, ensure_ascii=False, indent=2))
        _progress(f"Removed {len(drop)} weakness(es); corrections recorded in {src}")
    out = Path(args.out) if args.out else src.with_suffix(".md")
    out.write_text(render_review(res))
    _progress(f"Wrote {out}")
    return 0


def cmd_ingest(args) -> int:
    doc = load_document(args.input, args.grobid_url)
    if args.json:
        print(json.dumps(doc.to_dict(), ensure_ascii=False, indent=2))
        return 0
    print(f"Title:    {doc.title}\nFormat:   {doc.source_format}\nLanguage: {doc.language}")
    if doc.source_files:
        print(f"Files:    {len(doc.source_files)} .tex")
    print(f"Abstract: {len(doc.abstract.split())} words\nSections:")
    for s in doc.sections:
        print(f"  {'  ' * (s.level - 1)}- {s.title} ({s.word_count} words)")
    print(f"References: {len(doc.references)}")
    from reviewmypaper.ingest.security import scan

    for f in scan(doc):
        print(f"⚠ {f.kind}: {f.detail} — {f.excerpt[:120]}")
    return 0


def cmd_venues(args) -> int:
    for vid, name in list_venues():
        print(f"{vid:10s} {name}")
    print("\nCustom profile: copy a YAML from src/reviewmypaper/venues/data/ and pass its path to --venue.")
    return 0


def cmd_doctor(args) -> int:
    import shutil

    from reviewmypaper.llm.antigravity_cli import AntigravityCLI
    from reviewmypaper.llm.claude_cli import ClaudeCLI

    ok = True
    for cls in (ClaudeCLI, AntigravityCLI):
        b = cls()
        try:
            print(f"✔ {b.name:12s} {b.check()}")
        except BackendError as e:
            print(f"✘ {b.name:12s} {e}")
            ok = False
        if args.live:
            try:
                r = b.complete("Answer with JSON.", "Return ok=true.", {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}, "doctor")
                print(f"  live call: {r}")
            except BackendError as e:
                print(f"  live call failed: {e}")
                ok = False
    for tool in ("pdftotext", "latexmk", "git"):
        print(f"{'✔' if shutil.which(tool) else '·'} {tool:12s} {'found' if shutil.which(tool) else 'not found (optional)' if tool != 'git' else 'NOT FOUND (needed by revise)'}")
    try:
        import fitz  # noqa: F401

        print("✔ pymupdf      found")
    except ImportError:
        print("· pymupdf      not installed (optional: pip install 'reviewmypaper[pdf]')")
    return 0 if ok else 1


def cmd_eval(args) -> int:
    from reviewmypaper.eval import metrics, openreview, perturb, recall

    if args.eval_cmd == "fetch":
        rows = openreview.fetch(args.venue_id, Path(args.out), n=args.n, rating_field=args.rating_field, offset=args.offset)
        print(f"Fetched {len(rows)} papers with ratings into {args.out}")
        return 0

    if args.eval_cmd == "spearman":
        data = Path(args.data)
        rows = [json.loads(l) for l in (data / "labels.jsonl").read_text().splitlines() if l.strip()]
        venue = load_venue(args.venue)
        cfg = _cfg(args)
        preds, humans = [], []
        for r in rows[: args.limit or None]:
            cache = data / f"{r['id']}.review.json"
            if cache.exists():
                res = json.loads(cache.read_text())
            else:
                _progress(f"Reviewing {r['title'][:70]}…")
                try:
                    doc = load_document(r["pdf"], args.grobid_url)
                    res = run_review(doc, venue, _backends(args, data / "trace.jsonl"), cfg, progress=None)
                except (BackendError, IngestError) as e:
                    _progress(f"  skipped: {e}")
                    continue
                cache.write_text(json.dumps(res, ensure_ascii=False))
            preds.append(res["meta"]["overall"])
            humans.append(r["mean_rating"])
        rho = metrics.spearman(preds, humans)
        acc = metrics.decision_accuracy(preds, humans, venue.accept_threshold, args.human_threshold or venue.accept_threshold)
        print(json.dumps({"n": len(preds), "spearman": round(rho, 3), "decision_accuracy": round(acc, 3)}, indent=2))
        return 0

    if args.eval_cmd == "recall":
        venue = load_venue(args.venue)
        doc = load_document(args.input, args.grobid_url)
        kinds = args.kinds.split(",") if args.kinds else None
        pdoc, injected = perturb.perturb(doc, kinds, seed=args.seed)
        pdoc.source_files, pdoc.raw_source = [], ""
        out = _out_dir(args, Path(args.input).stem, "recall")
        (out / "manifest.json").write_text(json.dumps(perturb.manifest(injected), ensure_ascii=False, indent=2))
        _progress(f"Injected {len(injected)} errors: {', '.join(i.kind for i in injected)}")
        backends = _backends(args, out / "trace.jsonl")
        res = run_review(pdoc, venue, backends, _cfg(args), progress=_progress)
        (out / "review.json").write_text(json.dumps(res, ensure_ascii=False, indent=2))
        sc = recall.score(res, perturb.manifest(injected), judge=backends[0])
        (out / "recall.json").write_text(json.dumps(sc, ensure_ascii=False, indent=2))
        print(json.dumps({k: sc[k] for k in ("recall", "by_kind")}, indent=2))
        return 0
    return 2


# ------------------------------------------------------------------ parser
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="rmp", description="ReviewMyPaper: multi-agent pre-submission reviewer (Claude Code CLI / Antigravity CLI).")
    p.add_argument("--version", action="version", version=f"reviewmypaper {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, review=True):
        sp.add_argument("input", help="main .tex, LaTeX project folder, Overleaf .zip, or .pdf")
        sp.add_argument("--out", "-o", default=None, help="output directory (default: reviews/<name>-<venue>-<time>)")
        sp.add_argument("--quiet", "-q", action="store_true", help="do not print the report to stdout")
        sp.add_argument("--resume", action="store_true", help="reuse successful calls from <out>/trace.jsonl of an interrupted run (same --out)")
        _add_backend_args(sp)
        if review:
            _add_review_args(sp)

    sp = sub.add_parser("review", help="full multi-agent review (steps 1-7 + semantic module)")
    common(sp)
    sp.set_defaults(func=cmd_review)

    sp = sub.add_parser("semantic", help="only the semantic module: claim justification + human readability")
    common(sp, review=False)
    sp.add_argument("--offline", action="store_true", help="deterministic metrics and LaTeX lint only (no LLM)")
    sp.add_argument("--lang", default="auto", choices=["auto", "en", "pt"])
    sp.add_argument("--grobid-url", default=None)
    sp.add_argument("--max-chars", type=int, default=400_000)
    sp.set_defaults(func=cmd_semantic)

    sp = sub.add_parser("revise", help="review → fix → re-review loop on a copy of your LaTeX project")
    common(sp)
    sp.add_argument("--editor", choices=["claude", "antigravity"], default=None, help="CLI that edits the .tex (default: claude, or the single backend chosen)")
    sp.add_argument("--rounds", type=int, default=3, help="max act rounds (default 3)")
    sp.add_argument("--target", type=float, default=None, help="stop when overall ≥ target and no major weakness (default: venue acceptance threshold)")
    sp.add_argument("--max-actions", type=int, default=15, help="max edit actions per round (default 15)")
    sp.add_argument("--compile", action="store_true", help="check that the LaTeX still compiles after each round (needs latexmk)")
    sp.set_defaults(func=cmd_revise)

    sp = sub.add_parser("render", help="re-render review.md from review.json (optionally dropping wrong comments)")
    sp.add_argument("review_json")
    sp.add_argument("--drop-weakness", type=int, action="append", default=[], metavar="N", help="remove weakness number N (repeatable)")
    sp.add_argument("--reason", default="", help="why the weakness was removed (recorded in the report)")
    sp.add_argument("--out", "-o", default=None, help="output .md (default: next to the JSON)")
    sp.set_defaults(func=cmd_render)

    sp = sub.add_parser("ingest", help="show how the paper was parsed (debug)")
    sp.add_argument("input")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--grobid-url", default=None)
    sp.set_defaults(func=cmd_ingest)

    sp = sub.add_parser("venues", help="list built-in venue profiles")
    sp.set_defaults(func=cmd_venues)

    sp = sub.add_parser("doctor", help="check that the CLIs and optional tools are available")
    sp.add_argument("--live", action="store_true", help="also make one tiny live call per CLI")
    sp.set_defaults(func=cmd_doctor)

    ev = sub.add_parser("eval", help="calibrate the reviewer: OpenReview correlation and injected-error recall")
    evs = ev.add_subparsers(dest="eval_cmd", required=True)
    f = evs.add_parser("fetch", help="download OpenReview submissions + human ratings")
    f.add_argument("venue_id", help="e.g. ICLR.cc/2025/Conference")
    f.add_argument("--out", "-o", required=True)
    f.add_argument("--n", type=int, default=20)
    f.add_argument("--offset", type=int, default=0)
    f.add_argument("--rating-field", default="rating")
    s = evs.add_parser("spearman", help="review fetched papers and correlate with human ratings")
    s.add_argument("data", help="directory created by `rmp eval fetch`")
    s.add_argument("--limit", type=int, default=0)
    s.add_argument("--human-threshold", type=float, default=None)
    s.add_argument("--out", default=None)
    _add_backend_args(s)
    _add_review_args(s)
    r = evs.add_parser("recall", help="inject known errors into a paper and measure how many the review finds")
    common(r)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--kinds", default=None, help="comma list: number_swap,overclaim,contradiction,unsupported_fact,remove_citation,remove_detail")
    ev.set_defaults(func=cmd_eval)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (IngestError, BackendError, ValueError, RuntimeError) as e:
        _err(f"rmp: error: {e}")
        return 1
    except KeyboardInterrupt:
        _err("rmp: interrupted")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
