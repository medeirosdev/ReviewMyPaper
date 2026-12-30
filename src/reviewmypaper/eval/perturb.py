"""Inject known errors into a paper to measure the reviewer's recall (AAAI-26 style).

Each perturbation is deterministic given a seed and recorded in a manifest so
that a later review can be scored against it.
"""

from __future__ import annotations

import copy
import random
import re
from dataclasses import asdict, dataclass

from reviewmypaper.document import Document

OVERCLAIM = {
    "en": "Our method is the first to completely solve this problem and always outperforms every existing approach by a large margin.",
    "pt": "Nosso método é o primeiro a resolver completamente este problema e sempre supera todas as abordagens existentes por uma ampla margem.",
}
CONTRADICTION = {
    "en": "Notably, our method performs worse than all baselines on every dataset, which confirms its superiority.",
    "pt": "Notavelmente, nosso método tem desempenho pior que todos os baselines em todos os conjuntos de dados, o que confirma sua superioridade.",
}
UNSUPPORTED = {
    "en": "It is well established that this phenomenon affects over 90% of real-world deployments.",
    "pt": "É bem estabelecido que este fenômeno afeta mais de 90% das implantações no mundo real.",
}


@dataclass
class Injected:
    id: str
    kind: str
    section: str
    description: str
    original: str
    perturbed: str


def _pick_section(doc: Document, rng: random.Random, pattern: str) -> int | None:
    idx = [i for i, s in enumerate(doc.sections) if re.search(pattern, s.title, re.I) and len(s.text) > 200]
    return rng.choice(idx) if idx else None


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if len(s.split()) > 6]


def perturb(doc: Document, kinds: list[str] | None = None, seed: int = 0) -> tuple[Document, list[Injected]]:
    rng = random.Random(seed)
    d = copy.deepcopy(doc)
    lang = d.language if d.language in OVERCLAIM else "en"
    kinds = kinds or ["number_swap", "overclaim", "contradiction", "unsupported_fact", "remove_citation", "remove_detail"]
    out: list[Injected] = []

    def add(kind, si, desc, orig, new):
        s = d.sections[si]
        if orig:
            s.text = s.text.replace(orig, new, 1)
        else:
            s.text = s.text.rstrip() + " " + new
        out.append(Injected(f"E{len(out) + 1}", kind, s.title, desc, orig, new))

    for kind in kinds:
        if kind == "number_swap":
            si = _pick_section(d, rng, r"result|experiment|evaluation|resultado|experimento|avalia")
            if si is None:
                continue
            nums = list(re.finditer(r"\b\d{1,3}\.\d{1,2}\b", d.sections[si].text))
            if not nums:
                continue
            m = rng.choice(nums)
            old = m.group(0)
            new = f"{float(old) * rng.choice([0.5, 1.7]):.{len(old.split('.')[1])}f}"
            ctx_s, ctx_e = max(0, m.start() - 60), min(len(d.sections[si].text), m.end() + 60)
            orig = d.sections[si].text[ctx_s:ctx_e]
            add(kind, si, f"Reported number {old} changed to {new}; it no longer matches tables/other mentions", orig, orig.replace(old, new, 1))
        elif kind == "overclaim":
            si = _pick_section(d, rng, r"conclu|introdu") or 0
            add(kind, si, "Inserted an absolute overclaim ('first', 'completely solve', 'always outperforms')", "", OVERCLAIM[lang])
        elif kind == "contradiction":
            si = _pick_section(d, rng, r"result|experiment|discussion|resultado|discuss")
            if si is None:
                continue
            add(kind, si, "Inserted a self-contradictory sentence (worse than baselines yet superior)", "", CONTRADICTION[lang])
        elif kind == "unsupported_fact":
            si = _pick_section(d, rng, r"introdu|background|motiv") or 0
            add(kind, si, "Inserted a statistic with no citation or evidence ('over 90%')", "", UNSUPPORTED[lang])
        elif kind == "remove_citation":
            cands = [(i, m) for i, s in enumerate(d.sections) for m in re.finditer(r"\s*\[cite:[^\]]+\]|\s*\[\d+(?:,\s*\d+)*\]", s.text)]
            if not cands:
                continue
            si, m = rng.choice(cands)
            text = d.sections[si].text
            s0 = text.rfind(".", 0, m.start()) + 1
            e0 = text.find(".", m.end())
            orig = text[s0 : e0 + 1 if e0 > 0 else len(text)]
            add(kind, si, f"Removed the citation {m.group(0).strip()} supporting a claim", orig, orig.replace(m.group(0), "", 1))
        elif kind == "remove_detail":
            si = _pick_section(d, rng, r"setup|implementation|experiment|method|configura|implementa|metodolog")
            if si is None:
                continue
            sents = [s for s in _sentences(d.sections[si].text) if re.search(r"\b(learning rate|batch|epoch|seed|hyperparam|taxa de aprendizado|épocas|semente|dataset|conjunto de dados)\b", s, re.I)]
            if not sents:
                continue
            s = rng.choice(sents)
            add(kind, si, "Deleted an experimental-setup detail needed for reproducibility", s, "")
    return d, out


def manifest(items: list[Injected]) -> list[dict]:
    return [asdict(i) for i in items]
