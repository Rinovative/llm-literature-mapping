"""Import of PDFs in one mechanical pass: each is attached to the work its own DOI identifies, filed as a new work, or left with its reason.

Responsibilities:
  - Read the given PDF files and folders, or without any the project's `inbox/` and `records/fetched/` (module Notes), a folder
    recursively with every file of suffix `.pdf` in sorted order, other files skipped
  - Decide each PDF in input order (module Notes: outcomes): `duplicate` when a work holds its sha256 (also one filed
    earlier in the same import), `no_text` without a usable text layer on its first pages (blank or garbled), else
    identify it by its fetch receipt (module Notes) or else by its own DOI (`sources_identify.identify_by_pdf_doi`,
    OpenAlex with Crossref as fallback), or where that gives no work by its title among the works without PDF and the
    candidates no work with a PDF holds (module Notes: title route); a PDF without an own DOI or known title, whose DOIs
    or title name several works, without a provider answer, with an invalid receipt or whose request fails is
    `unidentified`
  - Guard the filing by a title match (`sources_identify.pdf_title_score` of the target's title on the first pages, at
    least `sources_identify.PDF_TITLE_SIMILARITY`, else `mismatch`); attach the PDF to the one work that holds the found
    OpenAlex id or DOI and declares no PDF, under the bare name `<key>.pdf` (`attached_name`, which `store` shares with
    the title check `title_problem`), or file it as a new work with the metadata
    as the provider gives it (`sources_identify.identified_metadata`) and its publication data, a conference paper with
    the year of its conference (`sources_publication.enrich`; a failed lookup leaves them out with the warning as the
    reason of the `created` PDF), its key and PDF name by the family rule
    (`project_keys.display_families`, `citation_authors`, `assign_names` next to the keys, legacy ids, PDF names and the
    files below `pdfs/`, `project_pdfs.pdf_files`); a PDF whose filing is refused (several holders, a holder with a PDF,
    an excluded candidate, a held name, a record that gives no key or does not validate) is `refused`
  - Copy each filed PDF into `<project>/pdfs/`, write its record with the PDF's source (`pdf_source`, which `store`
    shares: the download address of a fetched PDF, else its bare file name), and publish
    `<project>/records/reports/import.md` with the counts, one row per PDF and the text recovery and
    rerun commands of the `no_text` PDFs (the rerun naming `--env-file <absolute path>` exactly when the import was
    given one), the route of an attached or created PDF where it is not the DOI, and the archives found in the read
    folders as not read; then move the project's PDFs into their folders (`project_pdfs.file_pdfs`)
  - After that report, empty the project's own `inbox/` and `records/fetched/` of every PDF it filed or found filed
    (`_remove_filed`, module Notes: removal), and publish the report again with what was removed

Design principles:
  - No PDF is filed under a work that is not its own: on any doubt (two DOIs, two records with one title, a title only
    in the abstract) it stays where it is with its reason
  - Mechanical and trusting: no staging and no title-page or identity check beyond the title match; outputs are a
    first overview, and a PDF the import cannot file stays where it is, so the agent can add it with `store` (`new`
    or the `key` of a work without PDF, plus `pdf`)
  - One writer per project: the whole import holds the project lock (`common.locks.hold_project`) on a project on a
    local file system; every file is written through the project's
    slot (`common.paths.SLOT`) by the atomic writers, per PDF in the order PDF copy, record, so a PDF counts
    as filed only once its record holds it
  - Rerun after an interruption: a copy below `pdfs/` that no work declares and that holds a PDF's bytes is that PDF's
    own (not reserved for its names, not written again)
  - A failure of one PDF is its outcome, never the import's; the import refuses only for the project or the call (a
    given path that does not exist, a held lock, a cache folder inside a project or missing, a project that does not
    load, `reports` or `pdfs` that is no folder, a failed write)

This module does NOT:
  - Search titles online (the title route compares the PDF's text with titles the project already holds), run OCR, change
    an existing work's metadata, read an archive, or move or delete a PDF outside the project's `inbox/` and
    `records/fetched/`, an unfiled PDF, a receipt or any other file

Notes:
  Original path:
    the path of a given file as given, of a file in a folder as the folder joined with its relative path, in POSIX
    form; only the report holds it (as `sources_identify.literal` writes it), no record.
  Outcomes:
    `duplicate`, `attached` and `created` name the work and PDF name; `no_text`, `unidentified`, `mismatch` and `refused`
    leave the PDF where it is with the reason. A `no_text` PDF is recovered by `literature-evidence-map recover-texts
    --cache <cache>/pages <PDF>` (on ICE in a Slurm job step), after which a new import takes it.
  Fetch receipt:
    a PDF whose real path lies directly in the real `<project>/records/fetched/` and whose name is the `pdf` of the receipt
    `<candidate>.yaml` beside it (`sources_fetch.receipt`, the fetch's own loader) is identified by that receipt's
    `candidate` (`sources_openalex.work_by_id`) instead of its own DOI; filing, title guard and refusals stay the same. A
    PDF there whose receipt is missing or names another file takes the DOI route; an invalid receipt leaves it
    `unidentified` with the receipt's error, and an id OpenAlex does not know with the id.
  Title route:
    only where the DOI route gives no work and no conflict: a PDF whose DOIs name several works with its title stays
    where it is. The PDF's title text (`sources_identify.title_words`) is searched for each known title of at least 30
    letters: titles of works without PDF and of candidates no work with a PDF holds (a candidate a work holds is that
    work's record). The longest title there is the answer where it counts by the title rule the DOI route follows too
    (`sources_identify.title_counts`); several records with it, or with a title of its length there, are a conflict the
    reason names. A work is attached as by DOI, a candidate is identified by `sources_openalex.work_by_id` of its id; the
    report names the route `by title`. The candidate ledger is loaded once, when the first PDF needs it, and the index is
    not updated as PDFs are filed.
  Archives:
    a file of suffix `.zip`, `.7z`, `.rar`, `.tar`, `.gz` or `.tgz` in a read folder is never opened; the report lists it
    as not read.
  Default folders:
    `<project>/inbox/` (the user's PDFs) and `<project>/records/fetched/` (the fetch's PDFs beside their receipts),
    each where it exists.
  Removal:
    an attached, created or duplicate PDF is deleted when its real path lies below the project folder's own `inbox/` or
    `records/fetched/` (a symbolic link, a file a linked folder leads to and one of a project in there are left), it still holds the bytes the import
    read, and the file below `pdfs/` of a stored work with that sha256 has just been read back with it; without such a
    file it stays, with that reason. The folders inside `inbox/` a removal leaves empty go too.

"""

import contextlib
import dataclasses
import hashlib
import itertools
import os
import shlex
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, Literal

from literature_evidence_map import common, evidence
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_keys as keys
from literature_evidence_map.project import project_pdfs
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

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
_ARCHIVES = (".zip", ".7z", ".rar", ".tar", ".gz", ".tgz")  # module Notes: archives
_TITLE_LETTERS = 30  # the fewest letters a known title has to take part in the title route
_BY_TITLE = "by title"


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
        Why the PDF stays where it is; for an `attached` or `created` PDF its route where it is not the DOI (`by title`),
        for a `created` work also why it has no publication data (a failed lookup); why a filed PDF was not removed for
        want of a verified copy; empty otherwise.
    removed : bool
        Whether the PDF was deleted from `inbox/` or `records/fetched/` (module Notes: removal).

    """

    source: str
    sha256: str
    outcome: Outcome
    key: str | None = None
    pdf_name: str | None = None
    reason: str = ""
    removed: bool = False


@dataclass(frozen=True, slots=True)
class ImportReport:
    """Outcomes of the PDFs in input order, the report path, the commands of a pending text recovery and the archives not read."""

    pdfs: tuple[PdfResult, ...]
    path: Path
    commands: tuple[str, ...] = ()
    archives: tuple[str, ...] = ()

    def counts(self) -> dict[str, int]:
        """Return the number of PDFs per outcome."""
        return dict(sorted(Counter(result.outcome for result in self.pdfs).items()))

    def removed(self) -> int:
        """Return the number of PDFs removed from `inbox/` and `records/fetched/`."""
        return sum(result.removed for result in self.pdfs)


class _Filing:
    """The loaded project during the import: its records and the names in `pdfs/`, each updated as a PDF is filed."""

    def __init__(self, project: Path) -> None:
        """Load the project (ValueError when it does not load), its names in `pdfs/` and the undeclared copies there."""
        loaded = store.load_project(project)
        self.project, self.slot = project, project / common.paths.SLOT
        self.settings, self.taxonomy, self.resources, self.exclusions = loaded.settings, loaded.taxonomy, loaded.resources, loaded.exclusions
        self.works: dict[str, schema.Work] = dict(loaded.works)
        found = project_pdfs.pdf_files(project)
        self.files = sorted(found)
        self.filed = {pdf.sha256: (key, pdf.name) for key, work in self.works.items() if (pdf := work.metadata.pdf) and pdf.sha256}
        declared = {work.metadata.pdf.name for work in self.works.values() if work.metadata.pdf}
        self.copies = {  # module Design principles: rerun after an interruption
            hashlib.sha256(path.read_bytes()).hexdigest(): name for name, path in found.items() if name not in declared
        }

    @cached_property
    def titles(self) -> dict[str, dict[tuple[str, str], str]]:
        """Return the known titles (module Notes: title route) as letters, each with its records and the letters of their first author's surname.

        A record is `("work", key)` or `("candidate", id)`. Built at first use from the works and the candidate ledger
        (ValueError when it is invalid).
        """
        works, index = self.works, dict[str, dict[tuple[str, str], str]]()
        records = [(work.metadata.title, work.metadata.authors, ("work", key)) for key, work in works.items() if work.metadata.pdf is None]
        holders = candidates.holders(works)
        for candidate in candidates.load(self.project, self.exclusions).candidates.values():
            holder = holders.of(candidate)
            if holder is None:
                records.append((candidate.title, candidate.authors, ("candidate", candidate.id)))
            elif works[holder].metadata.pdf is None:  # a candidate and the work that holds it are one record
                records.append((candidate.title, candidate.authors, ("work", holder)))
        for title, authors, record in records:
            letters, surname = identify.title_key(title, authors)
            if len(letters) >= _TITLE_LETTERS:
                index.setdefault(letters, {}).setdefault(record, surname)
        return index

    def by_title(self, head: Sequence[str]) -> tuple[str, str] | None:
        """Return the one record of the longest known title in the PDF's title text if that title counts (`sources_identify.title_counts`), else None.

        Raises
        ------
        ValueError
            If it counts, but several records hold it or a title of its length there.

        """
        words = identify.title_words(head)
        text = "".join(words)
        known = [title for title in self.titles if title in text]
        longest = [title for title in known if len(title) == max(map(len, known))]
        records = {record: identify.title_counts(title, surname, words) for title in longest for record, surname in self.titles[title].items()}
        if not any(records.values()):
            return None
        if len(records) > 1:
            msg = f"several records hold its title: {', '.join(name for _, name in records)}"
            raise ValueError(msg)
        return next(iter(records))

    def _held_names(self, sha256: str) -> list[str]:
        """Return the names in `pdfs/` but the PDF's own undeclared copy."""
        return [name for name in self.files if name != self.copies.get(sha256)]

    def attach(self, result: PdfResult, key: str, data: bytes) -> PdfResult:
        """File the PDF with the work under its attached name (`attached_name`) unless another work or a file holds it."""
        name, holder = attached_name(key, self.works, self._held_names(result.sha256))
        if holder is not None:
            return _left(result, "refused", f"the PDF name {name} is held by {holder}", key)
        record = self.works[key].model_dump(mode="json")
        record["metadata"]["pdf"] = self._pdf(result, name)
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
        values["pdf"] = self._pdf(result, names.pdf_name)
        record = {"key": names.key, "legacy_id": names.key, "metadata": values, "classification": {"core": False}}
        record["display"] = {"title": values["title"]}
        return self._file(_named(result, "created", names.key, names.pdf_name), record, data)

    def _pdf(self, result: PdfResult, name: str) -> dict[str, str]:
        """Return the record's PDF entry (JSON of `schema.PdfFile`) of a PDF filed under the name."""
        return {"name": name, "sha256": result.sha256, "source": pdf_source(self.project, Path(result.source), result.sha256)}

    def _file(self, result: PdfResult, data: Mapping[str, Any], content: bytes) -> PdfResult:
        """Validate the record next to the project, then write the PDF and the record; refused without a write."""
        key, name = result.key or "", result.pdf_name or ""
        try:
            record = schema.Work.model_validate(data)
            store.validate_records(self.settings, self.taxonomy, self.works | {key: record}, self.resources)
        except ValueError as error:
            return _left(result, "refused", f"its record is refused: {error}", key)
        if self.copies.get(result.sha256) != name:
            common.files.write_new_bytes(self.project / common.paths.PDFS / name, content, temporary=self.slot)
            self.files.append(name)
        store.write_record(self.project / common.paths.WORKS / f"{key}.yaml", record, temporary=self.slot)
        self.works[key], self.filed[result.sha256] = record, (key, name)
        self.copies.pop(result.sha256, None)
        return result


def _left(result: PdfResult, outcome: Outcome, reason: str, key: str | None = None) -> PdfResult:
    return PdfResult(result.source, result.sha256, outcome, key=key, reason=reason)


def _named(result: PdfResult, outcome: Outcome, key: str, pdf_name: str) -> PdfResult:
    return PdfResult(result.source, result.sha256, outcome, key, pdf_name)


def _given(project: Path, paths: Sequence[Path]) -> tuple[list[tuple[Path, str]], tuple[str, ...]]:
    """Return each PDF file with its original path and the original paths of the archives in the folders.

    A folder gives its files of suffix `.pdf` in sorted order, a file is taken as given; without paths the default
    folders that exist (module Notes).

    Raises
    ------
    FileNotFoundError
        If a given path does not exist: a usage error of the call, not a failure of one PDF.

    """
    found: list[tuple[Path, str]] = []
    archives: list[str] = []
    for path in paths or [folder for name in _DEFAULT_FOLDERS if (folder := project / name).is_dir()]:
        if not path.exists():
            msg = f"the given path {path} does not exist"
            raise FileNotFoundError(msg)
        files = sorted(file for file in path.rglob("*") if file.suffix.lower() == ".pdf" and file.is_file()) if path.is_dir() else [path]
        found += [(file, file.as_posix()) for file in files]
        if path.is_dir():
            archives += sorted(file.as_posix() for file in path.rglob("*") if file.name.lower().endswith(_ARCHIVES) and file.is_file())
    return found, tuple(archives)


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


def pdf_source(project: Path, path: Path, sha256: str) -> str:
    """Return where a filed PDF came from (`schema.PdfFile.source`): the address its fetch receipt records, else its bare file name.

    Raises
    ------
    ValueError
        If the receipt of the PDF's candidate is invalid (`sources_fetch.receipt`).

    """
    known = _fetch_receipt(project, path)
    addresses = [attempt.url for attempt in (known.attempts if known else []) if attempt.sha256 == sha256]
    return addresses[-1] if addresses else path.name.rpartition("\\")[2]


def _import(filing: _Filing, client: http.JsonClient, path: Path, source: str) -> PdfResult:
    """Decide one PDF and file it where it goes (module Responsibilities)."""
    try:
        data = path.read_bytes()
    except OSError as error:
        return PdfResult(source, "", "unidentified", reason=f"cannot be read: {error}")
    result = PdfResult(source, hashlib.sha256(data).hexdigest(), "unidentified")
    if (held := filing.filed.get(result.sha256)) is not None:
        return _named(result, "duplicate", *held)
    route, own = "", None  # own: the key of a work the title route attaches to
    try:
        known = _fetch_receipt(filing.project, path)
        texts = identify.load_texts(path, client.cache)
        head = evidence.text.usable_pages(texts)[: identify.TEXT_PAGES]
        if not any(page.strip() for page in head):
            return _left(result, *_textless(texts))
        if known is None:
            doi, found, why = identify.identify_by_pdf_doi(client, head, identify.pdf_metadata(data))
            if found is None and (hit := filing.by_title(head)) is not None:  # module Notes: title route
                (kind, name), route, doi = hit, _BY_TITLE, None
                if kind == "work":
                    own = name
                else:
                    found, why = openalex.work_by_id(client, name), f"OpenAlex knows no work {name} (its title match)"
        else:  # module Notes: fetch receipt
            doi, found, why = None, openalex.work_by_id(client, known.candidate), f"OpenAlex knows no work {known.candidate} (its fetch receipt)"
    except (ValueError, http.SourceError) as error:
        # PDFium cannot read it, its DOIs or title name several works, or a request failed, which a rerun sends again
        return _left(result, "unidentified", str(error))
    if own is not None:
        return _routed(_attach(filing, result, own, head, data), route)
    if found is None:
        return _left(result, "unidentified", f"{why} ({doi})" if doi else why)
    return _routed(_place(filing, client, result, found, {value for value in (doi, found.doi) if value}, head, data), route)


def _attach(filing: _Filing, result: PdfResult, key: str, head: Sequence[str], data: bytes) -> PdfResult:
    """Attach an identified PDF to the work, unless the work holds a PDF or its title is not on the PDF's first pages."""
    if (pdf := filing.works[key].metadata.pdf) is not None:
        return _left(result, "refused", f"work {key} holds the PDF {pdf.name}", key)
    if problem := title_problem(filing.works[key].metadata.title, head):
        return _left(result, "mismatch", f"identified as work {key}, but its {problem}", key)
    return filing.attach(result, key, data)


def _routed(result: PdfResult, route: str) -> PdfResult:
    """Return an attached or created result with its route (module Notes: title route) ahead of its reason."""
    if not route or result.outcome not in {"attached", "created"}:
        return result
    return dataclasses.replace(result, reason="; ".join(filter(None, [route, result.reason])))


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
        return _attach(filing, result, holders[0], head, data)
    if reason := next((item.reason for item in filing.exclusions if item.id == found.id), None):
        return _left(result, "refused", f"identified as {found.id}, which {common.paths.EXCLUSIONS_FILE} leaves out: {reason}")
    metadata = identify.identified_metadata(found)
    if problem := title_problem(metadata["title"], head):
        return _left(result, "mismatch", f"identified as {found.id or found.doi}, but its {problem}")
    metadata, warning = publication.enrich(client, found, metadata)
    created = filing.create(result, metadata, data)
    return dataclasses.replace(created, reason=warning) if warning and created.outcome == "created" else created


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _remove_filed(project: Path, works: Mapping[str, schema.Work], pdfs: Sequence[tuple[Path, PdfResult]]) -> tuple[PdfResult, ...]:
    """Delete each filed PDF from the project's own `inbox/` and `records/fetched/` (module Notes: removal) and return the results.

    `works` are the stored works, loaded after the filing. A PDF that cannot be read or deleted stays.
    """
    root = Path(os.path.realpath(project))
    inbox, fetched = root / common.paths.INBOX, root / common.paths.FETCHED
    copies = project_pdfs.pdf_files(project)
    stored = {pdf.sha256: copies[pdf.name] for work in works.values() if (pdf := work.metadata.pdf) and pdf.sha256 and pdf.name in copies}
    results = []
    for given, result in pdfs:
        path = Path(os.path.realpath(given.parent)) / given.name  # the file's own entry, so that a link is seen as one
        own = (path.is_relative_to(inbox) or path.is_relative_to(fetched)) and common.locks.enclosing_project(path.parent) == root
        done = result
        if own and result.outcome in {"duplicate", "attached", "created"} and not path.is_symlink():
            with contextlib.suppress(OSError):  # it stays
                if (copy := stored.get(result.sha256)) is None or _sha256(copy) != result.sha256:
                    reason = f"left in place: {common.paths.PDFS}/ holds no intact file of it"
                    done = dataclasses.replace(result, reason="; ".join(filter(None, [result.reason, reason])))
                elif _sha256(path) == result.sha256:  # not replaced by another file since it was read
                    path.unlink()
                    done = dataclasses.replace(result, removed=True)
        results.append(done)
        if done.removed and path.is_relative_to(inbox):
            with contextlib.suppress(OSError):  # the first folder that still holds an entry ends the walk
                for folder in itertools.takewhile(lambda folder: folder != inbox, path.parents):
                    folder.rmdir()
    return tuple(results)


def _commands(project: Path, cache: Path, results: Sequence[PdfResult], env_file: Path | None) -> tuple[str, ...]:
    """Return the text recovery of the `no_text` PDFs and the import that takes them afterwards as absolute command lines, none without one.

    The import names the import's own environment file (`sources_fetch.env_file_option`); the text recovery takes none.
    """
    scanned = [Path(result.source).absolute() for result in results if result.outcome == "no_text"]
    if not scanned:
        return ()
    recover = ["literature-evidence-map", "recover-texts", "--cache", cache.absolute() / _PAGES, *dict.fromkeys(scanned)]
    rerun = ["literature-evidence-map", "import", "--project", project.absolute(), *fetch.env_file_option(env_file), "--cache", cache.absolute()]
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
    """Decide the PDFs, file each identified one with its work or as a new work, publish the report and remove what is filed (module Notes: removal).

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
    given, archives = _given(project, pdfs)  # before anything is written
    client = identify.cache_client(cache, env, transport)
    with common.locks.hold_project(project, _HELD):
        filing = _Filing(project)
        common.files.ensure_folders(project / common.paths.REPORTS, project / common.paths.PDFS)
        results = tuple(_import(filing, client, path, source) for path, source in given)
        report = ImportReport(results, project / _REPORT, _commands(project, cache, results, env_file), archives)
        common.files.replace_text(report.path, render_import_report(report), temporary=filing.slot)
        stored = store.load_project(project)
        project_pdfs.file_pdfs(project, stored)
        pdfs_read = [(path, result) for (path, _), result in zip(given, results, strict=True)]
        report = dataclasses.replace(report, pdfs=_remove_filed(project, stored.works, pdfs_read))
        common.files.replace_text(report.path, render_import_report(report), temporary=filing.slot)
    return report


def render_import_report(report: ImportReport) -> str:
    """Return the report as Markdown in English: the counts per outcome and of the removed PDFs, one row per PDF in input order, the text recovery."""
    lines = ["# Import report", "", "| Outcome | PDFs |", "| --- | ---: |", *(f"| {name} | {count} |" for name, count in report.counts().items())]
    lines += ["", f"Removed from `{common.paths.INBOX}/` and `{common.paths.FETCHED}/`, since `{common.paths.PDFS}/` holds them: {report.removed()}"]
    rows = [
        (identify.literal(result.source), result.outcome, result.key, result.pdf_name, result.reason, "yes" if result.removed else None)
        for result in report.pdfs
    ]
    lines += identify.table("PDFs", ["Original path", "Outcome", "Work", "PDF name", "Reason", "Removed"], rows)
    if any(result.outcome in {"unidentified", "mismatch", "refused"} for result in report.pdfs):
        hint = "A PDF left with its reason can be added with `literature-evidence-map store` (`pdf` with `new` or the `key` of a work without PDF)."
        lines += ["", hint]
    if report.archives:
        lines += ["", "## Archives not read", "", *(f"- {identify.literal(archive)}: not read" for archive in report.archives)]
        lines += ["", "Unpack an archive and import its PDFs."]
    if report.commands:
        intro = "Recover the text of the `no_text` PDFs, then import them again"
        lines += ["", "## Text recovery", "", f"{intro}:", "", "```bash", *report.commands, "```"]
    return "\n".join(lines) + "\n"
