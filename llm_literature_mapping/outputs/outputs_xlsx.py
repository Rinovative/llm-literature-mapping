"""Workbook output of a literature project: overview, implementations and three views of the method tree (docs/PLAN.md section 4.6).

Responsibilities:
  - Project the records of a loaded project onto six sheets: overview (a row per work), implementations (a row per
    implementation), method tree and approach comparison (a row per building-block assignment), research questions and
    original physics (a row per implementation)
  - Mark every statement whose item the review has not checked against the current PDF (`outputs_checks.checked`, D2):
    italic grey text; the next column shows the word for checked or else the locator's status word; a legend row at the
    top of each sheet explains it
  - Mark the overview title of every work whose bibliography is not checked (all four bibliographic fields,
    `outputs_checks.bibliography_state`) the same way, write the agent's word after a title verified by agent on its
    page images and leave one evidenced by code plain, and explain the three states in the legend
  - Show in the overview's classification column whether the work's classification bundle is checked (the checked word)
    or not (`outputs_checks.CLASSIFICATION_LABELS`, marked), a status cell apart from the tier, cluster and method values
  - Compute the current binding of each work's PDF from the page-text cache (`outputs_checks.current_bindings`)
  - Serialise the workbook in memory, publish it with `common.files.write_new_bytes` and report the rows per sheet, the
    number of marked cells and why each unchecked bibliography and classification is not checked; the destination is
    written into its folder's real path, under the lock and through the write slot (`common.locks.SLOT`) of the project
    that path lies in, and any entry there, a symbolic link included, refuses before anything is staged; a cache or a
    process temporary folder (openpyxl's scratch) inside a project refuses first

Design principles:
  - The workbook is a pure function of the project and the current bindings of its PDFs (marks, status words and counts
    change with a PDF or its page texts): document times are fixed, widths come from one table and no formula or
    error value is written (every text is a string, also one that starts with `=` or reads `#N/A`)
  - Texts and link targets lose the characters XML 1.0 cannot hold (control characters other than tab and line breaks,
    surrogates, U+FFFE and U+FFFF); a text longer than an Excel cell holds (32,767 UTF-16 code units) refuses the build
    instead of being cut, and the error names the sheet, the cell and the work or implementation of its row
  - Headers, sheet names, status words and group labels come from one table per project language
  - Rows follow the file order of works, implementations and taxonomy, so the same project gives the same sheets

This module does NOT:
  - Show alternatives, issues or relations, verify quotes, overwrite an existing file or create the output folder

Notes:
  The D2 marker by the item path whose check decides: `how` and `transfer` by `implementations[<legacy_id>]`; the
  overview counts the claims (`claims.<name>`), the scope (`matrix.scope`) and every `how` and `transfer` whose item is
  not checked.

"""

import contextlib
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, cast
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from openpyxl.writer.excel import ExcelWriter

from llm_literature_mapping import common
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import outputs_checks as checks

if TYPE_CHECKING:
    from openpyxl.cell.cell import Cell

_FIXED_TIME = datetime(2000, 1, 1)  # noqa: DTZ001 - a fixed document time, not a clock reading
_HELD = "another writer of the project runs"
_MAX_TEXT = 32_767  # UTF-16 code units in an Excel cell; openpyxl would cut a longer text without notice
_NOT_XML = re.compile(r"[^\t\n\r\x20-\U0000D7FF\U0000E000-\U0000FFFD\U00010000-\U0010FFFF]")  # a character outside XML 1.0
_MARK = Font(italic=True, color="808080")
_HEADER = Font(bold=True)
_LINK = Font(color="0563C1", underline="single")
_FIRST_ROW = 3  # the legend takes row 1 and the header row 2
_DEFAULT_WIDTH = 20.0
_SHEETS = ("overview", "implementations", "tree", "comparison", "questions", "physics")
_COLUMNS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "overview": (
            *("key", "label", "title", "year", "tier", "cluster", "method", "doi", "pdf"),
            *("code", "weights", "implementations", "unchecked", "classification"),
        ),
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
            "physics",
            "place",
            "page",
        ),
        "tree": ("question", "group", "block", "work", "implementation", "how", "how_status"),
        "comparison": ("block", "work", "implementation", "task", "how", "how_status", "transfer", "transfer_status", "physics", "transfer_physics"),
        "questions": ("question", "question_text", "work", "implementation", "block", "how", "how_status"),
        "physics": ("tag", "work", "implementation", "place", "how", "how_status"),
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
        "task": 30,
        "blocks": 34,
        "physics": 30,
        "tag": 30,
        "pdf": 30,
    },
)
# Texts as (German, English) pairs: sheet names, column headers and status words.
_SHEET_NAMES: Mapping[str, tuple[str, str]] = MappingProxyType(
    {
        "overview": ("Übersicht", "Overview"),
        "implementations": ("Umsetzungen", "Implementations"),
        "tree": ("Methodenbaum", "Method tree"),
        "comparison": ("Ansatzvergleich", "Approach comparison"),
        "questions": ("Forschungsfragen", "Research questions"),
        "physics": ("Originalphysik", "Original physics"),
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
        "classification": ("Einordnung", "Classification"),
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
        "physics": ("Physik", "Physics"),
        "transfer_physics": ("Physik im Transfer", "Transfer physics"),
        "place": ("Ort", "Place"),
        "page": ("Seite", "Page"),
        "question": ("Frage", "Question"),
        "question_text": ("Fragetext", "Question text"),
        "group": ("Gruppe", "Group"),
        "block": ("Baustein", "Block"),
        "work": ("Werk", "Work"),
        "implementation": ("Umsetzung", "Implementation"),
        "task": ("Aufgabe", "Task"),
        "tag": ("Physik-Tag", "Physics tag"),
    },
)
_STATUS_WORDS: Mapping[str, tuple[str, str]] = MappingProxyType(
    {
        "verified": ("verifiziert", "verified"),
        "verified_normalized": ("verifiziert (normalisiert)", "verified (normalized)"),
        "needs_review": ("zu prüfen", "needs review"),
        "unverified": ("ungeprüft", "unverified"),
        "no_text": ("kein Text", "no text"),
    },
)
_CHECKED = ("geprüft", "checked")  # status word of a statement whose item is checked
_AGENT = (checks.AGENT_MARKERS["de"], checks.AGENT_MARKERS["en"])  # after a title whose bibliography is verified by agent
_LEGEND = (
    "Kursiv grau: Aussage von der Prüfung nicht gegen das aktuelle PDF geprüft; ihr Status steht in der Spalte daneben. "
    "Ein kursiv grauer Titel: Bibliographie (Titel, Autoren, Jahr, Zitierlabel) nicht gegen das aktuelle PDF geprüft; "
    f"ein Titel mit{_AGENT[0]}: vom Agenten auf den Bildern der Titelseite des aktuellen PDF geprüft. "
    f"{checks.CLASSIFICATION_LABELS['de']}: Stufe, Cluster, Gebiet, Beitragsart und Methode nicht gegen das aktuelle PDF geprüft.",
    "Italic grey: statement not checked by the review against the current PDF; its status is in the column next to it. "
    "An italic grey title: bibliography (title, authors, year, citation label) not checked against the current PDF; a "
    f"title with{_AGENT[1]}: verified by agent on the title-page images of the current PDF. "
    f"{checks.CLASSIFICATION_LABELS['en']}: tier, cluster, area, contribution type and method not checked against the current PDF.",
)
_OTHER = ("(andere)", "(other)")  # group of the questions that name no guiding question
_NONE = ("(keine)", "(none)")  # question of the method groups that serve no guiding question
_NO_GROUP = ("(keine Gruppe)", "(no group)")  # group of the assignments whose block is in no method group


@dataclass(frozen=True, slots=True)
class _Words:
    """The texts of one project language."""

    sheets: Mapping[str, str]
    headers: Mapping[str, str]
    statuses: Mapping[str, str]
    checked: str
    agent: str
    unclassified: str
    legend: str
    other: str
    none: str
    no_group: str


def _words(language: str) -> _Words:
    index = 0 if language == "de" else 1
    return _Words(
        {key: pair[index] for key, pair in _SHEET_NAMES.items()},
        {key: pair[index] for key, pair in _HEADERS.items()},
        {key: pair[index] for key, pair in _STATUS_WORDS.items()},
        _CHECKED[index],
        _AGENT[index],
        checks.CLASSIFICATION_LABELS[language if language == "de" else "en"],
        _LEGEND[index],
        _OTHER[index],
        _NONE[index],
        _NO_GROUP[index],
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
    """Result of a build: rows per sheet name, marked cells (statements and titles), the unchecked bibliographies and classifications by key.

    `unchecked_bibliographies` and `unchecked_classifications` name why each is not checked
    (`outputs_checks.bibliography_problems`, `outputs_checks.unchecked_classifications`).
    """

    rows: Mapping[str, int]
    marked_cells: int
    unchecked_bibliographies: Mapping[str, str]
    unchecked_classifications: Mapping[str, str]


def _origin(work: schema.Work, implementation: schema.Implementation | None = None) -> str:
    """Return the work, and the implementation, of a row as an error names them."""
    return f"work {work.key}" + (f", implementation {implementation.legacy_id}" if implementation else "")


def _urls(links: list[schema.Link]) -> _Link | None:
    """Return every URL of the links, joined with "; " and linked to the first, or None without links."""
    return _Link("; ".join(link.url for link in links), links[0].url) if links else None


class _View:
    """The row projections of one project with the current bindings of its PDFs."""

    def __init__(self, project: store.Project, bindings: Mapping[str, schema.EvidenceBinding]) -> None:
        self.project, self.bindings = project, bindings
        self.words = _words(project.settings.language)
        taxonomy = project.taxonomy
        self._blocks = {block.id: block.name for block in taxonomy.building_blocks}
        self._physics = {entry.code: entry.label for entry in taxonomy.physics}
        self._clusters = {cluster.key: cluster.label for cluster in taxonomy.topic_clusters}
        self._tiers = {tier.key: tier.label for tier in project.settings.tiers}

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

    def checked(self, work: schema.Work, path: str) -> bool:
        """Return whether the work's item at the path is checked against the current PDF."""
        return checks.checked(self.bindings, work, path)

    def title(self, work: schema.Work) -> _Cell:
        """Return the overview title by its bibliography's state: plain by code, with the agent's word by agent, else marked."""
        state = checks.bibliography_state(self.bindings, work)
        title = work.metadata.title
        return title if state == "code" else title + self.words.agent if state else _Marked(title)

    def statement(self, statement: schema.Statement | None, work: schema.Work, implementation: schema.Implementation) -> list[_Cell]:
        """Return the statement cell of an implementation, marked unless the implementation is checked, and its status word."""
        if statement is None:
            return [None, None]
        if self.checked(work, f"implementations[{implementation.legacy_id}]"):
            return [statement.text, self.words.checked]
        return [_Marked(statement.text), self.words.statuses[statement.locator.status]]

    def blocks(self, implementation: schema.Implementation) -> str:
        blocks = dict.fromkeys(item.block for item in implementation.assignments)  # a block assigned for two tasks shows once
        return "; ".join(self._blocks.get(block, block) for block in blocks)

    def physics(self, codes: list[str]) -> str:
        return "; ".join(self._physics.get(code, code) for code in codes)

    def overview(self) -> list[_Row]:
        rows: list[_Row] = []
        for key, work in self.project.works.items():
            metadata, classification, links = work.metadata, work.classification, work.links
            claims = ((f"claims.{name}", getattr(work.claims, name)) for name in type(work.claims).model_fields)
            shown = [("matrix.scope", work.matrix.scope), *claims]
            for implementation in work.implementations:
                shown += [(f"implementations[{implementation.legacy_id}]", item) for item in (implementation.how, implementation.transfer)]
            doi = metadata.doi
            rows.append(
                (
                    _origin(work),
                    [
                        key,
                        metadata.citation_label,
                        self.title(work),
                        metadata.year,
                        self._tiers.get(classification.tier, classification.tier) if classification.tier else None,
                        self._clusters.get(classification.cluster, classification.cluster) if classification.cluster else None,
                        classification.method,
                        _Link(doi, doi if doi.startswith("http") else f"https://doi.org/{doi}") if doi else None,
                        _Link(metadata.pdf.name, f"../pdfs/{metadata.pdf.name}") if metadata.pdf else None,
                        _urls(links.code),
                        _urls(links.weights),
                        len(work.implementations),
                        sum(1 for path, item in shown if item is not None and not self.checked(work, path)),
                        self.words.checked if self.checked(work, "classification") else _Marked(self.words.unclassified),
                    ],
                ),
            )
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
                    self.physics(implementation.physics),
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
        by_block = self.assignments()
        return [
            (
                _origin(work, implementation),
                [
                    block.name,
                    work.metadata.citation_label,
                    implementation.name,
                    assignment.task,
                    *self.statement(implementation.how, work, implementation),
                    *self.statement(implementation.transfer, work, implementation),
                    self.physics(implementation.physics),
                    self.physics(implementation.transfer_physics),
                ],
            )
            for block in self.project.taxonomy.building_blocks
            for work, implementation, assignment in by_block.get(block.id, [])
        ]

    def questions(self) -> list[_Row]:
        """Return a row per implementation under the guiding question its `question` equals, then those that equal none.

        Guiding questions that share a name give one group, at the place of the first of them.
        """
        names = list(dict.fromkeys(question.name for question in self.project.taxonomy.guiding_questions))
        rows: list[_Row] = []
        for name in [*names, None]:
            for work, implementation in self.implementations():
                text = implementation.question
                if text == name or (name is None and text.strip() and text not in names):
                    rows.append(
                        (
                            _origin(work, implementation),
                            [
                                name or self.words.other,
                                None if name else text,
                                work.metadata.citation_label,
                                implementation.name,
                                self.blocks(implementation),
                                *self.statement(implementation.how, work, implementation),
                            ],
                        ),
                    )
        return rows

    def physics_rows(self) -> list[_Row]:
        return [
            (
                _origin(work, implementation),
                [
                    self.physics(implementation.physics),
                    work.metadata.citation_label,
                    implementation.name,
                    implementation.how.locator.place,
                    *self.statement(implementation.how, work, implementation),
                ],
            )
            for work, implementation in self.implementations()
            if implementation.physics
        ]


def _text(value: str) -> str:
    """Return the text without the characters XML 1.0 cannot hold; every cell text and link target passes here."""
    return _NOT_XML.sub("", value)


def _fill(sheet: Worksheet, columns: tuple[str, ...], rows: list[_Row], words: _Words) -> int:
    """Write the legend, header and rows, style links and marked cells, and return the number of marked cells.

    Raises
    ------
    ValueError
        If a text is longer than an Excel cell holds; the message names the sheet, the cell and the row's work or implementation.

    """
    sheet.cell(1, 1, _text(words.legend)).font = _MARK
    for index, column in enumerate(columns, start=1):
        sheet.cell(2, index, words.headers[column]).font = _HEADER
        sheet.column_dimensions[get_column_letter(index)].width = _WIDTHS.get(column, _DEFAULT_WIDTH)
    marked = 0
    for number, (origin, row) in enumerate(rows, start=_FIRST_ROW):
        for index, value in enumerate(row, start=1):
            cell = cast("Cell", sheet.cell(number, index))  # a fresh sheet has no merged cells
            shown = value.text if isinstance(value, _Link | _Marked) else value
            if isinstance(shown, str) and (size := len(_text(shown).encode("utf-16-le")) // 2) > _MAX_TEXT:
                msg = f"sheet {sheet.title!r}, cell {cell.coordinate} ({origin}): {size} UTF-16 code units exceed the {_MAX_TEXT} of an Excel cell"
                raise ValueError(msg)
            match value:
                case None:
                    continue
                case _Link(text, target):
                    cell.value, cell.hyperlink, cell.font = _text(text), _text(target), _LINK
                case _Marked(text):
                    cell.value, cell.font = _text(text), _MARK
                    marked += 1
                case _:
                    cell.value = _text(value) if isinstance(value, str) else value
            if isinstance(cell.value, str):  # a text that starts with "=" or reads "#N/A" stays a string, no formula or error value
                cell.data_type = "s"
    sheet.freeze_panes = f"A{_FIRST_ROW}"
    return marked


def _serialize(workbook: Workbook) -> bytes:
    """Return the workbook as xlsx bytes; `Workbook.save` would stamp the modified time with the clock, so the writer runs directly."""
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED, allowZip64=True) as archive:
        ExcelWriter(workbook, archive).save()
    return buffer.getvalue()


def build_xlsx(project: Path, out: Path, cache: Path) -> XlsxSummary:
    """Build the workbook of a project folder and write it to a new file.

    Parameters
    ----------
    project : Path
        Project folder, as `load_project` reads it.
    out : Path
        New workbook; its folder must exist (by convention `<project>/outputs/`, so a PDF link `../pdfs/<name>` reaches the PDFs).
        It is written into its folder's real path (`common.locks.resolve_new`); when that lies in a project folder, the
        build holds that project's lock (`common.locks.hold_project`, on a local file system) from the load through the
        publication, which goes through the project's write slot.
    cache : Path
        Existing page-text cache folder outside every project, from which the current binding of each work's PDF is computed.

    Returns
    -------
    XlsxSummary
        Data rows per sheet, the number of cells marked as not checked and the reasons of the unchecked bibliographies
        and classifications.

    Raises
    ------
    ValueError
        If the project folder is invalid, or a text is longer than an Excel cell holds (the message names the sheet, the cell
        and the work or implementation of its row).
    FileExistsError
        If an entry exists at `out`, a symbolic link (dangling or not) included, before anything is read or staged.
    FileNotFoundError
        If the cache folder does not exist.
    common.locks.LockError
        If the cache or the process's temporary folder, where openpyxl stages each sheet, lies inside a project folder
        (checked first, before any lock or read), or the destination's project is locked by another writer, holds a
        pending review apply or lies on no local file system.

    """
    common.locks.require_outside(cache)
    common.locks.temporary_folder()
    target, owner = common.locks.resolve_new(out)  # the real folder written into and its project; any entry at `out` refuses
    if owner is not None:
        common.locks.require_local(owner)
    with common.locks.hold_project(owner, _HELD) if owner is not None else contextlib.nullcontext():  # from the load to the publication
        loaded = store.load_project(project)
        bindings, unbound = checks.current_bindings(project, loaded, cache)
        view = _View(loaded, bindings)
        words = view.words
        sheets = {
            "overview": view.overview(),
            "implementations": view.implementation_rows(),
            "tree": view.tree(),
            "comparison": view.comparison(),
            "questions": view.questions(),
            "physics": view.physics_rows(),
        }
        workbook = Workbook()
        if workbook.active is not None:
            workbook.remove(workbook.active)
        workbook.properties.created = workbook.properties.modified = _FIXED_TIME
        marked = 0
        for name in _SHEETS:
            marked += _fill(workbook.create_sheet(words.sheets[name]), _COLUMNS[name], sheets[name], words)
        common.files.write_new_bytes(target, _serialize(workbook), temporary=None if owner is None else owner / common.locks.SLOT)
    rows = MappingProxyType({words.sheets[name]: len(sheets[name]) for name in _SHEETS})
    return XlsxSummary(
        rows, marked, checks.bibliography_problems(bindings, unbound, loaded), checks.unchecked_classifications(bindings, unbound, loaded)
    )
