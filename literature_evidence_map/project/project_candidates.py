"""The candidate ledger of a literature project: works a search found, with their provenance (REFERENCE.md sections 2, 4).

Responsibilities:
  - Load and validate `<project>/records/candidates/` (`load`): one `<run>.jsonl` per search run, whose lines are merged into
    one candidate per work, refused with one error that lists every violation; the ledger's part of the project's
    exclusions (`schema.Exclusion`) is checked against it
  - Record a search result (`record`), the one writer of search results: a conflicting DOI writes nothing, a new
    candidate is written whole, a seen one only as the new discovery and a DOI it lacks; a candidate a work holds is
    recorded like any other, since the fetch reads the open-access locations of a work without PDF from it
  - Tell which work of the project holds a candidate (`holders`, one index of the works by OpenAlex id and normalised
    DOI), the one comparison of the search, the fetch, the import and the status

Design principles:
  - A candidate never becomes a work here and never gets a work key; the import is the only way into `works/`
  - Append-only: a line is never changed, so a recorded candidate keeps every field as first recorded, with one
    exception: a later hit fills a DOI the candidate lacks, after the conflict check, so a DOI another candidate holds is
    refused and a recorded DOI is never replaced or removed
  - An interrupted run loses at most the hit being written: a line is written with its line end in one call and
    fsynced; what stands after a file's last line end is no line, ignored by `load` and cut off by the next append
  - `record` reads no line: it takes the ledger `load` or the previous call returned and returns the ledger after the
    call, equal to what `load` reads then; a call that writes nothing returns the ledger it was given
  - A DOI is compared normalised: a candidate holds it so (the schema refuses another form), a work's DOI is normalised by
    `schema.normalize_doi` for the comparison and stays as stored
  - Fail closed: a stray entry, a line that is none of the two forms or names another run than its file, a candidate
    without or with two full records, two DOIs of one candidate, a DOI of two candidates and an exclusion of an OpenAlex
    id that is no candidate refuse the ledger; a symbolic link at `candidates/` or at another folder writers write into
    refuses too, an unused ledger included (`project_store.linked_folders`)

This module does NOT:
  - Take the project lock or check that a ledger it is given is current: the commands that call it hold
    the project lock (`common.locks.hold_project`) for their whole run, as the import does, and pass the ledger `load` or
    the previous call returned
  - Query an API, decide on inclusion or write an exclusion (`project_update` does)

Notes:
  Lines:
    a JSON object: the first hit of a work is its full record (`schema.Candidate`) with that one discovery and without
    the fields at their default; every later hit, of whatever run, is `{"id", "discoveries": [<one>]}`, with `"doi"`
    where it fills a missing one (`schema.CandidateHit`). The run of every discovery is the file's name; the fetch's
    lookups are the run `fetch`.
  Order of the discoveries:
    the one of the full record first, so the run that found a candidate first stays known, then the others by run name
    and line, each once (a hit that fills only the DOI repeats a discovery); the order of the files does not count.

"""

import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from pydantic import TypeAdapter, ValidationError

from literature_evidence_map import common

from . import project_schema as schema
from . import project_store as store

Outcome = Literal["conflict", "new", "seen"]

_SUFFIX = ".jsonl"
_CANDIDATE, _HIT = TypeAdapter(schema.Candidate), TypeAdapter(schema.CandidateHit)
_FULL = b'"title":'  # the key only a full candidate record has; a string value `title` is followed by no colon, a quote inside one is escaped


@dataclass(frozen=True, slots=True)
class Ledger:
    """The candidates of a project, a read-only mapping sorted by id."""

    candidates: Mapping[str, schema.Candidate]


@dataclass(frozen=True, slots=True)
class Holders:
    """The works by OpenAlex id and by normalised DOI, each with its position among them (`holders`)."""

    by_id: Mapping[str, tuple[int, str]]
    by_doi: Mapping[str, tuple[int, str]]

    def of(self, candidate: schema.Candidate) -> str | None:
        """Return the key of the first work with the candidate's id as its OpenAlex id or with its DOI, None without one."""
        found = [work for work in (self.by_id.get(candidate.id), self.by_doi.get(candidate.doi or "")) if work is not None]
        return min(found)[1] if found else None


def holders(works: Mapping[str, schema.Work]) -> Holders:
    """Return the index that tells which of the works holds a candidate."""
    by_id: dict[str, tuple[int, str]] = {}
    by_doi: dict[str, tuple[int, str]] = {}
    for position, (key, work) in enumerate(works.items()):
        if work.metadata.openalex_id:
            by_id.setdefault(work.metadata.openalex_id, (position, key))
        if work.metadata.doi and (doi := schema.normalize_doi(work.metadata.doi)):
            by_doi.setdefault(doi, (position, key))
    return Holders(by_id, by_doi)


# ---------------------------------------------------------------- reading
def _line(data: bytes, where: str, run: str, errors: list[str]) -> schema.Candidate | schema.CandidateHit | None:
    """Return the validated line of a run's file, or None after appending its violations, named by file and line, to the errors."""
    line: schema.Candidate | schema.CandidateHit
    try:
        line = (_CANDIDATE if _FULL in data else _HIT).validate_json(data)
    except ValidationError as error:
        for item in error.errors(include_url=False):
            field = ".".join(map(str, item["loc"]))
            errors.append(f"{where}: {field + ': ' if field else ''}{item['msg']}")
        return None
    if len(line.discoveries) != 1 or line.discoveries[0].run != run:
        errors.append(f"{where}: a line holds one discovery, of the run its file names")
        return None
    return line


def _ordered(held: list[schema.Discovery], later: list[schema.Discovery]) -> list[schema.Discovery]:
    """Return the discoveries with the later ones, each once, in the ledger's order (module Notes); the first held one stays first."""
    first, *others = held
    return [first, *sorted((item for item in dict.fromkeys([*others, *later]) if item != first), key=lambda item: item.run)]


def _merged(full: list[tuple[str, schema.Candidate]], hits: list[tuple[str, schema.CandidateHit]], errors: list[str]) -> dict[str, schema.Candidate]:
    """Return the candidates of the full records and later hits in their file order, each with its place, after appending the violations."""
    records: dict[str, schema.Candidate] = {}
    for where, record in full:
        if record.id in records:
            errors.append(f"{where}: a second full record of candidate {record.id}")
        records.setdefault(record.id, record)
    later: dict[str, list[schema.Discovery]] = {}
    dois = {record.id: record.doi for record in records.values() if record.doi is not None}
    for where, hit in hits:
        if hit.id not in records:
            errors.append(f"{where}: candidate {hit.id} has no full record")
        elif hit.doi is not None and dois.setdefault(hit.id, hit.doi) != hit.doi:
            errors.append(f"{where}: doi {hit.doi!r} differs from the candidate's {dois[hit.id]!r}")
        later.setdefault(hit.id, []).extend(hit.discoveries)
    owners: dict[str, str] = {}
    for candidate, doi in sorted(dois.items()):
        if (owner := owners.setdefault(doi, candidate)) != candidate:
            errors.append(f"{common.paths.CANDIDATES}/: doi {doi!r} of candidate {candidate} is also the doi of {owner}")
    for name, discoveries in later.items():
        if name in records:
            merged = {"doi": dois.get(name), "discoveries": _ordered(records[name].discoveries, discoveries)}
            records[name] = records[name].model_copy(update=merged)
    return records


def load(folder: Path, exclusions: Iterable[schema.Exclusion]) -> Ledger:
    """Load and validate the candidate ledger of a project folder.

    Parameters
    ----------
    folder : Path
        Project folder; a folder without an entry `candidates` holds an empty ledger once its write folders hold no
        symbolic link.
    exclusions : Iterable[schema.Exclusion]
        The project's exclusions (`project_store.Project.exclusions`), whose OpenAlex ids must be candidates.

    Returns
    -------
    Ledger
        The candidates sorted by id.

    Raises
    ------
    ValueError
        If `candidates/` is a symbolic link, dangling or not, or another folder writers write into is one
        (`project_store.linked_folders`), before anything is read; or for any refusal of the module's Design principles;
        the message lists every violation, that of a line with its file and line number.

    """
    directory = folder / common.paths.CANDIDATES
    errors = store.linked_folders(folder)  # nothing is read through a link, and no unused ledger lets a writer write through one
    candidates: dict[str, schema.Candidate] = {}
    if not errors and os.path.lexists(directory):
        if directory.is_dir():
            candidates = _read(directory, errors)
        else:
            errors.append(f"{common.paths.CANDIDATES}: not a folder")
    if not errors:  # else a missing candidate may be a line that did not load
        errors += [
            f"{common.paths.EXCLUSIONS_FILE}: {item.id!r} is no candidate"
            for item in exclusions
            if re.fullmatch(schema.OPENALEX_ID_PATTERN, item.id) and item.id not in candidates
        ]
    if errors:
        raise ValueError("\n".join([f"Invalid candidate ledger {directory}:", *(f"- {error}" for error in errors)]))
    return Ledger(MappingProxyType(dict(sorted(candidates.items()))))


def _read(directory: Path, errors: list[str]) -> dict[str, schema.Candidate]:
    """Return the merged candidates of every run's file, after appending the violations."""
    full: list[tuple[str, schema.Candidate]] = []
    hits: list[tuple[str, schema.CandidateHit]] = []
    for path in sorted(directory.iterdir(), key=lambda path: path.stem):
        name = f"{common.paths.CANDIDATES}/{path.name}"
        if path.suffix != _SUFFIX or not re.fullmatch(schema.SEARCH_RUN_PATTERN, path.stem) or path.is_symlink() or not path.is_file():
            errors.append(f"{name}: not a ledger entry; only <run>{_SUFFIX} files belong here")
            continue
        lines = path.read_bytes().split(b"\n")[:-1]  # what follows the last line end is an interrupted append
        for number, data in enumerate(lines, start=1):
            line = _line(data, f"{name}:{number}", path.stem, errors)
            if isinstance(line, schema.Candidate):
                full.append((f"{name}:{number}", line))
            elif line is not None:
                hits.append((f"{name}:{number}", line))
    return _merged(full, hits, errors)


# ---------------------------------------------------------------- writing
def _append(folder: Path, line: schema.Candidate | schema.CandidateHit) -> None:
    """Append the line to its run's file, durable on return, after cutting off what an interrupted append left there."""
    path = folder / common.paths.CANDIDATES / f"{line.discoveries[0].run}{_SUFFIX}"
    if created := not path.exists():
        common.files.ensure_folders(path.parent)
    data = line.model_dump_json(exclude_defaults=True).encode() + b"\n"
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o666)
    try:
        end = _end(descriptor)
        os.ftruncate(descriptor, end)
        if os.pwrite(descriptor, data, end) != len(data):
            msg = f"{path}: the line of candidate {line.id} was not written whole"
            raise OSError(msg)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    if created:
        common.files.sync_folder(path.parent)


def _end(descriptor: int) -> int:
    """Return the position after the file's last line end: its size, unless an append was interrupted."""
    end = os.fstat(descriptor).st_size
    if end == 0 or os.pread(descriptor, 1, end - 1) == b"\n":
        return end
    return os.pread(descriptor, end, 0).rfind(b"\n") + 1


def record(folder: Path, ledger: Ledger, found: schema.Candidate) -> tuple[Outcome, Ledger]:
    """Record a candidate a search found, with its one discovery.

    Parameters
    ----------
    folder : Path
        Project folder.
    ledger : Ledger
        The ledger `load` or the previous call returned, while the caller holds the project lock for its run (not
        checked).
    found : schema.Candidate
        The candidate as the search read it, with exactly one discovery.

    Returns
    -------
    tuple[Outcome, Ledger]
        The first outcome that applies: `conflict` (the DOI is another candidate's, or the id is a candidate with
        another DOI where both are set), writing nothing; `new` (written whole); `seen` (the candidate exists: the
        discovery is appended unless an equal one is there, the DOI of `found` is taken when the candidate has none, and
        every other field stays as first recorded; written only when the discovery is new or the DOI is filled). Then the
        ledger after the call, the given one when nothing was written. A recorded DOI is never replaced or removed.

    Raises
    ------
    ValueError
        If `found` holds not exactly one discovery.

    """
    if len(found.discoveries) != 1:
        msg = f"candidate {found.id}: a search result holds exactly one discovery"
        raise ValueError(msg)
    existing = ledger.candidates.get(found.id)
    if found.doi is not None and any(other.doi == found.doi for other in ledger.candidates.values() if other.id != found.id):
        return "conflict", ledger
    if existing is None:
        _append(folder, found)
        return "new", Ledger(MappingProxyType(dict(sorted({**ledger.candidates, found.id: found}.items()))))
    if existing.doi is not None and found.doi is not None and existing.doi != found.doi:
        return "conflict", ledger
    discovery, filled = found.discoveries[0], found.doi if existing.doi is None else None
    if discovery in existing.discoveries and filled is None:
        return "seen", ledger
    _append(folder, schema.CandidateHit(id=found.id, discoveries=[discovery], doi=filled))
    updated = existing.model_copy(update={"doi": existing.doi or filled, "discoveries": _ordered(existing.discoveries, [discovery])})
    return "seen", Ledger(MappingProxyType({**ledger.candidates, found.id: updated}))
