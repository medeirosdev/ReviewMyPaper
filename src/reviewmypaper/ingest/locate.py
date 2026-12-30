"""Map a quoted passage back to ``file.tex:line`` in the LaTeX sources."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from reviewmypaper.document import _fuzzy_window, normalize
from reviewmypaper.ingest.latex import _strip_comments, latex_to_text


def _mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


@lru_cache(maxsize=128)
def _lines(path: str, mtime: float = 0.0) -> list[str]:  # mtime keys the cache (files change in `revise`)
    try:
        return Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return []


@lru_cache(maxsize=128)
def _paragraphs(path: str, mtime: float = 0.0) -> list[tuple[int, int, str]]:
    """(start_line, end_line, normalized_text) for each blank-line separated paragraph."""
    lines = _lines(path, mtime)
    out, buf, start = [], [], 1
    for i, line in enumerate(lines, 1):
        if line.strip():
            if not buf:
                start = i
            buf.append(_strip_comments(line))
        elif buf:
            out.append((start, i - 1, normalize(latex_to_text("\n".join(buf)))))
            buf = []
    if buf:
        out.append((start, len(lines), normalize(latex_to_text("\n".join(buf)))))
    return out


def _exact_line(path: str, start: int, end: int, q: str) -> int:
    """Line inside the paragraph where the quote starts (first 3 words), else ``start``."""
    head = " ".join(q.split()[:3])
    lines = _lines(path, _mtime(path))
    for i in range(start, end + 1):
        if head and head in normalize(latex_to_text(lines[i - 1])):
            return i
    return start


def locate(quote: str, files: list[str], root: str | None = None, threshold: float = 0.85) -> str:
    """Return ``relative/path.tex:LINE`` for the best match of ``quote`` or ''."""
    q = normalize(quote).strip(" .\"'")
    if len(q) < 8 or not files:
        return ""
    root = root or os.path.dirname(files[0])
    best = (0.0, "", 0, 0)
    for f in files:
        for start, end, para in _paragraphs(f, _mtime(f)):
            if q in para:
                return f"{os.path.relpath(f, root)}:{_exact_line(f, start, end, q)}"
            if len(para) >= len(q) * 0.5:
                s = _fuzzy_window(q, para)
                if s > best[0]:
                    best = (s, f, start, end)
    if best[0] >= threshold:
        return f"{os.path.relpath(best[1], root)}:{_exact_line(best[1], best[2], best[3], q)}"
    return ""
