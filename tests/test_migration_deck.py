"""Tests of the legacy deck reader for conserved-quantity codes.

Responsibilities:
  - Check a synthetic deck with a slide without cells, a publication-table slide (two rows with the same
    citation, a combined code, an alternative label, a footer number, a title behind an empty text box and a
    row without title) and a detail slide whose title repeats its citation
  - Check that lines which do not span the table split no row, and the refusals of an entry that lacks a column
    or holds both labels of one column, of a cell without a citation in its row band, of a detail slide with
    two citations and of grouped cells

Design principles:
  - Decks are built with python-pptx from text boxes and connectors placed like the legacy layout; the shared
    deck is built once per module and only read

This module does NOT:
  - Read a real legacy deck (the real-file acceptance of the migration owns that)
"""

from pathlib import Path

import pytest
from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.shapes.shapetree import GroupShapes, SlideShapes
from pptx.util import Cm

from llm_literature_mapping.migration import migration_deck

_COLUMNS = ("Alpha", "Beta Gamma", ("Delta", "Epsilon"))
_DASH = "\N{EN DASH}"
_Shape = tuple[float, float, str]  # left and top in cm, text
_LINES = {"-": 20, "_": 4}  # texts that draw a horizontal line of this length in cm instead of a text box
_Entry = tuple[str, str | None, list[tuple[str, str]]]  # citation, title, cells


def _add(tree: SlideShapes | GroupShapes, shapes: list[_Shape]) -> None:
    for left, top, text in shapes:
        if text in _LINES:
            tree.add_connector(MSO_CONNECTOR.STRAIGHT, Cm(left), Cm(top), Cm(left + _LINES[text]), Cm(top))
        else:
            tree.add_textbox(Cm(left), Cm(top), Cm(5), Cm(0.4)).text_frame.text = text


def _deck(path: Path, slides: list[list[_Shape]], *, grouped: bool = False) -> Path:
    deck = Presentation()
    for shapes in slides:
        tree = deck.slides.add_slide(deck.slide_layouts[6]).shapes
        _add(tree.add_group_shape().shapes if grouped else tree, shapes)
    deck.save(str(path))
    return path


def _cells(top: float, codes: tuple[str, str, str], third: str = "Delta") -> list[_Shape]:
    return [(8, top, f"Alpha {codes[0]}"), (11, top, f"Beta Gamma {codes[1]}"), (14, top, f"{third} {codes[2]}")]


def _summary(entries: list[migration_deck.DeckEntry]) -> list[_Entry]:
    return [(e.citation, e.title, list(e.cells.items())) for e in entries]


_HEAD = [(1, 2.0, "Paper"), (1, 2.5, "-")]
_TABLE = [
    *_HEAD,
    (8, 2.0, "Alpha"),  # column header without code
    (1, 2.6, "Alpha, Beta (2021)"),
    (1, 2.9, ""),  # empty text box between citation and title
    (1, 3.1, "First title"),
    (8, 3.1, "Alpha holds the first row"),  # prose that starts with a label
    *_cells(4.0, ("R", "B+M", "?")),
    (1, 5.0, "-"),
    (1, 5.1, "Alpha, Beta (2021)"),  # another work with the same citation
    (1, 5.6, "Second title"),
    *_cells(6.0, (_DASH, "V", "X"), third="Epsilon"),
    (1, 7.0, "-"),
    (1, 7.1, "Gamma (o. J.)"),
    *_cells(8.0, ("P", "?", "R")),
    (1, 9.0, "-"),
    (0.5, 17.9, "7"),
]
_TABLE_ENTRIES: list[_Entry] = [
    ("Alpha, Beta (2021)", "First title", [("Alpha", "R"), ("Beta Gamma", "B+M"), ("Delta", "?")]),
    ("Alpha, Beta (2021)", "Second title", [("Alpha", _DASH), ("Beta Gamma", "V"), ("Epsilon", "X")]),
    ("Gamma (o. J.)", None, [("Alpha", "P"), ("Beta Gamma", "?"), ("Delta", "R")]),
]
_DETAIL = [
    *_cells(0.2, ("?", _DASH, "V")),
    (1, 1.2, f"Section heading {_DASH}"),
    (10, 1.2, "Delta, Epsilon et al. (2020a)"),
    (1, 2.1, "Delta, Epsilon et al. (2020a)"),  # the slide title repeats the citation
]
_ROW = [*_HEAD, (1, 2.6, "Gamma (2021)"), *_cells(4.0, ("R", "R", "R"))]  # a table with one complete row


@pytest.fixture(scope="module")
def deck(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _deck(tmp_path_factory.mktemp("deck") / "deck.pptx", [[(1, 1, "Contents")], _TABLE, _DETAIL])


def test_read_deck_entries_reads_table_and_detail(deck: Path) -> None:
    entries = migration_deck.read_deck_entries(deck, _COLUMNS)
    assert [(e.ordinal, e.printed, e.kind) for e in entries] == [(2, 7, "table")] * 3 + [(3, None, "detail")]
    assert _summary(entries) == [
        *_TABLE_ENTRIES,
        ("Delta, Epsilon et al. (2020a)", None, [("Alpha", "?"), ("Beta Gamma", _DASH), ("Delta", "V")]),
    ]


def test_read_deck_entries_ignores_lines_that_do_not_span_the_table(tmp_path: Path) -> None:
    path = _deck(tmp_path / "deck.pptx", [[*_TABLE, (20, 3.5, "-"), (1, 3.6, "_")]])  # right of the cells; under the title only
    assert _summary(migration_deck.read_deck_entries(path, _COLUMNS)) == _TABLE_ENTRIES


@pytest.mark.parametrize(
    ("shapes", "reason"),
    [
        (_DETAIL[1:], "'Delta, Epsilon et al. \\(2020a\\)': column 'Alpha' found 0 times"),
        ([*_ROW, (14, 4.5, "Epsilon R")], "column \\('Delta', 'Epsilon'\\) found 2 times"),
        ([*_ROW, (1, 5.0, "-"), *_cells(6.0, ("R", "R", "R"))], "slide 1: quantity cell 'Alpha R' has no citation"),
        ([(1, 0.5, "Other (2020)"), (1, 1.0, "Owner (2021)"), *_cells(2.0, ("R", "R", "R"))], "slide 1: detail slide shows 2 citations"),
    ],
)
def test_read_deck_entries_refuses(tmp_path: Path, shapes: list[_Shape], reason: str) -> None:
    path = _deck(tmp_path / "deck.pptx", [shapes])
    with pytest.raises(ValueError, match=reason) as error:
        migration_deck.read_deck_entries(path, _COLUMNS)
    assert str(path) in str(error.value)


def test_read_deck_entries_refuses_grouped_cells(tmp_path: Path) -> None:
    path = _deck(tmp_path / "deck.pptx", [_TABLE], grouped=True)
    with pytest.raises(ValueError, match="slide 1: group shape") as error:
        migration_deck.read_deck_entries(path, _COLUMNS)
    assert str(path) in str(error.value)
