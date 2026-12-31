"""LaTeX ingestion: resolves \\input/\\include, extracts title/abstract/sections/bib."""

from __future__ import annotations

import re
from pathlib import Path

from reviewmypaper.document import Document, Section

_SECTION = re.compile(r"\\(section|subsection|subsubsection|paragraph)\*?\s*(?:\[[^\]]*\])?\s*\{")
_LEVEL = {"section": 1, "subsection": 2, "subsubsection": 3, "paragraph": 4}


def _strip_comments(src: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", src)


def _read_braced(src: str, start: int) -> tuple[str, int]:
    """Return the content of the {...} group whose '{' is at src[start-1]."""
    depth, i = 1, start
    while i < len(src) and depth:
        if src[i] == "\\":
            i += 2
            continue
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
        i += 1
    return src[start : i - 1], i


def _resolve_inputs(src: str, base: Path, depth: int = 0, seen: list[str] | None = None) -> str:
    if depth > 8:
        return src
    seen = seen if seen is not None else []

    def repl(m: re.Match) -> str:
        name = m.group(2).strip()
        p = base / name
        if not p.suffix:
            p = p.with_suffix(".tex")
        if p.exists():
            seen.append(str(p.resolve()))
            return _resolve_inputs(_strip_comments(p.read_text(errors="replace")), base, depth + 1, seen)
        return ""

    return re.sub(r"\\(input|include|subfile)\{([^}]+)\}", repl, src)


def _find_command_arg(src: str, cmd: str) -> str:
    m = re.search(r"\\" + cmd + r"\*?\s*(?:\[[^\]]*\])?\s*\{", src)
    if not m:
        return ""
    content, _ = _read_braced(src, m.end())
    return content


GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}


def _texorpdf(s: str) -> str:
    """\\texorpdfstring{TeX}{plain} -> TeX (keeping both duplicated headings)."""
    out, i = [], 0
    while True:
        j = s.find("\\texorpdfstring{", i)
        if j < 0:
            return "".join(out) + s[i:]
        first, k = _read_braced(s, j + len("\\texorpdfstring{"))
        if k < len(s) and s[k] == "{":
            _, k = _read_braced(s, k + 1)
        out += [s[i:j], first]
        i = k


_KEEP_ARG = ("textbf", "textit", "emph", "underline", "texttt", "textsc", "mbox", "text", "hl")


def latex_to_text(s: str) -> str:
    """Lossy LaTeX -> readable text; keeps citations/refs as markers reviewers can see."""
    s = re.sub(r"\\begin\{(figure|table|algorithm)\*?\}.*?\\end\{\1\*?\}", lambda m: _float_caption(m.group(0), m.group(1)), s, flags=re.S)
    s = re.sub(r"\\begin\{(equation|align|gather|multline)\*?\}(.*?)\\end\{\1\*?\}", r" $\2$ ", s, flags=re.S)
    s = _texorpdf(s)
    s = re.sub(r"\\(" + "|".join(GREEK) + r")(?![a-zA-Z])", lambda m: GREEK[m.group(1)], s)
    s = re.sub(r"\\(text|mathrm|mathit|mathbf|mathcal|operatorname|textrm|textsf)\{([^{}]*)\}", r"\2", s)
    s = re.sub(r"\\(cite[tp]?|citep|citet|citeauthor|autocite|parencite)\*?(\[[^\]]*\])*\{([^}]*)\}", r"[cite:\3]", s)
    s = re.sub(r"\\(eqref|autoref|cref|Cref|ref)\{([^}]*)\}", r"[ref:\2]", s)
    s = re.sub(r"\\label\{[^}]*\}", "", s)
    s = re.sub(r"\\(bibliographystyle|bibliography|addbibresource|usepackage|documentclass|includegraphics|graphicspath)(\[[^\]]*\])?\{[^}]*\}", "", s)
    s = re.sub(r"\\([%&_#$])", r"\1", s)
    s = re.sub(r"\\url\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\footnote\{", " (footnote: ", s)
    for c in _KEEP_ARG:
        s = re.sub(r"\\" + c + r"\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\item\s*", "\n- ", s)
    s = re.sub(r"\\(begin|end)\{[^}]*\}(\[[^\]]*\])?", "\n", s)
    s = re.sub(r"\\(vspace|hspace|vskip|hskip)\*?\{[^}]*\}", "", s)
    s = re.sub(r"\\[a-zA-Z@]+\*?(\[[^\]]*\])?", "", s)  # drop remaining commands, keep their args
    s = s.replace("~", " ").replace("\\\\", "\n").replace("{", "").replace("}", "")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n\s*(\n\s*)+", "\n\n", s)
    return s.strip()


def _float_caption(block: str, kind: str) -> str:
    cap = _find_command_arg(block, "caption")
    lab = re.search(r"\\label\{([^}]*)\}", block)
    tag = f"[{kind.capitalize()}{' ' + lab.group(1) if lab else ''}]"
    body = ""
    if kind == "table":
        tab = re.search(r"\\begin\{tabular\*?\}(.*?)\\end\{tabular\*?\}", block, re.S)
        if tab:
            rows = re.sub(r"\\(hline|toprule|midrule|bottomrule|cline\{[^}]*\})", "", tab.group(1))
            rows = re.sub(r"^\{[^}]*\}", "", rows.strip())
            body = "\n" + "\n".join(
                " | ".join(c.strip() for c in r.split("&")) for r in rows.split("\\\\") if r.strip()
            )
    return f"\n{tag} {cap}{body}\n"


def _parse_bib(path: Path) -> list[str]:
    refs = []
    src = path.read_text(errors="replace")
    for m in re.finditer(r"@\w+\s*\{\s*([^,]+),(.*?)\n\}", src, re.S):
        fields = dict(
            (k.lower(), re.sub(r"[{}\s]+", " ", v).strip())
            for k, v in re.findall(r"(\w+)\s*=\s*[{\"](.*?)[}\"]\s*,?\s*\n", m.group(2) + "\n", re.S)
        )
        refs.append(
            f"[{m.group(1).strip()}] {fields.get('author', '')} ({fields.get('year', '')}). {fields.get('title', '')}".strip()
        )
    return refs


def load_latex(path: Path) -> Document:
    src = _strip_comments(path.read_text(errors="replace"))
    seen: list[str] = [str(path.resolve())]
    src = _resolve_inputs(src, path.parent, seen=seen)
    doc = Document(source_path=str(path), source_format="latex", source_files=seen, raw_source=src)
    for cmd in ("title", "icmltitle", "Title", "papertitle"):  # \icmltitle: ICML template
        doc.title = latex_to_text(_find_command_arg(src, cmd))
        if doc.title:
            break
    m = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", src, re.S)
    if m:
        doc.abstract = latex_to_text(m.group(1))

    body_m = re.search(r"\\begin\{document\}(.*?)(\\end\{document\}|$)", src, re.S)
    body = body_m.group(1) if body_m else src
    body = re.sub(r"\\begin\{abstract\}.*?\\end\{abstract\}", "", body, flags=re.S)

    # references from \bibitem or .bib files
    for item in re.findall(r"\\bibitem(?:\[[^\]]*\])?\{([^}]*)\}(.*?)(?=\\bibitem|\\end\{thebibliography\})", body, re.S):
        doc.references.append(f"[{item[0]}] {latex_to_text(item[1])}")
    body = re.sub(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", "", body, flags=re.S)
    for bibarg in re.findall(r"\\(?:bibliography|addbibresource)\{([^}]*)\}", src):
        for name in bibarg.split(","):
            p = path.parent / name.strip()
            if not p.suffix:
                p = p.with_suffix(".bib")
            if p.exists():
                doc.references.extend(_parse_bib(p))

    matches = list(_SECTION.finditer(body))
    if not matches:
        doc.sections = [Section("Body", latex_to_text(body))]
        return doc
    for i, mm in enumerate(matches):
        title, end = _read_braced(body, mm.end())
        stop = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        doc.sections.append(
            Section(title=latex_to_text(title), text=latex_to_text(body[end:stop]), level=_LEVEL[mm.group(1)])
        )
    # Keep every heading, even with no text before its first child: dropping
    # "\subsection{X}\subsubsection{Y}" headings hides real structure from reviewers.
    return doc
