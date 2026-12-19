"""Import of PDFs that no work names: attached to their work, or staged, identified, title-page checked and filed as a new work.

Responsibilities:
  - Read the given PDFs (a folder recursively, every file with a `.pdf` suffix in sorted order), then every candidate
    the intake retains that is not filed (by sha256; its given file may be gone), and decide each one: `filed` (a
    work's record holds its sha256), `attached` (identified by its own DOI with PDF identity `match`, or a pending
    candidate of the intake without persisted names by the identification its stage holds, with PDF identity `match`
    against its snapshot's current page texts or identity evidence bound to them (`sources_identify.evidenced`, a
    version selected under another title) and without a request or an agent call, as the work of the one record
    that holds the found OpenAlex id or DOI and declares no PDF), `conflict` (that work stores another OpenAlex id or
    declares a PDF, another work declares its bare PDF name or a file in `pdfs/` holds it in other case, several works
    hold the found work, another PDF of the run that is no twin goes to that work too, or a twin goes first, module
    Notes: twins), `created` or `pending` (with the reason)
  - Take every other PDF through the intake (module Notes), found twins that would attach included (module Notes:
    twins): a staged one-work project outside the project under a temporary key, usable text on its first pages (else
    pending with the reason of module Notes, Text on the first pages: a blank or garbled text layer `OCR pending` with
    the commands of the text recovery and of the rerun in the report), the identification
    (`sources_identify.identify_works`, by the PDF's own DOI or by an accepted identity proposal: a row the review
    selected or the PDF alone, while a lookup only pins rows for the next run's review), the
    title-page check (`review.run.run` with `items="metadata"`, then `review.apply.apply`, or `recover` after a
    crash), until it is identified, its four bibliographic checks are current and its key surnames transliterate
    (`project_rekey.classify`; ready); else, or when its stage fails, it stays pending with the reason. An import with
    PATH advances only the retained candidates it gives (as a file or inside a given folder; Rino's decision 29.2) and
    makes no identification request and no agent call for any other one, which the publication still decides: one
    decided as a found PDF can attach, wait or meet a holder conflict, a ready or publishing one is decided as always,
    and every other one stands, its state unchanged, a pending one with its reason and how it is retried (an import
    without PATH, or one that gives it)
  - Publish under the project lock: plan without writing, deciding every PDF again against the current records (an
    interrupted publication that meets a holder or a twin now waits, module Notes: twins) and giving each ready
    candidate its key and PDF name by `project_keys.assign_names` from the checked year, title and families next to the
    keys, legacy ids and PDF names of the project, the names in `pdfs/` and the names the other intake states persisted
    (an interrupted publication keeps its own), the plan made again without each PDF that fails a check; then retain in
    the intake each found PDF the plan leaves pending, with the reason in its state (staged from its given file where
    it has none, the reason in the state its stage's rename publishes; Rino's decision 29.3), copy each attached or
    created PDF flat into `<project>/pdfs/` (an attached one with an intake folder from its snapshot), add its original
    path to `reports/pdf_sources.tsv`, write the records and publish `<project>/reports/import.md`, in this order, and
    mark each published candidate filed, also one an interrupted publication filed, once its work and PDF verify, and
    each candidate attached or filed by now

Design principles:
  - Deterministic identification: a PDF is identified by its own DOI (`sources_identify.identify_by_pdf_doi`: the
    title-block gate and the answer of the found work's own DOI), or by the review's identity proposal, and the found
    work must pass `sources_identify.pdf_identity` with `match`; there is no title search of its own, since a title read
    from a PDF is no record title (the review's title lookup only pins rows for the next review to select); every DOI
    that identified a candidate is kept and finds its holders (the DOI its record stores also before its state stores it)
  - Keys from checked data (D6): a created work's key, legacy id, PDF name and bibliography locators are set together
    from its checked bibliography; its checks and audit are the stage's, carried verbatim (the bibliographic digest
    excludes the locators' sources), and must be current against the bytes and page texts that are published; a
    candidate without identification gets no name; an attached work only gets its PDF, named by its unchanged key, and
    no PDF is overwritten
  - Agent calls and OCR never run under the project lock: one import per project at a time holds the intake lock for the
    whole run, the project lock (`common.locks.hold_project`, which refuses while a review apply is pending recovery)
    only while it decides and while it publishes; both folders lie on a local file system
  - A failure of one PDF is its outcome, never the import's, so no PDF blocks the others: an existing given PDF that
    cannot be read (by PDFium too), whose original path holds a tab or line break or whose identification fails other
    than by a failed request (`sources_http.SourceError`, which stages it unidentified for its intake to retry) is
    pending and never staged; a candidate whose state, stage or run fails (`_FAILURES`, a file that cannot be read or
    parsed, a missing staged work, a failed request and a staged project or write folder that is a symbolic link) is
    pending with the reason, written in its state where that loads; a PDF that fails a check of the publication's plan
    (a file it reads that cannot be read included) waits, pending with the reason (its stage and persisted names kept,
    its state written in the intake only, nothing of it in the project; a found PDF without stage is staged then, the
    reason in the state its stage's rename publishes, so a PDF given once from a temporary folder is never lost, and a
    write that fails then adds to its reason whether it is retained), and the plan is made again without it, one PDF
    per pass, a waiting PDF that fails again refusing as the guard of that bound; the import refuses only for the
    project or the call itself: a held lock, a given path that does not exist, a folder on no local file system, a
    cache folder or one derived from it (`pages/`, a host folder, the intake folder, a candidate's folder in it) inside
    any project, a candidate's folder that is a symbolic link, dangling or not (refused before the import reads, stages
    or writes in it), or a missing cache folder, a project that does not load, `reports` or `pdfs` that is no folder, a
    failed write and the verification after the writes
  - Checked before any write of the project: every PDF is decided again, every new or changed record validated next to
    the project and the records before it (`project_store.validate_records`), every created work's four checks
    recomputed against its staged PDF, every given PDF of a staged candidate to file read again, every target PDF
    found free or, where the publication resumes (an attachment's `<key>.pdf`, a persisted name), a regular file
    holding the PDF's bytes, and every new row of the PDF source list checked
  - Resumable: a pending candidate is advanced by an import without PATH or one that gives its PDF, so an import that
    only takes other PDFs makes no identification request and restarts no stopped check's agent calls for it (the
    publication still decides it); the names of a publication are persisted in its intake state before the first write
    of the project and revalidated on a rerun (it waits while another work or a file holds one, or while it meets a
    holder or a twin, its names reserved for every other work and its copy a reserved file of `pdfs/`); the source list
    is the union of its rows by work key (a row of the work with other values makes the PDF wait); every file of the
    project is written through its slot (`common.locks.SLOT`), which the next holder of the project lock clears after a
    kill, once `reports/` and `pdfs/` are created where missing and synced with every folder above them up to the mount
    on every run (`common.files.ensure_folders`, as the intake folder before a candidate is staged in it); a PDF counts
    as `filed` only once its record holds it, which is written after its PDF and its source row, and its intake is
    complete only once that work holds the persisted names and the PDF the staged bytes
  - No same-run retries without new input: a run is never applied twice, and its outcome stands while the page texts
    are those it started on and the staged record is the one its apply left (`binding`, `record`); a change (an
    identification, new page texts) gives a fresh run, a stopped run resumes, a killed apply is recovered first, and the
    record a completed apply left is stored before anything else writes the stage

This module does NOT:
  - Search titles, change an existing work's bibliographic fields, move or delete the given PDFs, run OCR, submit a
    Slurm job, or delete intake state

Notes:
  Original path:
    the path of a given file as given, of a file in a given folder as the folder joined with its relative path, in
    POSIX form, as the import that staged it saw it; the report (as `sources_identify.literal` writes it, whitespace
    kept) and the `legacy_path` column of `reports/pdf_sources.tsv` hold it.
  `reports/pdf_sources.tsv`:
    the migration's file (`project_store.PDF_SOURCES`, lines by `project_store.pdf_sources_row`); the import keeps its
    rows and adds one per attached or created PDF whose work has none; a missing file is started with the header.
  Intake folder (cache-side working state, not research data):
    `<cache>/intake/<project folder name>-<16 hex digits of the sha256 of its resolved path>/` holds the intake lock
    `.intake.lock` and one folder per candidate, named by the PDF's sha256 and published by one rename once every file
    and folder of it is synced (the intake folder after it): `state.json`, `project/` (the staged project: the
    project's settings without exclusions, an empty taxonomy, no resources, the one work `nd_intake_<sha256>` with the
    source values of its identification and the PDF snapshot `pdfs/nd_intake_<sha256>.pdf`) and `runs/r<n>/` (its
    review runs).
  `state.json`:
    `source` (the original path), `sha256` (the name of its folder: a state that names another does not load), `stage`
    (`pending`, `ready`, `publishing` or `filed`), `reason` (why it is pending), `run` (the number of the current run),
    `binding` (the sha256 of the snapshot's page-text binding when the current run started), `record` (the sha256 of
    the staged work's record bytes when the current run started, replaced by those its apply or recovery left),
    `applied` (the run whose apply left `record`, 0 before the first), `dois` (every DOI that identified it: the PDF's
    own and its work's, the proposed one and the one it found) and, from its first publication on, `key` and `pdf_name`
    (kept when it goes back to pending, so a resumed publication keeps them, and reserved in the names of every other
    work while the state is not filed).
  Order of a candidate in each import that advances it (module Responsibilities):
    a staged project that is or whose write folder is a symbolic link (`project_store.linked_folders`) waits before
    anything writes in it, then a crash marker of the current run's apply is recovered (what a killed write of the
    identification left lies at the stage's slot, which its next lock holder clears), and a completed apply of the
    current run that `applied` does not name stores the record it left (only that apply wrote the stage since, under
    the intake lock); then text on the first pages; an unidentified staged work is identified (by the proposal of the
    current run once applied, else by the PDF's own DOI); a current run whose page texts or record differ from
    `binding` or `record` gives way to a fresh run `r<n+1>` (keeping its proposal's DOI once that identified the work); a
    run not applied is started (storing `binding` and `record`) or resumed and applied, once more for the identity
    proposal of a run applied in this import; it is ready once identified (an OpenAlex id or DOI), checked and named
    (`project_rekey.classify`).
  Twins (PDFs of the run that identify the same work):
    linked by a shared OpenAlex id or DOI, as `_holders` finds holders. A found PDF is one identified by its own DOI
    outside the intake, or a pending candidate of the intake without persisted names whose staged work holds an
    identification that its snapshot's current page texts `match` (PDF identity, or its identity evidence bound to
    them: `sources_identify.evidenced`), under its original path. Each PDF is
    decided against its holder alone first, so a conflict of the holder's state (another OpenAlex id, a declared PDF, a
    declared or physical bare name, several holders) is never a twin's, and a found PDF that meets one is not advanced
    (one outside the intake stays outside it, a retained one stays retained). A found PDF that no work holds is staged
    or advanced, twins included, and so is one that would attach while another found PDF of its work in the call would
    attach too. Of the twins that can go, whether a record holds the work or not, the ready staged candidates go
    first: one with persisted names (an interrupted publication), then one whose checked bibliography is the
    `published` version, then the earlier in import order (the given PDFs in input order, then the retained ones by
    sha256); then the found PDFs, in import order. The first goes on, and each other one is a `conflict` naming its
    original path, which a later import decides against the work it went to as their holder (a found one outside the
    intake once it is given again). PDFs that go to one holder and are no twins are all conflicts. An interrupted
    publication that meets a holder or a twin now waits with its names kept, its twins planned again without it, and a
    copy under its persisted name stays a reserved file of `pdfs/`.
  Text on the first pages (`sources_identify.TEXT_PAGES`):
    a text layer without usable text (blank, or garbled: `evidence.text.usable_pages`) is `OCR pending`, to be
    recovered by `llm-literature-mapping review recover-texts --cache <cache>/pages <staged PDF>` (on ICE in a Slurm
    job step) and picked up by an import rerun on the login node, which needs no PDF; text only on later pages of a
    usable text layer, or none on the first pages of a recovered entry, stays pending with that reason. Every decision
    on page texts (the PDF's DOI, its identity, this reason) reads only the usable pages.

"""

import contextlib
import hashlib
import os
import re
import shlex
import shutil
import tempfile
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from llm_literature_mapping import common, evidence, review
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_keys as keys
from llm_literature_mapping.project import project_rekey as rekey
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import sources_http as http
from . import sources_identify as identify

Outcome = Literal["filed", "pending", "attached", "conflict", "created"]
_REPORT = Path("reports") / "import.md"
_FILING = frozenset({"attached", "created"})  # the outcomes that file the PDF in the project
_HELD = "another import, identification or review apply runs on the project"
_INTAKE, _INTAKE_LOCK, _INTAKE_HELD = "intake", ".intake.lock", "another import runs on the project"
_STATE, _STAGED, _RUNS, _PAGES = "state.json", "project", "runs", "pages"  # module Notes; `pages` as in sources_identify
_CANDIDATE = re.compile(r"[0-9a-f]{64}")  # a candidate folder of the intake, named by its sha256
_READY = frozenset({"ready", "publishing"})  # the stages whose candidate the publication decides
_FAILURES = (ValueError, OSError, RuntimeError, yaml.YAMLError)  # a failure of one PDF's files, stage, runs or requests: it waits
_OCR_PENDING = "OCR pending"
_GONE = "filed by an earlier import, but no work holds the PDF now"
_CHANGED = "the project changed during the import; run the import again"
_UNIDENTIFIED = "not identified: the staged work holds no identified OpenAlex id or DOI"
_UNGIVEN = "retried by an import without PATH or one that gives this PDF"  # a retained candidate an import with PATH does not give


@dataclass(frozen=True, slots=True)
class PdfResult:
    """Outcome of one PDF.

    Attributes
    ----------
    source : str
        Original path (module Notes).
    sha256 : str
        Hex digest of the PDF bytes; empty for a given file that cannot be read.
    outcome : Outcome
        The decision.
    key : str | None
        The work the PDF is filed with, attached to or created as, or the work a conflict names; None otherwise.
    pdf_name : str | None
        The PDF name in `<project>/pdfs/` of a filed, attached or created PDF; None otherwise.
    reason : str
        Why the PDF is pending or a conflict; empty otherwise.

    """

    source: str
    sha256: str
    outcome: Outcome
    key: str | None = None
    pdf_name: str | None = None
    reason: str = ""


@dataclass(frozen=True, slots=True)
class ImportReport:
    """Outcomes of the given PDFs in input order and of the retained candidates, the report path and the commands of a pending text recovery."""

    pdfs: tuple[PdfResult, ...]
    path: Path
    commands: tuple[str, ...] = ()

    def counts(self) -> dict[str, int]:
        """Return the number of PDFs per outcome."""
        return dict(sorted(Counter(result.outcome for result in self.pdfs).items()))


@dataclass(frozen=True, slots=True)
class _Found:
    """An identified PDF: its identity (OpenAlex id, else DOI), OpenAlex id, the DOIs that name it and the metadata to stage."""

    identity: str
    openalex_id: str | None
    dois: frozenset[str]
    metadata: Mapping[str, Any]


class _State(BaseModel):
    """Content of a candidate's `state.json` (module Notes)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    sha256: schema.Sha256
    stage: Literal["pending", "ready", "publishing", "filed"]
    reason: str = ""
    run: int = 1
    binding: schema.Sha256 | None = None
    record: schema.Sha256 | None = None
    applied: int = 0
    dois: tuple[str, ...] = ()
    key: schema.WorkKey | None = None
    pdf_name: str | None = None


class _PdfError(Exception):
    """A failure of one PDF in the plan of the publication: that PDF waits, pending with the reason (module Design principles)."""

    def __init__(self, index: int, reason: str) -> None:
        """Keep the PDF's index in the import and the reason."""
        super().__init__(reason)
        self.index, self.reason = index, reason


def _given(pdfs: Sequence[Path]) -> list[tuple[Path, str]]:
    """Return each given PDF file with its original path: a folder's files with a `.pdf` suffix in sorted order, a file as given.

    Raises
    ------
    FileNotFoundError
        If a given path does not exist: a usage error of the call, not a failure of one PDF.

    """
    found: list[tuple[Path, str]] = []
    for path in pdfs:
        if not path.exists():
            msg = f"the given path {path} does not exist"
            raise FileNotFoundError(msg)
        files = sorted(file for file in path.rglob("*") if file.suffix.lower() == ".pdf" and file.is_file()) if path.is_dir() else [path]
        found += [(file, file.as_posix()) for file in files]
    return found


def _identify(client: http.JsonClient, path: Path) -> _Found | None:
    """Return the work a PDF's own DOI identifies with PDF check `match`, None when it identifies none."""
    head = evidence.text.usable_pages(identify.load_texts(path, client.cache))[: identify.TEXT_PAGES]
    doi, work, _ = identify.identify_by_pdf_doi(client, head)
    if work is None:
        return None
    metadata = identify.identified_metadata(work)
    if identify.pdf_identity(schema.Work.model_construct(metadata=schema.Metadata.model_validate(metadata)), head).status != "match":
        return None
    return _Found(work.id or work.doi or "", work.id, frozenset(value for value in (doi, work.doi) if value), metadata)


def _staged_found(work: schema.Work, dois: Iterable[str]) -> _Found | None:
    """Return the identity of a staged work as its identification stored it, with the DOIs that identified it; None without one.

    A work identified from its PDF alone (an accepted `pdf` identity proposal, `identified_from` the PDF) is identified
    without an OpenAlex id or DOI: its identity names the PDF's sha256, which no other work holds.
    """
    metadata = work.metadata
    doi, source = schema.normalize_doi(metadata.doi or ""), metadata.identified_from
    document = f"pdf:{metadata.pdf.sha256}" if source is not None and source.artifact == "pdf" and metadata.pdf else ""
    if source is None or not (identity := metadata.openalex_id or doi or document):
        return None
    return _Found(identity, metadata.openalex_id, frozenset({doi, *dois} - {""}), {})


def _holders(found: _Found, works: Mapping[str, schema.Work]) -> list[str]:
    """Return the keys of the works that hold the found work's OpenAlex id or one of its DOIs."""
    return [
        key
        for key, work in works.items()
        if (found.openalex_id is not None and work.metadata.openalex_id == found.openalex_id)
        or schema.normalize_doi(work.metadata.doi or "") in found.dois
    ]


def _same(one: _Found, other: _Found) -> bool:
    """Return whether two found PDFs identify one work as `_holders` finds its holders: a shared OpenAlex id or a shared DOI."""
    return (one.openalex_id is not None and one.openalex_id == other.openalex_id) or not one.dois.isdisjoint(other.dois)


def _settle(found: Mapping[int, _Found], results: list[PdfResult], works: Mapping[str, schema.Work], files: Sequence[str]) -> dict[int, str]:
    """Set `conflict` in `results` for each found PDF that cannot go to its one holder; return the holder of each that can.

    A found PDF that no work holds keeps its outcome, and the PDFs of `found` that go to one holder are all conflicts,
    so a caller passes no twins together (module Notes: twins); `files` are the names in `pdfs/`.
    """
    holders = {index: _holders(item, works) for index, item in found.items()}
    claims = Counter(held[0] for held in holders.values() if len(held) == 1)
    declared = {work.metadata.pdf.name.casefold(): (key, work.metadata.pdf.name) for key, work in works.items() if work.metadata.pdf}
    attached: dict[int, str] = {}
    for index, item in found.items():
        held, found_id = holders[index], item.openalex_id
        key = held[0] if len(held) == 1 else None
        if len(held) > 1:
            reason = f"work {item.identity} is held by the works {', '.join(held)}"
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
        elif cased := [name for name in files if name != f"{key}.pdf" and name.casefold() == f"{key}.pdf".casefold()]:
            reason = f"pdfs/{cased[0]} holds the PDF name {key}.pdf in other case"
        else:
            attached[index] = key
            continue
        results[index] = replace(results[index], outcome="conflict", key=key, reason=reason)
    return attached


def _filed(works: Mapping[str, schema.Work]) -> dict[str, tuple[str, str]]:
    """Return the key and PDF name of every filed PDF by its sha256."""
    return {pdf.sha256: (key, pdf.name) for key, work in works.items() if (pdf := work.metadata.pdf) and pdf.sha256}


def _regular(path: Path) -> bool:
    """Return whether the path is a regular file, not a symbolic link, a folder or missing."""
    return path.is_file() and not path.is_symlink()


@contextlib.contextmanager
def _locked(project: Path) -> Iterator[tuple[store.Project, list[str]]]:
    """Hold the project lock (which clears its slot), yield the loaded project and the names in `pdfs/`."""
    with common.locks.hold_project(project, _HELD):
        folder = project / "pdfs"
        yield store.load_project(project), sorted(entry.name for entry in folder.iterdir()) if folder.is_dir() else []


# ---------------------------------------------------------------- intake
def _namespace(project: Path, cache: Path) -> Path:
    """Return the intake folder of the project in the cache folder (module Notes)."""
    resolved = project.resolve()
    return cache.resolve() / _INTAKE / f"{resolved.name}-{hashlib.sha256(str(resolved).encode()).hexdigest()[:16]}"


def _candidate_folder(intake: Path, sha256: str) -> Path:
    """Return a candidate's intake folder, refused (`LockError`) as a symbolic link, dangling or not, or inside a project, before any use."""
    if (folder := intake / sha256).is_symlink():
        msg = f"{folder} is a symbolic link; a candidate's intake folder is a real folder, never read or written through a link"
        raise common.locks.LockError(msg)
    with contextlib.suppress(PermissionError):  # a folder this process cannot search: nothing in it is read or written, its PDF waits
        common.locks.require_outside(folder)
    return folder


def _staged_key(sha256: str) -> str:
    return f"nd_intake_{sha256}"


def _snapshot(folder: Path, sha256: str) -> Path:
    return folder / _STAGED / "pdfs" / f"{_staged_key(sha256)}.pdf"


def _staged_work(folder: Path, sha256: str) -> schema.Work:
    """Return a candidate's staged work; ValueError, naming the stage, when the staged project lacks it."""
    if (work := store.load_project(folder / _STAGED).works.get(_staged_key(sha256))) is None:
        msg = f"the staged project {folder / _STAGED} holds no work {_staged_key(sha256)}"
        raise ValueError(msg)
    return work


def _retained(folder: Path, state: _State, cache: Path) -> _Found | None:
    """Return the identity a candidate's staged work holds if the snapshot's current page texts `match` it, else None.

    They match it by the PDF identity check, or by the identity evidence of an accepted proposal bound to them
    (`sources_identify.evidenced`, a version link under another title included). Its DOIs are the state's and the one its
    record stores (an accepted identity proposal's DOI enters the state only with the next run, module Notes: order);
    nothing is requested.
    """
    work = _staged_work(folder, state.sha256)
    if (found := _staged_found(work, state.dois)) is None:
        return None
    texts = identify.load_texts(_snapshot(folder, state.sha256), cache)
    matched = identify.pdf_identity(work, evidence.text.usable_pages(texts)).status == "match"
    return found if matched or identify.evidenced(work, work.metadata.identified_from, checks.binding(texts)) else None


def _read_state(folder: Path) -> _State:
    """Return a candidate's state; one that names another PDF than its folder is refused (ValueError, module Notes: `state.json`)."""
    state = _State.model_validate_json((folder / _STATE).read_bytes())
    if state.sha256 != folder.name:
        msg = f"{folder / _STATE} names the PDF {state.sha256}, not the one of its folder"
        raise ValueError(msg)
    return state


def _loaded_state(folder: Path) -> _State | str:
    """Return a candidate's state, or why it does not load (its PDF then waits, module Design principles)."""
    try:
        return _read_state(folder)
    except (ValueError, OSError) as error:  # a refused state is a pydantic ValidationError, a ValueError
        return f"its intake state does not load: {error}"


def _write_state(folder: Path, state: _State, **changes: object) -> _State:
    """Persist the state with the changes and return it."""
    state = _State.model_validate(state.model_dump() | changes)
    common.files.replace_text(folder / _STATE, state.model_dump_json(indent=2) + "\n")
    return state


def _stage(folder: Path, settings: schema.ProjectSettings, file: Path, result: PdfResult, found: _Found | None) -> None:
    """Write a candidate folder (module Notes) with the PDF's bytes, the found metadata and DOIs, and publish it by one rename.

    Its state is pending with the result's reason, so the rename publishes a retained found PDF's reason with its stage.
    Every staged file and folder is synced before the rename (`common.files.sync_tree`), the intake folder after it.
    """
    data = file.read_bytes()
    if hashlib.sha256(data).hexdigest() != result.sha256:
        msg = f"PDF {result.source} changed while it was read"
        raise ValueError(msg)
    key = _staged_key(result.sha256)
    values = dict(found.metadata) if found else schema.Metadata(title="", citation_label="").model_dump(mode="json")
    try:  # a provisional label where the source names give one; the title-page check derives the final one
        values["citation_label"] = keys.citation_label([name.split()[-1] for name in values["authors"]], values["year"])
    except ValueError:
        values["citation_label"] = ""
    values["pdf"] = {"name": f"{key}.pdf", "sha256": result.sha256}
    record = {"key": key, "legacy_id": key, "metadata": values, "classification": {"core": False}, "display": {"title": values["title"]}}
    partial = Path(tempfile.mkdtemp(prefix=f".{folder.name}.partial-", dir=folder.parent))
    try:
        stage = partial / _STAGED
        for name in ("taxonomy", "works", "resources", "pdfs", "reports"):
            (stage / name).mkdir(parents=True)
        store.write_record(stage / "project.yaml", settings.model_copy(update={"exclusions": []}))
        for item in fields(store.Taxonomy):
            store.write_record(stage / "taxonomy" / f"{item.name}.yaml", [])
        store.write_record(stage / "works" / f"{key}.yaml", schema.Work.model_validate(record))
        common.files.write_new_bytes(_snapshot(partial, result.sha256), data)
        dois = tuple(sorted(found.dois)) if found else ()
        _write_state(partial, _State(source=result.source, sha256=result.sha256, stage="pending", reason=result.reason, dois=dois))
        common.files.sync_tree(partial)  # every staged file and folder durable before the rename publishes them, as a fresh project's
        partial.rename(folder)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    common.files.sync_folder(folder.parent)


def _text_reason(texts: evidence.text.PageTexts) -> str:
    """Return why the first pages of a staged PDF hold no usable text (module Notes), empty when they hold some.

    The pages are those of `evidence.text.usable_pages`, so a blank or garbled text layer holds none and is `OCR pending`.
    """
    usable = evidence.text.usable_pages(texts)
    if any(page.strip() for page in usable[: identify.TEXT_PAGES]):
        return ""
    if texts.extractor != evidence.text.TEXT_LAYER:
        return "no text on the first pages after the text recovery"
    if usable:
        return "no text on the first pages; the text recovery serves only PDFs without a usable text layer"
    return _OCR_PENDING


def _families(work: schema.Work) -> list[str]:
    bibliography = work.metadata.bibliography
    return [name.family for name in bibliography.names] if bibliography is not None else []


def _digests(folder: Path, sha256: str, cache: Path) -> dict[str, str]:
    """Return the sha256 of the snapshot's page-text binding and of the staged work's record bytes (module Notes: `binding`, `record`)."""
    binding = checks.binding(identify.load_texts(_snapshot(folder, sha256), cache)).model_dump_json().encode()
    record = (folder / _STAGED / "works" / f"{_staged_key(sha256)}.yaml").read_bytes()
    return {"binding": hashlib.sha256(binding).hexdigest(), "record": hashlib.sha256(record).hexdigest()}


def _eligible(work: schema.Work, pdf: Path, cache: Path) -> str:
    """Return why the work gets no name from its checked data against the PDF's page texts, empty when it does.

    It gets one only when identified (an OpenAlex id or DOI and `identified_from`) and `project_rekey.classify` gives its
    key surnames.

    Raises
    ------
    ValueError
        If the PDF's bytes are not the record's sha256, or PDFium cannot read them.

    """
    texts = identify.load_texts(pdf, cache)
    if work.metadata.pdf is None or texts.sha256 != work.metadata.pdf.sha256:
        msg = f"PDF {pdf} has sha256 {texts.sha256}, not the one the record of work {work.key} names"
        raise ValueError(msg)
    if _staged_found(work, ()) is None:
        return _UNIDENTIFIED
    status = rekey.classify(work, checks.binding(texts))
    return f"{status[0]}: {status[1]}" if isinstance(status, tuple) else ""


def _advance(folder: Path, client: http.JsonClient, env: Mapping[str, str], transport: http.Transport, launcher: "review.run.Launcher") -> _State:
    """Take a candidate as far as it goes without the project: ready, or pending with the reason (module Notes: order).

    A failure of its state or stage propagates (`_FAILURES`); the caller keeps the PDF pending (`_stopped`).
    """
    state, cache = _read_state(folder), client.cache
    stage, key, pdf = folder / _STAGED, _staged_key(state.sha256), _snapshot(folder, state.sha256)
    if state.stage == "filed":
        return state
    linked = [f"{_STAGED}/: a symbolic link; a writer writes only into real folders"] if stage.is_symlink() else store.linked_folders(stage)
    if linked:  # before anything writes in the stage: never through a link into another folder
        msg = f"the staged project {stage}: {'; '.join(linked)}"
        raise ValueError(msg)
    report: review.apply.ApplyReport | None = None
    run = folder / _RUNS / f"r{state.run}"
    if (stage / f"{common.locks.PENDING}{run.name}").exists():  # a killed apply, completed before the stage is read
        report = review.apply.recover(stage, run)
    if (run / review.apply.REPORT).exists() and state.applied != state.run:  # only this apply wrote the stage since: the record it left
        state = _write_state(folder, state, record=_digests(folder, state.sha256, cache)["record"], applied=state.run)
    if problem := _text_reason(identify.load_texts(pdf, cache)):
        return _write_state(folder, state, stage="pending", reason=problem)
    unidentified: list[str] = []  # why the identifications of this import failed, while the work stays unidentified
    for _ in range(3):  # again for the identity proposal of a run applied here, once more for the review a lookup's rows need
        run = folder / _RUNS / f"r{state.run}"
        offered = review.run.read_proposals(run / review.run.PROPOSALS).get(key) if (run / review.apply.REPORT).exists() else None
        if _staged_found(_staged_work(folder, state.sha256), ()) is None:
            if offered is None and (found := _identify(client, pdf)) is not None:  # its DOIs kept before the record names it
                state = _write_state(folder, state, dois=tuple(sorted({*state.dois, *found.dois})))
            proposals = None if offered is None else review.run.accepted(run / review.run.PROPOSALS, stage, cache / _PAGES)
            (result,) = identify.identify_works(stage, cache, proposals=proposals, env=env, transport=transport).works
            reason = f"the identity proposal {offered.ref} ({result.proposal}) did not identify the PDF" if offered else "not identified"
            unidentified = [] if result.found is not None else [*unidentified, f"{reason}: {result.reason}"]
        if run.exists() and state.model_dump(include={"binding", "record"}) != _digests(folder, state.sha256, cache):  # new texts or record
            work = _staged_work(folder, state.sha256)
            proposed = (work.metadata.doi or "") if offered is not None and _staged_found(work, ()) is not None else ""  # the DOI it stores
            dois = tuple(sorted({*state.dois, schema.normalize_doi(proposed)} - {""}))
            state = _write_state(folder, state, stage="pending", run=state.run + 1, binding=None, record=None, dois=dois)
            run = folder / _RUNS / f"r{state.run}"
        if (run / review.apply.REPORT).exists():  # applied, and unchanged since: its outcome stands
            break
        if not run.exists():  # the page texts and the record it starts on
            state = _write_state(folder, state, stage="pending", reason="", **_digests(folder, state.sha256, cache))
        started = review.run.run(stage, run, cache / _PAGES, items="metadata", launcher=launcher)
        if started.stopped:
            stopped = [f"title-page check stopped ({group}): {reason}" for group, reason in started.stopped.items()]
            return _write_state(folder, state, stage="pending", reason="; ".join([*unidentified, *stopped]))
        report = review.apply.apply(stage, run, cache / _PAGES)
        state = _write_state(folder, state, record=_digests(folder, state.sha256, cache)["record"], applied=state.run)
        if _staged_found(_staged_work(folder, state.sha256), ()) is not None or key not in review.run.read_proposals(run / review.run.PROPOSALS):
            break
    if not (problem := _eligible(_staged_work(folder, state.sha256), pdf, cache)):
        return _write_state(folder, state, stage=state.stage if state.stage in _READY else "ready", reason="")
    if report is None:  # applied by an earlier import: its reason stands
        return _write_state(folder, state, stage="pending", reason=state.reason or "; ".join(unidentified) or problem)
    units = [unit for group in report.groups for unit in group.units if unit.state != "accepted" or unit.item == review.manifest.IDENTITY]
    reasons = [*unidentified, *(f"title-page check {unit.state}: {'; '.join(unit.reasons)}" for unit in units)]
    return _write_state(folder, state, stage="pending", reason="; ".join(reasons) or problem)


def _stopped(folder: Path, result: PdfResult, reason: str) -> _State:
    """Return a candidate pending with the reason, written in its state with its names kept where that loads (module Design principles)."""
    try:
        return _write_state(folder, _read_state(folder), stage="pending", reason=reason)
    except (ValueError, OSError):  # no state to keep: it waits all the same
        return _State(source=result.source, sha256=result.sha256, stage="pending", reason=reason)


# ---------------------------------------------------------------- publication
def _names(
    creating: Mapping[int, schema.Work], states: Mapping[int, _State], works: Mapping[str, schema.Work], files: Sequence[str]
) -> dict[int, keys.WorkNames]:
    """Return the key and PDF name of each work to create: its persisted names, else names assigned next to the reservations in input order.

    The reservations are the keys, legacy ids and PDF names of the works, the names in `pdfs/` and the names every other
    intake state that is not filed persisted, without regard to case (`project_keys.Reservations`); a file under a
    persisted PDF name is the publication's own (`_copies` checks it).

    Raises
    ------
    _PdfError
        For a PDF whose persisted name another work or a file holds by now, or whose checked data give no name.

    """
    existing: dict[str, str | None] = {work.legacy_id: None for work in works.values()}  # reserved like keys: a new legacy id is the key
    existing |= {key: work.metadata.pdf.name if work.metadata.pdf else None for key, work in works.items()}
    making = {states[index].sha256 for index in creating}
    for state in states.values():  # a waiting publication keeps its names (module Notes: `state.json`)
        if state.sha256 not in making and state.stage != "filed" and state.key is not None:
            existing.setdefault(state.key, state.pdf_name)
    persisted = {
        index: keys.WorkNames(key, name)
        for index in creating
        if (key := states[index].key) is not None and (name := states[index].pdf_name) is not None
    }
    reserved = keys.reservations(existing, set(files) - {names.pdf_name for names in persisted.values()})
    for index, names in persisted.items():
        if reserved.key_taken(names.key) or reserved.name_taken(names.pdf_name):
            raise _PdfError(index, f"its interrupted publication as {names.key}, {names.pdf_name} meets a name held by now")
        reserved.reserve(names)
        existing[names.key] = names.pdf_name
    entries: dict[int, tuple[int | None, keys.CitationAuthors, str]] = {}
    for index, work in creating.items():
        if index not in persisted:
            try:  # the rules `assign_names` refuses a whole call for, applied to this PDF alone
                entries[index] = (work.metadata.year, keys.citation_authors(_families(work)), work.metadata.title)
                keys.work_key(*entries[index])
            except ValueError as error:
                raise _PdfError(index, f"its checked data give no name: {error}") from error
    return persisted | dict(zip(entries, keys.assign_names(list(entries.values()), existing, files=files), strict=True))


def _final(work: schema.Work, names: keys.WorkNames) -> schema.Work:
    """Return the staged work under its final key, legacy id and PDF name, every PDF source reference citing that PDF (`project_rekey.relocated`)."""
    data = rekey.relocated(work, names.key, names.pdf_name).model_dump(mode="json")
    data["legacy_id"] = names.key
    data["display"]["title"] = data["metadata"]["title"]
    return schema.Work.model_validate(data)


def _with_pdf(work: schema.Work, sha256: str) -> schema.Work:
    """Return an attached work with its PDF under the bare name `<key>.pdf`, which every key reserves (D6)."""
    data = work.model_dump(mode="json")
    data["metadata"]["pdf"] = {"name": f"{work.key}.pdf", "sha256": sha256}
    return schema.Work.model_validate(data)


def _bytes(index: int, path: Path) -> bytes:
    """Return the bytes of a file the plan of the publication reads; one that cannot be read makes its PDF wait (`_PdfError`)."""
    try:
        return path.read_bytes()
    except OSError as error:
        raise _PdfError(index, f"{path} cannot be read: {error}") from error


def _read_again(index: int, path: Path, result: PdfResult) -> bytes:
    """Return a PDF's bytes, read again for the publication; unreadable, or other bytes than it was decided on, it waits (`_PdfError`)."""
    if hashlib.sha256(data := _bytes(index, path)).hexdigest() != result.sha256:
        raise _PdfError(index, f"PDF {result.source} changed while it was read")
    return data


def _copies(project: Path, sources: Mapping[int, Path], results: Sequence[PdfResult], resumable: Collection[int]) -> dict[Path, bytes]:
    """Return the bytes of each attached or created PDF, read from its source, by its target path; a target that holds them is left out.

    A target may exist only where the publication resumes (`resumable`: an attachment's `<key>.pdf`, a persisted name)
    and then only as a regular file with the PDF's bytes.

    Raises
    ------
    _PdfError
        For a PDF whose target is any other entry or cannot be read, the target untouched, or whose bytes changed since
        it was decided.

    """
    copies: dict[Path, bytes] = {}
    for index, source in sources.items():
        result = results[index]
        target, data = project / "pdfs" / (result.pdf_name or ""), _read_again(index, source, result)
        if not os.path.lexists(target):
            copies[target] = data
        elif not _regular(target) or index not in resumable:
            raise _PdfError(index, f"{target} exists and is not this publication's copy; it is never overwritten")
        elif hashlib.sha256(_bytes(index, target)).hexdigest() != result.sha256:
            raise _PdfError(index, f"{target} exists with other bytes and is never overwritten")
    return copies


def _sources_text(project: Path, results: Sequence[PdfResult]) -> str | None:
    """Return `reports/pdf_sources.tsv` with a row for each attached or created PDF whose work has none, None without such a row.

    A missing file starts with the header.

    Raises
    ------
    _PdfError
        For a PDF whose work has a row with other values, or whose values no row can hold.

    """
    path = project / store.PDF_SOURCES
    text = path.read_text(encoding="utf-8") if path.exists() else store.pdf_sources_row(store.PDF_SOURCES_HEADER)
    rows = {line.split("\t", 1)[0]: line + "\n" for line in text.split("\n")[1:] if line}
    added = ""
    for index, result in enumerate(results):
        if result.outcome not in _FILING or not result.key or not result.pdf_name:
            continue
        try:
            row = store.pdf_sources_row((result.key, result.pdf_name, result.source, result.sha256))
        except ValueError as error:  # a tab or line break in its original path
            raise _PdfError(index, str(error)) from error
        if result.key not in rows:
            rows[result.key], added = row, added + row
        elif rows[result.key] != row:
            raise _PdfError(index, f"{path}: the row of work {result.key} holds other values than this import gives")
    return text + ("" if text.endswith("\n") else "\n") + added if added else None


def _published(project: Path, works: Mapping[str, schema.Work], state: _State) -> str:
    """Return why a candidate's publication is incomplete, empty once its work holds the persisted names and its PDF the staged bytes.

    A PDF that cannot be read is a reason, so the plan makes its PDF wait and the verification after the writes refuses.
    """
    work, pdf = works.get(state.key or ""), project / "pdfs" / (state.pdf_name or "")
    declared = work.metadata.pdf if work is not None else None
    if declared is None or (declared.name, declared.sha256) != (state.pdf_name, state.sha256):
        return f"has no work {state.key} that declares {state.pdf_name} with the staged sha256"
    try:
        held = _regular(pdf) and hashlib.sha256(pdf.read_bytes()).hexdigest() == state.sha256
    except OSError as error:
        return f"has a file {pdf} that cannot be read: {error}"
    return "" if held else f"has no regular file {pdf} with the staged bytes"


def _commands(project: Path, cache: Path, staged: Mapping[int, Path], states: Mapping[int, _State]) -> tuple[str, ...]:
    """Return the text recovery of the candidates whose state is `OCR pending` and the rerun, which names no PDF, as absolute command lines.

    None without such a candidate. The stored reason decides, not the reported one, which may add how it is retried.
    """
    scanned = [_snapshot(folder, states[index].sha256) for index, folder in staged.items() if states[index].reason == _OCR_PENDING]
    if not scanned:
        return ()
    recover = ["llm-literature-mapping", "review", "recover-texts", "--cache", cache.absolute() / _PAGES, *dict.fromkeys(scanned)]
    rerun = ["llm-literature-mapping", "import", "--project", project.absolute(), "--cache", cache.absolute()]
    return shlex.join(map(str, recover)), shlex.join(map(str, rerun))


type _Decided = tuple[list[PdfResult], dict[int, _Found], dict[int, _Found | None], dict[int, _State], schema.ProjectSettings]


def _decide(project: Path, client: http.JsonClient, intake: Path, given: Sequence[tuple[Path, str]]) -> _Decided:
    """Under the project lock, return each PDF's first outcome, the found PDFs, the PDFs to stage or advance, the loaded states and the settings.

    The given PDFs come first in input order, then every candidate the intake retains that is not filed, by sha256. A
    given PDF that cannot be read, whose original path no source row can hold or whose identification fails other than
    by a failed request (`http.SourceError`, which stages it unidentified), and a retained candidate whose state does
    not load (under its intake folder) are pending with the reason, never staged. A candidate with an intake folder
    whose state loads keeps its original path; pending without persisted names (an interrupted publication never,
    Rino's decision 29.1), with a staged identification that its snapshot's current page texts `match` or its identity
    evidence binds, it is a found PDF (`_retained`: its DOIs include the one its record stores) decided without a request
    or an agent call; a stage that
    does not load or does not match leaves it to its intake. Each found PDF is decided against its holder alone: one
    that no work holds is staged or advanced, twins included, and so is one that would attach while another found PDF
    of its work would attach too, so the publication decides between them (module Notes: twins).
    """
    with _locked(project) as (loaded, files):
        filed = _filed(loaded.works)
        results: list[PdfResult] = []
        for path, source in given:
            try:
                results.append(PdfResult(source, hashlib.sha256(path.read_bytes()).hexdigest(), "pending"))
            except OSError as error:
                results.append(PdfResult(source, "", "pending", reason=f"cannot be read: {error}"))
        known = {result.sha256 for result in results}
        states: dict[int, _State] = {}
        for folder in sorted(intake.iterdir()):  # the retained candidates
            if _CANDIDATE.fullmatch(folder.name) and folder.name not in known:
                if isinstance(state := _loaded_state(_candidate_folder(intake, folder.name)), str):
                    results.append(PdfResult(folder.as_posix(), folder.name, "pending", reason=state))
                elif state.stage != "filed":
                    states[len(results)] = state
                    results.append(PdfResult(state.source, state.sha256, "pending"))
        found: dict[int, _Found] = {}
        staging: dict[int, _Found | None] = {}
        for index, result in enumerate(results):  # every request before any write
            if result.reason:  # it waits, never staged (module Design principles)
                continue
            item, folder = None, _candidate_folder(intake, result.sha256)  # new or existing, before it is read, staged or written
            if index < len(given) and folder.exists() and not isinstance(state := _loaded_state(folder), str):  # given, with its intake
                states[index], results[index] = state, replace(result, source=state.source)  # its original path, also given again or filed
            if result.sha256 in filed:
                results[index] = PdfResult(results[index].source, result.sha256, "filed", *filed[result.sha256])
                continue
            if index < len(given) and not folder.exists():  # a staged PDF goes on from its stage
                try:
                    store.pdf_sources_row([result.source])  # an original path that would split its source row
                    with contextlib.suppress(http.SourceError):  # a failed request: staged unidentified, its intake retries it
                        item = _identify(client, given[index][0])
                except _FAILURES as error:  # it waits, never staged (module Design principles)
                    results[index] = replace(result, reason=str(error))
                    continue
            elif index in states:  # a given one whose state does not load: its intake
                state = states[index]
                if state.stage == "pending" and state.key is None:  # identified: decided as a found PDF, never an interrupted publication (29.1)
                    with contextlib.suppress(*_FAILURES):  # a stage that does not load: its intake recovers or stops it
                        item = _retained(folder, state, client.cache)
            if item is None:
                staging[index] = None
            else:
                found[index] = item
        attaching = {index for index, item in found.items() if _settle({index: item}, results, loaded.works, files)}  # each against its holder alone
        staging |= {  # no holder, twins included, or a twin that would attach too (module Notes: twins)
            index: item
            for index, item in found.items()
            if results[index].outcome == "pending" and (index not in attaching or any(_same(item, found[other]) for other in attaching - {index}))
        }
        return results, {index: item for index, item in found.items() if index not in staging}, staging, states, loaded.settings


def _again(  # noqa: PLR0913 - the project, its intake, its records and files, the decisions so far, the candidates and their precedence, the PDFs that wait
    project: Path,
    intake: Path,
    loaded: store.Project,
    files: Sequence[str],
    results: list[PdfResult],
    candidates: dict[int, _Found],
    first: Sequence[int],
    waiting: Mapping[int, str],
) -> dict[int, Path]:
    """Decide every PDF again against the loaded project, in `results`: filed, attached, `created` for each candidate left, or a conflict.

    Each candidate is decided against its holder alone first; of the candidates of one work that can go, the first in
    `first` goes on, which lists the ready staged candidates in twin precedence, then the found PDFs in import order
    (module Notes: twins). A PDF that waits is in neither `candidates` nor `first` and is pending with its reason.
    Returns the intake folders, not yet filed, of the candidates a record holds by now (an interrupted publication once
    `_published` verifies it); a PDF filed when the import began that no work holds now is pending (`_CHANGED`).

    Raises
    ------
    _PdfError
        For such a candidate whose state does not load, or an interrupted publication that does not verify (`_published`;
        its intake stays publishing).

    """
    filed = _filed(loaded.works)
    completing: dict[int, Path] = {}
    for index, result in enumerate(results):
        if index in waiting:
            results[index] = replace(result, outcome="pending", key=None, pdf_name=None, reason=waiting[index])
        elif result.sha256 in filed:
            results[index] = PdfResult(result.source, result.sha256, "filed", *filed[result.sha256])
            candidates.pop(index, None)
            if not (folder := intake / result.sha256).exists():  # never staged; a folder that cannot be read fails below
                continue
            if isinstance(state := _loaded_state(folder), str):
                raise _PdfError(index, state)
            if state.stage == "publishing" and (problem := _published(project, loaded.works, state)):
                raise _PdfError(index, f"its interrupted publication {problem}; its intake stays publishing")
            if state.stage != "filed":  # filed by now: its intake completes
                completing[index] = folder
        elif index in candidates:
            results[index] = replace(result, outcome="created", key=None, pdf_name=None, reason="")
        elif result.outcome != "pending":  # filed when the import began, by no work now
            results[index] = replace(result, outcome="pending", key=None, pdf_name=None, reason=_CHANGED)
    for index, item in candidates.items():  # a conflict of its holder's state is never a twin's (module Notes: twins)
        _settle({index: item}, results, loaded.works, files)
    works: list[set[int]] = []  # the candidates of each work that can go
    for index in [index for index in first if results[index].outcome == "created"]:
        joined = [work for work in works if any(_same(candidates[index], candidates[other]) for other in work)]
        works = [work for work in works if work not in joined] + [{index}.union(*joined)]
    for work in works:  # its first goes on, whether a record holds the work or not
        winner = min(work, key=first.index)
        for index in work - {winner}:
            reason = f"identifies the same work {candidates[index].identity} as {results[winner].source}, which goes first"
            results[index] = replace(results[index], outcome="conflict", reason=reason)
    settling = {index: item for index, item in candidates.items() if results[index].outcome == "created"}  # the first of each work that can go
    for index, key in _settle(settling, results, loaded.works, files).items():
        results[index] = replace(results[index], outcome="attached", key=key, pdf_name=f"{key}.pdf")  # every key reserves its bare PDF name (D6)
    return completing


type _Plan = tuple[list[PdfResult], dict[int, keys.WorkNames], dict[Path, bytes], str | None, dict[str, schema.Work], dict[int, Path]]


def _plan(  # noqa: PLR0913 - the project, its cache and intake, the inputs, the decisions so far, the candidates and the PDFs that wait
    project: Path,
    cache: Path,
    intake: Path,
    given: Sequence[tuple[Path, str]],
    decided: Sequence[PdfResult],
    found: Mapping[int, _Found],
    staged: Mapping[int, Path],
    states: Mapping[int, _State],
    locked: tuple[store.Project, Sequence[str]],
    waiting: Mapping[int, str],
) -> _Plan:
    """Return what the publication writes, every PDF but those that wait decided again and checked, without a write.

    That is the outcomes, the names to persist, the PDF copies, the source list (None without a new row), the new and
    changed records by key and the intake folders to complete (module Responsibilities). A found PDF with an intake
    folder (`staged`, a pending state) counts as a found PDF in import order, and its snapshot is the copy source of
    its attachment, whether or not the call gives its file; a ready or publishing candidate is checked against the
    current bytes and page texts, also one this import did not advance.

    Raises
    ------
    _PdfError
        For the first PDF that fails a check; the publication plans again without it.

    """
    (loaded, files), results = locked, list(decided)
    ready: dict[int, schema.Work] = {}
    for index, state in states.items():
        if state.stage in _READY and index not in waiting:
            try:
                ready[index] = _staged_work(staged[index], state.sha256)
            except _FAILURES as error:  # a stage that does not load, or lacks its work
                raise _PdfError(index, f"its staged work does not load: {error}") from error
    candidates = {index: item for index, item in found.items() if index not in waiting}
    candidates |= {index: item for index, work in ready.items() if (item := _staged_found(work, states[index].dois)) is not None}
    published = {index for index, work in ready.items() if work.metadata.bibliography and work.metadata.bibliography.version == "published"}
    first = sorted(ready, key=lambda index: (states[index].key is None, index not in published, index))  # module Notes: twins
    first += sorted(found.keys() - waiting.keys())  # then the found PDFs outside the intake, in import order
    completing = _again(project, intake, loaded, files, results, candidates, first, waiting)
    for index in found:  # held when the import began, by no work now: it needs the intake this import did not take it through
        if results[index].outcome == "created":
            results[index] = replace(results[index], outcome="pending", reason=_CHANGED)
    for index in ready:  # an interrupted publication that meets a holder or a twin waits, never redirected: its PDF may lie in pdfs/
        if (state := states[index]).key is not None and (result := results[index]).outcome in {"attached", "conflict"}:
            meets = f"work {', '.join(held)}" if (held := _holders(candidates[index], loaded.works)) else f"a twin ({result.reason})"
            reason = f"its interrupted publication as {state.key}, {state.pdf_name} meets {meets} now; its PDF may lie in pdfs/ under that name"
            raise _PdfError(index, reason)
    creating = {index: work for index, work in ready.items() if results[index].outcome == "created"}
    names = _names(creating, states, loaded.works, files)
    for index, work_names in names.items():
        results[index] = replace(results[index], key=work_names.key, pdf_name=work_names.pdf_name)
    records: dict[str, schema.Work] = {}  # each new or changed record, valid next to the project and the records before it
    for index, result in enumerate(results):
        if result.outcome not in _FILING or result.key is None:
            continue
        try:
            record = _final(creating[index], names[index]) if index in names else _with_pdf(loaded.works[result.key], result.sha256)
            store.validate_records(loaded.settings, loaded.taxonomy, dict(loaded.works) | records | {result.key: record}, loaded.resources)
        except ValueError as error:
            raise _PdfError(index, f"its record is refused: {error}") from error
        records[result.key] = record
    sources = {
        index: _snapshot(staged[index], result.sha256) if index in staged else given[index][0]
        for index, result in enumerate(results)
        if result.outcome in _FILING
    }
    for index in sources:  # a given PDF still holds the staged bytes; the snapshot is the copy source
        if index in staged and index < len(given):
            _read_again(index, given[index][0], results[index])
    for index in creating:  # the four checks against the exact bytes and page texts that are published
        try:
            problem = _eligible(records[names[index].key], sources[index], cache)
        except _FAILURES as error:
            problem = str(error)
        if problem:
            raise _PdfError(index, problem)
    resumable = {index for index in sources if results[index].outcome == "attached" or states[index].key is not None}
    return results, names, _copies(project, sources, results, resumable), _sources_text(project, results), records, completing


def _publish(  # noqa: PLR0913 - the project, its cache and intake, the inputs, the decisions so far and the candidates with their states
    project: Path,
    cache: Path,
    intake: Path,
    given: Sequence[tuple[Path, str]],
    results: list[PdfResult],
    found: Mapping[int, _Found],
    staged: Mapping[int, Path],
    states: Mapping[int, _State],
) -> ImportReport:
    """Under the project lock, plan the publication, each PDF that fails a check set waiting in turn, then write it and verify it.

    Before the project's first write, each found PDF that the plan leaves pending (it waits, or its holder is gone,
    `_CHANGED`) is retained in the intake with the reason in its state: written in the state of its intake folder, or,
    where it has none yet, in the state of its stage from its given file, which one rename publishes. A failure there
    keeps it pending, added to its reason, which says whether it is retained (its folder published) or not (Rino's
    decision 29.3).
    """
    with _locked(project) as (loaded, files):
        waiting: dict[int, str] = {}
        while True:  # one PDF set waiting per pass, so at most one pass per PDF (module Design principles)
            try:
                planned, names, copies, rows, records, completing = _plan(
                    project, cache, intake, given, results, found, staged, states, (loaded, files), waiting
                )
                break
            except _PdfError as failure:
                if failure.index in waiting:  # the guard of that bound
                    msg = f"PDF {results[failure.index].source} fails again while it waits: {failure.reason}"
                    raise RuntimeError(msg) from failure
                waiting[failure.index] = failure.reason
        for index in found:  # retained with its reason, so a PDF given once from a temporary folder is never lost (module Design principles)
            if (result := planned[index]).outcome != "pending":
                continue
            folder = intake / result.sha256
            try:
                if index in staged:
                    _write_state(folder, states[index], stage="pending", reason=result.reason)
                else:  # the state its stage's rename publishes holds the reason
                    _stage(folder, loaded.settings, given[index][0], result, found[index])
            except _FAILURES as error:  # it stays pending, never failing the import
                kept = "retained in the intake, but a write there failed" if folder.exists() else "not retained in the intake"
                planned[index] = replace(result, reason=f"{result.reason}; {kept}: {error}")
        report = ImportReport(tuple(planned), project / _REPORT, _commands(project, cache, staged, states))
        filed = _filed(loaded.works)
        for index, reason in waiting.items():  # in its intake only, its names kept; one a work holds by now stays publishing
            if index in states and states[index].stage in _READY and planned[index].sha256 not in filed:
                _write_state(staged[index], states[index], stage="pending", reason=reason)
        for index, work in names.items():  # persisted before the first write, so an interrupted publication resumes with these names
            _write_state(staged[index], states[index], stage="publishing", key=work.key, pdf_name=work.pdf_name)
        common.files.ensure_folders(report.path.parent, project / "pdfs")  # both entries durable on every run, before the first write
        slot = project / common.locks.SLOT
        for target, content in copies.items():  # the order that lets a rerun complete an interrupted run (module Design principles)
            common.files.write_new_bytes(target, content, temporary=slot)
        if rows is not None:
            common.files.replace_text(project / store.PDF_SOURCES, rows, temporary=slot)
        for key, record in records.items():
            store.write_record(project / "works" / f"{key}.yaml", record, temporary=slot)
        common.files.replace_text(report.path, render_import_report(report), temporary=slot)
        works = store.load_project(project).works
        attaching = [folder for index, folder in staged.items() if planned[index].outcome == "attached"]
        for folder in [*(staged[index] for index in names), *attaching, *completing.values()]:  # a publication once it verifies
            state = _read_state(folder)
            if state.stage == "publishing" and (problem := _published(project, works, state)):
                msg = f"work {state.key} in {project}: its publication {problem}; its intake stays unfinished"
                raise ValueError(msg)
            _write_state(folder, state, stage="filed")
    return report


def import_pdfs(  # noqa: PLR0913 - the project, inputs and cache, the key, transport and agent launcher
    project: Path,
    pdfs: Sequence[Path],
    cache: Path,
    *,
    env: Mapping[str, str] = os.environ,
    transport: http.Transport = http.fetch,
    launcher: "review.run.Launcher | None" = None,  # quoted: `review` imports this package back, so its modules exist at call time only
) -> ImportReport:
    """Decide PDFs that no work names, take new ones through the intake, file the PDFs, write the records and publish the report.

    Parameters
    ----------
    project : Path
        Project folder on a local file system; PDFs are filed in `<project>/pdfs/`.
    pdfs : Sequence[Path]
        PDF files and folders, inbox or fetched, possibly none; a folder is read recursively for files with a `.pdf`
        suffix, in sorted order. Every candidate the intake retains that is not filed is decided besides them; with at
        least one PATH, only those given are advanced (module Responsibilities).
    cache : Path
        Existing cache folder outside every project folder on a local file system, the identification's
        (`sources_identify` Notes); it holds the intake folder (module Notes).
    env : Mapping[str, str]
        Environment that may hold `OPENALEX_API_KEY`; without it the shared quota applies.
    transport : http.Transport
        The request function; tests inject a fake.
    launcher : review.run.Launcher | None
        Starts the agent processes of the title-page check; None is `review.run.launch`, tests inject a fake.

    Returns
    -------
    ImportReport
        The outcome of every given PDF in input order, then of every retained candidate by sha256 (under its original
        path), the report path and the commands of a pending text recovery.

    Raises
    ------
    ValueError
        If the project does not load; nothing is written in the project then. Also after the writes, if a published work
        does not verify in the project; its intake then stays unfinished, and a rerun completes the other PDFs.
    RuntimeError
        If the cache folder, the intake folder or another folder derived from it lies inside this or another project
        (`common.locks.require_outside`, before any folder is created; a candidate's folder in the intake, new or
        existing, before it is read, staged or written), a candidate's folder is a symbolic link, dangling or not
        (`common.locks.LockError`, before then too), another holder holds the intake lock or the project lock, a review
        apply is pending recovery in the project (`common.locks.hold_project`), a folder lies on no local file system
        (`common.locks`), or a waiting PDF fails a check of the plan again (the guard of its bound); nothing is written
        in the project then.
    FileNotFoundError
        If a given path does not exist (a usage error, not a failure of one PDF) or the cache folder is missing; nothing
        is written then.
    FileExistsError
        If `reports` or `pdfs` is no folder; nothing is written in the project then.
    OSError
        If a write fails; a rerun completes the publication (module Design principles).

    Notes
    -----
    A failure of one PDF never refuses the import: that PDF is pending with the reason, and the others go on (module
    Design principles). The PDFs, the source rows, the records and last the report are published once every outcome is
    known and every check passed; when a write fails, the error propagates and a rerun completes it. A pending PDF is
    advanced by a rerun from its stage: by one without PATH, or by one that gives its PDF (as a file or inside a given
    folder). An import with PATH does not advance a retained candidate it does not give: no identification request and
    no agent call for it (Rino's decision 29.2). The publication still decides it: a retained identified one as a found
    PDF, so it can attach or meet a holder conflict, a ready or publishing one as always; every other one keeps its
    state, a pending one pending with its reason and how it is retried.

    """
    common.locks.require_local(project)
    given = _given(pdfs)  # before anything is written
    intake = _namespace(project, cache)
    common.locks.require_outside(intake)  # a derived cache folder too, refused before any is created
    client = identify.cache_client(cache, env, transport)
    common.files.ensure_folders(intake)  # durable with its parents before a candidate is staged in it
    common.locks.require_local(intake)
    with common.locks.hold(intake / _INTAKE_LOCK, _INTAKE_HELD):
        results, found, staging, states, settings = _decide(project, client, intake, given)
        staged = {index: intake / results[index].sha256 for index in found.keys() & states.keys()}  # found in its stage: its snapshot is copied
        advanced = {staged[index]: states[index] for index in staged}
        for index, item in staging.items():  # agent calls and OCR waits outside the project lock
            folder = staged[index] = intake / results[index].sha256
            ungiven = bool(pdfs) and index >= len(given)  # retained, and this import with PATH does not give it: its state stands
            if folder not in advanced:
                try:
                    if not folder.exists():
                        _stage(folder, settings, given[index][0], results[index], item)
                    advanced[folder] = states[index] if ungiven else _advance(folder, client, env, transport, launcher or review.run.launch)
                except _FAILURES as error:  # a failure of this PDF: it waits (module Design principles)
                    advanced[folder] = _stopped(folder, results[index], f"its intake stopped: {error}")
            state = advanced[folder]
            reason = state.reason if state.stage == "pending" else _GONE if state.stage == "filed" else ""
            reason = "; ".join(filter(None, [reason, _UNGIVEN])) if ungiven and state.stage == "pending" else reason
            results[index] = replace(results[index], source=state.source, reason=reason)  # its original path, as staged
        return _publish(project, cache, intake, given, results, found, staged, {index: advanced[folder] for index, folder in staged.items()})


def render_import_report(report: ImportReport) -> str:
    """Return the report as Markdown in English: the counts per outcome, one row per PDF in input order, the text recovery commands."""
    lines = ["# Import report", "", "| Outcome | PDFs |", "| --- | ---: |", *(f"| {name} | {count} |" for name, count in report.counts().items())]
    rows = [(identify.literal(result.source), result.outcome, result.key, result.pdf_name, result.reason) for result in report.pdfs]
    lines += identify.table("PDFs", ["Original path", "Outcome", "Work", "PDF name", "Reason"], rows)
    if report.commands:
        intro = "Recover the text of the `OCR pending` PDFs in a Slurm job step, then run this import again on the login node"
        lines += ["", "## Text recovery", "", f"{intro} (with the same `--env-file`, if any):", "", "```bash", *report.commands, "```"]
    return "\n".join(lines) + "\n"
