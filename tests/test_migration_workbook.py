"""Tests of the legacy worksheet reader.

Responsibilities:
  - Check header detection below title rows, stripped and numeric cell text, hyperlink targets (external,
    external with a location, internal, behind a blank caption), the number format beside the unformatted text,
    the skipped empty row and the kept heading row, and each refusal

Design principles:
  - One small synthetic workbook written with openpyxl into `tmp_path`, generic labels only

This module does NOT:
  - Read a real legacy workbook (the real-file acceptance of the migration owns that)
"""

from pathlib import Path

import pytest
from openpyxl import Workbook
from openpyxl.worksheet.hyperlink import Hyperlink

from llm_literature_mapping.migration import migration_workbook

_HEADER = ("Alpha", "Beta", "Gamma")
_TARGET = "Folder/Alpha%20Beta.pdf"
_LINK = "https://example.org/gamma"
_FORMAT = '"EUR "#,##0'


@pytest.fixture
def workbook(tmp_path: Path) -> Path:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Data"
    sheet["A1"] = "Title"
    sheet["A2"] = "Subtitle"
    for column, name in zip("ABC", _HEADER, strict=True):
        sheet[f"{column}4"] = name
    sheet["A5"] = "  first  "
    sheet["B5"] = 42
    sheet["C5"] = "open"
    sheet["C5"].hyperlink = _TARGET
    sheet["A7"] = "Heading"
    sheet["D8"] = "outside the header"
    sheet["A9"] = "page"
    sheet["A9"].hyperlink = Hyperlink(ref="A9", target=_TARGET, location="page=3")
    sheet["B9"] = "see"
    sheet["B9"].hyperlink = Hyperlink(ref="B9", location="Data!A1")
    sheet["C9"] = "   "
    sheet["C9"].hyperlink = _LINK
    sheet["A11"] = 579
    sheet["A11"].number_format = _FORMAT
    path = tmp_path / "book.xlsx"
    book.save(path)
    return path


def test_read_sheet_reads_rows_below_header(workbook: Path) -> None:
    rows = migration_workbook.read_sheet(workbook, "Data", _HEADER)
    assert [row.row for row in rows] == [5, 7, 9, 11]
    assert rows[0].cells == {
        "Alpha": migration_workbook.SheetCell("first", None),
        "Beta": migration_workbook.SheetCell("42", None),
        "Gamma": migration_workbook.SheetCell("open", _TARGET),
    }
    assert rows[1].cells == {"Alpha": migration_workbook.SheetCell("Heading", None)}
    assert rows[2].cells == {
        "Alpha": migration_workbook.SheetCell("page", f"{_TARGET}#page=3"),
        "Beta": migration_workbook.SheetCell("see", "#Data!A1"),
        "Gamma": migration_workbook.SheetCell("", _LINK),
    }


def test_read_sheet_keeps_number_format_and_raw_text(workbook: Path) -> None:
    rows = migration_workbook.read_sheet(workbook, "Data", _HEADER)
    assert rows[3].cells == {"Alpha": migration_workbook.SheetCell("579", None, _FORMAT)}
    assert rows[0].cells["Beta"].number_format is None  # General


@pytest.mark.parametrize(
    ("sheet", "header", "reason"),
    [
        ("Other", _HEADER, "no sheet"),
        ("Data", ("Alpha", "Gamma"), "not found"),
        ("Data", ("Alpha", "Alpha"), "twice"),
    ],
)
def test_read_sheet_refuses(workbook: Path, sheet: str, header: tuple[str, ...], reason: str) -> None:
    with pytest.raises(ValueError, match=reason) as error:
        migration_workbook.read_sheet(workbook, sheet, header)
    assert str(workbook) in str(error.value)
