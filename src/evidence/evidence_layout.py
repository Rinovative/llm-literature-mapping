"""Layout of the text-layer pages of a PDF: lines, fonts and word boxes mapped onto the exact page texts.

Responsibilities:
  - Read, with pypdfium2, every character's box, origin, font size, font name and weight on the first pages of a PDF
    whose page texts the text layer gave (`evidence_text.TEXT_LAYER`), the pages a consumer shows (the metadata pass its
    first `sources_identify.TEXT_PAGES` of the usable page texts, as `review_manifest` selects them), and map them onto
    the page text through PDFium's character and text indices
  - Give each such page as lines in page-text order (line k of the page text is layout line k), each with its box, its
    baseline, its dominant font and its words (runs between whitespace) with their boxes and dominant fonts
    (`read_layouts`)
  - Give the same layout of one requested physical page of an open document (`read_page_layout`), the page a figure
    caption was chosen on (evidence_figures)

Design principles:
  - Fail closed: PDF bytes of another sha256 than the page texts' refuse; an OCR entry, unusable page texts and bytes
    PDFium cannot open have no layout; a page whose characters do not rebuild its page text exactly (an index PDFium
    cannot translate, another character, a text position no character covers, a line break PDFium did not generate),
    a rotated page or a word without a box has none, never a guessed one; a page without layout is judged on its text
    alone
  - Deterministic and bound to the page texts: PDFium is pinned by the extractor (`TEXT_LAYER` names the pypdfium2
    version), so the layout adds no binding; nothing is written, a process-local memo serves a PDF read before
  - Documents, pages and text pages are closed on every path

This module does NOT:
  - Extract or cache page texts (evidence_text owns that), judge a byline (review_gate owns that) or read OCR boxes

Notes:
  Coordinates are PDF points as PDFium gives them, left, bottom, right, top, on the unrotated page. A character's font is
  its printed size rounded to 0.01 pt (PDFium's font size times the vertical scale of the character's matrix, so a font
  set at 1 pt and scaled by its text matrix, as Wiley's pages set it, reads its printed size), its base font name
  without a subset prefix (`ABCDEF+`) and PDFium's weight (the font descriptor's weight, else one derived from its stem
  width, so `CMBX10` reads 570 and `CMR10` 345; 0 or -1 when unknown, as for a standard font without a descriptor).
  PDFium's text indices count UTF-16 code units: a character beyond the Basic Multilingual Plane is two characters of
  PDFium's, its surrogates, at two text indices, so each code unit of the page text must be PDFium's character at its
  text index, and a position of the page text takes the character of its first unit. PDFium's character for a hyphen
  splitting a word (U+0002) stands as U+FFFE in its text output, so it rebuilds that. The dominant font of a word or
  line is the font of most of its letters (of most of its characters without a letter), a tie going to the larger size,
  then to the name and weight in order; a word also gives the font of each of its characters in order, so a glyph set
  in another font than the word (an envelope in a symbol font glued to a name) is seen. Lines are those of
  `str.splitlines`, each without its break, so they are the lines the review gate splits the page text into; each break
  must be a carriage return and line feed whose two characters PDFium generated, so a page whose text a glyph breaks
  otherwise (one mapped to U+2028, say) has no layout. A line's baseline is the y of the origin of its first letter (of
  its first character without a letter).

"""

import ctypes
import hashlib
import itertools
import math
import re
import struct
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker
import pypdfium2.raw as pdfium_c  # type: ignore[import-untyped]

from . import evidence_text as text

type Box = tuple[float, float, float, float]  # left, bottom, right, top in PDF points

_SUBSET = re.compile(r"^[A-Z]{6}\+")  # the subset prefix of an embedded font's name
_WORD = re.compile(r"\S+")
_TEXT_FORM = {0x2: 0xFFFE}  # PDFium's mark of a hyphen splitting a word, which its text output writes as U+FFFE
_PLANE = 0xFFFF  # the last code point of the Basic Multilingual Plane: one beyond it takes two UTF-16 code units
_BREAK = "\r\n"  # the line break PDFium generates between two lines of a page's text, the only one a layout admits
_NAME_BUFFER = 256  # bytes of a font name PDFium writes; a longer name is cut, still deterministic
_MEMO: dict[tuple[str, tuple[str, ...], int], tuple["PageLayout | None", ...]] = {}  # process-local: sha256, page texts, pages laid out


@dataclass(frozen=True, slots=True, order=True)
class Font:
    """The font of a character: size in points, base font name and PDFium's weight (module notes)."""

    size: float
    name: str
    weight: int


@dataclass(frozen=True, slots=True)
class Word:
    """A run between whitespace: its offsets in the page text, its box, its dominant font and the font of each character in order."""

    start: int
    end: int
    box: Box
    font: Font
    fonts: tuple[Font, ...]


@dataclass(frozen=True, slots=True)
class Line:
    """A line of the page text without its break: offsets, box, baseline, dominant font and words; all None without a word."""

    start: int
    end: int
    box: Box | None
    baseline: float | None
    font: Font | None
    words: tuple[Word, ...]


@dataclass(frozen=True, slots=True)
class PageLayout:
    """The layout of one page: the page text it maps and its lines in page-text order."""

    text: str
    lines: tuple[Line, ...]


def _font(textpage: object, index: int) -> Font:
    """Return the font of one character (module notes)."""
    buffer = ctypes.create_string_buffer(_NAME_BUFFER)
    flags = ctypes.c_int(0)
    pdfium_c.FPDFText_GetFontInfo(textpage, index, buffer, _NAME_BUFFER, ctypes.byref(flags))
    name = _SUBSET.sub("", buffer.value.decode("utf-8", errors="replace"))
    matrix = pdfium_c.FS_MATRIX()
    scale = math.hypot(matrix.c, matrix.d) if pdfium_c.FPDFText_GetMatrix(textpage, index, ctypes.byref(matrix)) else 1.0
    size = round(pdfium_c.FPDFText_GetFontSize(textpage, index) * scale, 2)
    return Font(size, name, pdfium_c.FPDFText_GetFontWeight(textpage, index))


def _box(textpage: object, index: int) -> Box | None:
    """Return the box of one character, None for an empty one."""
    left, right, bottom, top = (ctypes.c_double() for _ in range(4))
    if not pdfium_c.FPDFText_GetCharBox(textpage, index, *(ctypes.byref(value) for value in (left, right, bottom, top))):
        return None
    box = (left.value, bottom.value, right.value, top.value)
    return None if box[0] == box[2] and box[1] == box[3] else box


def _union(boxes: Sequence[Box]) -> Box:
    return (min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes))


def _dominant(fonts: Sequence[tuple[str, Font]]) -> Font:
    """Return the font of most letters, else of most characters; a tie to the larger size, then name and weight (module notes)."""
    letters = [font for char, font in fonts if char.isalpha()] or [font for _, font in fonts]
    counts = Counter(letters)
    return max(counts, key=lambda font: (counts[font], font.size, font.name, font.weight))


def _characters(textpage: object, count: int, page: str) -> list[int] | None:
    """Return the PDFium character of every position of the page text, None unless its characters rebuild it exactly.

    PDFium's text indices count UTF-16 code units (module notes): each unit of the page text must be the unicode of
    exactly one character at its text index, and a position takes the character of its first unit.
    """
    data = page.encode("utf-16-le", "surrogatepass")
    units = struct.unpack(f"<{len(data) // 2}H", data)
    found: list[int | None] = [None] * len(units)
    for index in range(count):
        unit = pdfium_c.FPDFText_GetTextIndexFromCharIndex(textpage, index)
        if unit < 0:  # a character the text leaves out
            continue
        code = pdfium_c.FPDFText_GetUnicode(textpage, index)
        if unit >= len(units) or found[unit] is not None or _TEXT_FORM.get(code, code) != units[unit]:
            return None
        found[unit] = index
    characters = [index for index in found if index is not None]
    if len(characters) != len(units):  # a unit no character covers
        return None
    starts = itertools.accumulate((2 if ord(char) > _PLANE else 1 for char in page), initial=0)  # each position's first unit
    return [characters[start] for start in itertools.islice(starts, len(page))]


def _baseline(textpage: object, positions: Sequence[int], characters: Sequence[int], page: str) -> float | None:
    """Return the y of the origin of the first letter at the positions (of the first character without one), None without."""
    first = next((position for position in positions if page[position].isalpha()), positions[0] if positions else None)
    x, y = ctypes.c_double(), ctypes.c_double()
    if first is None or not pdfium_c.FPDFText_GetCharOrigin(textpage, characters[first], ctypes.byref(x), ctypes.byref(y)):
        return None
    return y.value


def _layout(document: object, number: int, page_text: str) -> "PageLayout | None":
    """Return the layout of one page, None when its characters do not rebuild its page text or it is rotated (module notes)."""
    page = document[number]  # type: ignore[index]
    try:
        if page.get_rotation() % 360:
            return None
        textpage = page.get_textpage()
        try:
            characters = _characters(textpage.raw, textpage.count_chars(), page_text)
            if characters is None:
                return None
            lines: list[Line] = []
            start = 0
            for kept in page_text.splitlines(keepends=True):
                content = kept.splitlines()[0]
                ending = range(start + len(content), start + len(kept))
                generated = all(pdfium_c.FPDFText_IsGenerated(textpage.raw, characters[position]) == 1 for position in ending)
                if ending and (page_text[ending.start : ending.stop] != _BREAK or not generated):  # a break PDFium did not generate
                    return None
                words: list[Word] = []
                printed: list[tuple[str, Font]] = []  # every character of the line's words with its font
                for run in _WORD.finditer(content):
                    span = range(start + run.start(), start + run.end())
                    boxes = [box for position in span if (box := _box(textpage.raw, characters[position])) is not None]
                    if not boxes:
                        return None
                    fonts = [(page_text[position], _font(textpage.raw, characters[position])) for position in span]
                    words.append(Word(span.start, span.stop, _union(boxes), _dominant(fonts), tuple(font for _, font in fonts)))
                    printed += fonts
                box = _union([word.box for word in words]) if words else None
                baseline = _baseline(textpage.raw, [position for word in words for position in range(word.start, word.end)], characters, page_text)
                lines.append(Line(start, start + len(content), box, baseline, _dominant(printed) if printed else None, tuple(words)))
                start += len(kept)
            return PageLayout(page_text, tuple(lines))
        finally:
            textpage.close()
    finally:
        page.close()


def read_layouts(pdf: Path, texts: text.PageTexts, *, pages: int) -> tuple[PageLayout | None, ...]:
    """Return the layout of the first pages of a PDF's page texts, None for a page without one.

    Parameters
    ----------
    pdf : Path
        The PDF file the page texts were read from.
    texts : evidence.text.PageTexts
        Its page texts, as `evidence_text.load_page_texts` serves them.
    pages : int
        How many of the first usable page texts (`evidence_text.usable_pages`) a consumer shows and so are laid out:
        the metadata pass's `sources_identify.TEXT_PAGES`.

    Returns
    -------
    tuple[PageLayout | None, ...]
        One entry per page of `texts.pages`: all None for an OCR entry, unusable page texts or bytes PDFium cannot open;
        None for a page after the first `pages`, and for a page whose characters do not rebuild its page text exactly, a
        rotated page or a word without a box (module notes).

    Raises
    ------
    ValueError
        If the PDF bytes have another sha256 than the page texts, or another page count.

    """
    data = pdf.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    if sha256 != texts.sha256:
        msg = f"{pdf} has sha256 {sha256}, its page texts were read from {texts.sha256}"
        raise ValueError(msg)
    shown = len(text.usable_pages(texts)[:pages]) if texts.extractor == text.TEXT_LAYER else 0  # an OCR entry has no characters in the PDF
    key = (sha256, texts.pages, shown)
    if not shown:
        return (None,) * len(texts.pages)
    if key not in _MEMO:
        try:
            document = pdfium.PdfDocument(data)
        except pdfium.PdfiumError:  # bytes PDFium cannot open give no characters to lay out
            return (None,) * len(texts.pages)
        try:
            if len(document) != len(texts.pages):
                msg = f"{pdf} has {len(document)} pages, its page texts {len(texts.pages)}"
                raise ValueError(msg)
            _MEMO[key] = tuple(_layout(document, number, page) if number < shown else None for number, page in enumerate(texts.pages))
        finally:
            document.close()
    return _MEMO[key]


def read_page_layout(document: pdfium.PdfDocument, texts: text.PageTexts, page: int) -> PageLayout | None:
    """Return the layout of one physical page of an open PDF document, None for a page without one.

    Parameters
    ----------
    document : pypdfium2.PdfDocument
        The open document of the PDF bytes the page texts were read from; the caller binds the bytes to `texts.sha256`.
    texts : evidence.text.PageTexts
        Its page texts.
    page : int
        The 1-based physical page.

    Returns
    -------
    PageLayout | None
        The page's layout as `read_layouts` gives it; None for an OCR entry, unusable page texts, a page whose
        characters do not rebuild its page text exactly, a rotated page or a word without a box (module notes).

    Raises
    ------
    ValueError
        If the document has another page count than the page texts, or `page` is outside 1..that count.

    """
    if len(document) != len(texts.pages):
        msg = f"the document has {len(document)} pages, its page texts {len(texts.pages)}"
        raise ValueError(msg)
    if not 1 <= page <= len(texts.pages):
        msg = f"page {page} is outside 1..{len(texts.pages)}"
        raise ValueError(msg)
    if texts.extractor != text.TEXT_LAYER or not text.usable_pages(texts):
        return None
    return _layout(document, page - 1, texts.pages[page - 1])
