"""Fetch public submissions + reviewer scores from OpenReview (API v2) for calibration."""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api2.openreview.net"
UA = "ReviewMyPaper/0.1 (+https://github.com/medeirosdev/ReviewMyPaper)"


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def _val(content: dict, key: str):
    v = content.get(key)
    return v.get("value") if isinstance(v, dict) else v


def _score(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.match(r"\s*(-?\d+(\.\d+)?)", str(v))
    return float(m.group(1)) if m else None


def fetch(venue_id: str, out: Path, n: int = 20, rating_field: str = "rating", offset: int = 0) -> list[dict]:
    """Download ``n`` submissions of e.g. ``ICLR.cc/2025/Conference`` with mean human rating.

    Writes ``out/<id>.pdf`` and ``out/labels.jsonl``.
    """
    out.mkdir(parents=True, exist_ok=True)
    inv = urllib.parse.quote(f"{venue_id}/-/Submission")
    url = f"{API}/notes?invitation={inv}&details=replies&limit={n}&offset={offset}"
    data = json.loads(_get(url))
    rows = []
    for note in data.get("notes", []):
        content = note.get("content", {})
        ratings = []
        for rep in note.get("details", {}).get("replies", []):
            invs = rep.get("invitations", []) or [rep.get("invitation", "")]
            if any(i.endswith("Official_Review") for i in invs):
                s = _score(_val(rep.get("content", {}), rating_field))
                if s is not None:
                    ratings.append(s)
        if not ratings:
            continue
        pid = note["id"]
        pdf = out / f"{pid}.pdf"
        if not pdf.exists():
            try:
                pdf.write_bytes(_get(f"https://openreview.net/pdf?id={pid}"))
            except Exception:  # noqa: BLE001
                continue
            time.sleep(1.0)
        rows.append({
            "id": pid, "title": _val(content, "title"), "pdf": str(pdf),
            "ratings": ratings, "mean_rating": sum(ratings) / len(ratings),
            "venue": _val(content, "venue"),
        })
    with open(out / "labels.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return rows
