"""Numbers a statement names that none of its quotes holds: a verified quote proves only that its passage exists.

Responsibilities:
  - Return the numbers of a text that no quote holds (`missing_numbers`), in the order of the text, each once
  - Read a number as a quote prints it: decimal comma and point and thousands separators are equal (a group of three
    digits after a no-break or thin space or an apostrophe too), a decimal may lack its zero (`.95`), a sign and a percent
    sign are no part of it, a whole number from 0 to 10 and a number inside a word or identifier (`B12`, `ResNet50`) are
    no number of the text; a plain space may group thousands, so such digits count in both readings
  - Count a number as held when a quote holds it, or a quoted number rounds to it at the decimals the text states
    (59 for 58.97, 0.996 for 0.9960)

Design principles:
  - A hint for the operating agent, never a refusal: the result decides nothing about a statement
  - Pure text: no record, no PDF; a token that no reading makes a number is left out, so a miss is a missed hint and
    never a false one

This module does NOT:
  - Judge whether a quote carries the statement, read number words or units, or compare a number with another unit
"""

import re
from collections.abc import Iterable, Sequence
from decimal import ROUND_HALF_UP, Context, Decimal

_GROUP = 3  # digits of a thousands group
_SMALL = 10  # whole numbers up to this are no number of the text: they count items, not results
# a thousands separator that is a space or an apostrophe: only between a digit and a group of three
_SEPARATORS = "\N{NO-BREAK SPACE}\N{THIN SPACE}\N{NARROW NO-BREAK SPACE}'\N{RIGHT SINGLE QUOTATION MARK}"
_SPACE_GROUP = re.compile(rf"(?<=[0-9])[{_SEPARATORS}](?=[0-9]{{3}}(?![0-9]))")
# groups after plain spaces, which may be one number or several: the first of one to three digits, so "in 2020 300 samples" stays two
_PLAIN_GROUPS = re.compile(r"(?<![\w.,])[0-9]{1,3}(?: [0-9]{3})+(?![0-9])")
# digits with thousands groups and a decimal part, never next to a letter, digit or underscore (a word, an identifier, a longer figure)
_NUMBER = re.compile(r"(?<!\w)(?<!\w[.,])([0-9]{1,20}(?:[.,][0-9]{3}){0,10}(?:[.,][0-9]{1,20})?|[.,][0-9]{1,20})(?!\w)(?![.,][0-9])")
_CONTEXT = Context(prec=80, rounding=ROUND_HALF_UP)  # wide enough for every token the pattern admits


def _tokens(text: str) -> list[str]:
    """Return the numbers of the text as written, thousands spaces and apostrophes removed."""
    return _NUMBER.findall(_SPACE_GROUP.sub("", text))


def _joined(text: str) -> str:
    """Return the text with digit groups after plain spaces read as one number."""
    return _PLAIN_GROUPS.sub(lambda match: match[0].replace(" ", ""), text)


def _readings(token: str) -> list[tuple[Decimal, int]]:
    """Return what the token reads as with its decimals: the last separator as decimal mark, and a whole number where thousands groups fit."""
    *head, last = re.split(r"[.,]", token)
    readings = [(Decimal("".join(head) + ("." if head else "") + last), len(last) if head else 0)]
    if head and len(last) == _GROUP and 0 < len(head[0]) <= _GROUP and not head[0].startswith("0"):
        readings.append((Decimal("".join([*head, last])), 0))
    return readings


def _held(token: str, quoted: Sequence[Decimal]) -> bool:
    """Whether a quoted number equals a reading of the token once it is rounded to the decimals the token states."""
    return any(value.quantize(Decimal(1).scaleb(-places), context=_CONTEXT) == reading for reading, places in _readings(token) for value in quoted)


def missing_numbers(text: str, quotes: Iterable[str | None]) -> list[str]:
    """Return the numbers of `text` that none of the quotes holds, as the text writes them, in order and each once.

    Parameters
    ----------
    text : str
        The statement.
    quotes : Iterable[str | None]
        Its primary and supporting quotes; a missing quote holds nothing.

    Returns
    -------
    list[str]
        Empty when the text names no number beyond the whole numbers 0 to 10 or every one stands in a quote.

    """
    tokens = [token for quote in quotes if quote for reading in {quote, _joined(quote)} for token in _tokens(reading)]
    quoted = [value for token in tokens for value, _ in _readings(token)]

    def missing(reading: str) -> list[str]:
        named = (token for token in dict.fromkeys(_tokens(reading)) if not (token.isdigit() and int(token) <= _SMALL))
        return [token for token in named if not _held(token, quoted)]

    return min(missing(text), missing(_joined(text)), key=len)  # the reading of plain spaces that leaves fewer open
