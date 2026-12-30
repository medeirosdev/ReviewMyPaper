"""Heuristic segmentation of plain text (from PDF extraction) into sections."""

from __future__ import annotations

import re

from reviewmypaper.document import Document, Section

KNOWN_HEADINGS = [
    "abstract", "resumo", "introduction", "introdução", "introducao", "background",
    "related work", "related works", "trabalhos relacionados", "preliminaries",
    "method", "methods", "methodology", "metodologia", "approach", "proposed method",
    "model", "experiments", "experimental setup", "experimental results", "experimentos",
    "results", "resultados", "evaluation", "avaliação", "avaliacao", "discussion", "discussão",
    "discussao", "analysis", "limitations", "limitações", "limitacoes", "threats to validity",
    "ameaças à validade", "conclusion", "conclusions", "conclusão", "conclusao",
    "conclusões", "considerações finais", "future work", "trabalhos futuros",
    "acknowledgments", "acknowledgements", "agradecimentos", "references", "referências",
    "referencias", "bibliography", "appendix", "apêndice", "apendice", "ethics statement",
    "broader impact", "broader impacts", "reproducibility statement",
]

_NUMBERED = re.compile(
    r"^(?P<num>(?:\d{1,2}(?:\.\d{1,2}){0,2}|[IVX]{1,5}|[A-H](?:\.\d{1,2})?))\.?\s+"
    r"(?P<title>[A-ZÀ-Ú][^\n]{1,80})$"
)
_REF_HEAD = re.compile(r"^(references|referências|referencias|bibliography)$", re.I)
_ABS_HEAD = re.compile(r"^(abstract|resumo)[\s.:—-]*(?P<rest>.*)$", re.I)


def _is_heading(line: str) -> tuple[bool, str, int]:
    s = line.strip()
    if not s or len(s) > 90 or s.endswith((",", ";")):
        return False, "", 0
    low = s.lower().rstrip(":. ")
    m = _NUMBERED.match(s)
    if m:
        title = m.group("title").strip()
        # reject things that look like sentences or table rows / equations
        if title.endswith(".") and len(title.split()) > 6:
            return False, "", 0
        if sum(c.isdigit() for c in title) > len(title) * 0.3:
            return False, "", 0
        if len(title.split()) > 10:
            return False, "", 0
        num = m.group("num")
        level = num.count(".") + 1 if num[0].isdigit() else 1
        return True, title.rstrip(":. "), level
    bare = re.sub(r"^\d+(\.\d+)*\.?\s+", "", low)
    if bare in KNOWN_HEADINGS:
        return True, s.rstrip(":. "), 1
    if s.isupper() and 1 <= len(s.split()) <= 5 and bare.lower() in KNOWN_HEADINGS:
        return True, s.title(), 1
    return False, "", 0


def _clean(text: str) -> str:
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # de-hyphenate
    text = re.sub(r"[ \t]+", " ", text)
    # join hard-wrapped lines inside paragraphs
    text = re.sub(r"(?<![.!?:\n])\n(?!\n)", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_references(text: str) -> list[str]:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    refs: list[str] = []
    cur = ""
    start = re.compile(r"^(\[\d+\]|\d{1,3}\.\s|[A-Z][A-Za-zÀ-ú'\-]+,\s+[A-Z])")
    for l in lines:
        if start.match(l) and cur:
            refs.append(cur.strip())
            cur = l
        else:
            cur = f"{cur} {l}" if cur else l
    if cur:
        refs.append(cur.strip())
    return [re.sub(r"\s+", " ", r) for r in refs if len(r) > 15]


def segment_text(raw: str, title_hint: str = "") -> Document:
    lines = raw.splitlines()
    doc = Document()
    # title = first non-empty, reasonably short line
    for l in lines[:15]:
        if 3 <= len(l.strip()) <= 200 and not l.strip().lower().startswith(("arxiv", "preprint", "proceedings")):
            doc.title = title_hint or l.strip()
            break

    blocks: list[tuple[str, int, list[str]]] = [("__front__", 1, [])]
    in_refs = False
    ref_lines: list[str] = []
    for line in lines:
        if in_refs:
            ok, t, _ = _is_heading(line)
            if ok and re.match(r"^(appendix|apêndice|apendice|[A-H]\s)", line.strip(), re.I):
                in_refs = False
                blocks.append((t, 1, []))
            else:
                ref_lines.append(line)
            continue
        if _REF_HEAD.match(line.strip().rstrip(":")) or _REF_HEAD.match(
            re.sub(r"^\d+\.?\s+", "", line.strip())
        ):
            in_refs = True
            continue
        am = _ABS_HEAD.match(line.strip())
        if am and not doc.abstract and len(line.strip()) < 400:
            blocks.append(("Abstract", 1, [am.group("rest")] if am.group("rest") else []))
            continue
        ok, t, lvl = _is_heading(line)
        if ok:
            blocks.append((t, lvl, []))
        else:
            blocks[-1][2].append(line)

    for name, lvl, body in blocks:
        text = _clean("\n".join(body))
        if name == "__front__":
            continue
        if name == "Abstract":
            doc.abstract = text
            continue
        if text or lvl > 1:
            doc.sections.append(Section(title=name, text=text, level=lvl))

    if not doc.sections:  # segmentation failed: one big section
        front = _clean("\n".join(blocks[0][2]))
        doc.sections = [Section(title="Body", text=front)]
    elif not doc.abstract:
        front = _clean("\n".join(blocks[0][2]))
        # the front matter often holds the abstract when no explicit heading exists
        if 300 < len(front) < 4000:
            doc.abstract = front
    doc.references = _split_references("\n".join(ref_lines))
    return doc
