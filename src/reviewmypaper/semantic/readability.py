"""Deterministic readability metrics for English and Portuguese papers."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from reviewmypaper.document import Document

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-Ú\[(])")
_ABBR_END = re.compile(r"\b(et al|e\.g|i\.e|cf|vs|Figs?|Eqs?|Sec|Tab|Refs?|approx|resp|Dr|Prof|No|pp|vol|ex)\.$", re.I)
_WORD = re.compile(r"[A-Za-zÀ-ÿ]+(?:[-'][A-Za-zÀ-ÿ]+)*")

STRONG = {
    "en": [
        r"\bstate[- ]of[- ]the[- ]art\b", r"\bsignificantly\b", r"\boutperform", r"\b(the|our|is) first\b(?! (stage|step|time|pass|row|column|layer|part|half|author))|\bfirst to\b",
        r"\bnovel\b", r"\balways\b", r"\bnever\b", r"\bguarantee", r"\bprove[sn]?\b", r"\bclearly\b",
        r"\bwidely (used|known|accepted)\b", r"\bit is well known\b", r"\bdramatic", r"\bsuperior\b",
        r"\bbest\b", r"\bunprecedented\b", r"\bsolves?\b",
    ],
    "pt": [
        r"\bestado da arte\b", r"\bsignificativamente\b", r"\bsupera", r"\b(o|a|é o|é a) primeir[oa]\b(?! (etapa|fase|vez|parte))|\bprimeir[oa] a\b",
        r"\binédit[oa]\b", r"\bsempre\b", r"\bnunca\b", r"\bgarant", r"\bprova\b", r"\bclaramente\b",
        r"\bamplamente (utilizad|conhecid|aceit)", r"\bé (bem )?sabido\b", r"\bsuperior\b", r"\bmelhor\b",
        r"\bresolve\b",
    ],
}
SUPPORT = re.compile(
    r"\[cite:[^\]]+\]|\[\d+(?:[,–-]\s*\d+)*\]|\(\s*[A-Z][^()]{1,60}\d{4}[a-z]?\s*\)|"
    r"\b(Table|Tabela|Figure|Fig\.|Figura|Section|Seção|Sec\.|Eq\.|Equation|Equação|Theorem|Teorema|Lemma|Appendix|Apêndice)\b"
    r"|\[ref:[^\]]+\]",
    re.I,
)
HEDGE = {
    "en": [r"\bvery\b", r"\bobviously\b", r"\bclearly\b", r"\bbasically\b", r"\bquite\b", r"\breally\b", r"\bsomewhat\b"],
    "pt": [r"\bmuito\b", r"\bobviamente\b", r"\bclaramente\b", r"\bbasicamente\b", r"\bbastante\b", r"\brealmente\b"],
}
PASSIVE = {
    "en": re.compile(r"\b(is|are|was|were|be|been|being)\s+(\w+ly\s+)?\w+(ed|en)\b", re.I),
    "pt": re.compile(r"\b(é|são|foi|foram|ser|sido|será|serão)\s+\w+(ado|ada|ados|adas|ido|ida|idos|idas)\b", re.I),
}
COMMON_ACRONYMS = {
    "AI", "ML", "GPU", "GPUs", "CPU", "CPUs", "URL", "PDF", "API", "APIs", "USA", "EU", "UK", "IEEE", "ACM",
    "PhD", "RAM", "SQL", "HTML", "JSON", "XML", "HTTP", "TCP", "IP", "OK", "ID", "II", "III", "IV", "VI",
    "PC", "OS", "IoT", "DNA", "RNA", "TV", "SBC", "LaTeX", "TODO", "FIXME", "NB",
    "GB", "MB", "KB", "TB", "MiB", "GiB", "KiB", "VRAM", "LLM", "LLMs", "GPT", "RTX", "NVIDIA", "CUDA",
    "RGB", "RGBA", "FPS", "MIT", "BSD", "GPL", "BERT", "ViT", "CNN", "CNNs", "RNN", "GAN", "GANs", "MLP",
    "LSTM", "SOTA", "USB", "SSD", "HDD", "UI", "UX", "CLI", "SDK", "MSc", "BSc",
}


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text)
    merged: list[str] = []
    for part in _SENT_SPLIT.split(text):
        if merged and _ABBR_END.search(merged[-1]):
            merged[-1] += " " + part
        else:
            merged.append(part)
    return [s.strip() for s in merged if len(s.strip()) > 2]


def syllables(word: str, lang: str) -> int:
    w = word.lower()
    groups = re.findall(r"[aeiouyáàâãéêíóôõúü]+", w)
    n = len(groups)
    if lang == "en" and w.endswith("e") and n > 1 and not w.endswith(("le", "ee")):
        n -= 1
    return max(1, n)


@dataclass
class Flag:
    kind: str
    section: str
    text: str
    detail: str = ""


@dataclass
class ReadabilityReport:
    language: str
    words: int
    sentences: int
    avg_sentence_words: float
    avg_syllables_per_word: float
    flesch: float
    flesch_band: str
    passive_ratio: float
    hedge_per_1k: float
    long_sentences: list[Flag] = field(default_factory=list)
    long_paragraphs: list[Flag] = field(default_factory=list)
    acronyms_undefined: list[Flag] = field(default_factory=list)
    unsupported_strong_claims: list[Flag] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _band(score: float, lang: str) -> str:
    # Flesch (EN) and Martins et al. 1996 adaptation (PT) share the same bands
    if score >= 75:
        return "very easy"
    if score >= 50:
        return "standard"
    if score >= 25:
        return "difficult (typical of scientific prose)"
    return "very difficult"


def _units(doc: Document) -> list[tuple[str, str]]:
    units = []
    if doc.abstract:
        units.append(("Abstract", doc.abstract))
    for s in doc.sections:
        if re.match(r"(appendix|apêndice|acknowledg|agradec)", s.title, re.I):
            continue
        units.append((s.title, s.text))
    return units


def analyze(doc: Document, long_sentence_words: int = 35, long_paragraph_words: int = 220) -> ReadabilityReport:
    lang = doc.language if doc.language in STRONG else "en"
    n_words = n_sent = n_syll = n_passive = n_hedge = 0
    long_s, long_p, strong = [], [], []
    defined: set[str] = set()
    acr_flags: list[Flag] = []
    seen_acr: set[str] = set()

    for name, text in _units(doc):
        clean = re.sub(r"\$[^$]*\$", " ", text)  # drop inline math
        clean = "\n".join(
            l for l in clean.splitlines()
            if l.count(" | ") < 2 and not re.match(r"\s*\[(Table|Figure)\b", l)
        )  # tables and float captions are not prose
        for para in re.split(r"\n\s*\n", clean):
            pw = len(_WORD.findall(para))
            if pw > long_paragraph_words:
                long_p.append(Flag("long_paragraph", name, para[:160] + "…", f"{pw} words"))
        for sent in split_sentences(clean):
            words = _WORD.findall(sent)
            if not words:
                continue
            n_sent += 1
            n_words += len(words)
            n_syll += sum(syllables(w, lang) for w in words)
            n_passive += len(PASSIVE[lang].findall(sent))
            n_hedge += sum(len(re.findall(p, sent, re.I)) for p in HEDGE[lang])
            if len(words) > long_sentence_words:
                long_s.append(Flag("long_sentence", name, sent[:300], f"{len(words)} words"))
            if name.lower() not in ("related work", "trabalhos relacionados"):
                hits = [m.group(0) for p in STRONG[lang] if (m := re.search(p, sent, re.I))]
                if hits and not SUPPORT.search(sent):
                    strong.append(Flag("strong_claim_without_support", name, sent[:300], ", ".join(hits[:3])))
            # acronyms: definition = "(ACR)" or "ACR (long form)"
            for m in re.finditer(r"\(([A-Z][A-Za-z]*[A-Z]s?)\)", sent):
                defined.add(m.group(1).rstrip("s"))
            for m in re.finditer(r"\b([A-Z][A-Za-z]*[A-Z])s?\b(?!\()", sent):
                a = m.group(1)
                if a in COMMON_ACRONYMS or a in seen_acr or len(a) < 2 or len(a) > 8:
                    continue
                if "[cite:" in sent[m.end() : m.end() + 80]:  # name of a cited system/dataset
                    seen_acr.add(a)
                    continue
                seen_acr.add(a)
                if a not in defined and f"({a})" not in sent and f"({a}s)" not in sent:
                    acr_flags.append(Flag("acronym_used_before_definition", name, sent[:200], a))

    asl = n_words / n_sent if n_sent else 0.0
    asw = n_syll / n_words if n_words else 0.0
    base = 248.835 if lang == "pt" else 206.835
    flesch = round(base - 1.015 * asl - 84.6 * asw, 1) if n_words else 0.0
    # acronyms defined anywhere later are still "used before definition"; ones never defined are worse
    for f in acr_flags:
        f.detail += " (defined later)" if f.detail in defined else " (never defined)"
    return ReadabilityReport(
        language=lang,
        words=n_words,
        sentences=n_sent,
        avg_sentence_words=round(asl, 1),
        avg_syllables_per_word=round(asw, 2),
        flesch=flesch,
        flesch_band=_band(flesch, lang),
        passive_ratio=round(n_passive / n_sent, 3) if n_sent else 0.0,
        hedge_per_1k=round(1000 * n_hedge / n_words, 2) if n_words else 0.0,
        long_sentences=sorted(long_s, key=lambda f: -int(f.detail.split()[0]))[:15],
        long_paragraphs=long_p[:10],
        acronyms_undefined=acr_flags[:30],
        unsupported_strong_claims=strong[:40],
    )
