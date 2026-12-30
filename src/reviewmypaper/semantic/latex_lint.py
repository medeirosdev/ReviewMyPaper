"""Static checks on LaTeX sources: references, labels, citations, leftovers."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

from reviewmypaper.document import Document


@dataclass
class LintIssue:
    kind: str
    severity: str  # error | warning | info
    detail: str
    location: str = ""


def _line_index(files: list[str]) -> list[tuple[str, int, str]]:
    out = []
    root = Path(files[0]).parent if files else Path(".")
    for f in files:
        try:
            for i, line in enumerate(Path(f).read_text(errors="replace").splitlines(), 1):
                out.append((str(Path(f).relative_to(root)) if Path(f).is_relative_to(root) else f, i, line))
        except OSError:
            continue
    return out


def _where(index, pattern: str) -> str:
    rx = re.compile(pattern)
    for f, i, line in index:
        code = re.sub(r"(?<!\\)%.*", "", line)
        if rx.search(code):
            return f"{f}:{i}"
    return ""


def lint(doc: Document) -> list[LintIssue]:
    src = doc.raw_source
    if not src:
        return []
    idx = _line_index(doc.source_files)
    issues: list[LintIssue] = []

    labels = set(re.findall(r"\\label\{([^}]+)\}", src))
    refs: set[str] = set()
    for m in re.finditer(r"\\(?:ref|eqref|autoref|cref|Cref|pageref|nameref)\*?\{([^}]+)\}", src):
        refs.update(k.strip() for k in m.group(1).split(","))

    for r in sorted(refs - labels):
        issues.append(LintIssue("undefined_reference", "error", f"\\ref{{{r}}} points to a label that does not exist (renders as ??)", _where(idx, r"\\\w*ref\{[^}]*" + re.escape(r))))
    for lab in sorted(labels - refs):
        kind = lab.split(":")[0] if ":" in lab else ""
        if kind in {"fig", "tab", "tbl", "table", "figure", "alg", "algo"}:
            issues.append(LintIssue("float_never_referenced", "warning", f"{lab} is never referenced in the text: readers may never look at it", _where(idx, r"\\label\{" + re.escape(lab) + r"\}")))

    # floats without labels
    for m in re.finditer(r"\\begin\{(figure|table)\*?\}(.*?)\\end\{\1\*?\}", src, re.S):
        if "\\label" not in m.group(2):
            cap = re.search(r"\\caption\{([^}]{0,60})", m.group(2))
            issues.append(LintIssue("float_without_label", "warning", f"{m.group(1)} without \\label (cannot be referenced): {cap.group(1) if cap else ''}", ""))
        elif "\\caption" not in m.group(2):
            issues.append(LintIssue("float_without_caption", "warning", f"{m.group(1)} without \\caption", ""))

    # citations vs bibliography
    cited: set[str] = set()
    for m in re.finditer(r"\\(?:cite[a-z]*|parencite|autocite|textcite)\*?(?:\[[^\]]*\])*\{([^}]+)\}", src):
        cited.update(k.strip() for k in m.group(1).split(","))
    bib_keys = {r[1 : r.index("]")] for r in doc.references if r.startswith("[") and "]" in r}
    if bib_keys:
        for k in sorted(cited - bib_keys):
            issues.append(LintIssue("missing_bib_entry", "error", f"\\cite{{{k}}} has no bibliography entry", _where(idx, re.escape(k))))
    if not cited and not doc.references:
        issues.append(LintIssue("no_citations", "error", "The paper cites nothing", ""))

    # leftovers
    for pat, label in [
        (r"\\todo\b|\\TODO\b", "\\todo command left in the text"),
        (r"\b(TODO|FIXME|XXX|TBD)\b", "TODO/FIXME marker left in the text"),
        (r"\?\?", "literal ?? (broken reference) in the text"),
        (r"\\(hl|textcolor\{red\})\{", "highlighted / red text left in the source"),
    ]:
        for m in re.finditer(pat, src):
            ctx = src[max(0, m.start() - 40) : m.end() + 40].replace("\n", " ")
            issues.append(LintIssue("leftover", "warning", f"{label}: …{ctx}…", _where(idx, pat)))

    # duplicated words ("the the")
    plain = re.sub(r"\$[^$]*\$", " ", src)  # math is not prose
    plain = re.sub(r"\\(begin|end)\{[^}]*\}|\\[a-zA-Z]+\*?(\{[^}]*\})?|[{}$]", " ", plain)
    for m in re.finditer(r"\b(\w{2,})[ \t]+\1\b", plain, re.I):
        if not m.group(1).isdigit():
            issues.append(LintIssue("duplicated_word", "info", f'"{m.group(0)}"', _where(idx, r"(?i)\b" + re.escape(m.group(1)) + r"[ \t]+" + re.escape(m.group(1)) + r"\b")))

    # inconsistent reference style (Fig. vs Figure)
    if re.search(r"\bFig\.\s*~?\\ref", src) and re.search(r"\bFigure\s*~?\\ref", src):
        issues.append(LintIssue("inconsistent_style", "info", "Mixes 'Fig.' and 'Figure' when referencing figures", ""))
    if re.search(r"[^~]\\(ref|cite)\{", src):
        n = len(re.findall(r" \\(ref|cite)\{", src))
        if n:
            issues.append(LintIssue("no_nonbreaking_space", "info", f"{n} \\ref/\\cite preceded by a normal space (use ~ to avoid line breaks)", ""))
    return issues


def to_dicts(xs: list[LintIssue]) -> list[dict]:
    return [asdict(x) for x in xs]
