"""Verification of a quote against the page texts of a PDF (docs/PLAN.md section 4.5).

Responsibilities:
  - Normalize text for comparison (Unicode NFC, ligatures, typographic quotes, dashes, soft hyphens, whitespace)
  - Decide the locator status of a quote in three stages: exact match, exact match with line-break hyphenation undone,
    fuzzy match
  - Undo the line-break hyphenation of a raw text with every other whitespace kept (`join_wraps`), the step stage 2
    normalizes after
  - Find the page where a quote starts and detect a quote that stands on another page than the stated one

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
    U+FFFE between a letter and a letter that is not lowercase (uppercase, titlecase or without case) reads as a real
    compound hyphen: the whole match (the mark, spaces or tabs, the line break) becomes one hyphen-minus, so `Navier`
    U+FFFE `Stokes` matches the quote `Navier-Stokes`. A real hyphen before a line break keeps the rule above. A
    formula glyph pdfium could not map between two letters (a Greek capital in `x` U+FFFE `Y`) reads as a hyphen too, a
    known false reading that stays visible as a normalized match. Any other neighbour (a digit, an underscore,
    punctuation) leaves the match unchanged.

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


def join_wraps(text: str) -> str:
    """Return raw text in NFC with its line-break hyphenation undone (module notes) and every other whitespace kept.

    A letter, a line-break hyphen and a lowercase letter become the two letters joined; pdfium's mark between two other
    letters becomes `-`; any other match stays as it is, its line break included.
    """
    composed = unicodedata.normalize("NFC", text)  # composed first, so that a decomposed accented letter counts as a letter

    def read(match: re.Match[str]) -> str:
        before, after = composed[match.start() - 1], composed[match.end()]
        if before.isalpha() and after.islower():
            return ""
        return "-" if match[0][0] == "\ufffe" and before.isalpha() and after.isalpha() else match[0]  # pdfium's mark between two letters

    return _LINE_BREAK_HYPHEN.sub(read, composed)


def _dehyphenate(text: str) -> str:
    """Normalize raw text with line-break hyphenation undone (`join_wraps`)."""
    return normalize(join_wraps(text))


def _negations(text: str) -> Counter[str]:
    words = (word.lower() for word in _WORD.findall(text))
    return Counter(word for word in words if word in _NEGATIONS or word.endswith("n't"))


def _ranges(texts: Sequence[str]) -> list[tuple[str, int]]:
    """Search range of every page (its text, one space and the next page's text) with the length of the page's own part."""
    return [(f"{text} {texts[index + 1]}" if index + 1 < len(texts) else text, len(text)) for index, text in enumerate(texts)]


def _dehyphenated_ranges(pages: Sequence[str]) -> list[tuple[str, int]]:
    """Search range of every page for stage 2 with the length of the page's own part.

    The range is the raw text of the page and of the next page, joined by one line break for the page boundary (the
    whitespace at both page edges dropped) and normalized with line-break hyphenation undone, so a word hyphenated at the
    end of a page joins its continuation. The next page's own dehyphenated text ends the range unchanged, also after
    such a join; the rest is the page's own part.
    """
    texts = [_dehyphenate(text) for text in pages]
    ranges: list[tuple[str, int]] = []
    for index, text in enumerate(pages):
        if index + 1 < len(pages):
            joined = _dehyphenate(f"{text.rstrip()}\n{pages[index + 1].lstrip()}")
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
        short quote by other means (the review gate's byline attestation) passes a lower one, never below 1.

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
    pages, `needs_review` for the best fuzzy window with at least `FUZZY_MIN_SCORE` whose numbers and negations equal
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
    dehyphenated = _hit_pages(_dehyphenate(quote), _dehyphenated_ranges(pages))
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
