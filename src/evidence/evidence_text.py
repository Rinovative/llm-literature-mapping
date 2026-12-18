"""Page texts of a PDF, read once and cached by the sha256 of the PDF bytes, and recovered by OCR without a text layer.

Responsibilities:
  - Extract the text of every page of a PDF with pypdfium2 and bind it to the sha256 of the bytes it came from, the
    extractor and the sha256 of the page list (the evidence binding of a review check)
  - Publish the page texts as `<sha256>.json` in a cache folder and validate every cache file before it is served; a
    read-only load (`extract=False`) serves an entry alone and refuses a PDF without one, never extracting or writing
  - Decide whether the page texts of an entry are usable (`usable_pages`), the one rule its consumers (the recovery, the
    identification's PDF check, the review's scope) apply: no page with text, or a text layer that is garbled, is not
  - Replace a cache entry whose text layer is unusable (blank or garbled) with the page texts evidence_ocr recognises
    (`recover_page_texts`), under the per-PDF lock `<sha256>.lock`

Design principles:
  - A cache file records the sha256 of the PDF, the extractor and the sha256 of its own page list; it is served only
    when the sha256 values match and the extractor is one of exactly two, the current text layer (`TEXT_LAYER`) or the
    current OCR extraction (`evidence_ocr.EXTRACTOR`), so it never serves the text of another PDF, of another
    extractor or a page list edited after publication; an OCR entry is served only with text on some page, as the
    recovery never publishes one without
  - A cache file that does not match, including one of the first format without these records, is refused, never
    silently rebuilt or overwritten; the only replacement is that of an unusable (blank or garbled) text layer by
    recognised text, decided again under the lock and published atomically (`common.files.replace_text`), so a reader
    sees the old or the new entry
  - A text layer is garbled when more than `GARBLED_SHARE` of the whitespace-separated tokens over all its pages are
    longer than `GARBLED_TOKEN` characters (spaces extracted as a letter, control characters); calibrated on the 408
    cached text layers of the first two projects, whose six garbled ones have shares of 0.33 to 0.63 and every other at
    most 0.015; an OCR entry is never judged garbled, so a recovered entry is never recovered again
  - The per-PDF lock is a file created exclusively (`O_CREAT | O_EXCL`, honoured over NFSv4, unlike `flock`) by the
    process that recovers, holding its host, pid and start time, and removed by that process on every exit path; an
    existing one refuses and is never removed by the refused caller
  - SIGTERM and SIGINT are deferred (`common.files.deferred_signals`) while the lock is created and while it is removed,
    so a signal at any point after its creation ends the process only once the lock is removed again, chained from an
    error that ended the body, whose traceback then reaches stderr once
  - Documents, pages and text pages are closed on every path

This module does NOT:
  - Match quotes (evidence_quotes owns that), run the OCR engine (evidence_ocr owns that), create the cache folder,
    evict cache files or break a stale lock
"""

import contextlib
import hashlib
import json
import os
import socket
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any, Literal

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker

from src.common import files, locks

from . import evidence_ocr as ocr

# Names the page-text format (bump it when _extract changes its output) and the installed pypdfium2, which pins PDFium
TEXT_LAYER = f"text-range/1 pypdfium2/{metadata.version('pypdfium2')}"
_EXTRACTORS = (TEXT_LAYER, ocr.EXTRACTOR)  # a tuple: `in` compares by equality, also for an unhashable value of a tampered file
_CACHE_KEYS = frozenset({"sha256", "extractor", "pages_sha256", "pages"})
GARBLED_TOKEN = 25  # characters a token of a garbled text layer exceeds
GARBLED_SHARE = 0.2  # share of such tokens above which a text layer is garbled

type Recovery = Literal["recovered", "has_text", "nothing_recognised"]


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
        The extractor that read the pages: `TEXT_LAYER` or `evidence_ocr.EXTRACTOR`.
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
    return PageTexts(sha256=sha256, pages=tuple(pages), extractor=TEXT_LAYER, pages_sha256=_pages_sha256(pages))


def _pages_sha256(pages: Sequence[str]) -> str:
    """Return the sha256 of the canonical JSON of the page list (ASCII, no spaces)."""
    return hashlib.sha256(json.dumps(list(pages), separators=(",", ":")).encode("ascii")).hexdigest()


def _record(texts: PageTexts) -> str:
    """Return the JSON of a cache file for the page texts."""
    record = {"sha256": texts.sha256, "extractor": texts.extractor, "pages_sha256": texts.pages_sha256, "pages": list(texts.pages)}
    return json.dumps(record, ensure_ascii=False)


def _has_text(pages: Sequence[str]) -> bool:
    """Return whether any page holds more than whitespace."""
    return any(page.strip() for page in pages)


def _garbled(pages: Sequence[str]) -> bool:
    """Return whether more than `GARBLED_SHARE` of the whitespace-separated tokens of the pages exceed `GARBLED_TOKEN` characters."""
    tokens = [token for page in pages for token in page.split()]
    return bool(tokens) and sum(len(token) > GARBLED_TOKEN for token in tokens) / len(tokens) > GARBLED_SHARE


def _validated(cache_file: Path, sha256: str) -> PageTexts:
    """Read a cache file and refuse it unless it records this PDF, a current extractor and the sha256 of its own pages; an OCR entry needs text."""
    payload: Any = json.loads(cache_file.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or set(payload) != _CACHE_KEYS:
        msg = f"cache file {cache_file} must be an object with exactly the keys {', '.join(sorted(_CACHE_KEYS))}"
        raise ValueError(msg)
    pages = payload["pages"]
    if not isinstance(pages, list) or not all(isinstance(page, str) for page in pages):
        msg = f"cache file {cache_file} must hold the page texts as a list of strings"
        raise ValueError(msg)
    matches = {
        "sha256": payload["sha256"] == sha256,
        "extractor": payload["extractor"] in _EXTRACTORS,
        "pages_sha256": payload["pages_sha256"] == _pages_sha256(pages),
    }
    differing = [key for key, matched in matches.items() if not matched]
    if differing:
        msg = f"cache file {cache_file} does not match the PDF with sha256 {sha256} in {', '.join(differing)}; remove it to extract the PDF again"
        raise ValueError(msg)
    if payload["extractor"] == ocr.EXTRACTOR and not _has_text(pages):  # the recovery publishes an OCR entry only with text
        msg = f"cache file {cache_file} is an OCR entry without text on any page; remove it to extract the PDF again"
        raise ValueError(msg)
    return PageTexts(sha256=sha256, pages=tuple(pages), extractor=payload["extractor"], pages_sha256=payload["pages_sha256"])


def _holder(lock: Path) -> str:
    """Return the holder line of an existing lock file for its refusal; bytes that are not UTF-8 are replaced."""
    try:
        return lock.read_text(encoding="utf-8", errors="replace").strip() or "no holder recorded yet"
    except OSError as unreadable:
        return f"unreadable ({unreadable})"


@contextlib.contextmanager
def _locked(cache_dir: Path, sha256: str) -> Iterator[None]:
    """Hold the per-PDF lock `<cache_dir>/<sha256>.lock`, created exclusively and removed on exit; an existing one refuses.

    Its creation (with the holder line) and its removal run under `common.files.deferred_signals`, the body does not, so
    a cancellation still stops the engine at once. The exception that left the body is raised again inside the removal's
    deferral, so a signal noted there ends the process chained from it, its traceback on stderr once.
    """
    lock = cache_dir / f"{sha256}.lock"
    created = False
    pending: BaseException | None = None
    try:
        with files.deferred_signals():
            try:
                descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError as error:
                msg = f"{lock} is held: {_holder(lock)}; another recovery of this PDF runs, or one ended without removing it"
                raise locks.LockError(msg) from error
            created = True
            try:
                os.write(descriptor, f"{socket.gethostname()} pid {os.getpid()} since {datetime.now(UTC).isoformat(timespec='seconds')}\n".encode())
            finally:
                os.close(descriptor)
        yield
    except BaseException as error:
        pending = error
        raise
    finally:
        if created:  # a refused caller never removes the lock it found
            with files.deferred_signals():
                lock.unlink(missing_ok=True)
                if pending is not None:  # raised again inside: a signal noted during the removal reports it (`deferred_signals`)
                    raise pending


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


def usable_pages(texts: PageTexts) -> tuple[str, ...]:
    """Return the page texts a consumer may read as text, none when the entry is unusable.

    Parameters
    ----------
    texts : PageTexts
        Page texts of one PDF, as `load_page_texts` serves them.

    Returns
    -------
    tuple[str, ...]
        All pages of an entry with text on some page that is no garbled text layer (module Design principles), else an
        empty tuple, so a consumer treats a blank or garbled text layer as a PDF without text; an OCR entry is never
        judged garbled.

    """
    garbled = texts.extractor != ocr.EXTRACTOR and _garbled(texts.pages)
    return texts.pages if _has_text(texts.pages) and not garbled else ()


def load_page_texts(pdf: Path, cache_dir: Path, *, extract: bool = True) -> PageTexts:
    """Return the page texts of a PDF, served from `<cache_dir>/<sha256>.json` when it exists.

    Parameters
    ----------
    pdf : Path
        PDF file.
    cache_dir : Path
        Existing cache folder.
    extract : bool
        Whether a PDF without cache entry is extracted and its page texts published in the cache; False serves the
        entry alone and refuses a PDF without one, so the read never extracts or writes.

    Returns
    -------
    PageTexts
        The sha256 of the file and the page texts in order, of the text layer or of a recovered OCR entry.

    Raises
    ------
    FileNotFoundError
        If the cache folder does not exist, or, with `extract` False, it holds no entry of this PDF.
    ValueError
        If the cache file has another shape or does not record the sha256 of this PDF, a current extractor and the
        sha256 of its own page list, or is an OCR entry without text on any page; it is never rebuilt.

    """
    if not cache_dir.is_dir():
        msg = f"cache folder {cache_dir} does not exist"
        raise FileNotFoundError(msg)
    data = pdf.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    cache_file = cache_dir / f"{sha256}.json"
    if cache_file.exists():
        return _validated(cache_file, sha256)
    if not extract:
        msg = f"no cached page texts of PDF {pdf.name}"
        raise FileNotFoundError(msg)
    texts = _extract(data, sha256)
    try:
        files.write_new_text(cache_file, _record(texts))
    except FileExistsError:  # another process published it first
        return _validated(cache_file, sha256)
    return texts


def recover_page_texts(pdf: Path, cache_dir: Path, *, threads: int) -> Recovery:
    """Replace the cache entry of a PDF whose text layer is unusable (blank or garbled, `usable_pages`) with the page texts OCR recognises.

    Parameters
    ----------
    pdf : Path
        PDF file.
    cache_dir : Path
        Existing cache folder, the one `load_page_texts` serves.
    threads : int
        Threads of the OCR engine; the CPUs allocated to the job.

    Returns
    -------
    Recovery
        "has_text" when the entry is usable (an OCR entry always is) and nothing ran, "recovered" when the OCR entry
        replaced the blank or garbled one, "nothing_recognised" when OCR found no text on any page (entry unchanged).

    Raises
    ------
    FileNotFoundError
        If the cache folder does not exist.
    common.locks.LockError
        If the lock `<cache_dir>/<sha256>.lock` exists; it stays untouched.
    ValueError
        If the cache entry is refused as by `load_page_texts`, the PDF changed after its entry was read, or OCR returned
        another page count than the entry holds (entry unchanged).

    Notes
    -----
    The lock is held from the re-reading of the entry through the publication and removed on every exit path; errors
    of the engine propagate after it is removed. The lock's creation and removal and the publication defer SIGTERM and
    SIGINT (`common.files.deferred_signals`): a signal there raises SystemExit(128 + signal) only after the lock and any
    temporary file are removed, chained from an error that was propagating (of the engine, say), whose traceback then
    goes to stderr. Call it from the main thread only.

    """
    served = load_page_texts(pdf, cache_dir)
    if served.extractor != TEXT_LAYER or usable_pages(served):
        return "has_text"
    with _locked(cache_dir, served.sha256):
        data = pdf.read_bytes()  # read once: the bytes OCR sees are the bytes the sha256 check binds
        if hashlib.sha256(data).hexdigest() != served.sha256:
            msg = f"{pdf} changed after its cache entry {served.sha256}.json was read; run the recovery again"
            raise ValueError(msg)
        cache_file = cache_dir / f"{served.sha256}.json"
        current = _validated(cache_file, served.sha256)
        if current.extractor != TEXT_LAYER or usable_pages(current):  # another recovery finished before the lock
            return "has_text"
        pages = ocr.recognize_pages(data, threads)
        if len(pages) != len(current.pages):
            msg = f"OCR of {pdf} returned {len(pages)} pages, the cache entry {cache_file} holds {len(current.pages)}"
            raise ValueError(msg)
        if not _has_text(pages):
            return "nothing_recognised"
        recovered = PageTexts(sha256=served.sha256, pages=pages, extractor=ocr.EXTRACTOR, pages_sha256=_pages_sha256(pages))
        files.replace_text(cache_file, _record(recovered))
    return "recovered"
