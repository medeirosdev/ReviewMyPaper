from pathlib import Path

from reviewmypaper.ingest import load_document
from reviewmypaper.semantic import latex_lint, readability, run_semantic

TOY = Path(__file__).parent.parent / "examples" / "toy-paper"


def test_lint_finds_planted_problems():
    issues = latex_lint.lint(load_document(TOY))
    kinds = {(i.kind, i.detail.split()[0]) for i in issues}
    assert ("undefined_reference", "\\ref{sec:theory}") in kinds
    assert ("undefined_reference", "\\ref{tab:ablation}") in kinds
    assert any(i.kind == "float_never_referenced" and "fig:entropy" in i.detail for i in issues)
    assert any(i.kind == "leftover" for i in issues)
    locs = {i.location for i in issues if i.kind == "undefined_reference"}
    assert "sections/intro.tex:13" in locs


def test_readability_flags_unsupported_strong_claims():
    r = readability.analyze(load_document(TOY))
    texts = " ".join(f.text for f in r.unsupported_strong_claims)
    assert "first adapter method" in texts
    assert "always" in texts
    assert "well known" in texts
    assert 0 < r.flesch < 100
    assert any(f.detail.startswith("MoE") for f in r.acronyms_undefined)


def test_portuguese_flesch_uses_martins_formula():
    from reviewmypaper.document import Document, Section

    d = Document(sections=[Section("Introdução", "O gato subiu no telhado. A casa é azul.")], language="pt")
    r = readability.analyze(d)
    assert r.language == "pt" and r.flesch > 80


def test_offline_semantic_has_no_llm_keys():
    sem = run_semantic(load_document(TOY), None, "", "")
    assert set(sem) == {"readability", "latex_lint"}
