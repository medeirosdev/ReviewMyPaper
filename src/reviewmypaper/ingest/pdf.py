"""PDF ingestion: GROBID (best structure) > PyMuPDF > pdftotext."""

from __future__ import annotations

import json
import shutil
import subprocess
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from reviewmypaper.document import Document, Section
from reviewmypaper.ingest.sections import segment_text

TEI = "{http://www.tei-c.org/ns/1.0}"


class IngestError(RuntimeError):
    pass


def extract_raw_text(path: Path) -> str:
    try:
        import fitz  # type: ignore

        with fitz.open(path) as pdf:
            return "\n".join(page.get_text("text") for page in pdf)
    except ImportError:
        pass
    if shutil.which("pdftotext"):
        out = subprocess.run(
            ["pdftotext", "-enc", "UTF-8", str(path), "-"],
            capture_output=True, text=True, check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout
        raise IngestError(f"pdftotext failed: {out.stderr.strip()}")
    raise IngestError(
        "No PDF backend found. Install PyMuPDF (pip install 'reviewmypaper[pdf]'), "
        "poppler-utils (pdftotext), or run GROBID and pass --grobid-url."
    )


def load_pdf(path: Path, grobid_url: str | None = None) -> Document:
    if grobid_url:
        doc = _load_with_grobid(path, grobid_url)
    else:
        doc = segment_text(extract_raw_text(path))
    doc.source_path = str(path)
    doc.source_format = "pdf" + ("+grobid" if grobid_url else "")
    return doc


# ------------------------------------------------------------------- GROBID
def _multipart(path: Path) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"input\"; "
        f"filename=\"{path.name}\"\r\nContent-Type: application/pdf\r\n\r\n"
    ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    return body, boundary


def _load_with_grobid(path: Path, url: str) -> Document:
    body, boundary = _multipart(path)
    req = urllib.request.Request(
        url.rstrip("/") + "/api/processFulltextDocument",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            tei = r.read()
    except Exception as e:  # noqa: BLE001
        raise IngestError(f"GROBID request failed: {e}") from e
    return parse_tei(tei)


def _text(el) -> str:
    return " ".join("".join(el.itertext()).split()) if el is not None else ""


def parse_tei(tei: bytes | str) -> Document:
    root = ET.fromstring(tei)
    doc = Document()
    doc.title = _text(root.find(f".//{TEI}titleStmt/{TEI}title"))
    doc.abstract = "\n\n".join(_text(p) for p in root.iter(f"{TEI}abstract")).strip()
    body = root.find(f".//{TEI}body")
    if body is not None:
        for div in body.findall(f"{TEI}div"):
            head = div.find(f"{TEI}head")
            title = _text(head) or "Untitled"
            n = head.get("n", "") if head is not None else ""
            level = n.count(".") + 1 if n else 1
            paras = [_text(p) for p in div.findall(f"{TEI}p")]
            doc.sections.append(Section(title=title, text="\n\n".join(paras), level=level))
    for bib in root.iter(f"{TEI}biblStruct"):
        t = _text(bib.find(f".//{TEI}title"))
        authors = ", ".join(
            _text(a.find(f"{TEI}surname")) for a in bib.iter(f"{TEI}author") if a.find(f"{TEI}surname") is not None
        )
        year = bib.find(f".//{TEI}date")
        y = year.get("when", "")[:4] if year is not None else ""
        if t:
            doc.references.append(f"{authors} ({y}). {t}".strip())
    return doc


def dump_debug(doc: Document) -> str:
    return json.dumps(doc.to_dict(), ensure_ascii=False, indent=2)
