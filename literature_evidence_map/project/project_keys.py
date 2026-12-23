"""Citation labels, work keys, PDF names and folder names of a literature project (REFERENCE.md section 2).

Responsibilities:
  - Format the citation label `F1 (Y)`, `F1, F2 (Y)` or `F1, F2 et al. (Y)` from author families and the year, the one
    label format (`citation_label`), and read a label back into its first two names and an et-al flag
    (`citation_label_names`, any script) or into key authors (`parse_citation_label`, ASCII-transliterable names only)
  - Build the unsuffixed work key `Year_Author1[_Author2][_etal]_Title_words` with the length rule of at most 76 characters
  - Assign new works, in work order and next to the works already in the project and the file names on disk, unique keys
    (collision suffix directly after the year) and unique PDF names (the key plus further title words, at most 120
    characters including `.pdf`), by the one reservation rule (`Reservations`) that also revalidates names given earlier
  - Turn a label into a folder name of ASCII words by the same transliteration (`folder_name`, the PDF folders)

Design principles:
  - Pure string functions: no files and no module state; the same input always gives the same keys and names
  - ASCII only: NFKC, Greek by ISO 843 (type TL, folded to ASCII) and Cyrillic by ISO 9:1995, an explicit map for umlauts
    and other European letters, then NFKD without combining marks; case is kept; a surname that keeps another letter (any
    other script) is refused, a title word drops it
  - A label's output reads back through the label grammar to the families it was formatted from; `citation_label`
    refuses input for which it would not
  - A compound joined by hyphens, en dashes or minus signs is one title word, written with `_` between all its parts and
    significant when any part is; whitespace, slashes, em dashes and joiners next to whitespace separate words; standalone
    articles are dropped
  - Shortening is stepwise and cuts only at word boundaries; the title part and every PDF continuation never end on a small word,
    except a title without any significant word, which keeps all its words, and the last-resort cut of a key at 76 characters
  - The year is missing or has four digits, so the cut at 76 characters always keeps the year and its collision suffix
  - Every key reserves its own bare `<key>.pdf`: no other work's PDF name takes it, and a new key whose bare name an existing
    work or a file on disk holds counts as a collision, so the bare name is always a free fallback
  - Keys and PDF names are compared case-insensitively, so they stay distinct on case-insensitive file systems

This module does NOT:
  - Read or write records, rename files or decide which works exist
  - Fetch metadata: year and title come from the caller
  - Change the record's spelling of a name: the transliteration serves the key only

Notes:
  Greek (ISO 843 TL, ASCII-folded):
    a letter and the combining marks that follow it after NFKC form one cluster, so a separate mark counts as the letter's
    own: upsilon becomes u after alpha, epsilon, eta, omicron or omega (a diphthong) unless its cluster carries a
    dialytika, and that u stays lower case after a capital (capital omicron with either upsilon gives Ou); every other
    capital gives its letters with the first one capitalised (capital theta gives Th).

"""

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

MAX_KEY = 76  # characters of a key; key plus ".pdf" then always fits into MAX_PDF_NAME
MAX_PDF_NAME = 120  # characters of a PDF name including ".pdf": Windows refuses paths beyond 260, of which a project's folders take up to 118
NO_YEAR = "nd"  # year part of a work without year
ET_AL_FROM = 3  # authors from which the citation label says "et al." and the key "etal"
NO_YEAR_LABEL = "n.d."  # year of a citation label without year

_PDF_SUFFIX = ".pdf"
_ET_AL = "etal"
_YEARS = range(1000, 10000)  # four digits: the cut at MAX_KEY then always keeps the year and its collision suffix
_TRANSLITERATION = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "ø": "o", "æ": "ae", "œ": "oe", "ł": "l", "đ": "d", "ð": "d", "þ": "th"}
    | {"\N{LATIN SMALL LETTER DOTLESS I}": "i"}  # named: the literal letter is easily mistaken for "i"
    | {"Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ẞ": "Ss", "Ø": "O", "Æ": "Ae", "Œ": "Oe", "Ł": "L", "Đ": "D", "Ð": "D", "Þ": "Th"}
)
_GREEK_LATIN = ["a", "v", "g", "d", "e", "z", "i", "th", "i", "k", "l", "m", "n", "x", "o", "p", "r", "s", "s", "t", "y", "f", "ch", "ps", "o"]
_GREEK = dict(zip("αβγδεζηθικλμνξοπρσςτυφχψω", _GREEK_LATIN, strict=True))
_UPSILON = "\N{GREEK SMALL LETTER UPSILON}"
_DIPHTHONG_FIRST = frozenset("αεηοω")  # the vowels after which upsilon is u
# ISO 9:1995; the NFKD step then drops the marks, and the hard and soft signs (ISO 9 primes) are dropped here.
_HAT, _GRAVE = "\N{COMBINING CIRCUMFLEX ACCENT}", "\N{COMBINING GRAVE ACCENT}"
_CYRILLIC_LATIN = [*"abvgdeëžzijklmnoprstufhcčšŝ", "", "y", "", "è", "û", "â", *"êìï", f"g{_GRAVE}", *"ŭđǰćǵḱẑ", f"l{_HAT}", f"n{_HAT}", f"d{_HAT}"]
_CYRILLIC_LOWER = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяєіїґўђјћѓќѕљњџ", _CYRILLIC_LATIN, strict=True))
_CYRILLIC = str.maketrans(_CYRILLIC_LOWER | {letter.upper(): latin.capitalize() for letter, latin in _CYRILLIC_LOWER.items()})
# Separators cut a title into chunks and joiners cut a chunk into compound parts, so a joiner next to whitespace only separates.
_WORD_SEPARATORS = re.compile(r"[\s/\N{EM DASH}\N{HORIZONTAL BAR}]+")
_COMPOUND_JOINERS = re.compile(r"[\-\N{HYPHEN}\N{NON-BREAKING HYPHEN}\N{FIGURE DASH}\N{EN DASH}\N{MINUS SIGN}]")
_FOLDER_WORD = re.compile(r"[A-Za-z0-9]+")  # a word of a folder name: a run of ASCII letters and digits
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


@dataclass(frozen=True, slots=True)
class Reservations:
    """The keys and PDF names a new work must avoid, case-folded (module Design principles).

    Attributes
    ----------
    keys : set[str]
        Reserved keys; each also reserves its bare `<key>.pdf`.
    pdf_names : set[str]
        Held PDF names: of works, and of files on disk.

    """

    keys: set[str]
    pdf_names: set[str]

    def key_taken(self, key: str) -> bool:
        """Return whether a key collides: it is reserved, or a held PDF name is its bare `<key>.pdf`."""
        return key.casefold() in self.keys or (key + _PDF_SUFFIX).casefold() in self.pdf_names

    def name_taken(self, pdf_name: str) -> bool:
        """Return whether a PDF name is held or is the bare `<key>.pdf` of a reserved key."""
        folded = pdf_name.casefold()
        return folded in self.pdf_names or (folded.endswith(_PDF_SUFFIX) and folded.removesuffix(_PDF_SUFFIX) in self.keys)

    def reserve(self, names: WorkNames) -> None:
        """Reserve the key and the PDF name of a work."""
        self.keys.add(names.key.casefold())
        self.pdf_names.add(names.pdf_name.casefold())


def reservations(existing: Mapping[str, str | None], files: Iterable[str] = ()) -> Reservations:
    """Return the reservations of the existing works (key to PDF name, None for a work without one) and of the file names on disk."""
    return Reservations({key.casefold() for key in existing}, {name.casefold() for name in (*existing.values(), *files) if name is not None})


def _romanize_greek(text: str) -> str:
    """Return the text with each Greek letter by ISO 843 folded to ASCII, its cluster's marks dropped (module Notes)."""
    clusters: list[str] = []
    for char in text:
        if clusters and unicodedata.combining(char):  # a mark with no character before it starts a cluster of its own
            clusters[-1] += char
        else:
            clusters.append(char)
    latin: list[str] = []
    previous = ""
    for cluster in clusters:
        decomposed = unicodedata.normalize("NFD", cluster)
        base, marks = decomposed[0], decomposed[1:]
        lower = base.lower()
        if lower not in _GREEK:
            latin.append(cluster)
            previous = ""
            continue
        diphthong = lower == _UPSILON and previous in _DIPHTHONG_FIRST and "\N{COMBINING DIAERESIS}" not in marks
        letters = "u" if diphthong else _GREEK[lower]
        latin.append(letters.capitalize() if base.isupper() and not diphthong else letters)
        previous = lower
    return "".join(latin)


def _transliterate(text: str) -> str:
    """Return the text after NFKC, Greek and Cyrillic romanisation, the explicit letter map and NFKD; combining marks remain."""
    romanized = _romanize_greek(unicodedata.normalize("NFKC", text)).translate(_CYRILLIC)
    return unicodedata.normalize("NFKD", romanized.translate(_TRANSLITERATION))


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


def _pdf_name(key: str, rest: list[str], reserved: Reservations) -> str:
    """Return the key plus the longest continuation of rest that fits, is not taken and does not end on a small word."""
    for count in range(len(rest), 0, -1):
        name = "_".join([key, *rest[:count]]) + _PDF_SUFFIX
        if len(name) <= MAX_PDF_NAME and not _is_small(rest[count - 1]) and not reserved.name_taken(name):
            return name
    return key + _PDF_SUFFIX


def citation_label_names(label: str) -> tuple[tuple[str, ...], bool]:
    """Read the first two names and the et-al flag of a citation label such as `Lin, Su et al. (2026)`, in any script.

    The year in parentheses is ignored. A label that lists three or more names keeps the first two and counts as
    "et al." (three or more authors are the first two plus etal).

    Raises
    ------
    ValueError
        When the label has no parentheses, no name or an empty name field (any of them).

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
    return names[:_TWO], et_al_count > 0 or len(names) > _TWO


def citation_label(families: Sequence[str], year: int | None) -> str:
    """Return the citation label `F1 (Y)`, `F1, F2 (Y)` or `F1, F2 et al. (Y)` (et al. from ET_AL_FROM families on).

    Parameters
    ----------
    families : Sequence[str]
        The authors' family names in author order, as the record keeps them (any script).
    year : int | None
        The year; None gives NO_YEAR_LABEL.

    Raises
    ------
    ValueError
        When the label would not read back (`citation_label_names`) to the first two families and the et-al flag: no
        family, a blank one, one with a comma or parenthesis, surrounding whitespace or an "et al." tail.

    """
    et_al = len(families) >= ET_AL_FROM
    label = f"{', '.join(families[:_TWO])}{' et al.' if et_al else ''} ({NO_YEAR_LABEL if year is None else year})"
    try:
        read = citation_label_names(label)
    except ValueError as error:
        msg = f"the families {list(families)} give no citation label: {error}"
        raise ValueError(msg) from error
    if read != (tuple(families[:_TWO]), et_al):
        msg = f"the label {label!r} reads back to the names {list(read[0])}{' et al.' if read[1] else ''}"
        raise ValueError(msg)
    return label


def display_families(authors: Sequence[str]) -> list[str]:
    """Return each display name's last word as its family (no particle rules); a blank name gives "", which `citation_authors` refuses."""
    return [words[-1] if (words := name.split()) else "" for name in authors]


def citation_authors(families: Sequence[str]) -> CitationAuthors:
    """Return the key authors of the families: the first two, et al. from ET_AL_FROM families on.

    Raises
    ------
    ValueError
        When there is no family or one of the first two does not transliterate to ASCII letters and digits (`CitationAuthors`).

    """
    return CitationAuthors(tuple(families[:_TWO]), et_al=len(families) >= ET_AL_FROM)


def parse_citation_label(label: str) -> CitationAuthors:
    """Read the key authors of a citation label such as `Lin, Su et al. (2026)` (`citation_label_names`).

    The year in parentheses is ignored; the work's year field is the source.

    Raises
    ------
    ValueError
        When the label has no parentheses, no name, an empty name field (any of them) or a name without ASCII transliteration.

    """
    names, et_al = citation_label_names(label)
    try:
        return CitationAuthors(names, et_al)
    except ValueError as error:
        msg = f"citation label {label!r}: {error}"
        raise ValueError(msg) from error


def folder_name(text: str, *, limit: int = 60) -> str:
    """Return the folder name of a text: its ASCII letters and digits after the key rule's transliteration, as words joined by `_`.

    A name longer than `limit` characters keeps the text's leading whole words, a hyphenated compound such as
    "mechanisch-thermische" counting as one word, and never ends on a small word such as "and" (as the PDF names); a
    first word longer than `limit` is cut to `limit`. Case is kept.

    Raises
    ------
    ValueError
        When the text leaves no ASCII letter or digit.

    """
    plain = "".join(char for char in _transliterate(text) if not unicodedata.combining(char))
    words = ["_".join(parts) for token in plain.split() if (parts := _FOLDER_WORD.findall(token))]  # a compound stays one word
    if not words:
        msg = f"{text!r} has no ASCII letter or digit for a folder name"
        raise ValueError(msg)
    kept = [words[0][:limit].rstrip("_")]  # a cut compound does not end on its separator
    for word in words[1:]:
        if len("_".join([*kept, word])) > limit:
            while len(kept) > 1 and _is_small(kept[-1]):  # a cut name does not end on "and", "für" or "and/or"
                kept.pop()
            break
        kept.append(word)
    return "_".join(kept)


def work_key(year: int | None, authors: CitationAuthors, title: str) -> str:
    """Return the unsuffixed key of a work: at most MAX_KEY characters, year part `nd` without year.

    Raises
    ------
    ValueError
        When the year is neither None nor an integer from 1000 to 9999.

    """
    return _fit_key(_year_part(year), authors, _title_part(_title_words(title)))[0]


def assign_names(
    entries: Sequence[tuple[int | None, CitationAuthors, str]], existing: Mapping[str, str | None], *, files: Iterable[str] = ()
) -> list[WorkNames]:
    """Return a unique key and a unique PDF name for each new work, in input order.

    Parameters
    ----------
    entries : Sequence[tuple[int | None, CitationAuthors, str]]
        Year, authors and title of each new work, in work order.
    existing : Mapping[str, str | None]
        The keys already in the project and their PDF names (None for a work without one).
    files : Iterable[str]
        Names of files on disk, held like PDF names (`reservations`).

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
    Keys first: a key that equals an existing or an earlier assigned key, or whose bare `<key>.pdf` an existing work or a file
    holds, gets the suffix a, b, ..., z, aa, ab, ... directly after the year part and is shortened again if needed; the first
    holder keeps the unsuffixed key. Then PDF names in input order: the key plus the longest continuation of the title words
    after those the key kept, within MAX_PDF_NAME characters and not ending on a small word, that neither an existing nor an
    earlier work nor a file holds and that is not another work's bare `<key>.pdf`; the work's own bare name is the fallback
    and always free. All comparisons ignore case (`Reservations`).

    """
    year_parts = [_year_part(year) for year, _, _ in entries]
    reserved = reservations(existing, files)
    keyed: list[tuple[str, list[str]]] = []
    for year_part, (_, authors, title) in zip(year_parts, entries, strict=True):
        words = _title_words(title)
        part = _title_part(words)
        key, kept = _fit_key(year_part, authors, part)
        number = 0
        while reserved.key_taken(key):
            number += 1
            key, kept = _fit_key(year_part + _suffix(number), authors, part)
        reserved.keys.add(key.casefold())  # its PDF name follows once every key is assigned
        keyed.append((key, words[kept:]))
    assigned: list[WorkNames] = []
    for key, rest in keyed:
        assigned.append(WorkNames(key, _pdf_name(key, rest, reserved)))
        reserved.pdf_names.add(assigned[-1].pdf_name.casefold())
    return assigned
