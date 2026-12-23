"""Workbook output of a literature project: overview, implementations and three views of the method tree (REFERENCE.md section 6).

Responsibilities:
  - Project the records of the shown works (`outputs_checks.shown_project`, no excluded work) onto up to six sheets:
    overview (a row per work), implementations (a row per implementation), method tree and approach comparison (a row
    per building-block assignment, the comparison with the name of its guiding question), research questions and the
    project's aspects (a row per implementation with aspects, titled by `aspects_label`); every sheet but the overview
    that has no rows is left out, and a project without aspect codes gets no aspect columns
  - Give the overview the key, then the project's `presentation.xlsx_columns` in their order (citation, year, tier only
    for a project with tiers, cluster as its section's text (`project_sorting.Section.text`), method, area,
    contribution and the mechanism, the first sentence of the description as on the slides, `outputs_slides.mechanism`),
    then title, DOI, PDF (linked to its percent-encoded path below `pdfs/`, the name alone without a filed file), code,
    weights, implementations and unchecked statements
  - Style the sheets light (Excel's look) or dark (`_DARK`: a dark fill with light text on the legend row, the header
    and every row cell, links and markings in colours that read on it)
  - Mark every statement whose item is not `verified` (`outputs_checks.item_status`): italic grey text; the next
    column shows the status word of `outputs_checks.STATUS_LABELS`; a legend row at the top of each sheet explains it
  - Mark the overview title of every work whose bibliography was not found in OpenAlex or Crossref
    (`outputs_checks.bibliography_found`) the same way, followed by the label of `outputs_checks.BIBLIOGRAPHY_LABELS`
  - Serialise the workbook in memory and return its bytes with the rows per sheet, the number of marked cells, the
    counts of the `unverified` and `missing` items behind the workbook's statements and the works not found; a process
    temporary folder (openpyxl's scratch) inside a project refuses first

Design principles:
  - The workbook's bytes are a pure function of the project: document times and zip member times are fixed
    (`common.files.fix_zip_times`), widths come from one table and no formula or error value is written (every text is
    a string, also one that starts with `=` or reads `#N/A`)
  - Texts and link targets lose the characters XML 1.0 cannot hold (control characters other than tab and line breaks,
    surrogates, U+FFFE and U+FFFF); a text longer than an Excel cell holds (32,767 UTF-16 code units) refuses the build
    instead of being cut, and the error names the sheet, the cell and the work or implementation of its row
  - Headers, sheet names, status words and group labels come from one table per project language; the aspects' name
    (`aspects_label`, else «Aspekte» or «Aspects») fills the `{name}` of their texts
  - The overview's rows follow the sorting's one order, the deck's (`project_sorting.works_by_section`: the sections in
    order, then the works without cluster; inside a group by tier order, citation label and key); the other sheets'
    rows follow the file order of works, implementations and taxonomy; so the same project gives the same sheets

This module does NOT:
  - Show alternatives, issues or relations, verify quotes, load the project, take its lock or write a file
    (`outputs_build` does)

Notes:
  The marker by the item path whose status decides: `how` and `transfer` by `implementations[<legacy_id>]`; the
  overview counts the claims (`claims.<name>`), the scope (`matrix.scope`) and every `how` and `transfer` whose item is
  not `verified`; the build summary counts each of these items once (an implementation's `how` and `transfer` as one),
  not the other evidence items of the graph projection (matrix cells, relations, application evidence, the items of
  resources) that `status` and the page count.

"""

import re
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from types import MappingProxyType
from typing import TYPE_CHECKING, cast
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from openpyxl.writer.excel import ExcelWriter

from literature_evidence_map import common
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_sorting as sorting
from literature_evidence_map.project import project_store as store

from . import outputs_checks as checks
from . import outputs_slides as slides

if TYPE_CHECKING:
    from openpyxl.cell.cell import Cell

_FIXED_TIME = datetime(2000, 1, 1)  # noqa: DTZ001 - a fixed document time, not a clock reading
_MAX_TEXT = 32_767  # UTF-16 code units in an Excel cell; openpyxl would cut a longer text without notice
_NOT_XML = re.compile(r"[^\t\n\r\x20-\U0000D7FF\U0000E000-\U0000FFFD\U00010000-\U0010FFFF]")  # a character outside XML 1.0
_FIRST_ROW = 3  # the legend takes row 1 and the header row 2
_DEFAULT_WIDTH = 20.0
_SHEETS = ("overview", "implementations", "tree", "comparison", "questions", "aspects")
_ASPECT_COLUMNS = ("aspects", "transfer_aspects")  # left out when the project has no aspect codes
_ASPECTS = ("Aspekte", "Aspects")  # the project's name for its aspects when it sets no `aspects_label`
_OVERVIEW_TAIL = ("title", "doi", "pdf", "code", "weights", "implementations", "unchecked")  # after the key and the chosen columns
_COLUMNS: Mapping[str, tuple[str, ...]] = MappingProxyType(  # the sheets but the overview (`_View.overview_columns`)
    {
        "implementations": (
            "key",
            "label",
            "impl_id",
            "name",
            "blocks",
            "how",
            "how_status",
            "transfer",
            "transfer_status",
            "aspects",
            "place",
            "page",
        ),
        "tree": ("question", "group", "block", "work", "implementation", "how", "how_status"),
        "comparison": (
            "block",
            "work",
            "implementation",
            "question",
            "how",
            "how_status",
            "transfer",
            "transfer_status",
            "aspects",
            "transfer_aspects",
        ),
        "questions": ("question", "question_text", "work", "implementation", "block", "how", "how_status"),
        "aspects": ("tag", "work", "implementation", "place", "how", "how_status"),
    },
)
_WIDTHS: Mapping[str, float] = MappingProxyType(
    {
        "key": 34,
        "title": 50,
        "question": 34,
        "question_text": 34,
        "how": 60,
        "transfer": 60,
        "blocks": 34,
        "aspects": 30,
        "tag": 30,
        "pdf": 30,
        "mechanism": 60,
    },
)
# Texts as (German, English) pairs: sheet names and column headers; `{name}` is the project's name for its aspects.
_SHEET_NAMES: Mapping[str, tuple[str, str]] = MappingProxyType(
    {
        "overview": ("Übersicht", "Overview"),
        "implementations": ("Umsetzungen", "Implementations"),
        "tree": ("Methodenbaum", "Method tree"),
        "comparison": ("Ansatzvergleich", "Approach comparison"),
        "questions": ("Forschungsfragen", "Research questions"),
        "aspects": ("{name}", "{name}"),
    },
)
_HEADERS: Mapping[str, tuple[str, str]] = MappingProxyType(
    {
        "key": ("Schlüssel", "Key"),
        "label": ("Zitierlabel", "Citation label"),
        "title": ("Titel", "Title"),
        "year": ("Jahr", "Year"),
        "tier": ("Stufe", "Tier"),
        "cluster": ("Cluster", "Cluster"),
        "method": ("Methode", "Method"),
        "area": ("Bereich", "Area"),
        "contribution": ("Beitragsart", "Contribution"),
        "mechanism": ("Mechanismus", "Mechanism"),
        "doi": ("DOI", "DOI"),
        "pdf": ("PDF", "PDF"),
        "code": ("Code", "Code"),
        "weights": ("Gewichte", "Weights"),
        "implementations": ("Umsetzungen", "Implementations"),
        "unchecked": ("Ungeprüfte Aussagen", "Unchecked statements"),
        "impl_id": ("Umsetzungs-ID", "Implementation id"),
        "name": ("Name", "Name"),
        "blocks": ("Bausteine", "Building blocks"),
        "how": ("Wie", "How"),
        "how_status": ("Status Wie", "How status"),
        "transfer": ("Transfer", "Transfer"),
        "transfer_status": ("Status Transfer", "Transfer status"),
        "aspects": ("{name}", "{name}"),
        "transfer_aspects": ("{name} im Transfer", "{name} in transfer"),
        "place": ("Ort", "Place"),
        "page": ("Seite", "Page"),
        "question": ("Frage", "Question"),
        "question_text": ("Fragetext", "Question text"),
        "group": ("Gruppe", "Group"),
        "block": ("Baustein", "Block"),
        "work": ("Werk", "Work"),
        "implementation": ("Umsetzung", "Implementation"),
        "tag": ("{name}-Tag", "{name} tag"),
    },
)
_LEGEND = (
    "Kursiv grau: Aussage, deren Zitat nicht wörtlich im PDF-Text bestätigt ist (ungeprüft) oder fehlt; ihr Status steht "
    f"in der Spalte daneben. Ein kursiv grauer Titel: Bibliographie {checks.BIBLIOGRAPHY_LABELS['de']}.",
    "Italic grey: statement whose quote is not confirmed verbatim in the PDF text (unverified) or is missing; its status is "
    f"in the column next to it. An italic grey title: bibliography {checks.BIBLIOGRAPHY_LABELS['en']}.",
)
_OTHER = ("(andere)", "(other)")  # group of the implementations without a guiding question, by text or assignment
_NONE = ("(keine)", "(none)")  # question of the method groups that serve no guiding question
_NO_GROUP = ("(keine Gruppe)", "(no group)")  # group of the assignments whose block is in no method group


@dataclass(frozen=True, slots=True)
class _Words:
    """The texts of one project language."""

    sheets: Mapping[str, str]
    headers: Mapping[str, str]
    statuses: Mapping[checks.Status, str]
    not_found: str
    legend: str
    other: str
    none: str
    no_group: str


def _words(language: str, aspects: str | None) -> _Words:
    index, code = (0, "de") if language == "de" else (1, "en")
    name = aspects or _ASPECTS[index]
    return _Words(
        {key: pair[index].format(name=name) for key, pair in _SHEET_NAMES.items()},
        {key: pair[index].format(name=name) for key, pair in _HEADERS.items()},
        checks.STATUS_LABELS[code],
        checks.BIBLIOGRAPHY_LABELS[code],
        _LEGEND[index],
        _OTHER[index],
        _NONE[index],
        _NO_GROUP[index],
    )


@dataclass(frozen=True, slots=True)
class _Look:
    """The cell styles of a theme: plain text (None: Excel's default), marked text, header, link and the fill of every table cell."""

    plain: Font | None
    mark: Font
    header: Font
    link: Font
    fill: PatternFill | None


_LIGHT = _Look(None, Font(italic=True, color="808080"), Font(bold=True), Font(color="0563C1", underline="single"), None)
_DARK = _Look(
    Font(color="F2F2F2"),
    Font(italic=True, color="A6A6A6"),
    Font(bold=True, color="FFFFFF"),
    Font(color="6CB4FF", underline="single"),
    PatternFill("solid", fgColor="262626"),
)


@dataclass(frozen=True, slots=True)
class _Link:
    text: str
    target: str


@dataclass(frozen=True, slots=True)
class _Marked:
    text: str


type _Cell = str | int | None | _Link | _Marked
type _Row = tuple[str, list[_Cell]]  # the work or implementation the row shows, as an error names it, and the cells
type _Assignments = list[tuple[schema.Work, schema.Implementation, schema.Assignment]]


@dataclass(frozen=True, slots=True)
class XlsxSummary:
    """Result of a build: rows per sheet name, marked cells (statements and titles), status counts and the works not found.

    `unverified` and `missing` count the items behind the workbook's statements, each once (module notes), not every
    evidence item of the project; `not_found` holds the keys of the works whose bibliography was not found in OpenAlex
    or Crossref, in project order.
    """

    rows: Mapping[str, int]
    marked_cells: int
    unverified: int
    missing: int
    not_found: tuple[str, ...]


def _origin(work: schema.Work, implementation: schema.Implementation | None = None) -> str:
    """Return the work, and the implementation, of a row as an error names them."""
    return f"work {work.key}" + (f", implementation {implementation.legacy_id}" if implementation else "")


def _urls(links: list[schema.Link]) -> _Link | None:
    """Return every URL of the links, joined with "; " and linked to the first, or None without links."""
    return _Link("; ".join(link.url for link in links), links[0].url) if links else None


class _View:
    """The row projections of one project."""

    def __init__(self, project: store.Project, pdf_paths: Mapping[str, str]) -> None:
        self.project, self.pdf_paths = project, pdf_paths
        self.words = _words(project.settings.language, project.settings.aspects_label)
        taxonomy = project.taxonomy
        self._blocks = {block.id: block.name for block in taxonomy.building_blocks}
        self._aspects = {entry.code: entry.label for entry in taxonomy.aspects}
        self.coded = bool(self._aspects)  # whether the project has aspect codes: else no implementation holds an aspect (the store refuses it)
        self._clusters = {section.key: section.text for section in sorting.sections(taxonomy)}
        self._tiers = {tier.key: tier.label for tier in project.settings.tiers}

    def pdf(self, pdf: schema.PdfFile | None) -> _Cell:
        """Return the PDF cell: its name linked to `../pdfs/<path below pdfs/>` (percent-encoded, `/` kept), the name alone without a filed file."""
        if pdf is None:
            return None
        path = self.pdf_paths.get(pdf.name)
        return pdf.name if path is None else _Link(pdf.name, f"../{common.paths.PDFS.as_posix()}/{quote(path, safe='/')}")

    def implementations(self) -> Iterator[tuple[schema.Work, schema.Implementation]]:
        """Yield every implementation with its work, in file order."""
        for work in self.project.works.values():
            for implementation in work.implementations:
                yield work, implementation

    def assignments(self) -> dict[str, _Assignments]:
        """Return the assignments by building-block id, in file order."""
        by_block: dict[str, _Assignments] = {}
        for work, implementation in self.implementations():
            for assignment in implementation.assignments:
                by_block.setdefault(assignment.block, []).append((work, implementation, assignment))
        return by_block

    def title(self, work: schema.Work) -> _Cell:
        """Return the overview title: plain when its bibliography was found, else marked and followed by the label."""
        title = work.metadata.title
        return title if checks.bibliography_found(work) else _Marked(f"{title} [{self.words.not_found}]")

    def statement(self, statement: schema.Statement | None, work: schema.Work, implementation: schema.Implementation) -> list[_Cell]:
        """Return the statement cell of an implementation, marked unless the implementation is `verified`, and its status word."""
        if statement is None:
            return [None, None]
        status = checks.item_status(work, f"implementations[{implementation.legacy_id}]")
        return [statement.text if status == "verified" else _Marked(statement.text), self.words.statuses[status]]

    @staticmethod
    def shown(work: schema.Work) -> list[tuple[str, schema.Statement]]:
        """Return the statement items the overview counts (module notes): scope, claims, every `how` and `transfer`."""
        claims = ((f"claims.{name}", getattr(work.claims, name)) for name in type(work.claims).model_fields)
        shown = [("matrix.scope", work.matrix.scope), *claims]
        for implementation in work.implementations:
            shown += [(f"implementations[{implementation.legacy_id}]", item) for item in (implementation.how, implementation.transfer)]
        return [(path, item) for path, item in shown if item is not None]

    def blocks(self, implementation: schema.Implementation) -> str:
        blocks = dict.fromkeys(item.block for item in implementation.assignments)  # a block assigned for two questions shows once
        return "; ".join(self._blocks.get(block, block) for block in blocks)

    def aspects(self, codes: list[str]) -> str:
        return "; ".join(self._aspects.get(code, code) for code in codes)

    def aspect_cells(self, *lists: list[str]) -> list[_Cell]:
        """Return the cell of each code list, none for a project without aspect codes (its sheets have no aspect columns)."""
        return [self.aspects(codes) for codes in lists] if self.coded else []

    def columns(self, sheet: str) -> tuple[str, ...]:
        """Return the columns of a sheet, the overview's from the project's choice, without the aspect columns when the project has no codes."""
        if sheet == "overview":
            return self.overview_columns()
        return tuple(column for column in _COLUMNS[sheet] if self.coded or column not in _ASPECT_COLUMNS)

    def overview_columns(self) -> tuple[str, ...]:
        """Return the overview columns: the key, the project's `xlsx_columns` (the tier only with tiers), then `_OVERVIEW_TAIL`."""
        settings = self.project.settings
        chosen = ("label" if name == "citation" else name for name in settings.presentation.xlsx_columns if name != "tier" or settings.tiers)
        return ("key", *chosen, *_OVERVIEW_TAIL)

    def overview(self) -> list[_Row]:
        columns, contributions = self.overview_columns(), schema.CONTRIBUTION_LABELS[self.project.settings.language]
        rows: list[_Row] = []
        ordered = [work for _, works in sorting.works_by_section(self.project) for work in works]  # the deck's order
        for work in ordered:
            key, metadata, classification, links = work.key, work.metadata, work.classification, work.links
            doi, contribution = metadata.doi, classification.contribution
            values: dict[str, _Cell] = {
                "key": key,
                "label": metadata.citation_label,
                "title": self.title(work),
                "year": metadata.year,
                "tier": self._tiers.get(classification.tier, classification.tier) if classification.tier else None,
                "cluster": self._clusters.get(classification.cluster, classification.cluster) if classification.cluster else None,
                "method": classification.method,
                "area": classification.area,
                "contribution": contributions[contribution] if contribution else None,
                "mechanism": slides.mechanism(work) or None,
                "doi": _Link(doi, doi if doi.startswith("http") else f"https://doi.org/{doi}") if doi else None,
                "pdf": self.pdf(metadata.pdf),
                "code": _urls(links.code),
                "weights": _urls(links.weights),
                "implementations": len(work.implementations),
                "unchecked": sum(1 for path, _ in self.shown(work) if checks.item_status(work, path) != "verified"),
            }
            rows.append((_origin(work), [values[column] for column in columns]))
        return rows

    def implementation_rows(self) -> list[_Row]:
        return [
            (
                _origin(work, implementation),
                [
                    work.key,
                    work.metadata.citation_label,
                    implementation.legacy_id,
                    implementation.name,
                    self.blocks(implementation),
                    *self.statement(implementation.how, work, implementation),
                    *self.statement(implementation.transfer, work, implementation),
                    *self.aspect_cells(implementation.aspects),
                    implementation.how.locator.place,
                    implementation.how.locator.page,
                ],
            )
            for work, implementation in self.implementations()
        ]

    def tree(self) -> list[_Row]:
        """Return a row per assignment under each guiding question and method group that holds its block, in taxonomy order."""
        taxonomy, by_block = self.project.taxonomy, self.assignments()
        questions = [(question.name, question.id) for question in taxonomy.guiding_questions] + [(self.words.none, None)]
        placed = [
            (question, group.name, block)
            for question, question_id in questions
            for group in taxonomy.method_groups
            if (question_id in group.guides if question_id else not group.guides)
            for block in taxonomy.building_blocks
            if block.id in group.members  # the members only select blocks: their order and repetitions do not count
        ]
        grouped = {block for group in taxonomy.method_groups for block in group.members}
        placed += [(self.words.none, self.words.no_group, block) for block in taxonomy.building_blocks if block.id not in grouped]
        return [
            (
                _origin(work, implementation),
                [
                    question,
                    group,
                    block.name,
                    work.metadata.citation_label,
                    implementation.name,
                    *self.statement(implementation.how, work, implementation),
                ],
            )
            for question, group, block in placed
            for work, implementation, _ in by_block.get(block.id, [])
        ]

    def comparison(self) -> list[_Row]:
        by_block, questions = self.assignments(), {question.id: question.name for question in self.project.taxonomy.guiding_questions}
        return [
            (
                _origin(work, implementation),
                [
                    block.name,
                    work.metadata.citation_label,
                    implementation.name,
                    questions[assignment.question],
                    *self.statement(implementation.how, work, implementation),
                    *self.statement(implementation.transfer, work, implementation),
                    *self.aspect_cells(implementation.aspects, implementation.transfer_aspects),
                ],
            )
            for block in self.project.taxonomy.building_blocks
            for work, implementation, assignment in by_block.get(block.id, [])
        ]

    def questions(self) -> list[_Row]:
        """Return a row per implementation under its guiding question, then those without one that hold a question text.

        Its guiding question is the one whose name its `question` equals, else (the question was reworded) that of its
        first assignment. A text that is not the name of its group shows in the next column. Guiding questions that share
        a name give one group, at the place of the first of them.
        """
        names = {question.id: question.name for question in self.project.taxonomy.guiding_questions}
        known = dict.fromkeys(names.values())
        rows: list[_Row] = []
        for name in [*known, None]:
            for work, implementation in self.implementations():
                text, assigned = implementation.question, implementation.assignments[:1]
                group = text if text in known else next((names[entry.question] for entry in assigned), None)
                if group == name and (group is not None or text.strip()):
                    rows.append(
                        (
                            _origin(work, implementation),
                            [
                                name or self.words.other,
                                text if text != name and text.strip() else None,
                                work.metadata.citation_label,
                                implementation.name,
                                self.blocks(implementation),
                                *self.statement(implementation.how, work, implementation),
                            ],
                        ),
                    )
        return rows

    def aspect_rows(self) -> list[_Row]:
        return [
            (
                _origin(work, implementation),
                [
                    self.aspects(implementation.aspects),
                    work.metadata.citation_label,
                    implementation.name,
                    implementation.how.locator.place,
                    *self.statement(implementation.how, work, implementation),
                ],
            )
            for work, implementation in self.implementations()
            if implementation.aspects
        ]


def _text(value: str) -> str:
    """Return the text without the characters XML 1.0 cannot hold; every cell text and link target passes here."""
    return _NOT_XML.sub("", value)


def _paint(cell: "Cell", look: _Look, font: Font | None) -> None:
    """Set the cell's font (None keeps the default) and the look's fill, if it has one."""
    if font is not None:
        cell.font = font
    if look.fill is not None:
        cell.fill = look.fill


def _fill(sheet: Worksheet, columns: tuple[str, ...], rows: list[_Row], words: _Words, look: _Look) -> int:
    """Write the legend, header and rows in the look, style links and marked cells, and return the number of marked cells.

    Raises
    ------
    ValueError
        If a text is longer than an Excel cell holds; the message names the sheet, the cell and the row's work or implementation.

    """
    _paint(cast("Cell", sheet.cell(1, 1, _text(words.legend))), look, look.mark)
    for index, column in enumerate(columns, start=1):
        header = cast("Cell", sheet.cell(2, index, words.headers[column]))
        header.data_type = "s"  # a header holding the project's name for its aspects stays a string, as the cells below
        _paint(header, look, look.header)
        sheet.column_dimensions[get_column_letter(index)].width = _WIDTHS.get(column, _DEFAULT_WIDTH)
        if look.fill is not None and index > 1:  # the legend row filled across the table, under the legend's overflow
            _paint(cast("Cell", sheet.cell(1, index)), look, None)
    marked = 0
    for number, (origin, row) in enumerate(rows, start=_FIRST_ROW):
        for index, value in enumerate(row, start=1):
            cell = cast("Cell", sheet.cell(number, index))  # a fresh sheet has no merged cells
            shown = value.text if isinstance(value, _Link | _Marked) else value
            if isinstance(shown, str) and (size := len(_text(shown).encode("utf-16-le")) // 2) > _MAX_TEXT:
                msg = f"sheet {sheet.title!r}, cell {cell.coordinate} ({origin}): {size} UTF-16 code units exceed the {_MAX_TEXT} of an Excel cell"
                raise ValueError(msg)
            font = look.plain
            match value:
                case None:
                    pass
                case _Link(text, target):
                    cell.value, cell.hyperlink, font = _text(text), _text(target), look.link
                case _Marked(text):
                    cell.value, font = _text(text), look.mark
                    marked += 1
                case _:
                    cell.value = _text(value) if isinstance(value, str) else value
            _paint(cell, look, font)
            if isinstance(cell.value, str):  # a text that starts with "=" or reads "#N/A" stays a string, no formula or error value
                cell.data_type = "s"
    sheet.freeze_panes = f"A{_FIRST_ROW}"
    return marked


def _serialize(workbook: Workbook) -> bytes:
    """Return the workbook as xlsx bytes with every zip member time fixed (`common.files.fix_zip_times`; the zip writer stamps the clock).

    The writer runs directly: `Workbook.save` would also stamp the document's modified time with the clock.
    """
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED, allowZip64=True) as archive:
        ExcelWriter(workbook, archive).save()
    return common.files.fix_zip_times(buffer.getvalue())


def build_xlsx(project: store.Project, pdf_paths: Mapping[str, str], *, dark: bool) -> tuple[bytes, XlsxSummary]:
    """Build the workbook of a loaded project and return its xlsx bytes with the summary.

    Parameters
    ----------
    project : store.Project
        The loaded project.
    pdf_paths : Mapping[str, str]
        Each filed PDF's path below `pdfs/` by its name (`project_pdfs.pdf_files`); the PDF links
        `../pdfs/<path>`, the path percent-encoded with `/` kept, reach the PDFs from the project's `outputs/`.
    dark : bool
        Whether every table cell gets a dark fill with light text, links and markings; else Excel's look.

    Returns
    -------
    tuple[bytes, XlsxSummary]
        The workbook's bytes; data rows per sheet, the number of marked cells, the counts of the `unverified` and
        `missing` items behind the workbook's statements (`XlsxSummary`) and the works whose bibliography was not found.

    Raises
    ------
    ValueError
        If a text is longer than an Excel cell holds (the message names the sheet, the cell and the work or
        implementation of its row).
    common.locks.LockError
        If the process's temporary folder, where openpyxl stages each sheet, lies inside a project folder (checked
        first, before any sheet is built).

    """
    common.locks.temporary_folder()
    project = checks.shown_project(project)
    view = _View(project, pdf_paths)
    words = view.words
    sheets = {
        "overview": view.overview(),
        "implementations": view.implementation_rows(),
        "tree": view.tree(),
        "comparison": view.comparison(),
        "questions": view.questions(),
        "aspects": view.aspect_rows(),
    }
    built = [name for name in _SHEETS if name == "overview" or sheets[name]]  # the overview always stays, so a workbook has a sheet
    workbook = Workbook()
    if workbook.active is not None:
        workbook.remove(workbook.active)
    workbook.properties.created = workbook.properties.modified = _FIXED_TIME
    marked = 0
    for name in built:
        marked += _fill(workbook.create_sheet(words.sheets[name]), view.columns(name), sheets[name], words, _DARK if dark else _LIGHT)
    rows = MappingProxyType({words.sheets[name]: len(sheets[name]) for name in built})
    works = project.works.values()
    statuses = Counter(checks.item_status(work, path) for work in works for path in dict.fromkeys(path for path, _ in view.shown(work)))
    not_found = tuple(work.key for work in works if not checks.bibliography_found(work))
    return _serialize(workbook), XlsxSummary(rows, marked, statuses["unverified"], statuses["missing"], not_found)
