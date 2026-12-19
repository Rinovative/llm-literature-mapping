"""Reader of the conserved-quantity codes of a legacy deck: publication-table rows and per-work detail slides.

Responsibilities:
  - Find the quantity cells (`<column label> <code>` text shapes) of every slide and group them into one entry
    per citation, with the printed slide number and, in publication tables, the title below the citation
  - Classify each entry as a publication-table row or a per-work detail slide

Design principles:
  - Lossless and dumb: codes are returned exactly as written and keyed by the label as written; the caller
    owns the column labels, their meaning and the matching of entries to works
  - Fail closed: a cell without an owning citation, an entry that lacks a column or has one twice, a detail
    slide without exactly one citation, a group shape holding a citation or a quantity cell and a slide with
    several footer numbers raise ValueError naming the file and the slide ordinal (and the citation)

This module does NOT:
  - Read slide prose, tables, pictures, hyperlinks or the content of group shapes, or validate codes against
    a codebook

Notes:
  Shapes:
    Only top-level text shapes with text count; a shape's text is its whole text stripped, positions are in
    EMU. A citation shape holds one line that ends in a parenthesised year (`(2021)`, `(2021a)`) or
    `(o. J.)`. A quantity cell holds one line `<label> <code>`, where the label is one of the caller's labels
    (longest first) and the code is one or more of an upper-case letter, `?` or an en dash joined by `+`;
    column headers without code and prose that starts with a label are no cells. Slides without quantity
    cells are skipped. The legacy decks have no group shapes with citations or cells, so such a group is
    refused instead of read.
  Slide kinds:
    A slide with quantity cells is a publication table when a text shape reads exactly `Paper` (the header
    of the paper column, whose horizontal extent defines the column); otherwise it is a per-work detail slide.
  Publication tables:
    A shape lies in the paper column when its horizontal centre lies within the header's extent (the left
    edges of header and citations differ slightly). The citation shapes in the paper column are the entries.
    Table lines are horizontal lines (line shapes of zero height) that span the table, from the header's
    left edge to the right edge of the rightmost quantity cell, within a small slack (the legacy lines start
    slightly left of the header and run past the cells); shorter lines are ignored. Each cell belongs to the
    nearest citation whose top is at most the cell's top, and that citation must lie in the cell's row band,
    which starts at the lowest table line at or above the cell's top. The title is the next text shape below
    the citation in the paper column, if it lies above the next table line and is no citation.
  Detail slides:
    The cells sit in a block at the top right; the work's citation stands in the heading line below the
    block, and on some slides the slide title repeats it. A detail slide therefore shows exactly one
    citation text, in one or more shapes; none or several different citations are refused. The entry has no
    title (the title line holds a short name, a method label or the repeated citation).
  Printed number:
    A text shape of digits only whose top lies in the lowest tenth of the slide.

"""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.shapes.autoshape import Shape
from pptx.shapes.group import GroupShape
from pptx.slide import Slide
from pptx.util import Cm

PAPER_HEADER = "Paper"  # header text of the paper column in a publication table
_FOOTER_SHARE = 0.9  # a printed slide number starts below this share of the slide height
_LINE_SLACK = Cm(0.2)  # a table line may start or end this much inside the table's edges
_CITATION = re.compile(r"[^\n\v]+ \((?:\d{4}[a-z]?|o\. J\.)\)")
_DASH = "\N{EN DASH}"  # a code character besides upper-case letters and `?`
_CODE = re.compile(rf"[A-Z?{_DASH}](?:\+[A-Z?{_DASH}])*")
_DIGITS = re.compile(r"[0-9]+")


@dataclass(frozen=True, slots=True)
class DeckEntry:
    """Quantity codes of one work as shown on one slide.

    Attributes
    ----------
    ordinal : int
        1-based position of the slide in the file.
    printed : int | None
        Slide number printed in the footer, None if the slide shows none.
    kind : {"table", "detail"}
        Publication-table row or per-work detail slide.
    citation : str
        Citation label of the entry as written.
    title : str | None
        Text below the citation in the paper column (table rows only), None if none.
    cells : Mapping[str, str]
        Code of each column, keyed by the label as written, in column order.

    """

    ordinal: int
    printed: int | None
    kind: Literal["table", "detail"]
    citation: str
    title: str | None
    cells: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class _Text:
    """Position, width and stripped text of one text shape."""

    top: int
    left: int
    width: int
    text: str


def _alternatives(column: str | tuple[str, ...]) -> tuple[str, ...]:
    """Return the labels that satisfy one column."""
    return (column,) if isinstance(column, str) else column


def _cell(text: str, labels: Sequence[str]) -> tuple[str, str] | None:
    """Return label and code of a quantity cell, None for any other text."""
    for label in labels:
        if text.startswith(f"{label} ") and _CODE.fullmatch(text[len(label) + 1 :]):
            return label, text[len(label) + 1 :]
    return None


def _group_texts(group: GroupShape) -> Iterator[str]:
    """Yield the stripped text of every text shape inside a group shape, nested groups included."""
    for shape in group.shapes:
        if isinstance(shape, GroupShape):
            yield from _group_texts(shape)
        elif isinstance(shape, Shape) and shape.has_text_frame:
            yield shape.text_frame.text.strip()


def _printed(texts: Sequence[_Text], slide_height: int, where: str) -> int | None:
    """Return the digits-only footer number of a slide, None if it shows none."""
    numbers = [int(t.text) for t in texts if _DIGITS.fullmatch(t.text) and t.top >= slide_height * _FOOTER_SHARE]
    if len(numbers) > 1:
        msg = f"{where}: several footer numbers {numbers}"
        raise ValueError(msg)
    return numbers[0] if numbers else None


def _codes(found: Sequence[tuple[str, str]], columns: Sequence[str | tuple[str, ...]], where: str) -> Mapping[str, str]:
    """Return the code of each column from the cells of one entry, or raise ValueError if a column is missing or repeated."""
    values: dict[str, str] = {}
    for column in columns:
        hits = [(label, code) for label, code in found if label in _alternatives(column)]
        if len(hits) != 1:
            msg = f"{where}: column {column!r} found {len(hits)} times instead of once"
            raise ValueError(msg)
        values[hits[0][0]] = hits[0][1]
    return MappingProxyType(values)


def _slide_entries(slide: Slide, ordinal: int, slide_height: int, columns: Sequence[str | tuple[str, ...]], path: Path) -> list[DeckEntry]:
    """Return the entries of one slide, top to bottom."""
    where = f"{path}: slide {ordinal}"
    labels = sorted((label for column in columns for label in _alternatives(column)), key=len, reverse=True)
    for group in (shape for shape in slide.shapes if isinstance(shape, GroupShape)):
        if any(_CITATION.fullmatch(text) or _cell(text, labels) for text in _group_texts(group)):
            msg = f"{where}: group shape {group.name!r} holds a citation or quantity cell (unsupported layout)"
            raise ValueError(msg)
    texts = sorted(
        (
            _Text(shape.top or 0, shape.left or 0, shape.width or 0, shape.text_frame.text.strip())
            for shape in slide.shapes
            if isinstance(shape, Shape) and shape.has_text_frame
        ),
        key=lambda t: (t.top, t.left),
    )
    texts = [t for t in texts if t.text]  # empty text boxes are layout, never a title
    cells = [(t, found) for t in texts if (found := _cell(t.text, labels)) is not None]
    if not cells:
        return []
    printed = _printed(texts, slide_height, where)
    header = next((t for t in texts if t.text == PAPER_HEADER), None)
    if header is None:
        names = list(dict.fromkeys(t.text for t in texts if _CITATION.fullmatch(t.text)))
        if len(names) != 1:
            msg = f"{where}: detail slide shows {len(names)} citations {names} instead of one"
            raise ValueError(msg)
        return [DeckEntry(ordinal, printed, "detail", names[0], None, _codes([found for _, found in cells], columns, f"{where}, {names[0]!r}"))]
    in_paper = [t for t in texts if header.left <= t.left + t.width // 2 <= header.left + header.width]
    citations = [t for t in in_paper if _CITATION.fullmatch(t.text)]
    right = max(t.left + t.width for t, _ in cells)
    lines = sorted(
        shape.top or 0
        for shape in slide.shapes
        if shape.shape_type == MSO_SHAPE_TYPE.LINE
        and shape.height == 0
        and (shape.left or 0) <= header.left + _LINE_SLACK
        and (shape.left or 0) + (shape.width or 0) >= right - _LINE_SLACK
    )
    owned: dict[int, list[tuple[str, str]]] = {id(c): [] for c in citations}
    for text, found in cells:
        owner = max((c for c in citations if c.top <= text.top), key=lambda c: c.top, default=None)
        if owner is None or owner.top < max((top for top in lines if top <= text.top), default=0):
            msg = f"{where}: quantity cell {text.text!r} has no citation above it in its row"
            raise ValueError(msg)
        owned[id(owner)].append(found)
    entries: list[DeckEntry] = []
    for citation in citations:
        end = min((top for top in lines if top > citation.top), default=None)
        below = next((t for t in in_paper if t.top > citation.top), None)
        title = below.text if below is not None and (end is None or below.top < end) and not _CITATION.fullmatch(below.text) else None
        codes = _codes(owned[id(citation)], columns, f"{where}, {citation.text!r}")
        entries.append(DeckEntry(ordinal, printed, "table", citation.text, title, codes))
    return entries


def read_deck_entries(path: Path, columns: Sequence[str | tuple[str, ...]]) -> list[DeckEntry]:
    """Read the quantity codes of every publication-table row and detail slide of a deck.

    Parameters
    ----------
    path : Path
        Deck file (pptx).
    columns : Sequence[str | tuple[str, ...]]
        Column labels as written on the slides; a tuple lists the alternative labels of one column (exactly one
        of them must occur per entry), for a column whose label names a variant.

    Returns
    -------
    list[DeckEntry]
        Entries in slide order, then top to bottom.

    Raises
    ------
    ValueError
        If a quantity cell has no owning citation, an entry lacks a column or has one twice, a detail slide
        does not show exactly one citation, a group shape holds a citation or a quantity cell, or a slide
        shows several footer numbers.

    """
    deck = Presentation(str(path))
    height = int(deck.slide_height or 0)
    return [entry for ordinal, slide in enumerate(deck.slides, 1) for entry in _slide_entries(slide, ordinal, height, columns, path)]
