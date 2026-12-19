"""Merge of the legacy workbook, deck and product catalogue into a project migrated from its legacy page (REFERENCE.md section 10).

Responsibilities:
  - Join implementation-sheet rows to implementations by citation, title and name (or to a work's only implementation)
    and add their texts, physics codes (taxonomy labels plus the configured further labels, a label mapped to no code
    dropped), block assignments, places, tiers and links: as values where the page is empty, as alternatives where
    they differ; a row without implementation content joins its work by citation and title
  - Take the deck's publication-table entry of every work, assigned one to one, as its canonical matrix cells and
    specific column labels; keep the differing page readings, detail-slide codes, specific labels and table titles as
    alternatives, the readings of a detail slide whose citation names several works on each of them
  - Turn every product-catalogue row into an industrial resource with its product, its price (currency from the text or
    the cell's number format), setup statement, the work links its reference names by citation label or short form (a
    short form that fits several works links to one only through the slide citation, which method names can only veto)
    and its links: the datasheet link, then the hyperlinks of the model, price and reference cells
  - Offer the comparisons the migration rules reuse: `collapse` (whitespace) and `link_key` (a work's link targets)
  - List every reading that ends neither in a value nor in an alternative as a migration issue: unassigned deck cells,
    every cell of a heading or unmatched workbook row and of a catalogue row without model, and every cell part of a
    mapped row that its row kind does not consume

Design principles:
  - Nothing is dropped silently: every sheet row is either reported whole in one issue (heading, unmatched or skipped
    row, through `_row_text`) or mapped; for a mapped row, every non-empty part (text, hyperlink target, a number format
    other than `@`) of every cell, under a header that names no role too, is either declared consumed (compared or
    stored, an equal reading included) for the row kind it took or listed in its one `cell-unmapped` issue as
    `<header>: <part> <value>` with the row source
  - The page stays primary except for the matrix cells: a differing reading never replaces a page value, it becomes an
    `Alternative` with its own source, and a value taken over an empty page field leaves the empty page reading as one
  - Texts compare after collapsing whitespace; equal readings, repeated alternatives (same field, value and source) and
    repeated issues are added once; an issue about a row or slide names it, so repeated readings stay distinct
  - A link target on `doi.org`, `dx.doi.org` or `www.doi.org` (with scheme, `//` or neither) whose decoded path is a DOI
    (`10.<registrant>/<suffix>`) compares by that DOI with ASCII letters case-folded, query and fragment ignored; any
    other target compares as written, a workbook link without its fragment, a catalogue link whole; the stored target
    keeps its spelling, among a resource's links that of the first
  - A catalogue short form that fits several works links only through its slide citation: every cited number (`deck_slide`
    or `detail_slide`; the citation follows `,`, `;`, `:` or `(` and closes the whole reference) must be that of one
    candidate, which must also carry every method name (`method`, `method_short` or an implementation name, never a
    keyword or specific term) the reference holds as whole words in a row and any candidate carries; a method name
    never links, it only vetoes; otherwise (no citation, numbers that leave several candidates or none, a vetoing method
    name, any other slide mention, such as `linear slide 67`, `stage, slide 67, with 5 mm travel`, `slide 67 mm` or one
    across a line break) it stays an ambiguity issue
  - Column roles arrive as parameters, so no header of a real file lives here; every new locator is `unverified`
  - Each function returns a new project; every edited record is validated again by its schema model

This module does NOT:
  - Read files, map the page itself, write project folders or verify quotes against PDFs
  - Resolve alternatives by a rule (`migration_rules` does, after every merge)

Notes:
  Sources:
    Workbook and catalogue readings cite `<sheet>/row <n>`, deck readings `slide <printed> (ordinal <n>)` or
    `slide ordinal <n>`; an empty page reading cites the graph source of its own locator, else that of the
    implementation's page `how` locator, for a link list `availability/<legacy id>` (code, weights) or
    `publicationAccess/<legacy id>` (data); a page matrix cell cites `papers/<legacy id>/conservation` (the field path
    names the column).

"""

import re
import string
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any, Literal
from urllib.parse import unquote, urldefrag, urlsplit

from pydantic import JsonValue

from llm_literature_mapping.project import project_ids, project_keys  # concrete modules: `project` is the name of every function's input
from llm_literature_mapping.project import project_schema as schema

from . import migration_deck as deck
from . import migration_records as records
from . import migration_workbook as workbook

_LINK_PAGE = re.compile(r"page=([0-9]+)")  # fragment of a link to a PDF page
_LABEL_SEPARATOR = " · "
_NUMBER = r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?"
_CURRENCY = r"[A-Z]{3}|[€$£]"
_PRICE = re.compile(rf"(?P<before>{_CURRENCY})\s?(?P<amount>{_NUMBER})|(?P<number>{_NUMBER})\s?(?P<after>{_CURRENCY})")
_CURRENCY_CODES: Mapping[str, str] = MappingProxyType({"€": "EUR", "$": "USD", "£": "GBP"})
# First section of a number format: leading `[...]` directives (`[Green]`, `[$-409]`), then a quoted prefix or suffix.
_QUOTED_FORMAT = re.compile(r'(?:\[[^\]]*\])*(?:"(?P<prefix>[^"]*)"[^"]*|[^"]*"(?P<suffix>[^"]*)")')
# Leading short citation of a catalogue reference: `<Family> et al. (<year>)`, `<Family> (<year>)`, `<Family> and|& <Family> (<year>)`.
_REFERENCE = re.compile(r"(?P<family>[^,()\n]+?)(?: et al\.| (?:and|&) [^,()\n]+?)? \((?P<year>[0-9]{4})[a-z]?\)")

_DOI = re.compile(r"10\.[0-9]+(?:\.[0-9]+)*/.+")  # a DOI: `10.<registrant>/<suffix>`, the registrant with optional `.` sub-elements
_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)  # DOIs are case-insensitive in ASCII letters only
_WORD = re.compile(r"[\w+-]+")  # a word of a catalogue reference or method name; `+` and `-` belong to it (`SNE-RoadSeg+`)
# The slide citation of a catalogue reference: `slide` or `slides` after `,`, `;`, `:` or `(` and optional spaces, then numbers
# joined by `,`, `, and` or `and`, only spaces and tabs inside it, closing the whole reference (after at most one `.` or `)` and
# trailing whitespace), as every real reference cites its slide last; so there is at most one, and no line break lies inside it.
_SLIDES = re.compile(
    r"[,;:(][ \t]*\bslides?[ \t]+(?P<numbers>[0-9]+(?:(?:,[ \t]*(?:and[ \t]+)?|[ \t]+and[ \t]+)[0-9]+)*)(?=[.)]?\s*\Z)",
    re.IGNORECASE,
)
_SLIDE_WORD = re.compile(r"\bslides?\b", re.IGNORECASE)  # every mention of a slide, cited or not
_NO_LABELS: Mapping[str, Sequence[str]] = MappingProxyType({})

type _Data = dict[str, Any]  # a record as `model_dump` returns it, edited in place before it is validated again
type _Condition = Literal["linked", "page", "path", "currency"] | None
type _Parts = Mapping[str, _Condition]  # the cell parts (`text`, `target`, `format`) a role consumes, each with its condition
type _Kind = Mapping[str, _Parts]  # the parts a row kind consumes by column role; a role it does not name consumes nothing


@dataclass(frozen=True, slots=True)
class WorkbookColumns:
    """Header text of each role in the implementation sheet."""

    block: str
    work: str
    citation: str
    name: str
    how: str
    physics: str
    transfer: str
    place: str
    pdf: str
    publication: str
    code: str
    data: str
    weights: str
    tier: str


# The cell parts a mapped row consumes (compares or stores), by row kind and column role. A part with a condition counts
# only where it holds: `linked` text with a target (the link's caption), `page` a target whose fragment is `page=N`, `path`
# a target that names a location before its fragment, `currency` the format a plain-number price takes its currency from.
_TEXT: _Parts = MappingProxyType({"text": None})
_LINK: _Parts = MappingProxyType({"text": "linked", "target": None})
_PATH_LINK: _Parts = MappingProxyType({"text": "linked", "target": "path"})
_WORK_ROW: _Kind = MappingProxyType(  # a row without implementation content: it joins its work alone
    {"work": _TEXT, "citation": _TEXT, "tier": _TEXT, "publication": _PATH_LINK, "pdf": _PATH_LINK, "code": _LINK, "weights": _LINK, "data": _LINK}
)
_IMPLEMENTATION_ROW: _Kind = MappingProxyType(
    {**_WORK_ROW, "block": _TEXT, "name": _TEXT, "how": _TEXT, "physics": _TEXT, "transfer": _TEXT, "place": {"text": None, "target": "page"}}
)


@dataclass(frozen=True, slots=True)
class CatalogueColumns:
    """Header text of each role in the product catalogue."""

    category: str
    configuration: str
    model: str
    price: str
    setup: str
    datasheet: str
    reference: str


_TEXT_URL: _Parts = MappingProxyType({"text": None, "target": None})  # the hyperlink becomes a link of the resource
_PRICE_CELL: _Parts = MappingProxyType({"text": None, "target": None, "format": "currency"})
_CATALOGUE_ROW: _Kind = MappingProxyType(  # a row with a model
    {"category": _TEXT, "configuration": _TEXT, "model": _TEXT_URL, "price": _PRICE_CELL, "setup": _TEXT, "datasheet": _LINK, "reference": _TEXT_URL}
)


@dataclass(slots=True)
class _Issues:
    """The project's issues followed by the new ones, each once."""

    items: list[records.MigrationIssue]

    def add(self, kind: str, subject: str, detail: str) -> None:
        """Append an issue unless it is already listed."""
        issue = records.MigrationIssue(kind, subject, detail)
        if issue not in self.items:
            self.items.append(issue)


@dataclass(frozen=True, slots=True)
class _Row:
    """A workbook row joined to its work."""

    cells: Mapping[str, workbook.SheetCell]
    key: str
    work: _Data
    ref: str  # `<sheet>/row <n>`

    @property
    def source(self) -> _Data:
        """Source of the row's readings."""
        return _source("workbook", self.ref)


@dataclass(frozen=True, slots=True)
class _ImplRow(_Row):
    """A workbook row joined to one implementation of its work."""

    impl: _Data
    graph: _Data  # source of the implementation's page `how` locator, taken before any row edits it

    @property
    def note(self) -> str:
        """Note of the alternative that keeps an empty page reading."""
        return f"page had none; value from {self.ref}"

    def field(self, path: str) -> str:
        """Field path of the implementation's `path`."""
        return f"implementations[{self.impl['legacy_id']}].{path}"


def collapse(text: str | None) -> str:
    """Return the text with runs of whitespace collapsed to one space and stripped; None gives an empty string."""
    return " ".join((text or "").split())


def _fold(text: str | None) -> str:
    """Return the collapsed text case-folded."""
    return collapse(text).casefold()


def _source(artifact: schema.Artifact, ref: str) -> _Data:
    """Return a source reference as dumped data."""
    return {"artifact": artifact, "ref": ref}


def _alternative(record: _Data, path: str, value: JsonValue, source: _Data, note: str | None = None) -> None:
    """Append an alternative to the record unless one with the same field, value and source (artifact and ref) is there."""
    if not any(a["field"] == path and a["value"] == value and a["source"] == source for a in record["alternatives"]):
        record["alternatives"].append({"field": path, "value": value, "source": source, "note": note})


def _url(target: str | None) -> str:
    """Return a link target without its `#` fragment (the stored location), empty for None."""
    return urldefrag(target or "").url


def _target_key(target: str) -> tuple[Literal["doi", "url"], str]:
    """Return the key a link target compares by: `("doi", <DOI>)` for a resolver url with a DOI, else `("url", <target>)`.

    A resolver url is one `migration_records` reads a DOI from (host `doi.org`, `dx.doi.org` or `www.doi.org`), here also
    without scheme or `//`; its path, percent escapes decoded and query and fragment left out, is a DOI when it reads
    `10.<registrant>/<suffix>`, compared with ASCII letters lowercased. A target urllib cannot split is no resolver url.
    """
    try:
        url = target if urlsplit(target).scheme or target.startswith("//") else f"//{target}"  # a bare target starts with its host
        doi = records._doi(url)  # noqa: SLF001 - the migration's one reading of a doi.org url
    except ValueError:  # a bracketed host that is no IP address
        doi = None
    return ("doi", doi.translate(_ASCII_LOWER)) if doi is not None and _DOI.fullmatch(doi) else ("url", target)


def link_key(target: str | None) -> tuple[Literal["doi", "url"], str]:
    """Return the key a work's link or publication target compares by: `_target_key` of the target without its fragment."""
    return _target_key(_url(target))


def _text(cells: Mapping[str, workbook.SheetCell], column: str) -> str:
    """Return the text of a column's cell, empty when the row leaves it empty."""
    cell = cells.get(column)
    return "" if cell is None else cell.text


def _link_page(target: str | None) -> re.Match[str] | None:
    """Return the `page=N` match of a link target's fragment, None without one."""
    return _LINK_PAGE.fullmatch(urldefrag(target or "").fragment)


def _number_format(cell: workbook.SheetCell) -> str | None:
    """Return the cell's number format, None for none and for the text format `@`, which carry no reading."""
    return None if cell.number_format in {None, "@"} else cell.number_format


def _row_text(cells: Mapping[str, workbook.SheetCell]) -> str:
    """Return every cell of a row as `<header>: <text>`, then ` <target>` and ` [format <number format>]` where informative, in header order."""
    return "; ".join(
        f"{header}: " + " ".join(filter(None, (cell.text, cell.target, (number_format := _number_format(cell)) and f"[format {number_format}]")))
        for header, cell in cells.items()
    )


def _holds(condition: _Condition, cell: workbook.SheetCell) -> bool:
    """Whether the condition of a declared part holds for the cell; None always does."""
    if condition == "linked":
        return bool(cell.target)
    if condition == "page":
        return _link_page(cell.target) is not None
    if condition == "path":
        return bool(_url(cell.target))
    if condition == "currency":
        return _format_currency(cell) is not None
    return True


def _add_unmapped(
    cells: Mapping[str, workbook.SheetCell], columns: WorkbookColumns | CatalogueColumns, kind: _Kind, where: tuple[str, str], issues: _Issues
) -> None:
    """Add one `cell-unmapped` issue that lists each part of a mapped row's cells its row kind does not consume.

    `where` is the subject (the key of the row's work or resource) and the row reference. A header that names no role
    consumes nothing, one that several roles name what any of them consumes.
    """
    subject, ref = where
    unmapped = [
        f"{header}: {part} {value}"
        for header, cell in cells.items()
        for part, value in (("text", cell.text), ("target", cell.target), ("format", _number_format(cell)))
        if value and not any(part in parts and _holds(parts[part], cell) for role, parts in kind.items() if getattr(columns, role) == header)
    ]
    if unmapped:
        issues.add("cell-unmapped", subject, f"{ref}: {'; '.join(unmapped)}")


# ---------------------------------------------------------------- workbook
def _merge_statement(row: _ImplRow, name: Literal["how", "transfer"], text: str) -> None:
    """Add the row's text of a statement: as the statement where the page has none or a blank one, else as differing reading.

    A new statement has an unverified locator citing the row; the page's statement (None, or its blank text with its
    locator) becomes the alternative on the statement path, citing its locator's source.
    """
    statement = row.impl[name]
    page = "" if statement is None else collapse(statement["text"])
    if not text or page == collapse(text):
        return
    if page:
        _alternative(row.work, row.field(f"{name}.text"), text, row.source)
        return
    row.impl[name] = {"text": text, "locator": {"page": None, "place": None, "quote": None, "status": "unverified", "source": row.source}}
    _alternative(row.work, row.field(name), statement, row.graph if statement is None else statement["locator"]["source"], row.note)


def _physics_labels(taxonomy: Sequence[schema.CodeLabel], extra: Mapping[str, Sequence[str]]) -> dict[str, tuple[str, ...]]:
    """Return the codes of each physics label (whitespace collapsed): a taxonomy label its code, a configured label its codes.

    Raises
    ------
    ValueError
        If a configured label is also a taxonomy label, is another configured label after whitespace collapse, or maps
        to a code outside the taxonomy.

    """
    labels = {collapse(entry.label): (entry.code,) for entry in taxonomy}
    codes = {entry.code for entry in taxonomy}
    configured: dict[str, str] = {}  # the first configured spelling of each collapsed label
    for label, mapped in extra.items():
        if collapse(label) in labels:
            msg = f"workbook.physics_labels: {label!r} is a taxonomy physics label"
            raise ValueError(msg)
        if (first := configured.setdefault(collapse(label), label)) != label:
            msg = f"workbook.physics_labels: {label!r} and {first!r} are one label after whitespace collapse"
            raise ValueError(msg)
        if unknown := sorted(set(mapped) - codes):
            msg = f"workbook.physics_labels: {label!r} maps to codes outside the taxonomy: {unknown}"
            raise ValueError(msg)
    return labels | {collapse(label): tuple(mapped) for label, mapped in extra.items()}


def _merge_physics(row: _ImplRow, text: str, labels: Mapping[str, Sequence[str]], issues: _Issues) -> None:
    """Add the physics codes named by the row's labels; a label mapped to no code is dropped, an unknown one is an issue."""
    codes: list[str] = []
    for label in filter(None, collapse(text).split(_LABEL_SEPARATOR)):
        mapped = labels.get(label)
        if mapped is None:
            issues.add("unknown-label", row.key, f"{row.impl['legacy_id']}: physics label {label!r} ({row.ref})")
        elif not mapped:
            issues.add("dropped-label", row.key, f"{row.impl['legacy_id']}: physics label {label!r} ({row.ref}), mapped to no code")
        for code in mapped or ():
            if code not in codes:
                codes.append(code)
    page = row.impl["physics"]
    if not codes or set(codes) == set(page):
        return
    if page:
        _alternative(row.work, row.field("physics"), list(codes), row.source)
    else:
        row.impl["physics"] = codes
        _alternative(row.work, row.field("physics"), [], row.graph, row.note)


def _merge_block(row: _ImplRow, text: str, blocks: Mapping[str, str], issues: _Issues) -> None:
    """Add the row's building block as assignment where the page has none, else as differing reading."""
    if not text:
        return
    block = blocks.get(collapse(text))
    if block is None:
        issues.add("unknown-label", row.key, f"{row.impl['legacy_id']}: building block {text!r} ({row.ref})")
        return
    assignments = row.impl["assignments"]
    if any(assignment["block"] == block for assignment in assignments):
        return
    if assignments:
        _alternative(row.work, row.field("assignments"), {"block": block}, row.source)
    else:
        assignments.append({"block": block, "task": row.impl["task"]})
        _alternative(row.work, row.field("assignments"), [], row.graph, row.note)


def _merge_place(row: _ImplRow, cell: workbook.SheetCell | None) -> None:
    """Add the row's place caption, its `PDF-S.` page and its link's `page=N` fragment where they differ from the `how` locator."""
    if cell is None:
        return
    locator = row.impl["how"]["locator"]
    if cell.text and collapse(cell.text) != collapse(locator["place"]):
        _alternative(row.work, row.field("how.locator.place"), cell.text, row.source)
    pages = [records.PDF_PAGE.search(cell.text), _link_page(cell.target)]
    for page in (int(found[1]) for found in pages if found is not None):
        if page != locator["page"]:
            _alternative(row.work, row.field("how.locator.page"), page, row.source)


def _merge_work_fields(row: _Row, columns: WorkbookColumns, tiers: Mapping[str, str], pdf: Path | None, issues: _Issues) -> None:
    """Add the row's tier and links where they differ from the work's; a PDF link is an issue unless it names the work's PDF.

    A code, weights or data link joins a list the page left empty as a value, the empty page reading kept as one
    alternative (`[]`, graph source `availability/<id>` or `publicationAccess/<id>`); a link with another url than
    those of a list the page filled is an alternative.

    `pdf` is the work's PDF on disk, None when the page names none or it is missing (the records step reports both).
    """
    work, source = row.work, row.source
    tier_text = _text(row.cells, columns.tier)
    tier = tiers.get(collapse(tier_text))
    if tier_text and tier is None:
        issues.add("unknown-label", row.key, f"tier label {tier_text!r} ({row.ref})")
    elif tier is not None and tier != work["classification"]["tier"]:
        _alternative(work, "classification.tier", tier, source)
    publication = row.cells.get(columns.publication)
    if publication is not None and _url(publication.target) and link_key(publication.target) != link_key(work["metadata"]["url"]):
        _alternative(work, "metadata.url", publication.target, source)
    link_columns = (
        (columns.code, "code", "availability", None),
        (columns.weights, "weights", "availability", None),
        (columns.data, "access", "publicationAccess", f"column {columns.data!r}"),
    )
    for column, name, origin, note in link_columns:
        cell, field, graph = row.cells.get(column), f"links.{name}", _source("graph", f"{origin}/{work['legacy_id']}")
        if cell is None or not cell.target or link_key(cell.target) in {link_key(link["url"]) for link in work["links"][name]}:
            continue
        link: dict[str, JsonValue] = {"label": cell.text, "url": cell.target}
        # The page had none when the list is empty or an earlier row of this work filled it, leaving the list's own empty page reading.
        if work["links"][name] and not any(a["field"] == field and a["value"] == [] and a["source"] == graph for a in work["alternatives"]):
            _alternative(work, field, link, source, note)
        else:
            work["links"][name].append(link)
            _alternative(work, field, [], graph, f"page had none; value from {row.ref}")
    cell = row.cells.get(columns.pdf)
    if cell is not None and _url(cell.target):
        named = PurePosixPath(unquote(_url(cell.target)))
        if pdf is None:
            issues.add("pdf-workbook-only", row.key, f"{row.ref} names {str(named)!r}, the work has no PDF on disk")
        elif pdf.parts[-len(named.parts) :] != named.parts:
            issues.add("pdf-differs", row.key, f"{row.ref} names {str(named)!r}, the work's PDF is {pdf.name!r}")


def merge_workbook(  # noqa: PLR0913 - the project, the rows and the sheet's column roles, name, tier and physics labels
    project: records.MigratedProject,
    rows: Sequence[workbook.SheetRow],
    columns: WorkbookColumns,
    *,
    sheet: str,
    tiers: Mapping[str, str],
    physics_labels: Mapping[str, Sequence[str]] = _NO_LABELS,
) -> records.MigratedProject:
    """Add the readings of the implementation sheet to the migrated project.

    Parameters
    ----------
    project : MigratedProject
        Project migrated from its legacy page.
    rows : Sequence[SheetRow]
        Rows of the implementation sheet below its header.
    columns : WorkbookColumns
        Header text of each column role.
    sheet : str
        Sheet name, used in the sources.
    tiers : Mapping[str, str]
        Tier key of each tier cell text (compared with whitespace collapsed); another text is an `unknown-label` issue.
    physics_labels : Mapping[str, Sequence[str]]
        Taxonomy physics codes of each further physics label (compared with whitespace collapsed); a label mapped to no
        code is dropped with a `dropped-label` issue. A label that is neither here nor in the taxonomy is `unknown-label`.

    Returns
    -------
    MigratedProject
        The project with the edited works validated again and the new issues appended: `workbook-heading-row` (a row
        without work, citation and name, listing its cells), `workbook-row-unmatched` (also a row with one of the three
        but without citation, or one without name that has implementation content or no title; it lists the row's
        cells), `unknown-label`, `dropped-label`, `pdf-differs`, `pdf-workbook-only` (a PDF link on a work without a PDF
        on disk), `cell-unmapped` (the cell parts a joined row does not consume, by `_IMPLEMENTATION_ROW` or, for a row
        without implementation content, `_WORK_ROW`).

    Raises
    ------
    ValueError
        If a label of `physics_labels` is also a taxonomy physics label, is another of its labels after whitespace
        collapse, or maps to a code outside the taxonomy; refused before any row is merged.

    Notes
    -----
    A row joins the implementation of its work (citation label and title) with the same name; when no name matches and
    the work is the only one with exactly one implementation, it joins that one and its name becomes an alternative.
    A row without implementation content (no how, transfer or physics text and no place cell) lists further resources
    of a work: it joins the work by citation label and title alone, with or without a name, and adds only its tier,
    links and PDF; a row without a name stays unmatched when it has content or no title.

    A code, weights or data link fills a list the page left empty (later rows of the work add their other urls the
    same way) and the empty page reading becomes one alternative; where the page has links, another url is an alternative.

    """
    issues = _Issues(list(project.issues))
    labels = _physics_labels(project.taxonomy.physics, physics_labels)
    blocks = {collapse(block.name): block.id for block in project.taxonomy.building_blocks}
    tier_keys = {collapse(text): key for text, key in tiers.items()}
    by_work: dict[tuple[str, str], list[str]] = {}
    for key, work in project.works.items():
        by_work.setdefault((collapse(work.metadata.citation_label), collapse(work.metadata.title)), []).append(key)
    edited: dict[str, _Data] = {}
    for sheet_row in rows:
        cells, ref = sheet_row.cells, f"{sheet}/row {sheet_row.row}"
        citation, title, name = (collapse(_text(cells, column)) for column in (columns.citation, columns.work, columns.name))
        if not (citation or title or name):
            issues.add("workbook-heading-row", ref, _row_text(cells))
            continue
        content = columns.place in cells or any(_text(cells, column) for column in (columns.how, columns.transfer, columns.physics))
        keys = by_work.get((citation, title), []) if citation and (name or (title and not content)) else []
        hits: list[tuple[str, schema.Implementation | None]] = [(key, None) for key in keys]  # no content: the work alone
        if content:
            hits = [(key, impl) for key in keys for impl in project.works[key].implementations if collapse(impl.name) == name]
        renamed = content and not hits and len(keys) == 1 and len(project.works[keys[0]].implementations) == 1
        if renamed:  # the only implementation of the only work, under another name
            hits = [(keys[0], project.works[keys[0]].implementations[0])]
        if len(hits) != 1:
            detail = f"{len(hits)} {'implementations' if content else 'works'} match; {_row_text(cells)}"
            issues.add("workbook-row-unmatched", ref, detail)
            continue
        key, impl = hits[0]
        if key not in edited:
            edited[key] = project.works[key].model_dump()
        if impl is not None:
            data = next(item for item in edited[key]["implementations"] if item["legacy_id"] == impl.legacy_id)
            row = _ImplRow(cells, key, edited[key], ref, data, impl.how.locator.source.model_dump())
            if renamed:
                _alternative(row.work, row.field("name"), _text(cells, columns.name), row.source, "name in the workbook")
            _merge_statement(row, "how", _text(cells, columns.how))
            _merge_statement(row, "transfer", _text(cells, columns.transfer))
            _merge_physics(row, _text(cells, columns.physics), labels, issues)
            _merge_block(row, _text(cells, columns.block), blocks, issues)
            _merge_place(row, cells.get(columns.place))
        _merge_work_fields(_Row(cells, key, edited[key], ref), columns, tier_keys, project.pdf_sources.get(key), issues)
        _add_unmapped(cells, columns, _WORK_ROW if impl is None else _IMPLEMENTATION_ROW, (key, ref), issues)
    return _with_works(project, edited, issues)


# ---------------------------------------------------------------- deck
def _deck_source(entry: deck.DeckEntry) -> _Data:
    """Return the source of a deck entry."""
    slide = f"slide ordinal {entry.ordinal}" if entry.printed is None else f"slide {entry.printed} (ordinal {entry.ordinal})"
    return _source("deck", slide)


def _reading(entry: deck.DeckEntry) -> str:
    """Return slide, citation, title and cells of an entry for an issue detail, which keeps the readings in the report."""
    return f"{_deck_source(entry)['ref']}: {entry.citation!r} ({entry.title!r}) {dict(entry.cells)}"


def _known(code: str, codes: frozenset[str]) -> bool:
    """Whether every `+` part of a code is in the code list."""
    return all(part in codes for part in code.split("+"))


def _column(label: str, columns: Mapping[str, Sequence[str]]) -> str:
    """Return the matrix column of a deck label."""
    for column, labels in columns.items():
        if label in labels:
            return column
    msg = f"deck label {label!r} belongs to no matrix column of {dict(columns)}"
    raise ValueError(msg)


def _label_alternative(  # noqa: PLR0913 - the work, the column's label and labels, and the reading's source and note
    work: _Data, column: str, label: str, columns: Mapping[str, Sequence[str]], source: _Data, note: str | None = None
) -> None:
    """Keep a specific label that differs from the work's label of the column (stored, else the column's own) as alternative."""
    own = columns[column][0]
    if label not in {own, work["matrix"]["labels"].get(column, own)}:
        _alternative(work, "matrix.labels", {column: label}, source, note)


def _apply_table(work: _Data, entry: deck.DeckEntry, columns: Mapping[str, Sequence[str]], codes: frozenset[str], issues: _Issues) -> None:
    """Make the entry's cells canonical where their codes are known and keep each differing page cell, null included, as alternative.

    An unknown code leaves the page cell; the code and a specific label become alternatives citing the slide, and so
    does a title that differs from the work's (whitespace collapsed, case counts) on `metadata.title`.
    """
    matrix, source = work["matrix"], _deck_source(entry)
    graph = _source("graph", f"papers/{work['legacy_id']}/conservation")
    for label, code in entry.cells.items():
        column = _column(label, columns)
        path = f"matrix.cells.{column}"
        present = column in matrix["cells"]  # an explicit null is an unrated page reading
        page = matrix["cells"].setdefault(column, None)
        if not _known(code, codes):
            issues.add("unknown-code", work["key"], f"{path}: deck code {code!r} ({source['ref']}), page value kept")
            _alternative(work, path, code, source)
            _label_alternative(work, column, label, columns, source)
            continue
        matrix["cells"][column] = code
        if label != columns[column][0]:
            matrix["labels"][column] = label
        if present and collapse(page) != collapse(code):
            _alternative(work, path, page, graph)
    if entry.title and collapse(entry.title) != collapse(work["metadata"]["title"]):
        _alternative(work, "metadata.title", entry.title, source)


def _apply_detail(  # noqa: PLR0913 - the work, the entry, the matrix's columns and codes, the issues and the readings' note
    work: _Data, entry: deck.DeckEntry, columns: Mapping[str, Sequence[str]], codes: frozenset[str], issues: _Issues, note: str | None
) -> None:
    """Keep each detail-slide code and specific label that differs from the work's as alternative with the note.

    A column the work has no cell for gets an explicit null, the unrated reading, so the code's alternative has its path.
    """
    source = _deck_source(entry)
    for label, code in entry.cells.items():
        column = _column(label, columns)
        path = f"matrix.cells.{column}"
        if not _known(code, codes):
            issues.add("unknown-code", work["key"], f"{path}: deck code {code!r} ({source['ref']})")
        canonical = work["matrix"]["cells"].setdefault(column, None)
        if canonical is None or collapse(canonical) != collapse(code):
            _alternative(work, path, code, source, note)
        _label_alternative(work, column, label, columns, source, note)


def merge_deck(project: records.MigratedProject, entries: Sequence[deck.DeckEntry], columns: Mapping[str, Sequence[str]]) -> records.MigratedProject:
    """Take the deck's publication entries as the canonical matrix cells and keep the other readings as alternatives.

    Parameters
    ----------
    project : MigratedProject
        Project migrated from its legacy page; its settings define the matrix and its code list.
    entries : Sequence[DeckEntry]
        Deck entries as read, with the labels of `columns`.
    columns : Mapping[str, Sequence[str]]
        Deck labels of each matrix column key; the first is the column's own label, the others name specific forms.

    Returns
    -------
    MigratedProject
        The project with the edited works validated again and the new issues appended: `deck-entry-missing`,
        `deck-entry-ambiguous`, `unknown-code`, `deck-entry-without-work`, `deck-detail-ambiguous`; an issue about an
        entry that no work takes lists its cells.

    Raises
    ------
    ValueError
        If the settings define no matrix or an entry has a label of no column.

    Notes
    -----
    A work's candidates are the table entries on its `display.deck_slide` with its citation label; where several works
    or several entries share slide and citation, only the entries whose title equals the work's title (case and
    whitespace insensitive) remain. A work takes its candidate's cells only when it has one candidate that no other work
    claims; otherwise its page value stays and `deck-entry-ambiguous` lists every candidate.

    A specific label (not the column's own, its first deck label) that differs from the label the work holds for the
    column, the stored one or else the column's own, is an alternative `{<column key>: <label>}` on `matrix.labels`
    citing the slide, whether or not the code differs; the path names the mapping since the key may be absent from it.
    The title of the table entry a work takes is an alternative on `metadata.title` where it differs from the work's
    title after whitespace collapse; detail entries have no title.

    A detail entry whose citation names several works stays a `deck-detail-ambiguous` issue and gives its readings to
    each of them as alternatives (never as canonical values), each noting the slide and every candidate key.

    """
    if project.settings.matrix is None:
        msg = "the project settings define no matrix for the deck's cells"
        raise ValueError(msg)
    codes = frozenset(code.code for code in project.settings.matrix.codes)
    issues = _Issues(list(project.issues))
    by_citation: dict[str, list[str]] = {}
    for key, work in project.works.items():
        by_citation.setdefault(collapse(work.metadata.citation_label), []).append(key)
    tables: dict[tuple[int | None, str], list[deck.DeckEntry]] = {}
    for entry in (entry for entry in entries if entry.kind == "table"):
        tables.setdefault((entry.printed, collapse(entry.citation)), []).append(entry)
    places = {key: (work.display.deck_slide, collapse(work.metadata.citation_label)) for key, work in project.works.items()}
    sharing = Counter(places.values())
    candidates: dict[str, list[deck.DeckEntry]] = {}
    for key, place in ((key, place) for key, place in places.items() if place[0] is not None):
        found = tables.get(place, [])
        alone = sharing[place] == len(found) == 1  # one work and one entry: no title needed
        candidates[key] = [entry for entry in found if alone or _fold(entry.title) == _fold(project.works[key].metadata.title)]
    claims = Counter(id(entry) for found in candidates.values() for entry in found)
    edited: dict[str, _Data] = {}
    for key, found in candidates.items():
        where = f"{project.works[key].metadata.citation_label!r} on slide {places[key][0]}"
        if len(found) == 1 and claims[id(found[0])] == 1:
            edited[key] = project.works[key].model_dump()
            _apply_table(edited[key], found[0], columns, codes, issues)
        elif found:
            issues.add("deck-entry-ambiguous", key, f"table entries for {where} not one to one, page value kept: {'; '.join(map(_reading, found))}")
        else:
            issues.add("deck-entry-missing", key, f"no table entry for {where}")
    for entry in (entry for entry in entries if entry.kind == "detail"):
        keys, ref = by_citation.get(collapse(entry.citation), []), _deck_source(entry)["ref"]
        if len(keys) != 1:
            kind = "deck-detail-ambiguous" if keys else "deck-entry-without-work"
            issues.add(kind, ref, f"detail entry names {len(keys)} works: {_reading(entry)}")
        note = f"{ref} names the works {', '.join(keys)}; its owner is open" if len(keys) > 1 else None
        for key in keys:  # an ambiguous slide's readings go to every candidate, for the review of each against its PDF
            if key not in edited:
                edited[key] = project.works[key].model_dump()
            _apply_detail(edited[key], entry, columns, codes, issues, note)
    for entry in (entry for found in tables.values() for entry in found if id(entry) not in claims):
        issues.add("deck-entry-without-work", _deck_source(entry)["ref"], f"table entry matches no work: {_reading(entry)}")
    return _with_works(project, edited, issues)


# ---------------------------------------------------------------- catalogue
def _format_currency(cell: workbook.SheetCell) -> str | None:
    """Return the currency a plain-number cell takes from its format's quoted prefix or suffix (`"EUR "#,##0`, `#,##0" USD"`), else None."""
    match = _QUOTED_FORMAT.fullmatch((cell.number_format or "").split(";")[0])
    quoted = None if match is None else (match["prefix"] if match["prefix"] is not None else match["suffix"]).strip()
    return _CURRENCY_CODES.get(quoted, quoted) if quoted and re.fullmatch(_CURRENCY, quoted) and re.fullmatch(_NUMBER, cell.text) else None


def _price(cell: workbook.SheetCell | None) -> schema.Price:
    """Return the price: amount and currency for a plain number with a currency in its text or number format, else a status."""
    text = "" if cell is None else cell.text
    currency = None if cell is None else _format_currency(cell)
    if currency is not None:
        return schema.Price(text=text, amount=float(text.replace(",", "")), currency=currency)
    match = _PRICE.fullmatch(text)
    if match is None:
        return schema.Price(text=text, status=text or None)
    sign = match["before"] or match["after"]
    amount = float((match["amount"] or match["number"]).replace(",", ""))
    return schema.Price(text=text, amount=amount, currency=_CURRENCY_CODES.get(sign, sign))


def _fold_name(name: str) -> str:
    """Return a family name after NFKC, case-folded."""
    return unicodedata.normalize("NFKC", name).casefold()


def _words(text: str | None) -> tuple[str, ...]:
    """Return the words (`_WORD`) of a text after NFKC, case-folded."""
    return tuple(_WORD.findall(_fold_name(text or "")))


def _narrowed(reference: str, keys: list[str], works: Mapping[str, schema.Work]) -> list[str]:
    """Return the one candidate the slide citation picks, if no method name vetoes it, else all candidates.

    Only the slide citation (`_SLIDES`) links: every cited number must be the candidate's `display.deck_slide` or
    `detail_slide`, and the numbers must leave exactly one candidate. Every mention of `slide` must be that citation: any
    other (as in `linear slide 67`, `stage, slide 67, with`, `slide 67 mm` or one across a line break) leaves all
    candidates. A method name (`classification.method`, `method_short` or an implementation name of any candidate, never
    a keyword or specific term) whose words the reference holds in a row never links, it only vetoes: the picked
    candidate must carry every such name. `reference` is the text after the short form.
    """
    words = _words(reference)

    def names(work: schema.Work) -> set[tuple[str, ...]]:
        found = map(_words, (work.classification.method, work.classification.method_short, *(impl.name for impl in work.implementations)))
        return {name for name in found if name}

    carried = {key: names(works[key]) for key in keys}
    named = {name for found in carried.values() for name in found if any(words[at : at + len(name)] == name for at in range(len(words)))}
    citations = list(_SLIDES.finditer(reference))
    cited = len(citations) == len(_SLIDE_WORD.findall(reference))  # every mention of a slide is the citation
    slides = {int(number) for citation in citations for number in re.findall(r"[0-9]+", citation["numbers"])}
    if not (cited and slides):
        return keys
    kept = [key for key in keys if slides <= {works[key].display.deck_slide, works[key].display.detail_slide}]
    return kept if len(kept) == 1 and named <= carried[kept[0]] else keys


def _referenced(reference: str, works: Mapping[str, schema.Work], authors: Mapping[str, tuple[str, int | None]]) -> tuple[list[str], bool]:
    """Return the works a reference names and whether by full citation label (all count) or by its short form (one counts).

    The short form `<Family> et al. (<year>)`, `<Family> (<year>)` or `<Family> and|& <Family> (<year>)` at the start of
    the reference is read only when no citation label occurs in it, and compared with each work's first author and year;
    several works left are narrowed by the slide citation in the text after the short form, which the method names it
    holds can only veto (`_narrowed`).
    """
    collapsed = collapse(reference)
    named = [key for key, work in works.items() if collapse(work.metadata.citation_label) and collapse(work.metadata.citation_label) in collapsed]
    match = _REFERENCE.match(reference.strip())
    if named or match is None:
        return named, True
    wanted = (_fold_name(match["family"].strip()), int(match["year"]))
    facts = reference.strip()[match.end() :]  # what the reference names after its short form (`et al.` names no method `AL`)
    return _narrowed(facts, [key for key, author in authors.items() if author == wanted], works), False


def _work_links(
    reference: str, works: Mapping[str, schema.Work], authors: Mapping[str, tuple[str, int | None]], where: tuple[str, str], issues: _Issues
) -> list[schema.ResourceWorkLink]:
    """Return a `uses` link to each work the reference names; a short form that stays ambiguous or no work at all is an issue.

    `where` is the resource key and the row reference.
    """
    resource, ref = where
    named, by_label = _referenced(reference, works, authors)
    if not named:
        issues.add("catalogue-reference-unmatched", resource, f"{ref}: no work matches {collapse(reference)!r}")
    elif not by_label and len(named) > 1:
        issues.add("catalogue-reference-ambiguous", resource, f"{ref}: {collapse(reference)!r} matches the works {named}, no link")
        named = []
    locator = schema.Locator(place=reference, status="unverified", source=schema.SourceRef(artifact="catalogue", ref=ref))
    links: list[schema.ResourceWorkLink] = []
    for key in named:  # a new resource: only the links allocated here are taken
        link_id = project_ids.next_id("work_links", (link.id for link in links))
        links.append(schema.ResourceWorkLink(id=link_id, work=key, role="uses", reason=reference, locator=locator))
    return links


def merge_catalogue(
    project: records.MigratedProject, rows: Sequence[workbook.SheetRow], columns: CatalogueColumns, *, sheet: str
) -> records.MigratedProject:
    """Add every product-catalogue row as an industrial resource.

    Parameters
    ----------
    project : MigratedProject
        Project migrated from its legacy page.
    rows : Sequence[SheetRow]
        Rows of the catalogue sheet below its header.
    columns : CatalogueColumns
        Header text of each column role.
    sheet : str
        Sheet name, used in the sources.

    Returns
    -------
    MigratedProject
        The project with the new resources after the page's and the new issues appended: `catalogue-row-skipped` (row
        without model, listing its cells), `catalogue-reference-unmatched`, `catalogue-reference-ambiguous`,
        `catalogue-duplicates-resource`, `cell-unmapped` (the cell parts a row with model does not consume by
        `_CATALOGUE_ROW`, such as datasheet text without a link).

    Notes
    -----
    A work's first author is the first surname `project_keys.parse_citation_label` reads from its citation label, its year
    the `metadata.year` field. The resource's links are the datasheet link (labelled with its text), then the hyperlink
    of each model, price and reference cell in column order, labelled with the column's header; a target already among
    them (`_target_key`: a resolver url by its DOI, any other target as written, fragment included) is not added again.

    """
    issues = _Issues(list(project.issues))
    resources = dict(project.resources)
    by_name = {resource.name.casefold(): key for key, resource in project.resources.items()}
    authors = {
        key: (_fold_name(project_keys.parse_citation_label(work.metadata.citation_label).names[0]), work.metadata.year)
        for key, work in project.works.items()
    }
    for row in rows:
        model = _text(row.cells, columns.model)
        ref = f"{sheet}/row {row.row}"
        if not model:
            issues.add("catalogue-row-skipped", ref, f"row without model; {_row_text(row.cells)}")
            continue
        source = schema.SourceRef(artifact="catalogue", ref=ref)
        key = records.resource_key(model, resources)
        setup = _text(row.cells, columns.setup)
        reference = _text(row.cells, columns.reference)
        datasheet = row.cells.get(columns.datasheet)
        product = schema.Product(
            category=_text(row.cells, columns.category),
            configuration=_text(row.cells, columns.configuration),
            model=model,
            price=_price(row.cells.get(columns.price)),
            setup=schema.Statement(text=setup, locator=schema.Locator(status="unverified", source=source)) if setup else None,
        )
        work_links = _work_links(reference, project.works, authors, (key, ref), issues)
        if model.casefold() in by_name:
            issues.add("catalogue-duplicates-resource", key, f"{ref}: same name as resource {by_name[model.casefold()]!r}, both kept")
        links = [schema.Link(label=datasheet.text, url=datasheet.target)] if datasheet is not None and datasheet.target else []
        for header, cell in row.cells.items():  # the hyperlinks of the model, price and reference cells, in column order
            if (
                header in {columns.model, columns.price, columns.reference}
                and cell.target
                and _target_key(cell.target) not in {_target_key(link.url) for link in links}
            ):
                links.append(schema.Link(label=header, url=cell.target))
        resources[key] = schema.Resource(
            key=key,
            kind="industrial",
            name=model,
            description=product.configuration,
            links=links,
            work_links=work_links,
            product=product,
        )
        _add_unmapped(row.cells, columns, _CATALOGUE_ROW, (key, ref), issues)
    return replace(project, resources=MappingProxyType(resources), issues=tuple(issues.items))


# ---------------------------------------------------------------- shared
def _with_works(project: records.MigratedProject, edited: Mapping[str, _Data], issues: _Issues) -> records.MigratedProject:
    """Return the project with the edited works validated again, in the project's work order, and the issues."""
    works = {key: schema.Work.model_validate(edited[key]) if key in edited else work for key, work in project.works.items()}
    return replace(project, works=MappingProxyType(works), issues=tuple(issues.items))
