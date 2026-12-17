"""Typographic cleaning of the titles and author names a bibliographic source reports.

Responsibilities:
  - Clean a title: HTML entities and recognised HTML/JATS/MathML tags, Unicode NFC, whitespace, hyphen and dash spacing,
    curly quotes
  - Clean an author name: HTML entities, Unicode NFC, whitespace, hyphens, curly quotes

Design principles:
  - Pure and idempotent: a cleaning pass is repeated until it changes nothing, so an entity escaped twice (`&amp;amp;`)
    is decoded fully and cleaning a cleaned text returns it unchanged
  - Only typography changes; words, letters and their order stay, so a cleaned title still names the same work: a
    recognised tag goes only in the forms of the Notes, any other `<…>` (the inequalities in `x<y and z>0` and
    `x<b and y>0`) stays text; the one text dropped is a MathML annotation, a second copy of its formula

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
  bare word makes no tag, so `<b and y>` stays text even inside `<b>…</b>`):
    the HTML inline elements b, br, em, i, inf (Elsevier's subscript), p, scp, small, span, strong, sub, sup and u; the
    MathML elements math, mi, mo, mn, mrow, msub, msup, msubsup, mfrac, msqrt, mroot, mtext, mover, munder,
    munderover, mstyle, mspace, semantics, annotation and annotation-xml; and every element with the prefix `jats:`
    (JATS, as Crossref writes it) or `mml:` (MathML).
  Tag removal:
    an opening tag goes only together with the nearest closing tag of its element after it, the text between kept
    (`<i>`, `<sub>`, `<mml:mi>`), except that of an annotation or annotation-xml element (MathML repeats the formula
    there, as TeX source); a self-closing tag (`<br/>`, `<mml:mspace/>`) and a bare `<br>` go alone; a tag without its
    pair stays text.
  Repetition ends:
    after the first pass, a pass changes the text only by decoding an entity or dropping a tag, and both shorten it.

"""

import html
import re
import unicodedata
from collections.abc import Callable

_ATTRIBUTE = r"""\s+[^\s"'<>/=]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'<>=`]+)"""  # name=value only: a bare word makes no tag
_NAMES = (
    r"(?:jats|mml):[a-z][\w.-]*|annotation|annotation-xml|b|br|em|i|inf|math|mfrac|mi|mn|mo|mover|mroot|mrow|mspace|msqrt|mstyle|msub"
    r"|msubsup|msup|mtext|munder|munderover|p|scp|semantics|small|span|strong|sub|sup|u"
)
# an opening tag, the text up to the nearest closing tag of its element (no opening tag of the element between) and that tag
_PAIR = re.compile(
    rf"<(?P<name>{_NAMES})(?:{_ATTRIBUTE})*\s*>(?P<text>(?:(?!<(?P=name)(?:{_ATTRIBUTE})*\s*/?>).)*?)</(?P=name)\s*>", re.IGNORECASE | re.DOTALL
)
_SINGLE = re.compile(rf"<(?:{_NAMES})(?:{_ATTRIBUTE})*\s*/>|<br\s*>", re.IGNORECASE)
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


def clean_name(text: str) -> str:
    """Return the author name with entities unescaped, NFC, whitespace collapsed, U+2010 and U+2011 as `-` and curly quotes straight."""
    return _settled(_name_pass, text)


def clean_title(text: str) -> str:
    """Return the title cleaned by every rule of the module Notes."""
    return _settled(_title_pass, text)
