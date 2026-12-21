"""Verification of a quote against the page texts of a PDF (REFERENCE.md section 5).

Responsibilities:
  - Normalize text for comparison (Unicode NFC, ligatures, typographic quotes, dashes, soft hyphens, whitespace)
  - Decide the locator status of a quote in three stages: exact match, exact match with line-break hyphenation undone
    (a line-break hyphen at the hyphen of a quoted compound the document writes whole read as that hyphen), fuzzy match
  - Undo the line-break hyphenation of a raw text with every other whitespace kept (`join_wraps`), the step stage 2
    normalizes after
  - Find the page where a quote starts and detect a quote that stands on another page than the stated one
  - Locate every exact occurrence of a quote inside one page text alone, as offsets of that raw text (`locate_quote`),
    for a consumer that maps a quote onto the page's line boxes (evidence_figures)

Design principles:
  - A false verification is the worst defect: the exact stages count a match only where it neither starts nor ends
    inside a word or number, and the fuzzy stage gives at most `needs_review`, only for a passage whose numbers and
    negation words equal those of the quote
  - Notation stays distinct: no compatibility normalization (a superscript two is not the digit 2), and only line-break
    hyphens are undone, found in the raw text before whitespace is normalized, so a hyphen before a space stays
  - A quote may run over a page break: the search range of a page is its text joined with the next page, and a match
    or similar passage counts for the page where it starts; one that starts on another page than the stated one gives
    at most `needs_review` with that page
  - The statuses are a closed set shared with the data model

This module does NOT:
  - Read PDFs (evidence_text owns that), store locators or decide what happens to a status

Notes:
  Line-break hyphenation (stage 2):
    In quote and page texts alike, a letter, a hyphen (hyphen-minus, U+2010 or U+2011; dashes and the minus sign never
    split a word), optional spaces or tabs, one line break (CRLF, LF or CR), optional spaces or tabs and a lowercase
    letter become the two letters joined; so do a letter, U+FFFE (pdfium's mark for a hyphen that splits a word at the
    line end), optional spaces or tabs around at most one line break and a lowercase letter. The page boundary counts
    as one line break. A suspended hyphen at a line end before a lowercase word (`Ein-` / `und`) cannot be told apart
    and is joined too, a known false join; a quote that keeps the hyphen still matches exactly.
    Nor can the text alone tell a compound split at its own hyphen (`classifier-` / `free`; pdfium marks that hyphen
    with U+FFFE as well) from a split word. So for each quote, a line-break hyphen between two letters reads as one
    hyphen-minus when the raw word around it (letters and the hyphens between them, with no letter, digit or underscore
    next to it), read with that hyphen, is a hyphenated word of the quote (letters joined by single hyphens) that the
    document writes whole (a bounded occurrence in a stage 1 page text, on any page) and nowhere with a hyphen missing
    (in its pages dehyphenated by this same rule, so a closed spelling split at another place counts too). A quote
    `classifier-free` then matches the wrapped `classifier-` / `free`, while `experi-ment` never matches `experi-` /
    `ment`, nor `classifier-free` the wrapped `classifierf-` / `ree`, nor `state-of-the-art` a document that also writes
    `state-of-theart`. The join elsewhere in the same quote is unchanged, and boundaries are checked in the dehyphenated
    text, so such a quote never starts or ends inside a split word. A closed spelling split exactly at the hyphen's place
    reads as the hyphenated word, a known reading the evidence rule accepts: the document writes the word only whole.
    The raw word ends at another line-break hyphen, so a compound split at two line ends is missed, never misread.
    U+FFFE between a letter and a letter that is not lowercase (uppercase, titlecase or without case) reads as a real
    compound hyphen: the whole match (the mark, spaces or tabs, the line break) becomes one hyphen-minus, so `Navier`
    U+FFFE `Stokes` matches the quote `Navier-Stokes`. A real hyphen before a line break keeps the rule above. A
    formula glyph pdfium could not map between two letters (a Greek capital in `x` U+FFFE `Y`) reads as a hyphen too, a
    known false reading that stays visible as a normalized match. Any other neighbour (a digit, an underscore,
    punctuation) leaves the match unchanged.
  Page-local location (`locate_quote`):
    The raw page text is normalized character by character (a base character with its combining marks composed as one
    cluster) with the raw start and end of the cluster of every normalized character kept, so an occurrence maps back
    onto the raw text, its last cluster's combining marks included; it counts only when that raw passage normalizes
    back to the quote. The line-break hyphens are found in the raw text, not its NFC form, so a decomposed letter before
    one does not join (a missed match, never a false one).

"""

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, get_args

from rapidfuzz import fuzz

QuoteStatus = Literal["verified", "verified_normalized", "needs_review", "unverified", "no_text"]
QUOTE_STATUSES: tuple[str, ...] = get_args(QuoteStatus)

MIN_QUOTE_CHARS = 20  # letters and digits; shorter quotes match by chance
FUZZY_MIN_SCORE = 90.0  # percent similarity from which a fuzzy match is worth a review

_TRANSLATION = str.maketrans(
    {
        **dict(zip(range(0xFB00, 0xFB07), ("ff", "fi", "fl", "ffi", "ffl", "ft", "st"), strict=True)),
        **dict.fromkeys([0x2018, 0x2019, 0x201A, 0x201B], "'"),
        **dict.fromkeys([0x201C, 0x201D, 0x201E, 0x201F], '"'),
        **dict.fromkeys([*range(0x2010, 0x2016), 0x2212], "-"),
        0x00AD: None,
    },
)
# A line-break hyphen in raw text (module notes): a hyphen before one line break, or U+FFFE before at most one, each
# with only spaces or tabs around; joined only between a letter and a lowercase letter, see join_wraps
_LINE_BREAK_HYPHEN = re.compile(
    r"(?<=\w)(?:[-\N{HYPHEN}\N{NON-BREAKING HYPHEN}][ \t]*(?:\r\n|\n|\r)|\U0000fffe[ \t]*(?:\r\n|\n|\r)?)[ \t]*(?=\w)",
)
_COMPOUND = re.compile(r"(?<!\w)[^\W\d_]+(?:-[^\W\d_]+)+(?!\w)")  # a hyphenated word of a normalized quote (module notes)
_WORD_HYPHENS = "-\N{HYPHEN}\N{NON-BREAKING HYPHEN}"  # the hyphens of the line-break pattern, inside a raw word
_NUMBER = re.compile(r"(?:(?<![^\W_])[+-])?\d+(?:[.,]\d+)*")  # a sign belongs to the number unless a letter or digit precedes it
_WORD = re.compile(r"\w+(?:'\w+)*")  # quotes and apostrophes around a word delimit it, a contraction keeps its apostrophe
_NEGATIONS = frozenset(
    {"not", "no", "never", "none", "nor", "without", "cannot"}
    | {"nicht", "kein", "keine", "keinen", "keinem", "keiner", "keines", "nie", "niemals", "ohne", "weder"},
)


@dataclass(frozen=True, slots=True)
class QuoteCheck:
    """Outcome of the check of one quote.

    Attributes
    ----------
    status : QuoteStatus
        Locator status.
    page : int | None
        1-based page where the quote (or the similar passage) starts, None when nothing similar was found.
    score : float
        100 for the exact stages, the fuzzy score for the fuzzy stage, 0 when nothing matched.
    reason : str
        Short explanation for the check report.

    """

    status: QuoteStatus
    page: int | None
    score: float
    reason: str


def normalize(text: str) -> str:
    """Normalize text for comparison; case, superscripts, subscripts, Greek letters and other symbols are kept."""
    return " ".join(unicodedata.normalize("NFC", text).translate(_TRANSLATION).split())


def _in_word(text: str, index: int) -> bool:
    """Whether text[index] belongs to a raw hyphenated word: a letter, or a hyphen between two letters."""
    char = text[index]
    return char.isalpha() or (char in _WORD_HYPHENS and 0 < index < len(text) - 1 and text[index - 1].isalpha() and text[index + 1].isalpha())


def _compound_at(text: str, start: int, end: int, compounds: frozenset[str]) -> bool:
    """Whether the line-break hyphen text[start:end] stands at a hyphen of one of the given compounds (module notes)."""
    if not compounds:
        return False
    left, right = start, end
    while left > 0 and _in_word(text, left - 1):
        left -= 1
    while right < len(text) and _in_word(text, right):
        right += 1
    outside = (text[left - 1] if left > 0 else " ", text[right] if right < len(text) else " ")
    if any(char.isalnum() or char == "_" for char in outside):
        return False
    return normalize(f"{text[left:start]}-{text[end:right]}") in compounds


def join_wraps(text: str, compounds: frozenset[str] = frozenset()) -> str:
    """Return raw text in NFC with its line-break hyphenation undone (module notes) and every other whitespace kept.

    A letter, a line-break hyphen and a lowercase letter become the two letters joined; pdfium's mark between two other
    letters becomes `-`, and so does a line-break hyphen at a hyphen of one of the given compounds; any other match stays
    as it is, its line break included.
    """
    composed = unicodedata.normalize("NFC", text)  # composed first, so that a decomposed accented letter counts as a letter

    def read(match: re.Match[str]) -> str:
        before, after = composed[match.start() - 1], composed[match.end()]
        if before.isalpha() and after.isalpha() and _compound_at(composed, match.start(), match.end(), compounds):
            return "-"
        if before.isalpha() and after.islower():
            return ""
        return "-" if match[0][0] == "\ufffe" and before.isalpha() and after.isalpha() else match[0]  # pdfium's mark between two letters

    return _LINE_BREAK_HYPHEN.sub(read, composed)


def _dehyphenate(text: str, compounds: frozenset[str] = frozenset()) -> str:
    """Normalize raw text with line-break hyphenation undone (`join_wraps`)."""
    return normalize(join_wraps(text, compounds))


def _negations(text: str) -> Counter[str]:
    words = (word.lower() for word in _WORD.findall(text))
    return Counter(word for word in words if word in _NEGATIONS or word.endswith("n't"))


def _ranges(texts: Sequence[str]) -> list[tuple[str, int]]:
    """Search range of every page (its text, one space and the next page's text) with the length of the page's own part."""
    return [(f"{text} {texts[index + 1]}" if index + 1 < len(texts) else text, len(text)) for index, text in enumerate(texts)]


def _dehyphenated_ranges(pages: Sequence[str], compounds: frozenset[str] = frozenset()) -> list[tuple[str, int]]:
    """Search range of every page for stage 2 with the length of the page's own part.

    The range is the raw text of the page and of the next page, joined by one line break for the page boundary (the
    whitespace at both page edges dropped) and normalized with line-break hyphenation undone (`join_wraps` with the
    compounds), so a word hyphenated at the end of a page joins its continuation. The next page's own dehyphenated text
    ends the range unchanged, also after such a join; the rest is the page's own part.
    """
    texts = [_dehyphenate(text, compounds) for text in pages]
    ranges: list[tuple[str, int]] = []
    for index, text in enumerate(pages):
        if index + 1 < len(pages):
            joined = _dehyphenate(f"{text.rstrip()}\n{pages[index + 1].lstrip()}", compounds)
            ranges.append((joined, len(joined) - len(texts[index + 1])))
        else:
            ranges.append((texts[index], len(texts[index])))
    return ranges


def _bounded(text: str, start: int, end: int, quote: str) -> bool:
    """Whether the occurrence text[start:end] of the quote neither starts nor ends inside a word or a number."""
    before = text[start - 1] if start > 0 else " "
    after = text[end] if end < len(text) else " "
    if before.isalnum() or after.isalnum():
        return False
    if quote[0].isdigit() and (before in "+-" or (before in ".," and start > 1 and text[start - 2].isdigit())):
        return False
    return not (quote[-1].isdigit() and after in ".," and end + 1 < len(text) and text[end + 1].isdigit())


def _occurs(word: str, texts: Sequence[str]) -> bool:
    """Whether a bounded occurrence of the word stands in one of the texts."""
    for text in texts:
        start = text.find(word)
        while start >= 0:
            if _bounded(text, start, start + len(word), word):
                return True
            start = text.find(word, start + 1)
    return False


def _closed(word: str, texts: Sequence[str]) -> bool:
    """Whether one of the texts holds the hyphenated word with one of its hyphens missing (bounded)."""
    variants = re.compile("-?".join(map(re.escape, word.split("-"))))
    for text in texts:
        match = variants.search(text)
        while match:
            if match[0] != word and _bounded(text, match.start(), match.end(), word):
                return True
            match = variants.search(text, match.start() + 1)
    return False


def _compounds(needle: str, pages: Sequence[str], texts: Sequence[str]) -> frozenset[str]:
    """Return the hyphenated words of a dehyphenated quote whose hyphen a line-break hyphen may carry (module notes).

    Each word must stand whole in the stage 1 texts of the pages, and nowhere with a hyphen missing in the pages
    dehyphenated with the quote's hyphenated words read at their hyphens.
    """
    candidates = frozenset(_COMPOUND.findall(needle))
    if not candidates:
        return candidates
    joined = [text for text, _ in _dehyphenated_ranges(pages, candidates)]
    return frozenset(word for word in candidates if _occurs(word, texts) and not _closed(word, joined))


def _hit_pages(quote: str, ranges: Sequence[tuple[str, int]]) -> list[int]:
    """1-based pages, in order, where a bounded occurrence of the quote starts inside the page's own part of its range."""
    pages: list[int] = []
    for index, (text, own) in enumerate(ranges):
        start = text.find(quote)
        while 0 <= start < own and not _bounded(text, start, start + len(quote), quote):
            start = text.find(quote, start + 1)
        if 0 <= start < own:
            pages.append(index + 1)
    return pages


def _fuzzy(quote: str, ranges: Sequence[tuple[str, int]], searched: Sequence[int], page: int | None) -> QuoteCheck:
    """Fuzzy stage: the best eligible window as `needs_review`, otherwise the best rejected one as `unverified`."""
    eligible: list[QuoteCheck] = []
    rejected = [QuoteCheck("unverified", None, 0.0, "no match")]
    for index in searched:
        text, own = ranges[index]
        alignment = fuzz.partial_ratio_alignment(quote, text)
        if alignment is None:
            continue
        start = text.rfind(" ", 0, alignment.dest_start + 1) + 1  # widened to the whole tokens the alignment touches
        end = text.find(" ", max(alignment.dest_end - 1, start))
        window = text[start : len(text) if end < 0 else end]
        score = float(fuzz.ratio(quote, window))
        found = index + 1 if start < own else index + 2  # the page where the window starts
        if score < FUZZY_MIN_SCORE:
            rejected.append(QuoteCheck("unverified", None, score, "no match"))
        elif Counter(_NUMBER.findall(quote)) != Counter(_NUMBER.findall(window)):
            rejected.append(QuoteCheck("unverified", found, score, "similar passage, but the numbers differ"))
        elif _negations(quote) != _negations(window):
            rejected.append(QuoteCheck("unverified", found, score, "similar passage, but the negations differ"))
        elif page is not None and found != page:
            eligible.append(QuoteCheck("needs_review", found, score, f"similar passage on page {found}"))
        else:
            eligible.append(QuoteCheck("needs_review", found, score, f"similar passage ({score:.0f} %)"))
    return max(eligible or rejected, key=lambda check: check.score)


def _mapped(text: str, *, dehyphenate: bool, compounds: frozenset[str] = frozenset()) -> tuple[str, list[int], list[int]]:
    """Return the raw text normalized as `normalize` (after `join_wraps(text, compounds)` with `dehyphenate`) and each character's raw span."""
    joins: dict[int, tuple[int, str]] = {}  # raw start of a line-break hyphen: its raw end and what it becomes
    if dehyphenate:
        for match in _LINE_BREAK_HYPHEN.finditer(text):
            before, after = text[match.start() - 1], text[match.end()]
            if before.isalpha() and after.isalpha() and _compound_at(text, match.start(), match.end(), compounds):
                joins[match.start()] = (match.end(), "-")
            elif before.isalpha() and after.islower():
                joins[match.start()] = (match.end(), "")
            elif match[0][0] == "￾" and before.isalpha() and after.isalpha():
                joins[match.start()] = (match.end(), "-")
    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    index, space = 0, False
    while index < len(text):
        if index in joins:
            end, piece = joins[index]
        elif text[index].isspace():
            space, index = bool(chars), index + 1
            continue
        else:
            end = index + 1
            while end < len(text) and unicodedata.combining(text[end]):
                end += 1
            piece = unicodedata.normalize("NFC", text[index:end]).translate(_TRANSLATION)
        if piece:
            if space:
                chars.append(" ")
                starts.append(index)
                ends.append(index)
            space = False
            chars.extend(piece)
            starts.extend([index] * len(piece))
            ends.extend([end] * len(piece))
        index = end
    return "".join(chars), starts, ends


def locate_quote(
    quote: str, text: str, *, minimum: int = MIN_QUOTE_CHARS, document: Sequence[str] | None = None
) -> tuple[tuple[QuoteStatus, int, int], ...]:
    """Return every bounded exact occurrence of a quote inside one page text alone, with its raw offsets.

    Parameters
    ----------
    quote : str
        Quote as stated by the agent.
    text : str
        One raw page text; no next page is joined, so an occurrence that runs over a page break is not found.
    minimum : int
        The letters and digits a quote needs at least, as for `verify_quote`.
    document : Sequence[str] | None
        The raw page texts of the whole document, which decide as in `verify_quote` whether a line-break hyphen may
        carry the hyphen of a hyphenated word of the quote (module notes); None decides on `text` alone.

    Returns
    -------
    tuple[tuple[QuoteStatus, int, int], ...]
        One (status, start, end) per occurrence in order of its start, `text[start:end]` being the raw passage:
        `verified` for an exact match of the normalized texts, `verified_normalized` for one only once line-break
        hyphenation is undone (module notes); empty for a quote shorter than `minimum` or without an occurrence.

    """
    normalized = normalize(quote)
    if sum(char.isalnum() for char in normalized) < max(minimum, 1):
        return ()
    found: dict[int, tuple[QuoteStatus, int, int]] = {}
    pages = (text,) if document is None else document
    dehyphenated = _dehyphenate(quote)
    compounds = _compounds(dehyphenated, pages, [normalize(page) for page in pages])
    stages: tuple[tuple[QuoteStatus, str, bool], ...] = (("verified", normalized, False), ("verified_normalized", dehyphenated, True))
    for status, needle, dehyphenate in stages:
        mapped, starts, ends = _mapped(text, dehyphenate=dehyphenate, compounds=compounds)
        start = mapped.find(needle)
        while start >= 0:
            raw = (starts[start], ends[start + len(needle) - 1])
            passage = _dehyphenate(text[raw[0] : raw[1]], compounds) if dehyphenate else normalize(text[raw[0] : raw[1]])  # it must read as the quote
            if _bounded(mapped, start, start + len(needle), needle) and passage == needle:
                found.setdefault(raw[0], (status, *raw))
            start = mapped.find(needle, start + 1)
    return tuple(found[start] for start in sorted(found))


def verify_quote(quote: str, pages: Sequence[str], page: int | None, *, minimum: int = MIN_QUOTE_CHARS) -> QuoteCheck:
    """Check a quote against the page texts and return its locator status.

    Parameters
    ----------
    quote : str
        Quote as stated by the agent.
    pages : Sequence[str]
        Page texts in order; page 1 is index 0.
    page : int | None
        Stated 1-based page, or None to search every page.
    minimum : int
        The letters and digits a quote needs at least, else it is `unverified` as too short; a caller that judges a
        short quote by other means passes a lower one, never below 1.

    Returns
    -------
    QuoteCheck
        Status, page where the quote starts, score and reason.

    Raises
    ------
    ValueError
        If `page` is outside 1..len(pages).

    Notes
    -----
    Stages on the stated page (or on every page): `verified` for an exact match of the normalized texts,
    `verified_normalized` for an exact match once line-break hyphenation (module notes) is undone in the raw quote and
    pages (a line-break hyphen at a hyphen of a quoted compound read as that hyphen under the rule of the module
    notes), `needs_review` for the best fuzzy window with at least `FUZZY_MIN_SCORE` whose numbers and negations equal
    those of the quote. A match or window counts for the page where it starts, an exact match only between word and
    number boundaries. With a stated page and no result there, `needs_review` names another page: one with an exact
    match ("found on page N"), else the next page when the fuzzy window above starts there ("similar passage on page
    N"). Otherwise the status is `no_text` when the searched pages hold no text, else `unverified`.

    """
    if page is not None and not 1 <= page <= len(pages):
        msg = f"page {page} is outside 1..{len(pages)}"
        raise ValueError(msg)
    normalized = normalize(quote)
    if sum(char.isalnum() for char in normalized) < max(minimum, 1):  # an empty quote never verifies
        return QuoteCheck("unverified", None, 0.0, "quote too short")
    texts = [normalize(text) for text in pages]
    ranges = _ranges(texts)
    searched = range(len(texts)) if page is None else [page - 1]
    exact = _hit_pages(normalized, ranges)
    needle = _dehyphenate(quote)
    dehyphenated = _hit_pages(needle, _dehyphenated_ranges(pages, _compounds(needle, pages, texts)))
    stages: tuple[tuple[QuoteStatus, list[int], str], ...] = (
        ("verified", exact, "exact match"),
        ("verified_normalized", dehyphenated, "match with line-break hyphenation undone"),
    )
    for status, hits, reason in stages:
        if hits and (page is None or page in hits):
            return QuoteCheck(status, hits[0] if page is None else page, 100.0, reason)
    if any(char.isalnum() for index in searched for char in ranges[index][0]):
        result = _fuzzy(normalized, ranges, searched, page)
    else:
        result = QuoteCheck("no_text", None, 0.0, "no text layer on the searched pages")
    if page is None or (result.status == "needs_review" and result.page == page):
        return result
    elsewhere = [number for number in exact + dehyphenated if number != page]
    if elsewhere:
        return QuoteCheck("needs_review", elsewhere[0], 100.0, f"found on page {elsewhere[0]}")
    return result
