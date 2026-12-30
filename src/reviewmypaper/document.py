"""Structured representation of a paper and helpers to locate quoted spans in it."""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import asdict, dataclass, field


@dataclass
class Section:
    title: str
    text: str
    level: int = 1

    @property
    def word_count(self) -> int:
        return len(self.text.split())


@dataclass
class Document:
    title: str = ""
    abstract: str = ""
    sections: list[Section] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    source_path: str = ""
    source_format: str = ""
    language: str = "en"
    source_files: list[str] = field(default_factory=list)  # .tex files, main first
    raw_source: str = ""  # resolved LaTeX (inputs inlined, comments kept out)

    # ------------------------------------------------------------------ views
    @property
    def body_text(self) -> str:
        return "\n\n".join(s.text for s in self.sections)

    @property
    def full_text(self) -> str:
        parts = []
        if self.title:
            parts.append(self.title)
        if self.abstract:
            parts.append("Abstract\n" + self.abstract)
        parts.append(self.body_text)
        return "\n\n".join(parts)

    def to_prompt_text(self, max_chars: int | None = None) -> str:
        """Render the paper in a stable, tagged layout for LLM prompts.

        The layout is identical across calls so CLI prompt caching can reuse it.
        """
        out = [f"TITLE: {self.title or '(untitled)'}"]
        if self.abstract:
            out.append(f"\n## Abstract\n{self.abstract}")
        for s in self.sections:
            hashes = "#" * (1 + max(1, s.level))
            out.append(f"\n{hashes} {s.title}\n{s.text}")
        if self.references:
            out.append("\n## References")
            out.extend(f"[{i + 1}] {r}" for i, r in enumerate(self.references))
        text = "\n".join(out)
        if max_chars and len(text) > max_chars:
            text = text[:max_chars] + "\n\n[... truncated for length ...]"
        return text

    def section_names(self) -> list[str]:
        return [s.title for s in self.sections]

    def to_dict(self, include_raw: bool = False) -> dict:
        d = asdict(self)
        if not include_raw:
            d.pop("raw_source", None)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Document":
        secs = [Section(**s) for s in d.get("sections", [])]
        return cls(
            title=d.get("title", ""),
            abstract=d.get("abstract", ""),
            sections=secs,
            references=d.get("references", []),
            source_path=d.get("source_path", ""),
            source_format=d.get("source_format", ""),
            language=d.get("language", "en"),
            source_files=d.get("source_files", []),
            raw_source=d.get("raw_source", ""),
        )


# ---------------------------------------------------------------- span search
_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lowercase, strip accents/ligatures/hyphenation, collapse whitespace."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u00ad", "")
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)  # de-hyphenate line breaks
    text = "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")
    text = text.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    text = text.replace("–", "-").replace("—", "-")
    return _WS.sub(" ", text).strip().lower()


@dataclass
class SpanMatch:
    found: bool
    score: float
    section: str = ""


def find_quote(doc: Document, quote: str, threshold: float = 0.85) -> SpanMatch:
    """Check that ``quote`` appears (exactly or almost) in the paper.

    Exact normalized substring match first; otherwise a sliding-window fuzzy match
    over the containing section(s). Used to reject hallucinated evidence.
    """
    q = normalize(quote).strip(" .\"'")
    if len(q) < 8:
        return SpanMatch(False, 0.0)

    candidates: list[tuple[str, str]] = []
    if doc.abstract:
        candidates.append(("Abstract", doc.abstract))
    if doc.title:
        candidates.append(("Title", doc.title))
    candidates += [(s.title, s.text) for s in doc.sections]

    best = SpanMatch(False, 0.0)
    for name, text in candidates:
        t = normalize(text)
        if q in t:
            return SpanMatch(True, 1.0, name)
        score = _fuzzy_window(q, t)
        if score > best.score:
            best = SpanMatch(score >= threshold, score, name)
    return best


def _fuzzy_window(q: str, t: str) -> float:
    if not t:
        return 0.0
    n = len(q)
    if n > len(t):
        return difflib.SequenceMatcher(None, q, t, autojunk=False).ratio()
    # anchor candidate windows on rare-ish tokens of the quote to stay fast
    words = [w for w in q.split() if len(w) > 4] or q.split()
    anchors = set()
    for w in words[:6]:
        start = 0
        while True:
            i = t.find(w, start)
            if i < 0 or len(anchors) > 200:
                break
            anchors.add(i)
            start = i + 1
    best = 0.0
    qpos = {w: q.find(w) for w in words[:6]}
    for a in anchors:
        for w, off in qpos.items():
            if t.startswith(w, a) and off >= 0:
                s = max(0, a - off)
                win = t[s : s + n + 20]
                sm = difflib.SequenceMatcher(None, q, win, autojunk=False)
                covered = sum(b.size for b in sm.get_matching_blocks())
                best = max(best, covered / n)  # share of the quote found, in order
    return best
