"""Typographic cleaning of the titles and author names a bibliographic source reports.

Responsibilities:
  - Clean a title: HTML entities and recognised JATS/MathML tags, Unicode NFC, whitespace, hyphen and dash spacing,
    curly quotes
  - Clean an author name: HTML entities, Unicode NFC, whitespace, hyphens, curly quotes
  - Fold the accents of a text for a comparison (`fold_accents`, by the canonical decomposition NFD): the one folding of
    printed names, so a name extracted with LaTeX spacing accents ("Espa(U+02DC)nol", "O(U+00A8) ttinger",
    "bili (U+0301)c") compares equal to the stored name, while compatibility characters such as superscripts stay
  - Tell which lowercase letters a page prints as affiliation marks (`affiliation_letters`), the one evidence that a
    letter glued to a printed name is a mark and not part of the name

Design principles:
  - Pure and idempotent: a cleaning pass is repeated until it changes nothing, so an entity escaped twice (`&amp;amp;`)
    is decoded fully and cleaning a cleaned text returns it unchanged
  - Only typography changes; words, letters and their order stay, so a cleaned title still names the same work: a
    recognised tag goes only in the forms of the Notes, any other `<…>` (the inequalities in `x<y and z>0` and
    `x<mi and y>0`) stays text; the one text dropped is a MathML annotation, a second copy of its formula
  - Folding is for comparison only, never stored: it drops letters' accents, keeps the case, and removes whitespace only
    in the two forms of the Notes where it splits a word at an accent, so a space between two words stays a word
    boundary; its result holds no accent, so folding a folded text returns it unchanged

This module does NOT:
  - Compare titles or decide which source is canonical (sources_identify)

Notes:
  Rules of one title pass, in order:
    entities unescaped, then recognised tags dropped (below); NFC; every whitespace run (no-break spaces included) one
    space, stripped; U+2010 and U+2011 become `-`; `--` between two word characters becomes an en dash (U+2013); a single
    space on one side only of a hyphen or en dash joining two word characters is removed (`H -HIGNN`), a dash spaced on
    both sides stays; curly and low double quotes become `"`, curly and low single quotes `'`. A name pass applies the
    entity, NFC, whitespace, U+2010 and U+2011 and quote rules, so a byline cleaned alike names the stored family.
  Recognised tags (any letter case; every attribute is `name=value`, a value quoted with `"` or `'` may hold `>`, and a
  bare word makes no tag, so `<mi and y>` stays text even inside `<mi>…</mi>`), the structured markup alone, since no
  HTML inline element occurred in the 1,142 raw titles of the API cache (2026-12-18):
    the MathML elements math, mi, mo, mn, mrow, msub, msup, msubsup, mfrac, msqrt, mroot, mtext, mover, munder,
    munderover, mstyle, mspace, semantics, annotation and annotation-xml; and every element with the prefix `jats:`
    (JATS, as Crossref writes it) or `mml:` (MathML). An HTML element (`<i>`, `<sub>`) stays text.
  Tag removal:
    an opening tag goes only together with the nearest closing tag of its element after it, the text between kept
    (`<jats:italic>`, `<mml:mi>`), except that of an annotation or annotation-xml element (MathML repeats the formula
    there, as TeX source); a self-closing tag (`<mml:mspace/>`) goes alone; a tag without its pair stays text.
  Repetition ends:
    after the first pass, a pass changes the text only by decoding an entity or dropping a tag, and both shorten it.
  Accent folding:
    an accent is a combining mark (category Mn) or a spacing accent (U+0060, U+00A8, U+00B4, U+00B8, U+02C6 to U+02DD),
    and a letter one that is no accent (U+02C6 to U+02D1 are modifier letters). A whitespace run between two words goes
    in two forms only, where it splits one word at an accent: the word after starts with an accent other than U+0060
    and holds a letter, and the word before ends with a letter ("bili (U+0301)c"); or the word before ends with a
    spacing accent other than U+0060 directly after a letter, and the word after starts with a letter
    ("O(U+00A8) ttinger"), but with no capital after a small letter or after U+02DA, as which a PDF gives the footnote
    mark that ends a name ("Song(U+02DA) Stanford"). Every other run stays: after a combining mark that ends a word (decomposed
    "Jose(U+0301) Garci(U+0301)a" stays two words), beside U+0060, which LaTeX text also prints as an opening quote
    ("Van (U+0060)Dyke"), and around an accent standing alone ("Ottinger (U+00A8) next"). Then the canonical
    decomposition NFD applies and every accent goes, also one that NFD makes (U+1FEF GREEK VARIA gives U+0060), so the
    result holds none and folding is idempotent. NFD, not NFKD: compatibility characters stay (superscripts,
    subscripts, fullwidth forms, ligatures), so "x(U+00B2)" never folds into "x(U+2082)"; NFD leaves the spacing
    accents themselves unchanged, so they go with the combining marks.
  Affiliation letters:
    a lowercase letter with no letter or digit directly before it is printed as a mark in two forms only: glued, directly
    before an uppercase letter ("aDepartment of", "; and bGoogle Research"), or at a line start, as the first
    non-whitespace character of its line, with an uppercase letter as the next non-whitespace character, line breaks
    included ("a Mathematical Institute", "b" on its own line before "Jacobs"); a line breaks at LF, CR LF or CR only,
    so other whitespace (a vertical tab, U+2028) neither starts a line nor keeps a letter from starting one. A spaced letter
    inside a line is none, so the article in "John Sanda, a University researcher" prints no mark. The case and the line
    breaks are the text's, so the caller passes text that is neither lower-cased nor whitespace-collapsed. Affiliation
    marks run from "a" without a gap, so the affiliation letters are a, b, c, … up to the first letter the text does not
    print as a mark, and a lone letter further on is none (a footnote's "y" beside "a" and "b", "g" in "g Graduate
    Institute" without "a" to "f"). A line that starts with the article "a" before a capitalised word still counts (the
    residual), so the letter "a" is weak evidence; a caller combines it with other evidence (the PDF identity check
    needs the title) or takes the explicit glued form alone (`spaced` false, the review gate's identity evidence).

"""

import html
import itertools
import re
import string
import unicodedata
from collections.abc import Callable

_ATTRIBUTE = r"""\s+[^\s"'<>/=]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'<>=`]+)"""  # name=value only: a bare word makes no tag
_NAMES = (
    r"(?:jats|mml):[a-z][\w.-]*|annotation|annotation-xml|math|mfrac|mi|mn|mo|mover|mroot|mrow|mspace|msqrt|mstyle|msub"
    r"|msubsup|msup|mtext|munder|munderover|semantics"
)
# an opening tag, the text up to the nearest closing tag of its element (no opening tag of the element between) and that tag
_PAIR = re.compile(
    rf"<(?P<name>{_NAMES})(?:{_ATTRIBUTE})*\s*>(?P<text>(?:(?!<(?P=name)(?:{_ATTRIBUTE})*\s*/?>).)*?)</(?P=name)\s*>", re.IGNORECASE | re.DOTALL
)
_SINGLE = re.compile(rf"<(?:{_NAMES})(?:{_ATTRIBUTE})*\s*/>", re.IGNORECASE)
_ANNOTATIONS = frozenset({"annotation", "annotation-xml"})  # their text repeats the formula (TeX source), so it goes too
_HYPHENS = str.maketrans({"\N{HYPHEN}": "-", "\N{NON-BREAKING HYPHEN}": "-"})
_DOUBLE_QUOTES = (
    "\N{LEFT DOUBLE QUOTATION MARK}\N{RIGHT DOUBLE QUOTATION MARK}\N{DOUBLE LOW-9 QUOTATION MARK}\N{DOUBLE HIGH-REVERSED-9 QUOTATION MARK}"
)
_SINGLE_QUOTES = (
    "\N{LEFT SINGLE QUOTATION MARK}\N{RIGHT SINGLE QUOTATION MARK}\N{SINGLE LOW-9 QUOTATION MARK}\N{SINGLE HIGH-REVERSED-9 QUOTATION MARK}"
)
_QUOTES = str.maketrans(dict.fromkeys(_DOUBLE_QUOTES, '"') | dict.fromkeys(_SINGLE_QUOTES, "'"))
_DOUBLE_HYPHEN = re.compile(r"(?<=\w)--(?=\w)")
_SPACE_BEFORE_DASH = re.compile(r"(?<=\w) ([-\N{EN DASH}])(?=\w)")
_SPACE_AFTER_DASH = re.compile(r"(?<=\w)([-\N{EN DASH}]) (?=\w)")
_SPACING_ACCENTS = frozenset("\N{GRAVE ACCENT}\N{DIAERESIS}\N{ACUTE ACCENT}\N{CEDILLA}" + "".join(map(chr, range(0x02C6, 0x02DE))))
_QUOTE = "\N{GRAVE ACCENT}"  # also LaTeX's opening quote, so it never joins two words
_WHITESPACE_RUN = re.compile(r"(\s+)")
_GLUED_LETTER = re.compile(r"(?<![^\W_])([^\W\d_])(?=([^\W\d_]))")  # a letter after no letter or digit, and the letter glued to it
# a line's first non-whitespace character, a letter, and the next letter after any whitespace; a line breaks at LF, CR LF or CR
_LINE_LETTER = re.compile(r"(?:\A|(?<=[\r\n]))[^\S\r\n]*([^\W\d_])(?=\s*([^\W\d_]))")


def _settled(clean_pass: Callable[[str], str], text: str) -> str:
    """Return the text after repeating the pass until it changes nothing (see Notes for why this ends)."""
    while (cleaned := clean_pass(text)) != text:
        text = cleaned
    return text


def _name_pass(text: str) -> str:
    """Return the name after one pass of the entity, NFC, whitespace, hyphen and quote rules."""
    return " ".join(unicodedata.normalize("NFC", html.unescape(text)).split()).translate(_HYPHENS).translate(_QUOTES)


def _drop_tags(text: str) -> str:
    """Return the text without the recognised tags in the forms the module Notes name (Tag removal)."""
    text = _PAIR.sub(lambda pair: "" if pair["name"].lower().removeprefix("mml:") in _ANNOTATIONS else pair["text"], text)
    return _SINGLE.sub(" ", text)  # a line break or space element separates words; the whitespace rule collapses it


def _title_pass(text: str) -> str:
    """Return the title after one pass of every rule of the module Notes."""
    text = " ".join(unicodedata.normalize("NFC", _drop_tags(html.unescape(text))).split())
    text = _DOUBLE_HYPHEN.sub("\N{EN DASH}", text.translate(_HYPHENS))
    text = _SPACE_AFTER_DASH.sub(r"\1", _SPACE_BEFORE_DASH.sub(r"\1", text))
    return text.translate(_QUOTES)


def _accent(char: str) -> bool:
    """Return whether the character is a combining mark or a spacing accent (Notes, Accent folding)."""
    return char in _SPACING_ACCENTS or unicodedata.category(char) == "Mn"


def _letter(char: str) -> bool:
    """Return whether the character (one, or none) is a letter and no accent; U+02C6 to U+02D1 are modifier letters."""
    return char.isalpha() and not _accent(char)


def _joins(before: str, after: str) -> bool:
    """Return whether the whitespace between the two words splits one word at an accent, in a form of the Notes (Accent folding)."""
    if after[:1] not in {"", _QUOTE} and _accent(after[0]):  # "bili (U+0301)c"
        return _letter(before[-1:]) and any(map(_letter, after))
    if before[-1:] not in _SPACING_ACCENTS - {_QUOTE} or not _letter(before[-2:-1]) or not _letter(after[:1]):
        return False
    footnote = before[-2].islower() or before[-1] == "\N{RING ABOVE}"  # "Song(U+02DA) Stanford", unlike "O(U+00A8) TTINGER"
    return not (footnote and after[0].isupper())


def fold_accents(text: str) -> str:
    """Return the text for a comparison: NFD without combining marks and spacing accents, a word split at one rejoined.

    The case and the compatibility characters stay ("x(U+00B2)" and "x(U+2082)" differ), and the result holds no
    accent, so folding it again changes nothing. Whitespace goes only in the two forms of the module Notes (Accent
    folding), so "O(U+00A8) ttinger", "bili (U+0301)c" and "Espa(U+02DC)nol" give "Ottinger", "bilic" and "Espanol",
    while decomposed "Cafe(U+0301) Noir", "Van (U+0060)Dyke" and "Ottinger (U+00A8) next" keep two words.
    """
    parts = _WHITESPACE_RUN.split(text)  # words at even, whitespace runs at odd indices
    for index in range(1, len(parts) - 1, 2):
        if _joins(parts[index - 1], parts[index + 1]):
            parts[index] = ""
    return "".join(char for char in unicodedata.normalize("NFD", "".join(parts)) if not _accent(char))  # also one NFD makes


def affiliation_letters(text: str, *, spaced: bool = True) -> frozenset[str]:
    """Return the lowercase letters the text prints as affiliation marks (module Notes, Affiliation letters).

    The text keeps its case and its line breaks: "aDepartment" and "; and bGoogle" (glued) and "a Mathematical
    Institute" at a line start give "a" and "b", while "A Mathematical", "and Google", "Cheng, Wei" and the article inside
    the line "John Sanda, a University researcher" give none. The marks run from "a" without a gap, so a footnote's "y"
    beside "a" and "b" is none, and neither is "g" in "g Graduate Institute" without "a" to "f". Without `spaced` only
    the explicit glued form counts, never a letter alone at a line start, which an article can be ("a University
    Research Group"): the review gate's identity evidence.
    """
    found = itertools.chain(_GLUED_LETTER.finditer(text), _LINE_LETTER.finditer(text) if spaced else ())
    printed = {match[1] for match in found if match[1].islower() and match[2].isupper()}
    return frozenset(itertools.takewhile(printed.__contains__, string.ascii_lowercase))


def clean_name(text: str) -> str:
    """Return the author name with entities unescaped, NFC, whitespace collapsed, U+2010 and U+2011 as `-` and curly quotes straight."""
    return _settled(_name_pass, text)


def clean_title(text: str) -> str:
    """Return the title cleaned by every rule of the module Notes."""
    return _settled(_title_pass, text)
