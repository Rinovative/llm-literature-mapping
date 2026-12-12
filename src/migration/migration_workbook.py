"""Reader of a legacy workbook sheet: the rows below a named header with cell text and hyperlink targets.

Responsibilities:
  - Locate the header row of a sheet by its non-empty cell values
  - Return every later row with content in the header's columns, keyed by header name, with each cell's
    stripped text, its hyperlink target as stored, including the stored location within the target, and its
    number format unless it is `General`

Design principles:
  - Lossless and dumb: heading rows inside the table and link-bearing cells without text are returned too;
    relative hyperlink targets stay percent-encoded and the text never applies the number format (a currency
    format leaves `579`), the caller decodes and interprets
  - Fail closed: an unknown sheet, a header that is not found and a repeated header name raise ValueError
    naming the file and the sheet

This module does NOT:
  - Interpret cell values, follow hyperlinks or read cells outside the header's columns
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from openpyxl import load_workbook
from openpyxl.worksheet.hyperlink import Hyperlink

_GENERAL = "General"  # openpyxl's number format of a cell without one


@dataclass(frozen=True, slots=True)
class SheetCell:
    """One cell with text or a hyperlink.

    Attributes
    ----------
    text : str
        Cell value stripped; a non-string value as `str(value)`; empty for a cell that only carries a hyperlink.
    target : str | None
        Hyperlink target exactly as stored, followed by `#<location>` when the link also stores a location
        within the target (such as a PDF page `page=3`); an internal link without target gives `#<location>`
        (such as `#Sheet!A1`); None without hyperlink.
    number_format : str | None
        The cell's number format as stored (such as `"EUR "#,##0`), None for `General`; the text does not apply it.

    """

    text: str
    target: str | None
    number_format: str | None = None


@dataclass(frozen=True, slots=True)
class SheetRow:
    """One row below the header.

    Attributes
    ----------
    row : int
        1-based row number in the sheet.
    cells : Mapping[str, SheetCell]
        Cells with text or a hyperlink by header name.

    """

    row: int
    cells: Mapping[str, SheetCell]


def _text(value: object) -> str:
    """Return the stripped text of a cell value, empty for None."""
    return "" if value is None else str(value).strip()


def _target(link: Hyperlink | None) -> str | None:
    """Return the stored target of a hyperlink with `#<location>` appended when it has one, None without either."""
    if link is None:
        return None
    target = (link.target or "") + (f"#{link.location}" if link.location else "")
    return target or None


def read_sheet(path: Path, sheet: str, header: Sequence[str]) -> list[SheetRow]:
    """Read the rows of one sheet below its header row.

    Parameters
    ----------
    path : Path
        Workbook file.
    sheet : str
        Sheet name.
    header : Sequence[str]
        Header names in column order; the header row is the first row whose non-empty values equal them.

    Returns
    -------
    list[SheetRow]
        Every later row with at least one cell with text or a hyperlink in the header's columns, in sheet order.

    Raises
    ------
    ValueError
        If the sheet is unknown, the header is not found or a header name occurs twice.

    """
    names = list(header)
    if len(set(names)) != len(names):
        msg = f"{path}: header of sheet {sheet!r} names a column twice"
        raise ValueError(msg)
    book = load_workbook(path)
    if sheet not in book.sheetnames:
        msg = f"{path}: no sheet {sheet!r} (sheets: {book.sheetnames})"
        raise ValueError(msg)
    columns: dict[int, str] | None = None
    rows: list[SheetRow] = []
    for number, cells in enumerate(book[sheet].iter_rows(min_row=1, min_col=1), 1):
        if columns is None:
            filled = [(index, _text(cell.value)) for index, cell in enumerate(cells) if _text(cell.value)]
            if [text for _, text in filled] == names:
                columns = dict(filled)
            continue
        found = {
            columns[index]: SheetCell(_text(cell.value), _target(cell.hyperlink), None if cell.number_format == _GENERAL else cell.number_format)
            for index, cell in enumerate(cells)
            if index in columns
        }
        kept = {name: content for name, content in found.items() if content.text or content.target is not None}
        if kept:
            rows.append(SheetRow(number, MappingProxyType(kept)))
    if columns is None:
        msg = f"{path}: header {names} not found in sheet {sheet!r}"
        raise ValueError(msg)
    return rows
