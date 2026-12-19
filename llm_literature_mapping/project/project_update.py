"""The `store` command's update of a project: the operating agent's findings validated and written into the records.

Responsibilities:
  - Read update files (`UpdateFile`: `works` entries for an existing work by `key` or a new one by `new`, and `exclude`)
    and refuse a call with every reason of every file and entry before anything is written
  - Turn each statement `{text, quote?, page?}` into a `schema.Locator` against the work's usable PDF page texts
    (`evidence.quotes.verify_quote`), `unverified` without a quote and `no_text` without a PDF or usable text
  - Resolve a `new` work with OpenAlex by id or DOI, Crossref as the DOI fallback (an arXiv id by its DataCite DOI),
    name it by `project_keys.assign_names` next to the project's keys, legacy ids and PDF names, and file its given PDF
    under that name with its sha256; a resolved new work gets its publication data (`sources_publication.enrich`), a
    failed lookup only a warning
  - File a PDF given with an existing work without PDF under the import's attached name
    (`sources_import.attached_name`), with the same checks as a new work's PDF; a work with a PDF refuses one
  - Check the title of every given PDF on its first pages (`sources_import.title_problem`) and return a warning for
    each work whose title is not there; the PDF is filed anyway and nothing of the warning is stored
  - Replace the given sections of a work (classification, display, claims, implementations, relations, matrix, links,
    slide) together with their stored checks and alternatives, allocating the ids of list items without one (`project_ids`),
    and append exclusions of candidates (`candidates/exclusions.yaml`) and works (`project.yaml` `exclusions`)
  - Write the records under the project lock with the store's atomic writes

Design principles:
  - All or nothing: the records of the call pass the schema, the classification domain
    (`project_store.classification_problems`) and the cross-file checks (`project_store.validate_records`) before the
    first write; a refused call writes nothing
  - The record models are the one validator: an update file declares only what `store` turns into record data itself
    (targets, ids, locators, a given PDF), every other value reaches `schema.Work` as given
  - No agent call and no retry: a quote's status is what the quote check gives; a failed request fails the call, but
    for the optional publication data of a new work
  - Never writes `checks`, `audit` or review files, and a locator status comes only from the quote check: the checks
    and alternatives of a replaced section go with it, since they bound its old values; all others stay as they are
  - A given section replaces the stored one whole; a section not given stays; `slide: null` removes the stored slide; a
    display without title keeps the stored title (a new work's is its metadata title)
  - A slide's figure captions are stored as given: the deck build verifies them on their pages

This module does NOT:
  - Search, fetch, import or identify PDFs, judge quotes beyond the quote check, write a report file or rename existing
    works

Notes:
  A relative `pdf` path is read relative to its update file; its bytes must start with `%PDF-`. A page is a hint: the
  quote is checked on it first, then on every page; a quote found (`verified`, `verified_normalized`) or a similar
  passage (`needs_review`) is located on the page where it starts (a found quote on the hinted page, else on the first
  page that holds it), any other status keeps the hint, and a hint outside the document counts as none. The place of a
  located quote is its page (`page <n>`). A new work's key surnames are the last words of its authors
  (`project_keys.display_families`), so a work needs at least one author; one that no provider resolves is stored only
  with `title` and `year` and without `identified_from`, and reported as unidentified.

"""

import hashlib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from llm_literature_mapping import common, evidence
from llm_literature_mapping.extraction import extraction_inputs as inputs
from llm_literature_mapping.sources import sources_crossref as crossref
from llm_literature_mapping.sources import sources_fetch as fetch
from llm_literature_mapping.sources import sources_http as http
from llm_literature_mapping.sources import sources_identify as identify
from llm_literature_mapping.sources import sources_import as importer
from llm_literature_mapping.sources import sources_openalex as openalex
from llm_literature_mapping.sources import sources_publication as publication
from llm_literature_mapping.sources import sources_typography as typography

from . import project_candidates as candidates
from . import project_ids as ids
from . import project_keys as keys
from . import project_schema as schema
from . import project_store as store

_PAGES = "pages"  # the page-text folder of the cache folder, as `sources_identify` keeps it
_ARXIV_DOI = "10.48550/arxiv.{}"  # the DataCite DOI of an arXiv id
_HELD = "another writer of the project runs"
_EXCLUDED = "excluded by the operating agent (store)"  # the reason of a candidate exclusion, which the ledger requires
_AGENT = schema.SourceRef(artifact="agent", ref="store")  # the source of a locator of a work without PDF
_STATEMENT_SECTIONS = ("claims", "implementations", "relations", "matrix", "slide")
_SECTIONS = ("classification", "display", *_STATEMENT_SECTIONS, "links")  # also the first name of a check's or alternative's path
_SLIDE_TEXTS = ("problem", "core", "results", "scope")  # the statements of a slide; its footnote and figures reach the record as given
_FOUND = ("verified", "verified_normalized")  # the statuses of a quote found in the page texts

_Page = Annotated[int, Field(ge=1)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class _Quote(_In):
    quote: str | None = None
    page: _Page | None = None


class _Statement(_Quote):
    text: str


class _Implementation(_In):
    model_config = ConfigDict(extra="allow")  # the fields store does not treat reach `schema.Implementation` as given

    legacy_id: str | None = None
    how: _Statement
    transfer: _Statement | None = None


class _Relation(_Quote):
    id: str | None = None
    role: schema.RelationRole
    target: str
    detail: str


class _Matrix(_In):
    scope: _Statement | None = None
    cells: dict[str, str | None] = {}
    labels: dict[str, str] = {}
    quotes: dict[str, _Quote] = {}


class _Slide(_In):
    model_config = ConfigDict(extra="allow")  # footnote and figures reach `schema.Slide` as given

    problem: _Statement | None = None
    core: _Statement | None = None
    results: _Statement | None = None
    scope: _Statement | None = None


class _New(_In):
    doi: str | None = None
    openalex: schema.OpenAlexId | None = None
    arxiv: str | None = None
    title: str | None = None
    year: int | None = None
    authors: list[str] = []

    @model_validator(mode="after")
    def _one_identifier(self) -> Self:
        if sum(value is not None for value in (self.doi, self.openalex, self.arxiv)) > 1:
            msg = "new names at most one of doi, openalex and arxiv"
            raise ValueError(msg)
        return self

    def given_doi(self) -> str | None:
        return self.doi or (_ARXIV_DOI.format(self.arxiv) if self.arxiv else None)


class _Work(_In):
    key: str | None = None
    new: _New | None = None
    pdf: str | None = None
    classification: schema.Classification | None = None
    display: dict[str, Any] | None = None
    claims: dict[schema.ClaimName, _Statement] | None = None
    implementations: list[_Implementation] | None = None
    relations: list[_Relation] | None = None
    matrix: _Matrix | None = None
    links: schema.WorkLinks | None = None
    slide: _Slide | None = None  # given as null, it removes the stored slide

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if (self.key is None) == (self.new is None):
            msg = "an entry names exactly one of key (an existing work) and new"
            raise ValueError(msg)
        if self.classification is not None and self.classification.method_short_locator is not None:
            msg = "classification.method_short_locator is never given: a locator status comes only from the quote check"
            raise ValueError(msg)
        return self


class UpdateFile(_In):
    """Content of an update file: the works to store and the candidate ids or work keys to exclude."""

    works: list[_Work] = []
    exclude: list[str] = []


@dataclass(frozen=True, slots=True)
class Stored:
    """What a call stored: one line per work, the quote status counts, the exclusions and the warnings (failed publication lookups, PDF titles)."""

    lines: tuple[str, ...]
    statuses: Mapping[str, int]
    excluded: tuple[str, ...]
    warnings: tuple[str, ...] = ()


@dataclass(slots=True)
class _Entry:
    """One works entry while it is planned: its file and place, its record data, its given PDF and its outcome line."""

    file: Path
    where: str
    given: _Work
    data: dict[str, Any] = field(default_factory=dict)  # empty while the entry has no record (refused)
    pdf: tuple[Path, str] | None = None  # the source of a given PDF and its sha256
    texts: tuple[str, tuple[str, ...]] | None = None  # the PDF name and its usable page texts (none when unusable)
    line: str = ""


def _reasons(error: Exception) -> list[str]:
    """Return one reason per error of a pydantic refusal, else the message on one line."""
    if isinstance(error, ValidationError):
        return [f"{'.'.join(map(str, entry['loc'])) or 'record'}: {entry['msg']}" for entry in error.errors(include_url=False)]
    return [" ".join(str(error).split())]


def _refusal(errors: Sequence[str]) -> ValueError:
    return ValueError("\n".join(["store refused; nothing was written:", *(f"- {error}" for error in errors)]))


def _locator(quote: str | None, page: int | None, entry: _Entry, statuses: Counter[str]) -> dict[str, Any]:
    """Return the locator of a quote against the entry's usable page texts (module Notes: a page is a hint) and count its status."""
    source = _AGENT if entry.texts is None else schema.SourceRef(artifact="pdf", ref=entry.texts[0])
    if quote is None or entry.texts is None or not entry.texts[1]:  # no usable text gives `no_text` before any check of the quote
        locator = schema.Locator(page=page, quote=quote, status="unverified" if quote is None else "no_text", source=source)
    else:
        pages = entry.texts[1]
        hint = page if page is not None and page <= len(pages) else None
        check = evidence.quotes.verify_quote(quote, pages, hint)
        if hint is not None and check.status not in _FOUND:  # the hinted page first, then every page
            check = evidence.quotes.verify_quote(quote, pages, None)
        located = check.status in inputs.ACCEPTED_STATUSES
        at = check.page if located else hint
        locator = schema.Locator(page=at, place=f"page {at}" if located else None, quote=quote, status=check.status, source=source)
    statuses[locator.status] += 1
    return locator.model_dump(mode="json")


def _statement(given: _Statement, entry: _Entry, statuses: Counter[str]) -> dict[str, Any]:
    return {"text": given.text, "locator": _locator(given.quote, given.page, entry, statuses), "supporting": []}


def _apply_sections(entry: _Entry, stored: Mapping[str, Any], statuses: Counter[str]) -> None:
    """Replace the given sections of the entry's record data and drop their checks and alternatives, allocating the ids of list items without one."""
    given, data = entry.given, entry.data
    replaced = {name for name in _SECTIONS if getattr(given, name) is not None} | ({"slide"} & given.model_fields_set)
    for name in ("checks", "alternatives"):
        data[name] = [item for item in data.get(name, []) if item["field"].split(".")[0].split("[")[0] not in replaced]
    if given.classification is not None:
        data["classification"] = given.classification.model_dump(mode="json")
    if given.display is not None:
        data["display"] = {**given.display, "title": given.display.get("title") or data["display"]["title"]}
    if given.claims is not None:
        data["claims"] = {name: _statement(statement, entry, statuses) for name, statement in given.claims.items()}
    if given.implementations is not None:
        taken = ids.taken_ids(stored, ids.IMPLEMENTATIONS) | {item.legacy_id for item in given.implementations if item.legacy_id}
        data["implementations"] = []
        for item in given.implementations:
            legacy_id = item.legacy_id or ids.next_id(ids.IMPLEMENTATIONS, taken, owner=data["key"])
            taken.add(legacy_id)
            how = _statement(item.how, entry, statuses)
            transfer = None if item.transfer is None else _statement(item.transfer, entry, statuses)
            data["implementations"].append({**(item.model_extra or {}), "legacy_id": legacy_id, "how": how, "transfer": transfer})
    if given.relations is not None:
        taken = ids.taken_ids(stored, "relations") | {relation.id for relation in given.relations if relation.id}
        data["relations"] = []
        for relation in given.relations:
            relation_id = relation.id or ids.next_id("relations", taken)
            taken.add(relation_id)
            citing = _locator(relation.quote, relation.page, entry, statuses)
            data["relations"].append(relation.model_dump(mode="json", exclude={"quote", "page"}) | {"id": relation_id, "citing": citing})
    if (matrix := given.matrix) is not None:
        data["matrix"] = {
            "scope": None if matrix.scope is None else _statement(matrix.scope, entry, statuses),
            "cells": matrix.cells,
            "labels": matrix.labels,
            "locators": {column: _locator(quoted.quote, quoted.page, entry, statuses) for column, quoted in matrix.quotes.items()},
        }
    if given.links is not None:
        data["links"] = given.links.model_dump(mode="json")
    if "slide" in given.model_fields_set:
        slide = given.slide
        texts = {} if slide is None else {name: getattr(slide, name) for name in _SLIDE_TEXTS}
        statements = {name: None if text is None else _statement(text, entry, statuses) for name, text in texts.items()}
        data["slide"] = None if slide is None else {**(slide.model_extra or {}), **statements}


def _found(client: http.JsonClient, new: _New) -> openalex.SourceWork | None:
    """Return the provider record of a new work: OpenAlex by id or DOI, else Crossref by DOI; None when none resolves it."""
    if new.openalex is not None:
        return openalex.work_by_id(client, new.openalex)
    doi = new.given_doi()
    return None if doi is None else openalex.work_by_doi(client, doi) or crossref.work_by_doi(client, doi)


def _new_metadata(found: openalex.SourceWork | None, new: _New) -> dict[str, Any]:
    """Return the metadata of a new work: the provider's values (the given ones where it has none), else the given ones.

    Raises
    ------
    ValueError
        If an unresolved work lacks its title or year, there is no title or no author, or the authors give no citation
        label.

    """
    title: str | None
    year: int | None
    if found is None:
        if new.title is None or new.year is None:
            msg = "no provider resolves the work; an unidentified work needs title and year"
            raise ValueError(msg)
        title, authors, year, doi = new.title, new.authors, new.year, new.given_doi()
    else:
        title = typography.clean_title(found.title) if found.title else new.title
        authors = [typography.clean_name(name) for name in found.authors] or new.authors
        year, doi = found.year if found.year is not None else new.year, found.doi
    if not title:
        msg = "the provider gives no title and none is given"
        raise ValueError(msg)
    if not authors:
        msg = "a work needs at least one author for its key; none is given or found"
        raise ValueError(msg)
    return {
        "title": title,
        "citation_label": keys.citation_label(keys.display_families(authors), year),
        "authors": authors,
        "year": year,
        "publication_date": None if found is None else found.publication_date,
        "doi": schema.normalize_doi(doi) if doi else None,
        "openalex_id": None if found is None else found.id,
        "open_access": None if found is None or found.open_access is None else found.open_access.model_dump(mode="json"),
        "identified_from": None if found is None else {"artifact": found.source, "ref": found.id or found.doi or ""},
    }


def _read(paths: Sequence[Path], errors: list[str]) -> list[tuple[Path, UpdateFile]]:
    """Return the valid update files, after appending the reasons of each refused one (a YAML syntax error included)."""
    read: list[tuple[Path, UpdateFile]] = []
    for path in paths:
        try:
            read.append((path, UpdateFile.model_validate(store.read_yaml(path))))
        except (ValueError, OSError, yaml.YAMLError) as error:
            errors += [f"{path}: {reason}" for reason in _reasons(error)]
    return read


def _read_pdf(entry: _Entry, held: Mapping[str, str]) -> list[str]:
    """Read the entry's given PDF into `entry.pdf` and return its problems: unreadable, no `%PDF-` header, a sha256 held already."""
    source = entry.file.parent / (entry.given.pdf or "")
    try:
        data = source.read_bytes()
    except OSError as error:
        return [f"its PDF cannot be read: {error}"]
    entry.pdf = (source, hashlib.sha256(data).hexdigest())
    problems = [] if data.startswith(fetch.PDF_HEADER) else [f"its PDF {source} does not start with {fetch.PDF_HEADER.decode()}"]
    return problems + ([f"its PDF is the PDF of {held[entry.pdf[1]]}"] if entry.pdf[1] in held else [])


def _attach(entry: _Entry, project: store.Project, files: Sequence[str], held: dict[str, str]) -> list[str]:
    """Plan the given PDF of an existing work without PDF under the import's attached name; return the problems."""
    key, pdf = entry.data["key"], entry.data["metadata"].get("pdf")
    if pdf is not None:
        return [f"work {key} holds the PDF {pdf['name']}; a PDF is not replaced"]
    name, holder = importer.attached_name(key, project.works, files)
    problems = _read_pdf(entry, held) + ([] if holder is None else [f"the PDF name {name} is held by {holder}"])
    if entry.pdf is not None:
        held[entry.pdf[1]] = f"the work of {entry.where}"  # reserved as accepted
        entry.data["metadata"]["pdf"] = {"name": name, "sha256": entry.pdf[1]}
    return problems


def _plan_new(
    entries: Sequence[_Entry], project: store.Project, folder: Path, found: Mapping[int, openalex.SourceWork | None], errors: list[str]
) -> None:
    """Set the record data, names and PDF of the new works among the entries, and the PDF given with an existing work (module Responsibilities)."""
    works = project.works.items()
    # the identities a new work must not repeat; a DOI, an OpenAlex id and a PDF's sha256 never collide
    held = {schema.normalize_doi(work.metadata.doi): f"work {key}" for key, work in works if work.metadata.doi}
    held |= {work.metadata.openalex_id: f"work {key}" for key, work in works if work.metadata.openalex_id}
    held |= {work.metadata.pdf.sha256: f"work {key}" for key, work in works if work.metadata.pdf and work.metadata.pdf.sha256}
    files = [path.name for path in (folder / "pdfs").iterdir()] if (folder / "pdfs").is_dir() else []
    named: list[tuple[_Entry, tuple[int | None, keys.CitationAuthors, str]]] = []
    for index, entry in enumerate(entries):
        if (new := entry.given.new) is None:
            if entry.given.pdf is not None and entry.data:
                errors += [f"{entry.where}: {problem}" for problem in _attach(entry, project, files, held)]
            continue
        try:
            metadata = _new_metadata(found[index], new)
            authors = keys.citation_authors(keys.display_families(metadata["authors"]))
            keys.work_key(metadata["year"], authors, metadata["title"])  # refuses a year outside four digits
        except ValueError as error:
            errors.append(f"{entry.where}: {error}")
            continue
        problems = [f"it is {held[value]} already" for value in (metadata["doi"], metadata["openalex_id"]) if value in held]
        if entry.given.pdf is not None:
            problems += _read_pdf(entry, held)
        errors += [f"{entry.where}: {problem}" for problem in problems]
        digest = None if entry.pdf is None else entry.pdf[1]
        held |= {value: f"the work of {entry.where}" for value in (metadata["doi"], metadata["openalex_id"], digest) if value}  # reserved as accepted
        entry.data = {"metadata": metadata, "classification": {"core": False}, "display": {"title": metadata["title"]}}
        named.append((entry, (metadata["year"], authors, metadata["title"])))
    existing: dict[str, str | None] = {work.legacy_id: None for work in project.works.values()}  # a new legacy id is its key
    existing |= {key: work.metadata.pdf.name if work.metadata.pdf else None for key, work in project.works.items()}
    for (entry, _), names in zip(named, keys.assign_names([values for _, values in named], existing, files=files), strict=True):
        entry.data |= {"key": names.key, "legacy_id": names.key}
        if entry.pdf is not None:
            entry.data["metadata"]["pdf"] = {"name": names.pdf_name, "sha256": entry.pdf[1]}
        source = entry.data["metadata"]["identified_from"]
        entry.line = f"new {names.key} ({'identified from ' + source['artifact'] if source else 'unidentified'})"


def _texts(entry: _Entry, stored: schema.Work | None, folder: Path, cache: Path) -> tuple[str, tuple[str, ...]] | None:
    """Return the PDF name and usable page texts of a given PDF, or of a stored one for a section that holds quotes; None otherwise."""
    if entry.pdf is not None:  # always read: its title check needs the first pages
        name, texts = entry.data["metadata"]["pdf"]["name"], evidence.text.load_page_texts(entry.pdf[0], cache / _PAGES)
    elif stored is not None and stored.metadata.pdf is not None and any(getattr(entry.given, name) is not None for name in _STATEMENT_SECTIONS):
        name, texts = inputs.pdf_pages(folder, stored, cache / _PAGES)
    else:
        return None
    return name, evidence.text.usable_pages(texts)


def _plan_works(
    entries: Sequence[_Entry], project: store.Project, folder: Path, cache: Path, errors: list[str]
) -> tuple[dict[str, schema.Work], Counter[str], list[str]]:
    """Return the records of the entries with their given sections, the counts of their quote statuses and the title warnings of given PDFs."""
    works: dict[str, schema.Work] = {}
    statuses: Counter[str] = Counter()
    warnings: list[str] = []
    for entry in entries:
        if not entry.data:
            continue
        key: str = entry.data["key"]
        stored = project.works.get(key) if entry.given.new is None else None
        try:
            entry.texts = _texts(entry, stored, folder, cache)
            problem = "" if entry.pdf is None or entry.texts is None else importer.title_problem(entry.data["metadata"]["title"], entry.texts[1])
            warnings += [f"{key}: its PDF's {problem}; filed anyway, look at it again"] if problem else []
            _apply_sections(entry, {} if stored is None else stored.model_dump(mode="json"), statuses)
            work = schema.Work.model_validate(entry.data)
        except (ValueError, OSError, RuntimeError) as error:  # PDFium's error is a RuntimeError
            errors += [f"{entry.where}: {reason}" for reason in _reasons(error)]
            continue
        if entry.given.classification is not None:
            previous = None if stored is None else stored.classification
            problems = store.classification_problems(work.classification, project.settings, project.taxonomy, stored=previous)
            errors += [f"{entry.where}: classification: {problem}" for problem in problems]
        if key in works:
            errors.append(f"{entry.where}: work {key} is given twice")
        works[key] = work
    return works, statuses, warnings


def _exclusions(
    files: Sequence[tuple[Path, UpdateFile]], project: store.Project, ledger: candidates.Ledger, errors: list[str]
) -> tuple[list[str], list[str]]:
    """Return the candidate ids and work keys to exclude that are not excluded yet, each once, refusing a value that is neither."""
    done = {exclusion.candidate for exclusion in ledger.exclusions} | set(project.settings.exclusions)
    values = {value: path for path, update in files for value in update.exclude if value not in done}  # in the order first given
    known = {*ledger.candidates, *project.works}
    errors += [f"{path}: exclude: {value!r} is neither a candidate nor a work of the project" for value, path in values.items() if value not in known]
    return [value for value in values if value in ledger.candidates], [value for value in values if value in project.works]


def store_files(folder: Path, cache: Path, paths: Sequence[Path], *, env: Mapping[str, str], transport: http.Transport = http.fetch) -> Stored:
    """Validate the update files against the project and write them, all or nothing, under the project lock.

    Parameters
    ----------
    folder : Path
        The project folder, on a local file system.
    cache : Path
        Existing cache folder outside every project (API answers and `pages/`, `sources_identify.cache_client`).
    paths : Sequence[Path]
        Update files (`UpdateFile`).
    env : Mapping[str, str]
        The environment; it may hold `OPENALEX_API_KEY`.
    transport : http.Transport
        The request function of the lookups.

    Returns
    -------
    Stored
        One line per stored work, the quote status counts and the exclusions, the summary the caller prints.

    Raises
    ------
    ValueError
        If a file, an entry or the resulting records are refused (the message lists every reason; nothing is written),
        or the project does not load.
    common.locks.LockError
        If another writer holds the project lock, or the cache folder lies inside a project.
    http.SourceError
        If a lookup fails; nothing is written.

    """
    errors: list[str] = []
    files = _read(paths, errors)
    if errors:
        raise _refusal(errors)
    common.locks.require_local(folder)
    client = identify.cache_client(cache, env, transport)
    with common.locks.hold_project(folder, _HELD):
        project, ledger = store.load_project(folder), candidates.load(folder)
        entries = [_Entry(path, f"{path}: works[{index}]", work) for path, update in files for index, work in enumerate(update.works)]
        for entry in entries:
            if (key := entry.given.key) is not None:
                if key in project.works:
                    entry.data, entry.line = project.works[key].model_dump(mode="json"), f"stored {key}"
                else:
                    errors.append(f"{entry.where}: {key!r} is no work of the project")
        found = {index: _found(client, entry.given.new) for index, entry in enumerate(entries) if entry.given.new is not None}
        _plan_new(entries, project, folder, found, errors)
        lookups: list[str] = []
        for index, resolved in found.items():
            if resolved is not None and (data := entries[index].data):
                data["metadata"]["publication"], warning = publication.enrich(client, resolved)
                lookups += [f"{data['key']}: {warning}"] if warning else []
        works, statuses, warnings = _plan_works(entries, project, folder, cache, errors)
        excluded = _exclusions(files, project, ledger, errors)
        try:
            store.validate_records(project.settings, project.taxonomy, {**project.works, **works}, project.resources)
        except ValueError as error:
            errors.append(str(error))
        if errors:
            raise _refusal(errors)
        slot = folder / common.locks.SLOT
        common.files.ensure_folders(folder / "pdfs")
        for entry in entries:
            if entry.pdf is not None:
                store.copy_pdf(entry.pdf[0], folder / "pdfs" / entry.data["metadata"]["pdf"]["name"], entry.pdf[1])
        for key, work in works.items():
            store.write_record(folder / "works" / f"{key}.yaml", work, temporary=slot)
        for candidate in excluded[0]:
            ledger = candidates.exclude(folder, ledger, candidate, _EXCLUDED)
        if excluded[1]:
            settings = project.settings.model_copy(update={"exclusions": [*project.settings.exclusions, *excluded[1]]})
            store.write_record(folder / "project.yaml", settings, temporary=slot)
    return Stored(tuple(entry.line for entry in entries), dict(sorted(statuses.items())), (*excluded[0], *excluded[1]), (*lookups, *warnings))
