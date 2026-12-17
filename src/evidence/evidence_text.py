"""Page texts of a PDF, read once and cached by the sha256 of the PDF bytes.

Responsibilities:
  - Extract the text of every page of a PDF with pypdfium2 and bind it to the sha256 of the bytes it came from, the
    extractor and the sha256 of the page list (the evidence binding of a review check)
  - Publish the page texts as `<sha256>.json` in a cache folder and validate every cache file before it is served

Design principles:
  - A cache file records the sha256 of the PDF, the extractor (text format version and pypdfium2 version) and the
    sha256 of its own page list; it is served only when all three match, so it never serves the text of another PDF,
    of another extractor or a page list edited after publication
  - A cache file that does not match, including one of the first format without these records, is refused, never
    silently rebuilt or overwritten
  - Documents, pages and text pages are closed on every path

This module does NOT:
  - Match quotes (evidence_quotes owns that), run OCR for scanned PDFs, create the cache folder or evict cache files
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker

from src.common import files

# Names the page-text format (bump it when _extract changes its output) and the installed pypdfium2, which pins PDFium
_EXTRACTOR = f"text-range/1 pypdfium2/{metadata.version('pypdfium2')}"
_CACHE_KEYS = frozenset({"sha256", "extractor", "pages_sha256", "pages"})


@dataclass(frozen=True, slots=True)
class PageTexts:
    """Text of every page of one PDF.

    Attributes
    ----------
    sha256 : str
        Hex digest of the PDF bytes.
    pages : tuple[str, ...]
        Page texts in order; page 1 is index 0.
    extractor : str
        The extractor that read the pages (text format version and pypdfium2 version).
    pages_sha256 : str
        Hex digest of the canonical JSON of the page list, the digest a cache file records.

    """

    sha256: str
    pages: tuple[str, ...]
    extractor: str
    pages_sha256: str


def _extract(data: bytes, sha256: str) -> PageTexts:
    """Read the text of every page of the PDF bytes."""
    document = pdfium.PdfDocument(data)
    try:
        pages: list[str] = []
        for index in range(len(document)):
            page = document[index]
            try:
                textpage = page.get_textpage()
                try:
                    pages.append(textpage.get_text_range())
                finally:
                    textpage.close()
            finally:
                page.close()
    finally:
        document.close()
    return PageTexts(sha256=sha256, pages=tuple(pages), extractor=_EXTRACTOR, pages_sha256=_pages_sha256(pages))


def _pages_sha256(pages: Sequence[str]) -> str:
    """Return the sha256 of the canonical JSON of the page list (ASCII, no spaces)."""
    return hashlib.sha256(json.dumps(list(pages), separators=(",", ":")).encode("ascii")).hexdigest()


def _validated(cache_file: Path, sha256: str) -> PageTexts:
    """Read a cache file and refuse it unless it records this PDF, the current extractor and the sha256 of its own pages."""
    payload: Any = json.loads(cache_file.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or set(payload) != _CACHE_KEYS:
        msg = f"cache file {cache_file} must be an object with exactly the keys {', '.join(sorted(_CACHE_KEYS))}"
        raise ValueError(msg)
    pages = payload["pages"]
    if not isinstance(pages, list) or not all(isinstance(page, str) for page in pages):
        msg = f"cache file {cache_file} must hold the page texts as a list of strings"
        raise ValueError(msg)
    expected = {"sha256": sha256, "extractor": _EXTRACTOR, "pages_sha256": _pages_sha256(pages)}
    differing = [key for key, value in expected.items() if payload[key] != value]
    if differing:
        msg = f"cache file {cache_file} does not match the PDF with sha256 {sha256} in {', '.join(differing)}; remove it to extract the PDF again"
        raise ValueError(msg)
    return PageTexts(sha256=sha256, pages=tuple(pages), extractor=_EXTRACTOR, pages_sha256=payload["pages_sha256"])


def read_page_texts(pdf: Path) -> PageTexts:
    """Extract the text of every page of a PDF.

    Parameters
    ----------
    pdf : Path
        PDF file.

    Returns
    -------
    PageTexts
        The sha256 of the file and the page texts in order.

    """
    data = pdf.read_bytes()
    return _extract(data, hashlib.sha256(data).hexdigest())


def load_page_texts(pdf: Path, cache_dir: Path) -> PageTexts:
    """Return the page texts of a PDF, served from `<cache_dir>/<sha256>.json` when it exists.

    Parameters
    ----------
    pdf : Path
        PDF file.
    cache_dir : Path
        Existing cache folder.

    Returns
    -------
    PageTexts
        The sha256 of the file and the page texts in order.

    Raises
    ------
    FileNotFoundError
        If the cache folder does not exist.
    ValueError
        If the cache file has another shape or does not record the sha256 of this PDF, the current extractor and the
        sha256 of its own page list; it is never rebuilt.

    """
    if not cache_dir.is_dir():
        msg = f"cache folder {cache_dir} does not exist"
        raise FileNotFoundError(msg)
    data = pdf.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    cache_file = cache_dir / f"{sha256}.json"
    if cache_file.exists():
        return _validated(cache_file, sha256)
    texts = _extract(data, sha256)
    record = {"sha256": sha256, "extractor": texts.extractor, "pages_sha256": texts.pages_sha256, "pages": list(texts.pages)}
    try:
        files.write_new_text(cache_file, json.dumps(record, ensure_ascii=False))
    except FileExistsError:  # another process published it first
        return _validated(cache_file, sha256)
    return texts
