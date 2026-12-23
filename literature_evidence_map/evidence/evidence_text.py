"""Page texts of a PDF, read once and cached by the sha256 of the PDF bytes, repaired or recovered by OCR without a usable text layer.

Responsibilities:
  - Extract the text of every page of a PDF with pypdfium2 and bind it to the sha256 of the bytes it came from, the
    extractor and the sha256 of the page list (the evidence binding of a review check)
  - Publish the page texts as `<sha256>.json` in a cache folder and validate every cache file before it is served; a
    read-only load (`extract=False`) serves an entry alone and refuses a PDF without one, never extracting or writing
  - Decide whether the page texts of an entry are usable (`usable_pages`), the one rule its consumers (the recovery, the
    identification's PDF check, the review's scope) apply: no page with text, or a text layer that is garbled, is not
  - Repair a garbled text layer that prints every word space as one letter of a separator font, where the repair is what
    makes it usable, for the PDF and font by font on every page (`_repaired`)
  - Replace a cache entry whose text layer is unusable (blank or garbled) with its repaired text layer, else with the
    page texts evidence_ocr recognises, with `force` also a named PDF's usable one whose title block extracts with
    broken glyphs (by OCR, as only a garbled text layer is repaired), and with `force` an OCR entry with a repaired text
    layer (`recover_page_texts`), under the per-PDF lock `<sha256>.lock`

Design principles:
  - A cache file records the sha256 of the PDF, the extractor and the sha256 of its own page list; it is served only
    when the sha256 values match and the extractor is one of exactly three, the current text layer (`TEXT_LAYER`), or a
    recovered text of the current format, a repaired text layer (`REPAIRED_LAYER`) or an OCR extraction
    (`evidence_ocr.EXTRACTOR`), whatever package versions made it (`_RECOVERED`), since a new recovery costs a job and
    gains nothing; so it never serves the text of another PDF, of another extractor or a page list edited after
    publication; an OCR entry is served only with text on some page, as the recovery never publishes one without
  - An intact entry (its keys and both sha256 values match) of a text layer read by another version, or of a recovery
    in another format (`_KNOWN_KINDS`: the same names, other numbers), counts as no entry: a load extracts the PDF
    again, which takes a moment, and replaces it, so an update of a package needs no manual step
  - Any other cache file that does not match, including one of the first format without these records, is refused, never
    silently rebuilt or overwritten; the only replacements of a current entry are that of an unusable (blank or garbled)
    text layer by a repaired text layer or else by recognised text, that of a forced usable one by recognised text, and
    that of a forced OCR entry by a repaired text layer, decided again under the lock; every replacement is published
    atomically (`common.files.replace_text`), so a reader sees the old or the new entry; a repaired entry is never
    replaced, and an OCR entry is never recognised again
  - The rename of that publication is the commit point of both routes, repair and OCR: a failure before it leaves the
    old entry intact; once it ran, the repaired or OCR entry is published, also when the recovery then raises (the
    folder sync failing, or the exit of a signal deferred through the publication), and a rerun serves that entry and
    returns `has_text`
  - A separator font of a page is a font name that prints at least `SEPARATOR_MINIMUM` characters other than whitespace
    among those the text range shows, all one and the same ASCII lowercase letter, with exactly as many hidden NULs of
    that font as letters (U+0000 without text index, which the range leaves out) and each letter right after one of
    them in PDFium's character order: the signature of the broken font, paired and not only counted, so a font of
    genuine letters (a variable `g`) is refused also when it carries as many NULs elsewhere; calibrated on five Elsevier
    PDFs whose font `F15` prints 183 to 544 `g` on page 1, while their real `g` come from the text fonts, and on every
    page of three of them, where each of the 8957 to 13933 letters of `F15` per PDF has its NUL right before it, none
    after it or apart. A page with one is rebuilt from its characters as the range shows them (those with a text index,
    none above the Basic Multilingual Plane, PDFium's hyphen mark U+0002 as U+FFFE) with each separator letter as a
    space; text indices cannot locate a letter, as the range loses characters above that plane while their indices
    count. A page without one reads exactly as the text layer. A rebuild that differs from the range in anything but
    separator letters gives way to OCR
  - A repair is taken only where it is what makes the text layer usable, for the PDF and on every page it changes: a
    page has a separator font, the repaired pages are usable, the text layer they repair (the range of every page, as
    `TEXT_LAYER` reads it) is garbled, and on every page each separator font alone, its letters as spaces, lowers the
    page's share of tokens longer than `GARBLED_TOKEN` (0 without tokens) by at least `SEPARATOR_DROP`; otherwise the
    whole PDF goes to OCR (an OCR entry stays), never partly repaired, so a usable text layer is never repaired, also
    under `force`, nor is the OCR entry of such a PDF, nor a page of genuine letters in a PDF garbled on other pages.
    The signature cannot tell the defect from genuine letters that copy its structure (code 0, then the letter, in one
    font: a variable `g`, each right after a hidden NUL); the effect can, calibrated on the three PDFs probed on every
    page, whose text layers are garbled (shares of long tokens 0.451, 0.631 and 0.399) and their repairs usable (0.005,
    0.000 and 0.000), with one separator font on each of their 56 separated pages, whose share it lowers by at least
    0.200, 0.162 (the title page of Lê et al., 0.174 to 0.012) and 0.194, while a normal text layer with a font of
    single letters has 0.000 before and after. No page needs a share of its own after the repair, as pages with DOIs or
    URLs keep long tokens; the repaired pages are judged together. Known residual: a single-letter font with paired NULs
    whose letters alone lower its page's share by `SEPARATOR_DROP`, in a PDF whose text layer is garbled, is treated as
    the defect, which its structure cannot be told apart from
  - A text layer, repaired or not, is garbled when more than `GARBLED_SHARE` of the whitespace-separated tokens over all
    its pages are longer than `GARBLED_TOKEN` characters (spaces extracted as a letter, control characters); calibrated
    on the 408 cached text layers of the first two projects, whose six garbled ones have shares of 0.33 to 0.63 and
    every other at most 0.015; an OCR entry is never judged garbled, so a recovered entry is never recovered again
  - The per-PDF lock is a file created exclusively (`O_CREAT | O_EXCL`, honoured over NFSv4, unlike `flock`) by the
    process that recovers, holding its host, pid and start time, and removed by that process on every exit path; an
    existing one refuses and is never removed by the refused caller
  - SIGTERM and SIGINT are deferred (`common.files.deferred_signals`) while the lock is created and while it is removed,
    so a signal at any point after its creation ends the process only once the lock is removed again, chained from an
    error that ended the body, whose traceback then reaches stderr once
  - Documents, pages and text pages are closed on every path
  - The cache lies outside every project folder (`common.locks.require_outside`, symlinked parents resolved): a load or
    recovery from a cache inside one refuses before anything is read or written, so a cache write, such as OCR on a
    compute node, never bypasses a project's lock

This module does NOT:
  - Match quotes (evidence_quotes owns that), run the OCR engine (evidence_ocr owns that), create the cache folder,
    evict cache files or break a stale lock
"""

import contextlib
import ctypes
import hashlib
import json
import os
import re
import socket
import string
from collections import Counter
from collections.abc import Container, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any, Literal

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker
import pypdfium2.raw as pdfium_c  # type: ignore[import-untyped]  # as above

from literature_evidence_map.common import files, locks

from . import evidence_ocr as ocr

# Names the page-text format (bump it when _extract changes its output) and the installed pypdfium2, which pins PDFium
TEXT_LAYER = f"text-range/1 pypdfium2/{metadata.version('pypdfium2')}"
# The text layer with the letters of separator fonts as spaces (bump space-font when _repaired changes its output)
REPAIRED_LAYER = f"text-range/1 space-font/1 pypdfium2/{metadata.version('pypdfium2')}"
_EXTRACTORS = (TEXT_LAYER, REPAIRED_LAYER, ocr.EXTRACTOR)  # a tuple: `in` compares by equality, also for an unhashable value of a tampered file
# The same three extractors with any numbers, and the two recoveries in their current format with any package versions
_KNOWN_KINDS = re.compile("|".join(re.sub(r"/[^ /]+", lambda _: r"/\d[^ /]*", extractor) for extractor in _EXTRACTORS))
_RECOVERED = re.compile("|".join(re.sub(r"(rapidocr|onnxruntime|pypdfium2)/[^ /]+", r"\1/\\d[^ /]*", kind) for kind in _EXTRACTORS[1:]))
_CACHE_KEYS = frozenset({"sha256", "extractor", "pages_sha256", "pages"})
GARBLED_TOKEN = 25  # characters a token of a garbled text layer exceeds
GARBLED_SHARE = 0.2  # share of such tokens above which a text layer is garbled
SEPARATOR_MINIMUM = 20  # characters other than whitespace a separator font prints on a page, all one ASCII lowercase letter
SEPARATOR_DROP = 0.1  # least drop of its page's share of long tokens when a separator font's letters alone become spaces
_HYPHEN_MARK = "\x02"  # PDFium's code of a hyphen that splits a word, which its text range gives as U+FFFE
_LAST_BMP = 0xFFFF  # the text range loses every character above the Basic Multilingual Plane

type Recovery = Literal["repaired", "recovered", "has_text", "nothing_recognised"]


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
        The extractor that read the pages: `TEXT_LAYER`, `REPAIRED_LAYER` or `evidence_ocr.EXTRACTOR`.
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


def _font(handle: Any, index: int) -> bytes:  # noqa: ANN401 - the untyped FPDF_TEXTPAGE handle of pypdfium2
    """Return the base font name PDFium reports for a character, empty for a generated one."""
    length = pdfium_c.FPDFText_GetFontInfo(handle, index, None, 0, None)
    if not length:
        return b""
    buffer = ctypes.create_string_buffer(length)
    pdfium_c.FPDFText_GetFontInfo(handle, index, buffer, length, None)
    return buffer.raw[: length - 1]


def _spaced(shown: Sequence[tuple[str, bytes]], fonts: Container[bytes]) -> str:
    """Return the shown characters, each with its font, as text with every letter of the fonts as a space."""
    return "".join(" " if font in fonts and not char.isspace() else char for char, font in shown)


def _repaired_page(textpage: Any) -> tuple[str, bool] | None:  # noqa: ANN401 - an untyped pypdfium2 PdfTextPage
    """Return the page's text range with each separator-font letter as a space and whether it has one (module Design principles).

    The page is rebuilt from its characters as the text range shows them: only those with a text index (the NUL before
    each separator has none), none outside the Basic Multilingual Plane (the range loses them, while their text index
    still counts, so text indices cannot locate a letter), and PDFium's hyphen mark U+0002 as U+FFFE; None when that
    rebuild is not the text range, so a repair never changes anything but separator letters. A separator font also
    needs a NUL of its own without a text index right before each letter it shows in PDFium's character order, and no
    other such NUL: paired, not only counted, so a font of genuine letters that carries as many NULs elsewhere is refused.
    None also when a separator font's letters alone, as spaces, lower the page's share of long tokens by less than
    `SEPARATOR_DROP`, so a page of genuine letters that copy the signature sends the whole PDF to OCR.
    """
    handle = textpage.raw
    text = textpage.get_text_range()
    shown: list[tuple[str, bytes]] = []
    nuls: dict[int, bytes] = {}  # the font of each NUL without a text index, by its character index
    paired: Counter[bytes] = Counter()  # per font the letters shown right after such a NUL of the same font
    for index in range(pdfium_c.FPDFText_CountChars(handle)):
        char = chr(pdfium_c.FPDFText_GetUnicode(handle, index))
        if pdfium_c.FPDFText_GetTextIndexFromCharIndex(handle, index) < 0:
            if char == "\0":
                nuls[index] = _font(handle, index)
        elif ord(char) <= _LAST_BMP:
            font = _font(handle, index)
            shown.append(("\ufffe" if char == _HYPHEN_MARK else char, font))
            paired[font] += not char.isspace() and nuls.get(index - 1) == font
    by_font: dict[bytes, list[str]] = {}
    for char, font in shown:
        if not char.isspace():
            by_font.setdefault(font, []).append(char)
    hidden = Counter(nuls.values())  # per font the NULs without a text index
    separators = {
        font
        for font, chars in by_font.items()
        if font and len(chars) >= SEPARATOR_MINIMUM and len(set(chars)) == 1 and chars[0] in string.ascii_lowercase
        if hidden[font] == len(chars) == paired[font]  # as many such NULs as letters, each right before its letter
    }
    if not separators:
        return text, False
    if "".join(char for char, _ in shown) != text:
        return None
    if any(_long_share([text]) - _long_share([_spaced(shown, {font})]) < SEPARATOR_DROP for font in separators):
        return None  # a font whose letters alone do not de-garble the page: the whole PDF goes to OCR
    return _spaced(shown, separators), True


def _repaired(data: bytes, sha256: str) -> PageTexts | None:
    """Read the PDF bytes with every separator-font letter as a space (module Design principles).

    None unless a page has one, each separator font alone lowers its page's share of long tokens by at least
    `SEPARATOR_DROP` (`_repaired_page`), the repaired pages are usable and the text layer they repair (the text range of
    every page, as `_extract` reads it) is garbled: a repair is taken only where it is what makes the text layer usable,
    for the PDF and on every page it changes.
    """
    document = pdfium.PdfDocument(data)
    try:
        layer: list[str] = []
        pages: list[str] = []
        separated = False
        for index in range(len(document)):
            page = document[index]
            try:
                textpage = page.get_textpage()
                try:
                    layer.append(textpage.get_text_range())
                    repaired = _repaired_page(textpage)
                finally:
                    textpage.close()
            finally:
                page.close()
            if repaired is None:
                return None
            pages.append(repaired[0])
            separated = separated or repaired[1]
    finally:
        document.close()
    texts = PageTexts(sha256=sha256, pages=tuple(pages), extractor=REPAIRED_LAYER, pages_sha256=_pages_sha256(pages))
    return texts if separated and usable_pages(texts) and _garbled(layer) else None


def _is_ocr(extractor: str) -> bool:
    """Return whether the texts of a served extractor were recognised, by any version of the engine."""
    return extractor.startswith("ocr/")


def _recoverable(texts: PageTexts, *, force: bool) -> bool:
    """Return whether a recovery may replace the entry: an unusable text layer, or with `force` any text layer or an OCR entry."""
    if texts.extractor == TEXT_LAYER:
        return force or not usable_pages(texts)
    return force and _is_ocr(texts.extractor)  # a repaired entry is never replaced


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


def _long_share(pages: Sequence[str]) -> float:
    """Return the share of the whitespace-separated tokens of the pages that exceed `GARBLED_TOKEN` characters, 0 without tokens."""
    tokens = [token for page in pages for token in page.split()]
    return sum(len(token) > GARBLED_TOKEN for token in tokens) / len(tokens) if tokens else 0.0


def _garbled(pages: Sequence[str]) -> bool:
    """Return whether more than `GARBLED_SHARE` of the whitespace-separated tokens of the pages exceed `GARBLED_TOKEN` characters."""
    return _long_share(pages) > GARBLED_SHARE


def _validated(cache_file: Path, sha256: str) -> PageTexts | None:
    """Read a cache file, None for an intact one that counts as no entry (module Design principles).

    Any other file is refused unless it records this PDF, an extractor that is served and the sha256 of its own pages;
    an OCR entry needs text.
    """
    payload: Any = json.loads(cache_file.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or set(payload) != _CACHE_KEYS:
        msg = f"cache file {cache_file} must be an object with exactly the keys {', '.join(sorted(_CACHE_KEYS))}"
        raise ValueError(msg)
    pages = payload["pages"]
    if not isinstance(pages, list) or not all(isinstance(page, str) for page in pages):
        msg = f"cache file {cache_file} must hold the page texts as a list of strings"
        raise ValueError(msg)
    extractor = payload["extractor"]
    current = extractor in _EXTRACTORS or (isinstance(extractor, str) and _RECOVERED.fullmatch(extractor) is not None)
    matches = {
        "sha256": payload["sha256"] == sha256,
        "extractor": current or (isinstance(extractor, str) and _KNOWN_KINDS.fullmatch(extractor) is not None),
        "pages_sha256": payload["pages_sha256"] == _pages_sha256(pages),
    }
    differing = [key for key, matched in matches.items() if not matched]
    if differing:
        msg = f"cache file {cache_file} does not match the PDF with sha256 {sha256} in {', '.join(differing)}; remove it to extract the PDF again"
        raise ValueError(msg)
    if not current:
        return None
    if _is_ocr(extractor) and not _has_text(pages):  # the recovery publishes an OCR entry only with text
        msg = f"cache file {cache_file} is an OCR entry without text on any page; remove it to extract the PDF again"
        raise ValueError(msg)
    return PageTexts(sha256=sha256, pages=tuple(pages), extractor=extractor, pages_sha256=payload["pages_sha256"])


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
    garbled = not _is_ocr(texts.extractor) and _garbled(texts.pages)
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
        entry alone and refuses a PDF without one, so the read never extracts or writes. An intact text layer read by
        another version counts as none, and the extraction replaces it.

    Returns
    -------
    PageTexts
        The sha256 of the file and the page texts in order, of the text layer, of a repaired text layer or of a
        recovered OCR entry.

    Raises
    ------
    FileNotFoundError
        If the cache folder does not exist, or, with `extract` False, it holds no entry of this PDF.
    common.locks.LockError
        If the cache folder resolves into a project folder (`common.locks.require_outside`), so no cache write
        bypasses a project's lock; before anything is read.
    ValueError
        If the cache file has another shape or does not record the sha256 of this PDF, a known extractor and the
        sha256 of its own page list, or is an OCR entry without text on any page; it is never rebuilt.

    Notes
    -----
    The replacement of an entry of another version takes no lock. The entry is read again after the extraction, so one
    published meanwhile, a recovery's OCR entry too, is served and stays. The window left is the write between that read
    and its rename: a recovery would have to replace the older entry itself, run and publish within it to be overwritten.

    """
    if not cache_dir.is_dir():
        msg = f"cache folder {cache_dir} does not exist"
        raise FileNotFoundError(msg)
    locks.require_outside(cache_dir)  # a cache write there would bypass the project's lock
    data = pdf.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    cache_file = cache_dir / f"{sha256}.json"
    if cache_file.exists() and (served := _validated(cache_file, sha256)) is not None:
        return served
    if not extract:
        msg = f"no cached page texts of PDF {pdf.name}"
        raise FileNotFoundError(msg)
    texts = _extract(data, sha256)
    try:
        files.write_new_text(cache_file, _record(texts))
    except FileExistsError:  # an entry of another version, or one another process published during the extraction
        if (served := _validated(cache_file, sha256)) is not None:  # read again right before the replacement: a current entry stays
            return served
        files.replace_text(cache_file, _record(texts))
    return texts


def recover_page_texts(pdf: Path, cache_dir: Path, *, threads: int, force: bool = False) -> Recovery:
    """Replace the cache entry of a PDF whose text layer is unusable (blank or garbled, `usable_pages`) by its repaired layer, else by OCR.

    Parameters
    ----------
    pdf : Path
        PDF file.
    cache_dir : Path
        Existing cache folder, the one `load_page_texts` serves.
    threads : int
        Threads of the OCR engine; the CPUs allocated to the job.
    force : bool
        Replace a usable text layer too, by OCR, as only a garbled text layer is repaired: the explicit route for a
        named PDF whose text layer extracts its title block with broken glyphs; the OCR entry then binds every later
        check of the PDF, so checks bound to the text layer go stale. With `force` an OCR entry is replaced by a
        repaired text layer only (where the PDF's text layer is garbled, each separator font lowers its page's share of
        long tokens and the repair is usable), never recognised again; a repaired entry is never replaced.

    Returns
    -------
    Recovery
        "has_text" when nothing ran or no repair replaced a forced OCR entry (entry unchanged), "repaired" when the
        repaired text layer replaced the entry, "recovered" when the OCR entry replaced the text layer,
        "nothing_recognised" when OCR found no text on any page (entry unchanged).

    Raises
    ------
    FileNotFoundError
        If the cache folder does not exist.
    common.locks.LockError
        If the lock `<cache_dir>/<sha256>.lock` exists; it stays untouched. Also if the cache folder lies inside a
        project folder (`load_page_texts`).
    ValueError
        If the cache entry is refused as by `load_page_texts`, the PDF changed after its entry was read, or the repair
        or OCR returned another page count than the entry holds (entry unchanged).

    Notes
    -----
    The lock is held from the re-reading of the entry through the publication and removed on every exit path; errors
    of the engine propagate after it is removed. The rename of the publication (`common.files.replace_text`) is the
    commit point of both routes, repair and OCR: a failure before it leaves the entry unchanged; a failure after it
    (the folder sync) raises with the repaired or OCR entry already published, which a rerun serves and answers with
    "has_text". The lock's creation and removal and the publication defer SIGTERM and SIGINT
    (`common.files.deferred_signals`): a signal there raises SystemExit(128 + signal) only after the lock and any
    temporary file are removed, chained from an error that was propagating (of the engine, say), whose traceback then
    goes to stderr. Call it from the main thread only.

    """
    served = load_page_texts(pdf, cache_dir)
    if not _recoverable(served, force=force):
        return "has_text"
    with _locked(cache_dir, served.sha256):
        data = pdf.read_bytes()  # read once: the bytes the repair and OCR see are the bytes the sha256 check binds
        if hashlib.sha256(data).hexdigest() != served.sha256:
            msg = f"{pdf} changed after its cache entry {served.sha256}.json was read; run the recovery again"
            raise ValueError(msg)
        cache_file = cache_dir / f"{served.sha256}.json"
        current = _validated(cache_file, served.sha256) or served  # None: an installation of another version replaced the served entry
        if not _recoverable(current, force=force):  # another recovery finished before the lock
            return "has_text"
        recovered = _repaired(data, served.sha256)
        if recovered is None:
            if current.extractor != TEXT_LAYER:  # an OCR entry is replaced by a repaired layer only, never recognised again
                return "has_text"
            pages = ocr.recognize_pages(data, threads)
            recovered = PageTexts(sha256=served.sha256, pages=pages, extractor=ocr.EXTRACTOR, pages_sha256=_pages_sha256(pages))
        if len(recovered.pages) != len(current.pages):
            source = "the repair" if recovered.extractor == REPAIRED_LAYER else "OCR"
            msg = f"{source} of {pdf} returned {len(recovered.pages)} pages, the cache entry {cache_file} holds {len(current.pages)}"
            raise ValueError(msg)
        if not _has_text(recovered.pages):
            return "nothing_recognised"
        files.replace_text(cache_file, _record(recovered))
    return "repaired" if recovered.extractor == REPAIRED_LAYER else "recovered"
