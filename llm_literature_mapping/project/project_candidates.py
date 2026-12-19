"""The candidate ledger of a literature project: works a search found, with provenance and screening decisions (docs/PLAN.md 4.2, 4.4).

Responsibilities:
  - Load and validate `<project>/candidates/` (`load`): one `<id>.yaml` per candidate and the owner's `exclusions.yaml`,
    each of its rows validated on its own, refused with one error that lists every violation
  - Tell whether a work of the project holds a candidate (`held`: by OpenAlex id or normalised DOI), the one comparison
    of the search's record and the fetch's eligibility
  - Record a search result (`record`), the one writer of search results: a known work or a conflicting DOI writes nothing,
    a new candidate is written, a seen one gets the discovery appended and a DOI it lacks filled
  - Append a screening decision (`decide`, its composition `appended` without a write, which the review apply stages)
    and an owner exclusion (`exclude`), and select the decision taken under the current inclusion criteria (`current`,
    by the digest `criteria_sha256`)
  - Create the ledger (`create`): `candidates/` with an empty `exclusions.yaml`, published together, before its first
    candidate or search run folder

Design principles:
  - A candidate never becomes a work here and never gets a work key; the import is the only way into `works/`
  - Append-only: a recorded candidate keeps every field as first recorded, the abstract its decisions were taken on
    included, with one exception: a later hit fills a DOI the candidate lacks, after the conflict check, so a DOI another
    candidate holds is refused and a recorded DOI is never replaced or removed; discoveries, decisions and exclusions are
    only appended, and a decision under other criteria stays as history
  - The writers (`record`, `decide`, `exclude`) read no file: each takes the ledger `load` or the previous writer call
    returned and returns the ledger after the call, equal to what `load` reads then; a call that writes nothing returns
    the ledger it was given
  - Each call writes at most one file, replaced atomically by `project_store.write_record` through the project's slot
    (`common.locks.SLOT`), so no call leaves two files inconsistent; `record` with nothing new writes nothing
  - The owner's exclusions are never lost silently: an existing `candidates/` without a regular `exclusions.yaml`
    refuses the ledger, and `create` publishes the folder only together with that file; only a missing entry
    `candidates` is an unused ledger, and a symbolic link there, at `runs/`, at a run folder in it or at another folder
    writers write into refuses, dangling or not, an unused ledger included (`project_store.linked_folders`)
  - A DOI is compared normalised: a candidate holds it so (the schema refuses another form), a work's DOI is normalised by
    `schema.normalize_doi` for the comparison and stays as stored
  - Fail closed: a stray entry, a file name that is not its candidate's id, a DOI two candidate files share, an exclusion
    of no candidate and a repeated exclusion refuse the ledger
  - A candidate id becomes a path only through `file`, which refuses an id that is no OpenAlex id before any path
    exists, so no id names a file outside `candidates/`

This module does NOT:
  - Take the project lock or check that a ledger it is given is current: the commands that call it hold
    `common.locks.PROJECT_LOCK` for their whole run, as the import does, and pass the ledger `load` or the previous writer
    call returned
  - Read `candidates/runs/` (the search's run records), query an API or decide on inclusion

Notes:
  Cost:
    `load` reads every file of the ledger; a writer reads none and writes at most one, so a search run that records n hits
    reads the ledger once and writes at most n files.
  Creation:
    `create` writes `exclusions.yaml` into a private `.<project name>.candidates.partial-<random>/` beside the
    project's real path (its parent, which must lie in no project and on the project's file system), renames that
    folder to `candidates/` and fsyncs the project folder; a kill before the rename leaves no ledger (an unused one)
    and nothing in the project, only that staging folder beside it, which nothing reads, for removal by hand.

"""

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal

import yaml
from pydantic import ConfigDict, TypeAdapter, ValidationError

from llm_literature_mapping import common

from . import project_schema as schema
from . import project_store as store

FOLDER = "candidates"  # `<project>/candidates/`
EXCLUSIONS = "exclusions.yaml"
RUNS = "runs"  # the search's run records, a folder this module neither reads nor writes

Outcome = Literal["known_work", "conflict", "new", "seen"]

_CANDIDATE = TypeAdapter(schema.Candidate)
_EXCLUSION = TypeAdapter(schema.CandidateExclusion)
_ROWS = TypeAdapter(list[object], config=ConfigDict(strict=True))  # `exclusions.yaml`, a list whose rows are validated one by one


@dataclass(frozen=True, slots=True)
class Ledger:
    """The candidates of a project, a read-only mapping sorted by id, and the owner's exclusions in file order."""

    candidates: Mapping[str, schema.Candidate]
    exclusions: tuple[schema.CandidateExclusion, ...]


def _field(loc: Iterable[str | int]) -> str:
    path = "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in loc).lstrip(".")
    return f"{path}: " if path else ""


def _valid[T](adapter: TypeAdapter[T], data: object, label: str, errors: list[str], loc: tuple[int, ...] = ()) -> T | None:
    """Return the validated data, or None after appending each violation, named by its field below `loc`, to the errors."""
    try:
        return adapter.validate_python(data)
    except ValidationError as error:
        errors.extend(f"{label}: {_field((*loc, *item['loc']))}{item['msg']}" for item in error.errors(include_url=False))
    return None


def _read[T](path: Path, adapter: TypeAdapter[T], errors: list[str]) -> T | None:
    """Return the validated content of a ledger file, or None after appending its violations to the errors."""
    label = f"{FOLDER}/{path.name}"
    try:
        data = store.read_yaml(path)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        errors.append(f"{label}: {' '.join(str(error).split())}")
    except ValueError as error:  # `read_yaml` refused repeated keys, one per line
        errors.extend(f"{label}: {line}" for line in str(error).splitlines())
    else:
        return _valid(adapter, data, label, errors)
    return None


def _candidate(path: Path, errors: list[str]) -> schema.Candidate | None:
    """Return the validated candidate file, after appending its violations and a candidate id that is not the file name."""
    candidate = _read(path, _CANDIDATE, errors)
    if candidate is not None and candidate.id != path.stem:
        errors.append(f"{FOLDER}/{path.name}: id {candidate.id!r} differs from the file name")
    return candidate


def _exclusions(path: Path, errors: list[str]) -> list[tuple[int, schema.CandidateExclusion]]:
    """Return the valid rows of `exclusions.yaml` with their indexes, after appending the violations of the file and its rows."""
    rows = _read(path, _ROWS, errors) or []
    checked = [(index, _valid(_EXCLUSION, data, f"{FOLDER}/{path.name}", errors, (index,))) for index, data in enumerate(rows)]
    return [(index, row) for index, row in checked if row is not None]


def _check(files: Mapping[str, schema.Candidate | None], exclusions: Iterable[tuple[int, schema.CandidateExclusion]], errors: list[str]) -> None:
    """Append a violation for every DOI an earlier file holds, every exclusion of no candidate file and every repeated one."""
    owners: dict[str, str] = {}
    errors.extend(
        f"{FOLDER}/{name}.yaml: doi {candidate.doi!r} is also the doi of {FOLDER}/{owner}.yaml"
        for name, candidate in files.items()
        if candidate is not None and candidate.doi is not None and (owner := owners.setdefault(candidate.doi, name)) != name
    )
    excluded: set[str] = set()
    for index, exclusion in exclusions:
        where = f"{FOLDER}/{EXCLUSIONS}: [{index}].candidate: {exclusion.candidate!r}"
        if exclusion.candidate not in files:
            errors.append(f"{where} is no candidate")
        if exclusion.candidate in excluded:
            errors.append(f"{where} is excluded before")
        excluded.add(exclusion.candidate)


def load(folder: Path) -> Ledger:
    """Load and validate the candidate ledger of a project folder.

    Parameters
    ----------
    folder : Path
        Project folder; a folder without an entry `candidates` holds an empty ledger once its write folders hold no
        symbolic link.

    Returns
    -------
    Ledger
        The candidates sorted by id and the exclusions.

    Raises
    ------
    ValueError
        If `candidates/` is a symbolic link, dangling or not, or another folder writers write into is one
        (`project_store.linked_folders`), before anything is read; if an entry of `candidates/` is neither `<id>.yaml`,
        `exclusions.yaml` nor the folder `runs/`, a file is invalid or its candidate's id is not its file name, two
        candidate files hold one DOI, `exclusions.yaml` is missing, no regular file (a symbolic link included) or no
        list, or one of its rows is invalid, or a valid row excludes no candidate or repeats an exclusion; the message
        lists every violation. A candidate file that did not load still counts as a candidate by its file name for the
        exclusion check.

    """
    directory = folder / FOLDER
    if linked := store.linked_folders(folder):  # nothing is read through a link, and no unused ledger lets a writer write through one
        raise ValueError("\n".join([f"Invalid candidate ledger {directory}:", *(f"- {error}" for error in linked)]))
    if not os.path.lexists(directory):  # only a missing entry is an unused ledger: a link there, dangling or not, refused above
        return Ledger(MappingProxyType({}), ())
    if not directory.is_dir():
        msg = f"Invalid candidate ledger {directory}:\n- {FOLDER}: not a folder"
        raise ValueError(msg)
    errors: list[str] = []
    files: dict[str, schema.Candidate | None] = {}
    owner = directory / EXCLUSIONS
    if owner.is_file() and not owner.is_symlink():
        exclusions = _exclusions(owner, errors)
    else:  # never read as empty: the owner's exclusions would be lost silently
        exclusions = []
        errors.append(f"{FOLDER}/{EXCLUSIONS}: missing or no regular file; restore it, or create it holding [] once the owner confirms none is lost")
    for path in sorted(directory.iterdir()):
        if (path.name == RUNS and path.is_dir()) or path == owner:
            continue
        if path.is_file() and path.suffix == ".yaml":
            files[path.stem] = _candidate(path, errors)
        else:
            errors.append(f"{FOLDER}/{path.name}: not a ledger entry; only <id>.yaml, {EXCLUSIONS} and {RUNS}/ belong here")
    _check(files, exclusions, errors)
    if errors:
        raise ValueError("\n".join([f"Invalid candidate ledger {directory}:", *(f"- {error}" for error in errors)]))
    candidates = {name: candidate for name, candidate in sorted(files.items()) if candidate is not None}
    return Ledger(MappingProxyType(candidates), tuple(exclusion for _, exclusion in exclusions))


def file(folder: Path, candidate_id: str) -> Path:
    """Return the file `<folder>/candidates/<id>.yaml` of a candidate id, the one place that builds it.

    Raises
    ------
    ValueError
        If the id does not match `schema.OPENALEX_ID_PATTERN`, before a path is built from it.

    """
    if not re.fullmatch(schema.OPENALEX_ID_PATTERN, candidate_id):
        msg = f"candidate id {candidate_id!r} does not match {schema.OPENALEX_ID_PATTERN}"
        raise ValueError(msg)
    return folder / FOLDER / f"{candidate_id}.yaml"


def load_files(folder: Path, ids: Iterable[str]) -> Mapping[str, schema.Candidate]:
    """Load and validate exactly the named candidate files of a project folder, for a stage that works on a few candidates.

    Each file gets the validation `load` applies to it. The ledger-wide rules (a DOI held by two files, the exclusions)
    are not applied, `exclusions.yaml` and the other files are not read.

    Parameters
    ----------
    folder : Path
        Project folder.
    ids : Iterable[str]
        The candidate ids, which name the files `<id>.yaml` (`file`).

    Returns
    -------
    Mapping[str, schema.Candidate]
        The candidates by id, every named one.

    Raises
    ------
    ValueError
        If an id is no OpenAlex id (`file`), before any file is touched; or if a named file is missing or invalid or its
        candidate's id is not its file name, the message listing every violation.

    """
    names = list(dict.fromkeys(ids))
    if invalid := [name for name in names if not re.fullmatch(schema.OPENALEX_ID_PATTERN, name)]:  # all named before a file is touched
        msg = f"candidate ids {invalid} do not match {schema.OPENALEX_ID_PATTERN}"
        raise ValueError(msg)
    paths = {name: file(folder, name) for name in names}
    errors: list[str] = []
    found: dict[str, schema.Candidate] = {}
    for name, path in paths.items():
        if not path.is_file():
            errors.append(f"{FOLDER}/{path.name}: no candidate file")
        elif (candidate := _candidate(path, errors)) is not None:  # a misnamed one has its error: nothing is left out silently
            found[name] = candidate
    if errors:
        raise ValueError("\n".join([f"Invalid candidate files of {folder / FOLDER}:", *(f"- {error}" for error in errors)]))
    return MappingProxyType(found)


def criteria_sha256(settings: schema.ProjectSettings) -> str:
    """Return the sha256 of the inclusion criteria as canonical JSON (sorted keys, no spaces, UTF-8), a decision's criteria version."""
    text = json.dumps(settings.inclusion_criteria, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def create(folder: Path) -> None:
    """Create `candidates/` holding `exclusions.yaml` with `[]`, by one rename of a folder staged beside the project, unless it exists.

    The first write of the ledger and of a search run folder calls it, under the project lock (not checked); module
    Notes: creation.

    Raises
    ------
    common.locks.LockError
        If the project's parent lies inside a project folder.
    ValueError
        If the project folder is a mount point.

    """
    if os.path.lexists(folder / FOLDER):
        return
    real = Path(os.path.realpath(folder))
    common.locks.require_outside(real.parent)  # staged beside the project, in no project
    if real.parent.stat().st_dev != real.stat().st_dev:
        msg = f"{folder} is a mount point: its ledger is staged in the parent folder, which lies on another file system"
        raise ValueError(msg)
    staging = Path(tempfile.mkdtemp(prefix=f".{real.name}.{FOLDER}.partial-", dir=real.parent))
    common.files.write_new_text(staging / EXCLUSIONS, store.dump_record([]))
    staging.rename(real / FOLDER)
    common.files.sync_folder(real)


def _write(folder: Path, ledger: Ledger, candidate: schema.Candidate) -> Ledger:
    """Write the candidate's file and return the ledger holding it, the candidates in id order."""
    create(folder)
    store.write_record(file(folder, candidate.id), candidate, temporary=folder / common.locks.SLOT)
    return Ledger(MappingProxyType(dict(sorted({**ledger.candidates, candidate.id: candidate}.items()))), ledger.exclusions)


def held(candidate: schema.Candidate, works: Mapping[str, schema.Work]) -> bool:
    """Return whether a work holds the candidate: its id is a work's OpenAlex id, or its DOI a work's DOI after `schema.normalize_doi`."""
    dois = {schema.normalize_doi(work.metadata.doi) for work in works.values() if work.metadata.doi is not None}
    return any(candidate.id == work.metadata.openalex_id for work in works.values()) or candidate.doi in dois


def record(folder: Path, ledger: Ledger, found: schema.Candidate, works: Mapping[str, schema.Work]) -> tuple[Outcome, Ledger]:
    """Record a candidate a search found, with its one discovery.

    Parameters
    ----------
    folder : Path
        Project folder.
    ledger : Ledger
        The ledger `load` or the previous writer call returned, while the caller holds the project lock for its run (not
        checked).
    found : schema.Candidate
        The candidate as the search read it, with exactly one discovery and no decisions.
    works : Mapping[str, schema.Work]
        The project's works (`project_store.load_project(folder).works`).

    Returns
    -------
    tuple[Outcome, Ledger]
        The first outcome that applies: `known_work` (a work holds the candidate, `held`), `conflict` (the DOI is another
        candidate's, or the id is a candidate with another DOI where both are set), both writing nothing; `new`
        (written); `seen` (the candidate exists: the discovery is appended unless an equal one is there, the DOI of
        `found` is taken when the candidate has none, and every other field stays as first recorded; written only when
        the discovery is new or the DOI is filled). Then the ledger after the call, the given one when nothing was
        written. A recorded DOI is never replaced or removed.

    Raises
    ------
    ValueError
        If `found` holds not exactly one discovery or holds a decision.

    """
    if len(found.discoveries) != 1 or found.decisions:
        msg = f"candidate {found.id}: a search result holds exactly one discovery and no decisions"
        raise ValueError(msg)
    if held(found, works):
        return "known_work", ledger
    existing = ledger.candidates.get(found.id)
    if found.doi is not None and any(other.doi == found.doi for other in ledger.candidates.values() if other.id != found.id):
        return "conflict", ledger
    if existing is None:
        return "new", _write(folder, ledger, found)
    if existing.doi is not None and found.doi is not None and existing.doi != found.doi:
        return "conflict", ledger
    discovery = found.discoveries[0]
    discoveries = existing.discoveries if discovery in existing.discoveries else [*existing.discoveries, discovery]
    updated = existing.model_copy(update={"doi": existing.doi or found.doi, "discoveries": discoveries})
    return "seen", ledger if updated == existing else _write(folder, ledger, updated)


def appended(ledger: Ledger, candidate_id: str, decision: schema.Decision) -> schema.Candidate:
    """Return the ledger's candidate with the screening decision appended, writing nothing: what `decide` writes.

    Raises
    ------
    ValueError
        If the id is no candidate of the ledger.

    """
    candidate = ledger.candidates.get(candidate_id)
    if candidate is None:
        msg = f"{candidate_id!r} is no candidate of the ledger"
        raise ValueError(msg)
    return candidate.model_copy(update={"decisions": [*candidate.decisions, decision]})


def decide(folder: Path, ledger: Ledger, candidate_id: str, decision: schema.Decision) -> Ledger:
    """Append a screening decision to a candidate (`appended`), write its file and return the ledger after the call.

    `ledger` is the one `load` or the previous writer call returned, while the caller holds the project lock for its run
    (not checked).

    Raises
    ------
    ValueError
        If the id is no candidate of the ledger.

    """
    return _write(folder, ledger, appended(ledger, candidate_id, decision))


def current(candidate: schema.Candidate, criteria: str) -> schema.Decision | None:
    """Return the candidate's latest decision taken under the criteria digest (`criteria_sha256`), or None."""
    return next((decision for decision in reversed(candidate.decisions) if decision.criteria_sha256 == criteria), None)


def exclude(folder: Path, ledger: Ledger, candidate_id: str, reason: str) -> Ledger:
    """Append an owner exclusion of a candidate to `candidates/exclusions.yaml` and return the ledger after the call.

    `ledger` is the one `load` or the previous writer call returned, while the caller holds the project lock for its run
    (not checked).

    Raises
    ------
    ValueError
        If the id is no candidate of the ledger or is excluded already, or the reason is blank.

    """
    if candidate_id not in ledger.candidates:
        msg = f"{candidate_id!r} is no candidate of {folder}"
        raise ValueError(msg)
    if any(exclusion.candidate == candidate_id for exclusion in ledger.exclusions):
        msg = f"candidate {candidate_id} is excluded already"
        raise ValueError(msg)
    exclusions = (*ledger.exclusions, schema.CandidateExclusion(candidate=candidate_id, reason=reason))
    store.write_record(folder / FOLDER / EXCLUSIONS, exclusions, temporary=folder / common.locks.SLOT)
    return Ledger(ledger.candidates, exclusions)
