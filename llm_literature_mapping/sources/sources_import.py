"""Import of PDFs in one mechanical pass: each is attached to the work its own DOI identifies, filed as a new work, or left with its reason.

Responsibilities:
  - Read the given PDF files and folders, or without any the project's `inbox/` and `records/fetched/` (module Notes), a folder
    recursively with every file of suffix `.pdf` in sorted order, other files skipped
  - Decide each PDF in input order (module Notes: outcomes): `duplicate` when a work holds its sha256 (also one filed
    earlier in the same import), `no_text` without a usable text layer on its first pages (blank or garbled), else
    identify it by its fetch receipt (module Notes) or else by its own DOI (`sources_identify.identify_by_pdf_doi`,
    OpenAlex with Crossref as fallback); a PDF without an own DOI, without a provider answer, with an invalid receipt
    or whose request fails is `unidentified`
  - Guard the filing by a title match (`sources_identify.pdf_title_score` of the target's title on the first pages, at
    least `sources_identify.PDF_TITLE_SIMILARITY`, else `mismatch`); attach the PDF to the one work that holds the found
    OpenAlex id or DOI and declares no PDF, under the bare name `<key>.pdf` (`attached_name`, which `store` shares with
    the title check `title_problem`), or file it as a new work with the metadata
    as the provider gives it (`sources_identify.identified_metadata`) and its publication data
    (`sources_publication.enrich`; a failed lookup leaves it out with the warning as the reason of the `created`
    PDF), its key and PDF name by the family rule
    (`project_keys.display_families`, `citation_authors`, `assign_names` next to the keys, legacy ids, PDF names and the
    files below `pdfs/`, `project_pdfs.pdf_files`); a PDF whose filing is refused (several holders, a holder with a PDF,
    a held name, a record that gives no key or does not validate, an original path no source row can hold) is `refused`
  - Copy each filed PDF into `<project>/pdfs/`, add its original path to `records/reports/pdf_sources.tsv`, write its
    record, and publish `<project>/records/reports/import.md` with the counts, one row per PDF and the text recovery and
    rerun commands of the `no_text` PDFs (the rerun naming `--env-file <absolute path>` exactly when the import was
    given one); then move the project's PDFs into their folders (`project_pdfs.file_pdfs`)

Design principles:
  - Mechanical and trusting: no staging and no title-page or identity check beyond the title match; outputs are a
    first overview, and a PDF the import cannot file stays where it is, so the agent can add it with `store` (`new`
    or the `key` of a work without PDF, plus `pdf`)
  - One writer per project: the whole import holds the project lock (`common.locks.hold_project`) on a project on a
    local file system; every file is written through the project's
    slot (`common.paths.SLOT`) by the atomic writers, per PDF in the order PDF copy, source row, record, so a PDF counts
    as filed only once its record holds it
  - Rerun after an interruption: a copy below `pdfs/` that no work declares and that holds a PDF's bytes is that PDF's
    own (not reserved for its names, not written again), and a source row with the same values is kept
  - A failure of one PDF is its outcome, never the import's; the import refuses only for the project or the call (a
    given path that does not exist, a held lock, a cache folder inside a project or missing, a project that does not
    load, `reports` or `pdfs` that is no folder, a failed write)

This module does NOT:
  - Search titles, run OCR, change an existing work's metadata, or move or delete the given PDFs

Notes:
  Original path:
    the path of a given file as given, of a file in a folder as the folder joined with its relative path, in POSIX
    form; the report (as `sources_identify.literal` writes it) and the `legacy_path` column of `records/reports/pdf_sources.tsv`
    hold it.
  Outcomes:
    `duplicate`, `attached` and `created` name the work and PDF name; `no_text`, `unidentified`, `mismatch` and `refused`
    leave the PDF where it is with the reason. A `no_text` PDF is recovered by `llm-literature-mapping recover-texts
    --cache <cache>/pages <PDF>` (on ICE in a Slurm job step), after which a new import takes it.
  Fetch receipt:
    a PDF whose real path lies directly in the real `<project>/records/fetched/` and whose name is the `pdf` of the receipt
    `<candidate>.yaml` beside it (`sources_fetch.receipt`, the fetch's own loader) is identified by that receipt's
    `candidate` (`sources_openalex.work_by_id`) instead of its own DOI; filing, title guard and refusals stay the same. A
    PDF there whose receipt is missing or names another file takes the DOI route; an invalid receipt leaves it
    `unidentified` with the receipt's error, and an id OpenAlex does not know with the id.
  Default folders:
    `<project>/inbox/` (the user's PDFs) and `<project>/records/fetched/` (the fetch's PDFs beside their receipts),
    each where it exists.

"""

import dataclasses
import hashlib
import os
import shlex
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from llm_literature_mapping import common, evidence
from llm_literature_mapping.project import project_keys as keys
from llm_literature_mapping.project import project_pdfs
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import sources_fetch as fetch
from . import sources_http as http
from . import sources_identify as identify
from . import sources_openalex as openalex
from . import sources_publication as publication

Outcome = Literal["duplicate", "attached", "created", "no_text", "unidentified", "mismatch", "refused"]
_REPORT = common.paths.REPORTS / "import.md"
_DEFAULT_FOLDERS = (common.paths.INBOX, common.paths.FETCHED)  # module Notes: default folders
_HELD = "another writer runs on the project"
_PAGES = "pages"  # the page-text folder of the cache, as in sources_identify


@dataclass(frozen=True, slots=True)
class PdfResult:
    """Outcome of one PDF.

    Attributes
    ----------
    source : str
        Original path (module Notes).
    sha256 : str
        Hex digest of the PDF bytes; empty for a file that cannot be read.
    outcome : Outcome
        The decision (module Notes: outcomes).
    key : str | None
        The work that holds, gained or is the PDF, or the work a `refused` or `mismatch` PDF identifies; None otherwise.
    pdf_name : str | None
        The PDF name in `<project>/pdfs/` of a duplicate, attached or created PDF; None otherwise.
    reason : str
        Why the PDF stays where it is, or for a `created` work why it has no publication data (a failed lookup); empty
        otherwise.

    """

    source: str
    sha256: str
    outcome: Outcome
    key: str | None = None
    pdf_name: str | None = None
    reason: str = ""


@dataclass(frozen=True, slots=True)
class ImportReport:
    """Outcomes of the PDFs in input order, the report path and the commands of a pending text recovery."""

    pdfs: tuple[PdfResult, ...]
    path: Path
    commands: tuple[str, ...] = ()

    def counts(self) -> dict[str, int]:
        """Return the number of PDFs per outcome."""
        return dict(sorted(Counter(result.outcome for result in self.pdfs).items()))


class _Filing:
    """The loaded project during the import: its records, the names in `pdfs/`, the source list, each updated as a PDF is filed."""

    def __init__(self, project: Path) -> None:
        """Load the project (ValueError when it does not load), its names in `pdfs/`, its source list and the undeclared copies there."""
        loaded = store.load_project(project)
        self.project, self.slot = project, project / common.paths.SLOT
        self.settings, self.taxonomy, self.resources = loaded.settings, loaded.taxonomy, loaded.resources
        self.works: dict[str, schema.Work] = dict(loaded.works)
        found = project_pdfs.pdf_files(project)
        self.files = sorted(found)
        self.filed = {pdf.sha256: (key, pdf.name) for key, work in self.works.items() if (pdf := work.metadata.pdf) and pdf.sha256}
        declared = {work.metadata.pdf.name for work in self.works.values() if work.metadata.pdf}
        self.copies = {  # module Design principles: rerun after an interruption
            hashlib.sha256(path.read_bytes()).hexdigest(): name for name, path in found.items() if name not in declared
        }
        path = project / store.PDF_SOURCES
        self.sources = path.read_text(encoding="utf-8") if path.exists() else store.pdf_sources_row(store.PDF_SOURCES_HEADER)
        self.rows = {line.split("\t", 1)[0]: line + "\n" for line in self.sources.split("\n")[1:] if line}

    def _held_names(self, sha256: str) -> list[str]:
        """Return the names in `pdfs/` but the PDF's own undeclared copy."""
        return [name for name in self.files if name != self.copies.get(sha256)]

    def attach(self, result: PdfResult, key: str, data: bytes) -> PdfResult:
        """File the PDF with the work under its attached name (`attached_name`) unless another work or a file holds it."""
        name, holder = attached_name(key, self.works, self._held_names(result.sha256))
        if holder is not None:
            return _left(result, "refused", f"the PDF name {name} is held by {holder}", key)
        record = self.works[key].model_dump(mode="json")
        record["metadata"]["pdf"] = {"name": name, "sha256": result.sha256}
        return self._file(_named(result, "attached", key, name), record, data)

    def create(self, result: PdfResult, metadata: Mapping[str, Any], data: bytes) -> PdfResult:
        """File the PDF as a new work with the provider's metadata, named from its year, families and title next to every held name."""
        values = dict(metadata)
        existing: dict[str, str | None] = {work.legacy_id: None for work in self.works.values()}  # a legacy id is reserved like a key
        existing |= {key: work.metadata.pdf.name if work.metadata.pdf else None for key, work in self.works.items()}
        try:
            families = keys.display_families(values["authors"])
            values["citation_label"] = keys.citation_label(families, values["year"])
            entry = (values["year"], keys.citation_authors(families), values["title"])
            (names,) = keys.assign_names([entry], existing, files=self._held_names(result.sha256))
        except ValueError as error:
            return _left(result, "refused", f"its record gives no key: {error}")
        values["pdf"] = {"name": names.pdf_name, "sha256": result.sha256}
        record = {"key": names.key, "legacy_id": names.key, "metadata": values, "classification": {"core": False}}
        record["display"] = {"title": values["title"]}
        return self._file(_named(result, "created", names.key, names.pdf_name), record, data)

    def _file(self, result: PdfResult, data: Mapping[str, Any], content: bytes) -> PdfResult:
        """Validate the record next to the project, then write the PDF, its source row and the record; refused without a write."""
        key, name = result.key or "", result.pdf_name or ""
        try:
            record = schema.Work.model_validate(data)
            store.validate_records(self.settings, self.taxonomy, self.works | {key: record}, self.resources)
            row = store.pdf_sources_row((key, name, result.source, result.sha256))
        except ValueError as error:  # an invalid record, or a tab or line break in the original path
            return _left(result, "refused", f"its record is refused: {error}", key)
        if self.rows.get(key, row) != row:
            return _left(result, "refused", f"{store.PDF_SOURCES}: the row of work {key} holds other values", key)
        if self.copies.get(result.sha256) != name:
            common.files.write_new_bytes(self.project / common.paths.PDFS / name, content, temporary=self.slot)
            self.files.append(name)
        if key not in self.rows:
            self.rows[key], self.sources = row, self.sources + ("" if self.sources.endswith("\n") else "\n") + row
            common.files.replace_text(self.project / store.PDF_SOURCES, self.sources, temporary=self.slot)
        store.write_record(self.project / common.paths.WORKS / f"{key}.yaml", record, temporary=self.slot)
        self.works[key], self.filed[result.sha256] = record, (key, name)
        self.copies.pop(result.sha256, None)
        return result


def _left(result: PdfResult, outcome: Outcome, reason: str, key: str | None = None) -> PdfResult:
    return PdfResult(result.source, result.sha256, outcome, key=key, reason=reason)


def _named(result: PdfResult, outcome: Outcome, key: str, pdf_name: str) -> PdfResult:
    return PdfResult(result.source, result.sha256, outcome, key, pdf_name)


def _given(project: Path, paths: Sequence[Path]) -> list[tuple[Path, str]]:
    """Return each PDF file with its original path: a folder's files of suffix `.pdf` in sorted order, a file as given.

    Without paths the default folders that exist (module Notes).

    Raises
    ------
    FileNotFoundError
        If a given path does not exist: a usage error of the call, not a failure of one PDF.

    """
    found: list[tuple[Path, str]] = []
    for path in paths or [folder for name in _DEFAULT_FOLDERS if (folder := project / name).is_dir()]:
        if not path.exists():
            msg = f"the given path {path} does not exist"
            raise FileNotFoundError(msg)
        files = sorted(file for file in path.rglob("*") if file.suffix.lower() == ".pdf" and file.is_file()) if path.is_dir() else [path]
        found += [(file, file.as_posix()) for file in files]
    return found


def _textless(texts: evidence.text.PageTexts) -> tuple[Outcome, str]:
    """Return the outcome and reason of a PDF whose first pages hold no usable text: `no_text` only where OCR can help."""
    if texts.extractor != evidence.text.TEXT_LAYER:
        return "unidentified", "no text on the first pages after the text recovery"
    if evidence.text.usable_pages(texts):
        return "unidentified", "no text on the first pages; the text recovery serves only PDFs without a usable text layer"
    return "no_text", "no usable text layer: recover its text (text recovery below), then import it again"


def attached_name(key: str, works: Mapping[str, schema.Work], files: Sequence[str]) -> tuple[str, str | None]:
    """Return the name of a PDF attached to a work, the bare `<key>.pdf` every key reserves, and its holder (work or file) or None."""
    name = f"{key}.pdf"
    declared = [other for other, work in works.items() if work.metadata.pdf and work.metadata.pdf.name.casefold() == name.casefold()]
    held = declared or [file for file in files if file.casefold() == name.casefold()]
    return name, held[0] if held else None


def title_problem(title: str, head: Sequence[str]) -> str:
    """Return why the title does not stand on the first pages, empty when it does (`sources_identify.pdf_title_score`)."""
    score = identify.pdf_title_score(title, head)
    return "" if score >= identify.PDF_TITLE_SIMILARITY else f"title {title!r} reaches similarity {score:.0f} on the first pages"


def _fetch_receipt(project: Path, path: Path) -> schema.FetchReceipt | None:
    """Return the receipt that names the PDF in `records/fetched/` (module Notes: fetch receipt), None for any other PDF.

    Raises
    ------
    ValueError
        If the receipt of the PDF's candidate exists and is invalid (`sources_fetch.receipt`).

    """
    real = path.resolve()
    if real.parent != (project / common.paths.FETCHED).resolve():
        return None
    known = fetch.receipt(project, real.stem.rpartition("-")[0])
    return known if known is not None and known.pdf == real.name else None


def _import(filing: _Filing, client: http.JsonClient, path: Path, source: str) -> PdfResult:
    """Decide one PDF and file it where it goes (module Responsibilities)."""
    try:
        data = path.read_bytes()
    except OSError as error:
        return PdfResult(source, "", "unidentified", reason=f"cannot be read: {error}")
    result = PdfResult(source, hashlib.sha256(data).hexdigest(), "unidentified")
    if (held := filing.filed.get(result.sha256)) is not None:
        return _named(result, "duplicate", *held)
    try:
        known = _fetch_receipt(filing.project, path)
        texts = identify.load_texts(path, client.cache)
        head = evidence.text.usable_pages(texts)[: identify.TEXT_PAGES]
        if not any(page.strip() for page in head):
            return _left(result, *_textless(texts))
        if known is None:
            doi, found, why = identify.identify_by_pdf_doi(client, head)
        else:  # module Notes: fetch receipt
            doi, found, why = None, openalex.work_by_id(client, known.candidate), f"OpenAlex knows no work {known.candidate} (its fetch receipt)"
    except (ValueError, http.SourceError) as error:  # PDFium cannot read it, or a request failed: a rerun tries again
        return _left(result, "unidentified", str(error))
    if found is None:
        return _left(result, "unidentified", f"{why} ({doi})" if doi else why)
    return _place(filing, client, result, found, {value for value in (doi, found.doi) if value}, head, data)


def _place(  # noqa: PLR0913 - the project, the client, the PDF's result, its found work and DOIs, its first pages and bytes
    filing: _Filing, client: http.JsonClient, result: PdfResult, found: openalex.SourceWork, dois: set[str], head: Sequence[str], data: bytes
) -> PdfResult:
    """Attach an identified PDF to the one work that holds its OpenAlex id or a DOI, else file it as a new work, guarded by its title."""
    holders = [
        key
        for key, work in filing.works.items()
        if (found.id is not None and work.metadata.openalex_id == found.id) or schema.normalize_doi(work.metadata.doi or "") in dois
    ]
    if len(holders) > 1:
        return _left(result, "refused", f"work {found.id or found.doi} is held by the works {', '.join(holders)}")
    if holders:
        key = holders[0]
        if (pdf := filing.works[key].metadata.pdf) is not None:
            return _left(result, "refused", f"work {key} holds the PDF {pdf.name}", key)
        if problem := title_problem(filing.works[key].metadata.title, head):
            return _left(result, "mismatch", f"identified as work {key}, but its {problem}", key)
        return filing.attach(result, key, data)
    metadata = identify.identified_metadata(found)
    if problem := title_problem(metadata["title"], head):
        return _left(result, "mismatch", f"identified as {found.id or found.doi}, but its {problem}")
    metadata["publication"], warning = publication.enrich(client, found)
    created = filing.create(result, metadata, data)
    return dataclasses.replace(created, reason=warning) if warning and created.outcome == "created" else created


def _commands(project: Path, cache: Path, results: Sequence[PdfResult], env_file: Path | None) -> tuple[str, ...]:
    """Return the text recovery of the `no_text` PDFs and the import that takes them afterwards as absolute command lines, none without one.

    The import names the import's own environment file (`sources_fetch.env_file_option`); the text recovery takes none.
    """
    scanned = [Path(result.source).absolute() for result in results if result.outcome == "no_text"]
    if not scanned:
        return ()
    recover = ["llm-literature-mapping", "recover-texts", "--cache", cache.absolute() / _PAGES, *dict.fromkeys(scanned)]
    rerun = ["llm-literature-mapping", "import", "--project", project.absolute(), *fetch.env_file_option(env_file), "--cache", cache.absolute()]
    rerun += dict.fromkeys(scanned)
    return shlex.join(map(str, recover)), shlex.join(map(str, rerun))


def import_pdfs(  # noqa: PLR0913 - the project, the PDFs, the cache, the key's environment and file and the transport
    project: Path,
    pdfs: Sequence[Path],
    cache: Path,
    *,
    env: Mapping[str, str] = os.environ,
    env_file: Path | None = None,
    transport: http.Transport = http.fetch,
) -> ImportReport:
    """Decide the PDFs, file each identified one with its work or as a new work, and publish the report.

    Parameters
    ----------
    project : Path
        Project folder on a local file system; PDFs are filed in `<project>/pdfs/`.
    pdfs : Sequence[Path]
        PDF files and folders, a folder read recursively for files of suffix `.pdf` in sorted order; none takes the
        project's `inbox/` and `fetched/` (module Notes).
    cache : Path
        Existing cache folder outside every project folder on a local file system (`sources_identify` Notes).
    env : Mapping[str, str]
        Environment that may hold `OPENALEX_API_KEY`; without it the shared quota applies.
    env_file : Path | None
        The environment file the caller read `env` from, which the rerun import of a pending text recovery then names;
        None for none.
    transport : http.Transport
        The request function; tests inject a fake.

    Returns
    -------
    ImportReport
        The outcome of every PDF in input order, the report path and the commands of a pending text recovery.

    Raises
    ------
    FileNotFoundError
        If a given path does not exist or the cache folder is missing; nothing is written then.
    ValueError
        If the project does not load; nothing is written in the project then.
    RuntimeError
        If the project or the cache folder lies on no local file system, the cache folder lies inside a project, or
        another holder holds the project lock (`common.locks`).
    FileExistsError
        If `reports` or `pdfs` is no folder.
    OSError
        If a write fails; a rerun takes the PDFs not filed yet (module Design principles).

    """
    common.locks.require_local(project)
    given = _given(project, pdfs)  # before anything is written
    client = identify.cache_client(cache, env, transport)
    with common.locks.hold_project(project, _HELD):
        filing = _Filing(project)
        common.files.ensure_folders(project / common.paths.REPORTS, project / common.paths.PDFS)
        results = tuple(_import(filing, client, path, source) for path, source in given)
        report = ImportReport(results, project / _REPORT, _commands(project, cache, results, env_file))
        common.files.replace_text(report.path, render_import_report(report), temporary=filing.slot)
        project_pdfs.file_pdfs(project, store.load_project(project))
    return report


def render_import_report(report: ImportReport) -> str:
    """Return the report as Markdown in English: the counts per outcome, one row per PDF in input order and the text recovery."""
    lines = ["# Import report", "", "| Outcome | PDFs |", "| --- | ---: |", *(f"| {name} | {count} |" for name, count in report.counts().items())]
    rows = [(identify.literal(result.source), result.outcome, result.key, result.pdf_name, result.reason) for result in report.pdfs]
    lines += identify.table("PDFs", ["Original path", "Outcome", "Work", "PDF name", "Reason"], rows)
    if any(result.outcome in {"unidentified", "mismatch", "refused"} for result in report.pdfs):
        hint = "A PDF left with its reason can be added with `llm-literature-mapping store` (`pdf` with `new` or the `key` of a work without PDF)."
        lines += ["", hint]
    if report.commands:
        intro = "Recover the text of the `no_text` PDFs, then import them again"
        lines += ["", "## Text recovery", "", f"{intro}:", "", "```bash", *report.commands, "```"]
    return "\n".join(lines) + "\n"
