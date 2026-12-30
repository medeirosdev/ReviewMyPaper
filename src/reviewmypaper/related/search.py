"""Related-work retrieval for novelty checking (arXiv + Semantic Scholar).

Both APIs are public and keyless. Set S2_API_KEY to raise Semantic Scholar's
rate limit. Failures degrade gracefully: novelty is then judged from the
paper's own related-work section and the model's knowledge, and the report says so.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass

UA = "ReviewMyPaper/0.1 (+https://github.com/medeirosdev/ReviewMyPaper)"
ATOM = "{http://www.w3.org/2005/Atom}"


@dataclass
class RelatedPaper:
    title: str
    year: str
    abstract: str
    url: str
    source: str
    citations: int | None = None

    def to_prompt(self, i: int) -> str:
        cit = f", {self.citations} citations" if self.citations is not None else ""
        return f"[R{i}] {self.title} ({self.year}{cit}) <{self.url}>\n{self.abstract[:900]}"


def _get(url: str, headers: dict | None = None, timeout: int = 30, retries: int = 4) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < retries:
                time.sleep(2 ** (attempt + 1))  # rate limited: back off 2, 4, 8, 16 s
                continue
            raise
    raise RuntimeError("unreachable")


def search_arxiv(query: str, limit: int = 8) -> list[RelatedPaper]:
    stop = {"of", "the", "for", "and", "in", "on", "a", "an", "with", "to", "via", "using"}
    words = [w for w in re.findall(r"[A-Za-z0-9-]+", query) if w.lower() not in stop][:5]
    q = urllib.parse.quote(" AND ".join(f"all:{w}" for w in words))  # require every keyword
    url = f"https://export.arxiv.org/api/query?search_query={q}&start=0&max_results={limit}&sortBy=relevance"
    root = ET.fromstring(_get(url))
    out = []
    for e in root.findall(f"{ATOM}entry"):
        out.append(
            RelatedPaper(
                title=" ".join((e.findtext(f"{ATOM}title") or "").split()),
                year=(e.findtext(f"{ATOM}published") or "")[:4],
                abstract=" ".join((e.findtext(f"{ATOM}summary") or "").split()),
                url=e.findtext(f"{ATOM}id") or "",
                source="arxiv",
            )
        )
    return out


def search_s2(query: str, limit: int = 8) -> list[RelatedPaper]:
    q = urllib.parse.quote(query)
    url = (
        "https://api.semanticscholar.org/graph/v1/paper/search"
        f"?query={q}&limit={limit}&fields=title,year,abstract,url,citationCount"
    )
    headers = {"x-api-key": os.environ["S2_API_KEY"]} if os.environ.get("S2_API_KEY") else {}
    data = json.loads(_get(url, headers))
    return [
        RelatedPaper(
            title=p.get("title") or "",
            year=str(p.get("year") or ""),
            abstract=p.get("abstract") or "",
            url=p.get("url") or "",
            source="semantic_scholar",
            citations=p.get("citationCount"),
        )
        for p in data.get("data", [])
    ]


def _norm_title(t: str) -> str:
    return "".join(c for c in t.lower() if c.isalnum())


def find_related(queries: list[str], own_title: str = "", per_query: int = 6, max_total: int = 20) -> tuple[list[RelatedPaper], list[str]]:
    """Run each query on both sources, dedupe by title, drop the paper itself."""
    seen = {_norm_title(own_title)} if own_title else set()
    results: list[RelatedPaper] = []
    errors: list[str] = []
    for q in queries:
        for fn in (search_s2, search_arxiv):
            try:
                hits = fn(q, per_query)
            except Exception as e:  # noqa: BLE001 - network issues are non-fatal
                errors.append(f"{fn.__name__}('{q}'): {e}")
                continue
            for h in hits:
                k = _norm_title(h.title)
                if k and k not in seen and h.abstract:
                    seen.add(k)
                    results.append(h)
            time.sleep(1.0)  # be polite to public APIs
    return results[:max_total], errors


def to_dicts(rs: list[RelatedPaper]) -> list[dict]:
    return [asdict(r) for r in rs]
