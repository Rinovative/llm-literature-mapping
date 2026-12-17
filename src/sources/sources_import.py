"""Import of PDFs that no work names: identified by their own DOI, then attached to their work or filed as a new work.

Responsibilities:
  - Read the given PDFs (a folder recursively, every file with a `.pdf` suffix in sorted order) and decide each one:
    `filed` (a work's record holds its sha256), `no_text` (its first pages hold no text), `unidentified` (no DOI, a DOI
    the identification rejects, a PDF identity check other than `match` or found authors whose citation label does not
    read back to them, with the reason), `attached` (the one work that holds the found OpenAlex id or DOI and declares no
    PDF), `conflict` (that work stores another OpenAlex id or declares a PDF, another work declares its bare PDF name,
    several works hold the found work, or several PDFs of the run identify the same work) or `created`
  - Build each created work: key and PDF name by `project_keys.assign_names` beside the keys and the retained legacy ids
    of the project, the metadata a first identification sets, the citation label `A (Y)`, `A, B (Y)` or `A, B et al. (Y)`
    from the author surnames and the year
  - Copy each attached or created PDF flat into `<project>/pdfs/`, add its original path to `reports/pdf_sources.tsv`,
    write the records and publish `<project>/reports/import.md`, in this order

Design principles:
  - Deterministic only: a PDF is identified by its own DOI with the identification's rules
    (`sources_identify.identify_by_pdf_doi`: the title-block gate and the answer of the found work's own DOI), and the
    found work's cleaned metadata must pass `sources_identify.pdf_identity` with `match`; there is no title search,
    since a title read from a PDF is no record title
  - Bibliographic fields are set only on a created work, from a `match`; an attached work only gets its PDF, named by
    its unchanged key, so its next identification decides its fields from that PDF; no key or PDF name changes and no
    PDF is overwritten
  - One writer per project: the whole run holds the project lock (`common.locks.PROJECT_LOCK`, an empty file that stays)
    and needs a project folder on a local file system, as the identification and the review's apply do
  - Fail closed before any write: every PDF is decided, every new or changed record validated alone and with the whole
    project (`project_store.validate_records`), every target PDF found free or holding the PDF's bytes and every new
    row of the PDF source list checked; a refused input, a changed file or a failed request changes nothing
  - A rerun completes an interrupted run: a target that holds the PDF's bytes counts as copied, the source list is the
    union of its rows by work key (a row of the work with other values refuses), and a PDF counts as `filed` only once
    its record holds it, which is written after its PDF and its source row

This module does NOT:
  - Search titles, change an existing work's bibliographic fields, move or delete the given PDFs or recover the text of
    a PDF without one

Notes:
  Original path:
    the path of a given file as given, of a file in a given folder as the folder joined with its relative path, in
    POSIX form; the report (as `sources_identify.literal` writes it, whitespace kept) and the `legacy_path` column of
    `reports/pdf_sources.tsv` hold it.
  `reports/pdf_sources.tsv`:
    the migration's file (`project_store.PDF_SOURCES`, lines by `project_store.pdf_sources_row`); the import keeps its
    rows and adds one per attached or created PDF whose work has none; a missing file is started with the header.

"""

import hashlib
import os
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from src import common
from src.project import project_keys as keys
from src.project import project_schema as schema
from src.project import project_store as store

from . import sources_http as http
from . import sources_identify as identify
from . import sources_openalex as openalex

Outcome = Literal["filed", "no_text", "unidentified", "attached", "conflict", "created"]
_REPORT = Path("reports") / "import.md"
_FILING = frozenset({"attached", "created"})  # the outcomes that file the PDF in the project
_ET_AL_FROM = 3  # authors from which the citation label says "et al."
_NO_YEAR = "n.d."
_HELD = "another import, identification or review apply runs on the project"


@dataclass(frozen=True, slots=True)
class PdfResult:
    """Outcome of one given PDF.

    Attributes
    ----------
    source : str
        Original path (module Notes).
    sha256 : str
        Hex digest of the PDF bytes.
    outcome : Outcome
        The decision.
    key : str | None
        The work the PDF is filed with, attached to or created as, or the work a conflict names; None otherwise.
    pdf_name : str | None
        The PDF name in `<project>/pdfs/` of a filed, attached or created PDF; None otherwise.
    reason : str
        Why the PDF is unidentified or a conflict; empty otherwise.

    """

    source: str
    sha256: str
    outcome: Outcome
    key: str | None = None
    pdf_name: str | None = None
    reason: str = ""


@dataclass(frozen=True, slots=True)
class ImportReport:
    """Outcomes per given PDF in input order and the path of the report."""

    pdfs: tuple[PdfResult, ...]
    path: Path

    def counts(self) -> dict[str, int]:
        """Return the number of PDFs per outcome."""
        return dict(sorted(Counter(result.outcome for result in self.pdfs).items()))


@dataclass(frozen=True, slots=True)
class _Found:
    """A PDF identified with `match`: the found work, the metadata a first identification sets and the DOIs that name it."""

    work: openalex.SourceWork
    metadata: dict[str, Any]
    dois: frozenset[str]


def _given(pdfs: Sequence[Path]) -> list[tuple[Path, str]]:
    """Return each given PDF file with its original path: a folder's files with a `.pdf` suffix in sorted order, a file as given."""
    found: list[tuple[Path, str]] = []
    for path in pdfs:
        files = sorted(file for file in path.rglob("*") if file.suffix.lower() == ".pdf" and file.is_file()) if path.is_dir() else [path]
        found += [(file, file.as_posix()) for file in files]
    return found


def _identify(client: http.JsonClient, path: Path) -> tuple[Outcome, str, _Found | None]:
    """Return a PDF's outcome before the PDFs of the run are settled, the reason and the found work.

    The outcome is `created` for a work identified with PDF check `match`, else `no_text` or `unidentified`.
    """
    head = identify.load_texts(path, client.cache).pages[: identify.TEXT_PAGES]
    if not "".join(head).strip():
        return "no_text", "", None
    doi, work, reason = identify.identify_by_pdf_doi(client, head)
    if work is None:
        return "unidentified", f"DOI {doi}: {reason}" if doi else reason, None
    metadata = identify.identified_metadata(work)
    check = identify.pdf_identity(schema.Work.model_construct(metadata=schema.Metadata.model_validate(metadata)), head)
    if check.status != "match":
        return "unidentified", f"PDF identity {check.status} with {work.source} {work.id or work.doi}: {check.detail}", None
    return "created", "", _Found(work, metadata, frozenset(value for value in (doi, work.doi) if value))


def _holders(found: _Found, works: Mapping[str, schema.Work]) -> list[str]:
    """Return the keys of the works that hold the found work's OpenAlex id or one of its DOIs."""
    return [
        key
        for key, work in works.items()
        if (found.work.id is not None and work.metadata.openalex_id == found.work.id) or openalex.normalize_doi(work.metadata.doi or "") in found.dois
    ]


def _citation(metadata: Mapping[str, Any]) -> tuple[str, keys.CitationAuthors]:
    """Return the citation label from the first two author surnames and the year, and those authors.

    Refuse a label that `parse_citation_label` reads back to other surnames or another et-al flag, since the key is built
    from the authors the label names.
    """
    surnames = [name.split()[-1] for name in metadata["authors"]]
    authors = keys.CitationAuthors(tuple(surnames[:2]), et_al=len(surnames) >= _ET_AL_FROM)
    label = f"{', '.join(authors.names)}{' et al.' if authors.et_al else ''} ({_NO_YEAR if metadata['year'] is None else metadata['year']})"
    if (read := keys.parse_citation_label(label)) != authors:
        msg = f"the label {label!r} reads back to the surnames {list(read.names)}{' et al.' if read.et_al else ''}"
        raise ValueError(msg)
    return label, authors


def _settle(found: Mapping[int, _Found], results: list[PdfResult], works: Mapping[str, schema.Work]) -> dict[int, str]:
    """Set `conflict` in `results` for each found PDF that cannot go to its one holder; return the holder of each that can.

    A found PDF that no work holds stays `created`.
    """
    identity = {index: item.work.id or item.work.doi or "" for index, item in found.items()}
    twins = Counter(identity.values())
    holders = {index: _holders(item, works) for index, item in found.items()}
    claims = Counter(held[0] for held in holders.values() if len(held) == 1)
    declared = {work.metadata.pdf.name.casefold(): (key, work.metadata.pdf.name) for key, work in works.items() if work.metadata.pdf}
    attached: dict[int, str] = {}
    for index, item in found.items():
        held, found_id = holders[index], item.work.id
        key = held[0] if len(held) == 1 else None
        if twins[identity[index]] > 1:
            others = ", ".join(results[other].source for other in found if other != index and identity[other] == identity[index])
            key, reason = None, f"identifies the same work {identity[index]} as {others}"
        elif len(held) > 1:
            reason = f"work {identity[index]} is held by the works {', '.join(held)}"
        elif key is None:
            continue
        elif claims[key] > 1:
            reason = f"another PDF of the run identifies work {key} too"
        elif found_id is not None and (stored := works[key].metadata.openalex_id) not in (None, found_id):
            reason = f"identity conflict: work {key} holds OpenAlex id {stored}, the PDF identifies {found_id}"
        elif (pdf := works[key].metadata.pdf) is not None:
            reason = f"work {key} holds the PDF {pdf.name}"
        elif (owner := declared.get(f"{key}.pdf".casefold())) is not None:
            reason = f"work {owner[0]} declares the PDF name {owner[1]}"
        else:
            attached[index] = key
            continue
        results[index] = replace(results[index], outcome="conflict", key=key, reason=reason)
    return attached


def _create(found: Mapping[int, _Found], results: list[PdfResult], works: Mapping[str, schema.Work], changed: dict[str, schema.Work]) -> None:
    """Add a new work to `changed` for each found PDF, in input order, and set its outcome in `results`.

    A PDF whose found authors give no citation label that reads back to them is `unidentified` with the reason.
    """
    creating: list[tuple[int, str, keys.CitationAuthors]] = []
    for index, item in found.items():
        try:
            creating.append((index, *_citation(item.metadata)))
        except ValueError as error:
            results[index] = replace(results[index], outcome="unidentified", reason=f"no citation label from the found authors: {error}")
    existing: dict[str, str | None] = {work.legacy_id: None for work in works.values()}  # reserved like keys: a new legacy id is the key
    existing |= {key: work.metadata.pdf.name if work.metadata.pdf else None for key, work in works.items()}
    entries = [(found[index].metadata["year"], authors, found[index].metadata["title"]) for index, _, authors in creating]
    for (index, label, _), names in zip(creating, keys.assign_names(entries, existing), strict=True):
        metadata = found[index].metadata | {"citation_label": label, "pdf": {"name": names.pdf_name, "sha256": results[index].sha256}}
        record = {"key": names.key, "legacy_id": names.key, "metadata": metadata, "classification": {"core": False}}
        changed[names.key] = schema.Work.model_validate(record | {"display": {"title": metadata["title"]}})
        results[index] = replace(results[index], outcome="created", key=names.key, pdf_name=names.pdf_name)


def _copies(project: Path, files: Sequence[Path], results: Sequence[PdfResult]) -> dict[Path, bytes]:
    """Return the bytes of each attached or created PDF by its target path; a target that holds these bytes is left out.

    Refuse a target that holds other bytes and a given PDF whose bytes changed since it was decided.
    """
    copies: dict[Path, bytes] = {}
    for file, result in zip(files, results, strict=True):
        if result.outcome not in _FILING or result.pdf_name is None:
            continue
        target, data = project / "pdfs" / result.pdf_name, file.read_bytes()
        if hashlib.sha256(data).hexdigest() != result.sha256:
            msg = f"PDF {result.source} changed while it was read"
            raise ValueError(msg)
        if not target.exists(follow_symlinks=False):
            copies[target] = data
        elif hashlib.sha256(target.read_bytes()).hexdigest() != result.sha256:
            msg = f"PDF {result.source}: {target} exists with other bytes and is never overwritten"
            raise FileExistsError(msg)
    return copies


def _sources_text(project: Path, results: Sequence[PdfResult]) -> str | None:
    """Return `reports/pdf_sources.tsv` with a row for each attached or created PDF whose work has none, None without such a row.

    A missing file starts with the header; a row of the work with other values refuses.
    """
    path = project / store.PDF_SOURCES
    text = path.read_text(encoding="utf-8") if path.exists() else store.pdf_sources_row(store.PDF_SOURCES_HEADER)
    rows = {line.split("\t", 1)[0]: line + "\n" for line in text.split("\n")[1:] if line}
    new = {
        result.key: store.pdf_sources_row((result.key, result.pdf_name, result.source, result.sha256))
        for result in results
        if result.outcome in _FILING and result.key and result.pdf_name
    }
    if clashes := sorted(key for key, row in new.items() if rows.get(key, row) != row):
        msg = f"{path}: the rows of the works {clashes} hold other values than this import gives"
        raise ValueError(msg)
    added = "".join(row for key, row in new.items() if key not in rows)
    return text + ("" if text.endswith("\n") else "\n") + added if added else None


def import_pdfs(
    project: Path,
    pdfs: Sequence[Path],
    cache: Path,
    *,
    env: Mapping[str, str] = os.environ,
    transport: http.Transport = http.fetch,
) -> ImportReport:
    """Identify PDFs that no work names, file the PDFs, write the records and publish `<project>/reports/import.md`.

    Parameters
    ----------
    project : Path
        Project folder on a local file system; PDFs are filed in `<project>/pdfs/`.
    pdfs : Sequence[Path]
        PDF files and folders; a folder is read recursively for files with a `.pdf` suffix, in sorted order.
    cache : Path
        Existing cache folder outside the project folder, the identification's (`sources_identify` Notes).
    env : Mapping[str, str]
        Environment that may hold `OPENALEX_API_KEY`; without it the shared quota applies.
    transport : http.Transport
        The request function; tests inject a fake.

    Returns
    -------
    ImportReport
        The outcome of every given PDF in input order and the report path.

    Raises
    ------
    ValueError
        If the cache folder lies inside the project folder, the project does not load before or after the writes, PDFium
        cannot read a PDF, a PDF changes while read, a new or changed record is invalid, or `reports/pdf_sources.tsv`
        holds a row of an attached or created work with other values; nothing is written then.
    RuntimeError
        If another holder, in this or another process, holds the project lock or the project folder lies on no local
        file system (`common.locks`); nothing is written then.
    FileNotFoundError
        If a given path or the cache folder is missing.
    FileExistsError
        If a target PDF in `<project>/pdfs/` holds other bytes, or `reports` or `pdfs` is no folder; nothing is written then.
    SourceError
        If a request fails or an answer is refused; nothing is written then.

    Notes
    -----
    The whole run holds the project lock. The PDFs, the source rows, the records and last the report are published once
    every outcome is known and every check passed; when a publication fails, the error propagates and a rerun with the
    same PDFs completes the run (module Design principles).

    """
    common.locks.require_local(project)
    with common.locks.hold(project / common.locks.PROJECT_LOCK, _HELD):
        client = identify.cache_client(project, cache, env, transport)
        loaded = store.load_project(project)
        given = _given(pdfs)
        filed = {pdf.sha256: (key, pdf.name) for key, work in loaded.works.items() if (pdf := work.metadata.pdf) and pdf.sha256}
        results: list[PdfResult] = []
        found: dict[int, _Found] = {}
        for index, (path, source) in enumerate(given):  # every request before any write
            sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
            if sha256 in filed:
                results.append(PdfResult(source, sha256, "filed", *filed[sha256]))
                continue
            outcome, reason, item = _identify(client, path)
            results.append(PdfResult(source, sha256, outcome, reason=reason))
            if item is not None:
                found[index] = item
        changed: dict[str, schema.Work] = {}
        for index, key in _settle(found, results, loaded.works).items():
            data = loaded.works[key].model_dump(mode="json")
            data["metadata"]["pdf"] = {"name": f"{key}.pdf", "sha256": results[index].sha256}  # every key reserves its bare PDF name (D6)
            changed[key] = schema.Work.model_validate(data)
            results[index] = replace(results[index], outcome="attached", key=key, pdf_name=f"{key}.pdf")
        _create({index: item for index, item in found.items() if results[index].outcome == "created"}, results, loaded.works, changed)
        store.validate_records(loaded.settings, loaded.taxonomy, dict(loaded.works) | changed, loaded.resources)
        copies, sources = _copies(project, [path for path, _ in given], results), _sources_text(project, results)
        report = ImportReport(tuple(results), project / _REPORT)
        for folder in (report.path.parent, project / "pdfs"):
            folder.mkdir(exist_ok=True)
        for target, content in copies.items():  # the order that lets a rerun complete an interrupted run (module Design principles)
            common.files.write_new_bytes(target, content)
        if sources is not None:
            common.files.replace_text(project / store.PDF_SOURCES, sources)
        for key, record in changed.items():
            store.write_record(project / "works" / f"{key}.yaml", record)
        common.files.replace_text(report.path, render_import_report(report))
        store.load_project(project)
    return report


def render_import_report(report: ImportReport) -> str:
    """Return the report as Markdown in English: the counts per outcome, then one row per PDF in input order."""
    lines = ["# Import report", "", "| Outcome | PDFs |", "| --- | ---: |", *(f"| {name} | {count} |" for name, count in report.counts().items())]
    rows = [(identify.literal(result.source), result.outcome, result.key, result.pdf_name, result.reason) for result in report.pdfs]
    return "\n".join([*lines, *identify.table("PDFs", ["Original path", "Outcome", "Work", "PDF name", "Reason"], rows)]) + "\n"
