"""Paper ingestion. LaTeX sources are the primary input; PDF is a fallback.

Accepted inputs:
  * a ``.tex`` file (its ``\\input``/``\\include`` tree is followed)
  * a project directory (the main ``.tex`` is auto-detected)
  * an Overleaf-style ``.zip`` export
  * ``.pdf`` (GROBID if available, else PyMuPDF/pdftotext), ``.md``/``.txt``
"""

from __future__ import annotations

import re
import tempfile
import zipfile
from pathlib import Path

from reviewmypaper.document import Document
from reviewmypaper.ingest.latex import load_latex
from reviewmypaper.ingest.pdf import IngestError, load_pdf
from reviewmypaper.ingest.sections import segment_text

__all__ = ["load_document", "find_main_tex", "IngestError"]


def find_main_tex(directory: Path) -> Path:
    cands = []
    for p in sorted(directory.rglob("*.tex")):
        try:
            src = p.read_text(errors="replace")
        except OSError:
            continue
        if re.search(r"^[^%\n]*\\documentclass", src, re.M) and "\\begin{document}" in src:
            score = 0
            score += 5 if p.stem.lower() in {"main", "paper", "article", "manuscript", "ms"} else 0
            score += src.count("\\input") + src.count("\\include") + src.count("\\section")
            score -= len(p.relative_to(directory).parts)  # prefer top-level files
            cands.append((score, p))
    if not cands:
        raise IngestError(f"No main .tex file (with \\documentclass and \\begin{{document}}) under {directory}")
    return max(cands, key=lambda t: t[0])[1]


def detect_language(text: str) -> str:
    words = re.findall(r"[a-záàâãéêíóôõúç]+", text.lower()[:20000])
    pt = sum(w in {"de", "que", "não", "uma", "para", "com", "os", "das", "dos", "são", "é", "em"} for w in words)
    en = sum(w in {"the", "of", "and", "to", "is", "that", "with", "for", "are", "this", "we", "in"} for w in words)
    return "pt" if pt > en else "en"


_ZIP_DIRS: list[tempfile.TemporaryDirectory] = []  # keep extracted zips alive for the run


def load_document(path: str | Path, grobid_url: str | None = None) -> Document:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        raise IngestError(f"Input not found: {p}")
    if p.is_dir():
        doc = load_latex(find_main_tex(p))
    elif p.suffix.lower() == ".zip":
        tmp = tempfile.TemporaryDirectory(prefix="rmp-")
        _ZIP_DIRS.append(tmp)
        with zipfile.ZipFile(p) as z:
            root = Path(tmp.name).resolve()
            for member in z.namelist():  # zip-slip guard
                if not (root / member).resolve().is_relative_to(root):
                    raise IngestError(f"Unsafe path in zip: {member}")
            z.extractall(root)
        doc = load_latex(find_main_tex(Path(tmp.name)))
    elif p.suffix.lower() == ".tex":
        doc = load_latex(p)
    elif p.suffix.lower() == ".pdf":
        doc = load_pdf(p, grobid_url)
    elif p.suffix.lower() in {".md", ".txt"}:
        doc = segment_text(p.read_text(errors="replace"))
        doc.source_path, doc.source_format = str(p), p.suffix.lstrip(".")
    else:
        raise IngestError(f"Unsupported input type: {p.suffix} (use .tex, a project folder, .zip, or .pdf)")
    doc.language = detect_language(doc.full_text)
    return doc
