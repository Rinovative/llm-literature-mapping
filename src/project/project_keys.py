"""Work keys and PDF names of a literature project (plan decision D6).

Responsibilities:
  - Parse the author part of a legacy citation label into surnames and an et-al flag
  - Build the unsuffixed work key `Year_Author1[_Author2][_etal]_Title_words` with the length rule of at most 76 characters
  - Assign new works, in work order and next to the works already in the project, unique keys (collision suffix directly after
    the year) and unique PDF names (the key plus further title words, at most 80 characters including `.pdf`)

Design principles:
  - Pure string functions: no files, no state; the same input always gives the same keys and names
  - ASCII only: NFKC, an explicit map for umlauts and other European letters, then NFKD without combining marks; case is kept;
    a surname that keeps another letter is refused, a title word drops it
  - A compound joined by hyphens, en dashes or minus signs is one title word, written with `_` between all its parts and
    significant when any part is; whitespace, slashes, em dashes and joiners next to whitespace separate words; standalone
    articles are dropped
  - Shortening is stepwise and cuts only at word boundaries; the title part and every PDF continuation never end on a small word,
    except a title without any significant word, which keeps all its words, and the last-resort cut of a key at 76 characters
  - The year is missing or has four digits, so the cut at 76 characters always keeps the year and its collision suffix
  - Every key reserves its own bare `<key>.pdf`: no other work's PDF name takes it, and a new key whose bare name an existing
    work holds counts as a collision, so the bare name is always a free fallback
  - Keys and PDF names are compared case-insensitively, so they stay distinct on case-insensitive file systems

This module does NOT:
  - Read or write records, rename files or decide which works exist
  - Fetch metadata: year and title come from the caller
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

MAX_KEY = 76  # characters of a key; key plus ".pdf" then always fits into MAX_PDF_NAME
MAX_PDF_NAME = 80  # characters of a PDF name including ".pdf"
NO_YEAR = "nd"  # year part of a work without year

_PDF_SUFFIX = ".pdf"
_ET_AL = "etal"
_YEARS = range(1000, 10000)  # four digits: the cut at MAX_KEY then always keeps the year and its collision suffix
_TRANSLITERATION = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "ø": "o", "æ": "ae", "œ": "oe", "ł": "l", "đ": "d", "ð": "d", "þ": "th"}
    | {"\N{LATIN SMALL LETTER DOTLESS I}": "i"}  # named: the literal letter is easily mistaken for "i"
    | {"Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ẞ": "Ss", "Ø": "O", "Æ": "Ae", "Œ": "Oe", "Ł": "L", "Đ": "D", "Ð": "D", "Þ": "Th"}
)
# Separators cut a title into chunks and joiners cut a chunk into compound parts, so a joiner next to whitespace only separates.
_WORD_SEPARATORS = re.compile(r"[\s/\N{EM DASH}\N{HORIZONTAL BAR}]+")
_COMPOUND_JOINERS = re.compile(r"[\-\N{HYPHEN}\N{NON-BREAKING HYPHEN}\N{FIGURE DASH}\N{EN DASH}\N{MINUS SIGN}]")
_LABEL = re.compile(r"^(?P<names>[^()]+?)\s*\([^()]*\)$")
_ET_AL_TAIL = re.compile(r"[\s,]+et\s+al\.?$")
_TWO = 2
_SIGNIFICANT_IN_TITLE_PART = 2  # the title part ends with the second significant word
_ARTICLES = frozenset({"a", "an", "the", "der", "die", "das", "des", "dem", "den", "ein", "eine", "einer", "eines", "einem", "einen"})
_SMALL_WORDS = frozenset(
    {
        # English
        *("of", "for", "in", "on", "at", "by", "to", "from", "with", "without", "into", "onto", "over", "under", "via", "as"),
        *("and", "or", "nor", "but", "vs", "versus", "per", "through", "between", "among", "about", "against", "toward", "towards"),
        *("upon", "within", "across", "after", "before", "during", "beyond"),
        # German, after transliteration
        *("und", "oder", "aber", "von", "vom", "zu", "zum", "zur", "im", "an", "am", "auf", "aus", "bei", "beim", "mit", "nach"),
        *("ueber", "unter", "durch", "fuer", "gegen", "ohne", "um", "vor", "zwischen", "als", "wie", "sowie"),
    }
)


@dataclass(frozen=True, slots=True)
class CitationAuthors:
    """Surnames of a citation label.

    Attributes
    ----------
    names : tuple[str, ...]
        One or two surnames as written in the label; each transliterates to ASCII letters and digits only, at least one.
    et_al : bool
        True when the label says "et al.".

    """

    names: tuple[str, ...]
    et_al: bool

    def __post_init__(self) -> None:
        """Refuse a name count other than one or two and a name that does not transliterate to ASCII letters and digits."""
        if len(self.names) not in {1, _TWO}:
            msg = f"expected one or two author names, got {len(self.names)}"
            raise ValueError(msg)
        for name in self.names:
            unmapped = "".join(char for char in _transliterate(name) if char.isalnum() and not char.isascii())
            if unmapped:
                msg = f"author name {name!r} keeps characters without ASCII transliteration: {unmapped!r}"
                raise ValueError(msg)
            if not _ascii(name):
                msg = f"author name {name!r} has no ASCII letter or digit"
                raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class WorkNames:
    """Key and PDF name assigned to one work.

    Attributes
    ----------
    key : str
        Unique work key of at most MAX_KEY characters.
    pdf_name : str
        Unique PDF file name of at most MAX_PDF_NAME characters: the key, possibly further title words, then `.pdf`.

    """

    key: str
    pdf_name: str


def _transliterate(text: str) -> str:
    """Return the text after NFKC, the explicit letter map and NFKD; combining marks remain as separate characters."""
    return unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).translate(_TRANSLITERATION))


def _ascii(text: str) -> str:
    """Keep only the ASCII letters and digits of the transliterated text."""
    return "".join(char for char in _transliterate(text) if char.isascii() and char.isalnum())


def _is_small(word: str) -> bool:
    """Return whether a title word is a small word; a compound is one only when all its parts are."""
    return all(part.lower() in _SMALL_WORDS for part in word.split("_"))


def _title_words(title: str) -> list[str]:
    """Return the transliterated title words in order, compound parts joined by `_`, standalone articles dropped."""
    words: list[str] = []
    for chunk in _WORD_SEPARATORS.split(unicodedata.normalize("NFKC", title)):
        parts = [part for part in map(_ascii, _COMPOUND_JOINERS.split(chunk)) if part]
        if parts and not (len(parts) == 1 and parts[0].lower() in _ARTICLES):  # a compound keeps all its parts (A-stable)
            words.append("_".join(parts))
    return words


def _title_part(words: list[str]) -> list[str]:
    """Return the words up to the second significant word without trailing small words; all words when none is significant."""
    significant = [index for index, word in enumerate(words) if not _is_small(word)][:_SIGNIFICANT_IN_TITLE_PART]
    return words[: significant[-1] + 1] if significant else words


def _compose(year_part: str, names: Sequence[str], words: Sequence[str], *, et_al: bool) -> str:
    return "_".join([year_part, *names, *([_ET_AL] if et_al else []), *words])


def _fit_key(year_part: str, authors: CitationAuthors, words: list[str]) -> tuple[str, int]:
    """Build the key, shortened step by step to at most MAX_KEY characters, and the number of title words it kept."""
    names = [_ascii(name) for name in authors.names]
    et_al = authors.et_al
    key = _compose(year_part, names, words, et_al=et_al)
    floor = next((index + 1 for index, word in enumerate(words) if not _is_small(word)), len(words))
    while len(key) > MAX_KEY and len(words) > floor:
        words = words[:-1]
        while len(words) > floor and _is_small(words[-1]):
            words = words[:-1]
        key = _compose(year_part, names, words, et_al=et_al)
    if len(key) > MAX_KEY and len(names) == _TWO:
        names, et_al = names[:1], True
        key = _compose(year_part, names, words, et_al=et_al)
    return key[:MAX_KEY].rstrip("_"), len(words)


def _year_part(year: int | None) -> str:
    """Return the year part; refuse anything but None or an int from 1000 to 9999 (a bool is not a year)."""
    if year is None:
        return NO_YEAR
    if type(year) is not int or year not in _YEARS:
        msg = f"year must be None or an integer from 1000 to 9999, got {year!r}"
        raise ValueError(msg)
    return str(year)


def _suffix(number: int) -> str:
    """Return the collision suffix a, b, ..., z, aa, ab, ... for number 1, 2, ..."""
    letters = ""
    while number > 0:
        number, remainder = divmod(number - 1, 26)
        letters = chr(ord("a") + remainder) + letters
    return letters


def _pdf_name(key: str, rest: list[str], unavailable: set[str]) -> str:
    """Return the key plus the longest continuation of rest that fits, is available and does not end on a small word."""
    for count in range(len(rest), 0, -1):
        name = "_".join([key, *rest[:count]]) + _PDF_SUFFIX
        if len(name) <= MAX_PDF_NAME and not _is_small(rest[count - 1]) and name.casefold() not in unavailable:
            return name
    return key + _PDF_SUFFIX


def parse_citation_label(label: str) -> CitationAuthors:
    """Read the surnames of a legacy citation label such as `Lin, Su et al. (2026)`.

    The year in parentheses is ignored; the work's year field is the source. A label that lists three or more
    names keeps the first two and counts as "et al." (D6: three or more authors are the first two plus etal).

    Raises
    ------
    ValueError
        When the label has no parentheses, no name, an empty name field (any of them) or a name without ASCII transliteration.

    """
    match = _LABEL.match(label.strip())
    if match is None:
        msg = f"citation label {label!r} does not have the form 'Names (year)'"
        raise ValueError(msg)
    names_text, et_al_count = _ET_AL_TAIL.subn("", match.group("names").strip())
    names = tuple(name.strip() for name in names_text.split(","))
    if not all(names):
        msg = f"citation label {label!r} has an empty name field"
        raise ValueError(msg)
    try:
        return CitationAuthors(names[:_TWO], et_al_count > 0 or len(names) > _TWO)
    except ValueError as error:
        msg = f"citation label {label!r}: {error}"
        raise ValueError(msg) from error


def work_key(year: int | None, authors: CitationAuthors, title: str) -> str:
    """Return the unsuffixed key of a work: at most MAX_KEY characters, year part `nd` without year.

    Raises
    ------
    ValueError
        When the year is neither None nor an integer from 1000 to 9999.

    """
    return _fit_key(_year_part(year), authors, _title_part(_title_words(title)))[0]


def assign_names(entries: Sequence[tuple[int | None, CitationAuthors, str]], existing: Mapping[str, str | None]) -> list[WorkNames]:
    """Return a unique key and a unique PDF name for each new work, in input order.

    Parameters
    ----------
    entries : Sequence[tuple[int | None, CitationAuthors, str]]
        Year, authors and title of each new work, in work order.
    existing : Mapping[str, str | None]
        The keys already in the project and their PDF names (None for a work without one).

    Returns
    -------
    list[WorkNames]
        One key and PDF name per entry.

    Raises
    ------
    ValueError
        When a year is neither None nor an integer from 1000 to 9999; all years are checked before any key is assigned.

    Notes
    -----
    Keys first: a key that equals an existing or an earlier assigned key, or whose bare `<key>.pdf` an existing work holds, gets
    the suffix a, b, ..., z, aa, ab, ... directly after the year part and is shortened again if needed; the first holder keeps the
    unsuffixed key. Then PDF names in input order: the key plus the longest continuation of the title words after those the key
    kept, within MAX_PDF_NAME characters and not ending on a small word, that neither an existing nor an earlier work holds and
    that is not another work's bare `<key>.pdf`; the work's own bare name is the fallback and always free.

    """
    year_parts = [_year_part(year) for year, _, _ in entries]
    # Compared case-insensitively, so keys and PDF names stay distinct on case-insensitive file systems too.
    held = {name.casefold() for name in existing.values() if name is not None}
    taken = {key.casefold() for key in existing}
    keyed: list[tuple[str, list[str]]] = []
    for year_part, (_, authors, title) in zip(year_parts, entries, strict=True):
        words = _title_words(title)
        part = _title_part(words)
        key, kept = _fit_key(year_part, authors, part)
        number = 0
        while key.casefold() in taken or (key + _PDF_SUFFIX).casefold() in held:
            number += 1
            key, kept = _fit_key(year_part + _suffix(number), authors, part)
        taken.add(key.casefold())
        keyed.append((key, words[kept:]))
    unavailable = held | {key + _PDF_SUFFIX for key in taken}  # every key reserves its own bare name (taken is casefolded)
    assigned: list[WorkNames] = []
    for key, rest in keyed:
        assigned.append(WorkNames(key, _pdf_name(key, rest, unavailable)))
        unavailable.add(assigned[-1].pdf_name.casefold())
    return assigned
