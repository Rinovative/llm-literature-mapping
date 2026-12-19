"""Apply of a review run: the accepted outcomes of every group written into the project's records, all or nothing and crash-safe.

Responsibilities:
  - Hold the mutexes of a project and a run for one whole `apply` or `recover`: a module-level `threading.Lock`, then
    the `flock` locks of `common.locks` on the permanent `<project>/.review.lock` (`common.locks.PROJECT_LOCK`) and then
    `<run>/.apply.lock`, both folders on a local file system only; the same process lock and run lock for a whole start of the runner
    (`hold_run`), so a start, an apply and a recover of a run exclude each other
  - Check the group folders of a run against the runner's plan for both of them (`unplanned`): no folder that is no
    planned group, every planned one a real directory (no symbolic link), none with other works, another work order or
    another recorded pass than its planned group
  - Compose the run (`apply`): require the folder of every group the runner's plan names and only planned groups
    matching it (`unplanned`), verify every group's chain,
    require the owner records the stages saw and the page texts the chains used, apply the accepted units per owner
    with `review_gate.materialize` onto one copy, each to the value of its verified outcome, allocate final ids, write
    checks and audit entries, withdraw the checks of declined and refused units, and validate the composed project; in
    the screening pass check every planned candidate against the ledger and compose one decision per accepted include
    or exclude (module notes, screening)
  - Move the staging and journal of an earlier attempt that died before its marker aside, stage every new record and
    the report in `<run>/apply/`, write the journal, check the staged transaction (the preflight), write the crash
    marker, replace the records, publish the report and remove the marker; `recover` completes a run a crash
    interrupted from its journal

Design principles:
  - All or nothing: nothing is replaced before every check passed and every payload, the report, the journal and the
    marker are durable; a crash before the marker replaced nothing, a crash after it leaves every record at its old or
    its new content and a marker only `recover` clears
  - One replacement branch for `apply` and `recover`, the preflight and then the replacement: every staged payload must
    match its journaled sha256 and load as the record of its target, the report as UTF-8 text, and every target be at
    its old sha256 (in `recover` also at its new one) before the first replacement; only targets still at old are
    replaced, from the verified bytes
  - The lock files are created once and never deleted or renamed, and a lock file is never read or replaced as a record
    or another file of the call: no file apply or recover reads or replaces below the project or run folder is reached
    through a symbolic link or is either lock file's inode
  - Fail closed: a held lock, another file system type, a marker or a record's temporary file of any run, a journal of
    the run that names another project, a run without its plan, a group of the run's plan without folder, a group folder that is no group of
    the plan, a planned one that is a symbolic link, or one that holds other works, another work order or another
    recorded pass than it, a chain `verify_chain` refuses, a project record, group file or `run.yaml` that changed
    since the stages, the plan check or this call read it, a work in two groups or an owner
    path decided twice in the run, a page text a chain used that no longer loads as it did, an applied value other
    than the verified one, a composed project the store or the endpoint rule refuses, or a journal that is not exactly
    the marker's refuses the call

This module does NOT:
  - Run stages, call agents or decide outcomes (`review_stages`), or judge candidates (`review_gate`)
  - Write the identification proposals of accepted identity units (the runner does)

Notes:
  Files: `<project>/.review.lock` and `<run>/.apply.lock` (mutexes, taken in this order; under them the project's
  write slot `common.locks.SLOT` is cleared first), `<project>/.review.pending.<run folder name>` (crash marker: the
  journal's path and sha256, written through that slot),
  `<run>/apply/<project path>.new` (staged records), `<run>/apply/apply_report.md` (staged report),
  `<run>/apply.journal.json` (journal: the project's real path, the run, every target and the report),
  `<run>/apply_report.md` (published report), `<run>/apply.abandoned.<n>/` (the staging and journal of an earlier
  attempt, moved aside), and `.review.<16 hex digits>.tmp` in a target's folder (the temporary file of its
  replacement, named by the sha256 of the run and the target, so `recover` finds and removes what a killed replacement
  left). A group is every folder of the run but a hidden one (`.` first, as the `.prepare-*` folder of an interrupted
  preparation or the `.superseded-*` folder of a group the runner prepared again with other models), `apply/` and
  `apply.abandoned.<n>/`, in name order (`groups`). The runner's plan in the run folder (`run.yaml`,
  `review_model.RunPlan`) is required, and every group it plans must be one and every group one it plans, with its
  works in its order and, once its worker stage is recorded, its pass, before apply writes or moves anything, so a run
  whose start stopped before it prepared a planned group, or whose plan is lost, is never applied in part (a plan is
  never rebuilt from the surviving groups); the models are each group's own `models.yaml`, not the plan's. The check
  runs on the one listing of the groups apply then verifies and notes the sha256 of every file it reads (`run.yaml`,
  each planned group's `manifest.yaml` and `worker.record.json`), or that it is missing; the read of a group's files
  right before its verification must find each of them so, and `run.yaml` is compared again with the group files, so
  the check decides on the bytes the verification and the replacement use.
  Earlier attempts: under both mutexes (so no other apply or recover of the run runs) and in a project that holds no
  marker (so no `recover` of this project needs them), apply renames the run's staging and journal, either alone,
  into a new `<run>/apply.abandoned.<n>/` (n the next free number from 1) and fsyncs it and the run folder, deleting
  nothing; a journal that names another project refuses, so only that project's `recover` reads it, and `recover`
  requires the journal to name the real path of the project it is called on. A completed run's staging moves aside
  the same way; its chains then no longer verify against the owner records the apply replaced.
  Preflight (apply, after the staging, before the marker): every project file at the sha256 it had at the load,
  every group file at the sha256 read right before its group's verification and found again right after it (no group
  added or removed), `run.yaml` as the plan check read it, every target at its old sha256 and every staged payload and
  the report verified; the replacement writes those verified bytes.
  Paths: every target, staged file, the journal and the marker is reached by `lstat` per component without a symbolic
  link and is a regular file; a target is spelled canonically (`works/` or `resources/` and one `.yaml` name, or a
  vocabulary `taxonomy/areas.yaml` or `taxonomy/methods.yaml`, whose payload must load as its list of entries), named
  once and never a lock file's inode; apply checks every project and group file it hashes the same way before
  reading it, and the whole inventory of a group folder (its image readers' folders with their files) before its
  `verify_chain` opens any of it.
  Durable order: staged payloads and report (each fsynced with its folder), the staging folders, the run folder and
  every folder above it up to the mount (`common.files.sync_path`, on every attempt), the journal, the marker;
  `recover` fsyncs the project folder before any write, for an apply that died before syncing its marker. Then each
  replacement (the run's leftover temporary file removed, the temporary file written exclusively, fsynced, renamed, its
  folder fsynced), the published report, the folder of every target (one already new included), and last the marker's
  removal with its folder fsynced.
  Composition: units in group, then manifest order (an addition after its slot by proposal number); an addition gets
  its final id when it is applied (`project_ids`, which never reuses an id a check or audit path names). A unit's value
  after `materialize` must equal its verified outcome's value (an addition's compared without its id). Checks: keep
  `confirmed`, correct `corrected`, add `added` (at the new entry's path for an addition), digest over the final record
  and the unit's binding; a removal or a rejected proposal or identity writes none; a declined or refused unit
  withdraws the check of its path (audit `check_withdrawn`). Audit entries name `<role>:<model>` of the role that
  decided: the arbiter if it decided, else the checker.
  Metadata pass (the pass of the plan and of every stage record, one per run): an accepted `metadata.bibliography`
  unit writes the four checks of `project_schema.BIBLIOGRAPHIC_PATHS`, each `confirmed` when its exact JSON value stayed
  and `corrected` otherwise, all with the unit's binding; a declined or refused unit and a work out of scope (decided by
  `gate`) withdraw the existing checks of those four paths, one `check_withdrawn` each, checks on page images alike,
  but after a failed image recheck (the outcome bound to the readers' page images) checks on page images still current
  against the work's PDF stay, which keeps a bibliography verified by agent. A work the image
  readers agreed on (`review_stages`, image route; its outcome bound to the page images, no candidate, also a work out
  of its manifest's scope) gets the outcome's verified value as its metadata fields and bibliography, one `corrected`
  audit entry per changed field and the four checks on the image binding; a later accepted bundle replaces them and
  audits the bibliography it replaces. The report gives each work's version and the state its composed record has
  (`project_checks.bibliography_basis` against the binding of the page texts the chains used: evidenced by code,
  verified by agent, else unverified), so a failed image recheck that kept a current reading states it verified by agent
  after the attempt's reasons.
  Classification: an accepted `classification` unit writes its bundle with its `method_short` locator
  (`review_gate.materialize`, its audit naming the reason that decided) and its check, `confirmed`, `added` or
  `corrected` by `review_gate.classification_outcome`; each value it marks `new` (admitted only with the agreement of
  worker and checker, `review_stages`) is appended to its vocabulary, a name two units define with other
  descriptions refusing the run before anything is staged (one description stays one entry), the composed project
  validated with it, the file replaced with the records and the entry listed in the report. A declined or refused
  unit writes no value and withdraws only a stale check: one still current against the binding of the page texts the
  chains used stays (a forced reclassification's). A record is staged only when a unit changed it, so a run that
  changes nothing of a record leaves its file as it is. The manifests of a group are built in its plan's mode
  (`RunPlan.reclassify`, as the stage replay builds them) and must be what its verified `manifest.yaml` holds.
  Not reviewed: the run's manifests' `not_reviewed` lines, a resource proposal naming no work of the project, and
  every other alternative of a resource that names no work and lies under no item path of a project work.
  Screening pass (its plan required, `review_model.ScreeningPlan`; a plan that selected no candidate applies as a
  no-op): the snapshot adds every YAML file of `candidates/`, so a ledger file changed or added since the load refuses
  like a record. Preflight, under both mutexes and before anything is staged: refuse a plan whose criteria digest is
  not that of the current criteria, also when it planned no candidate, and over every planned candidate a missing one,
  a manifest other than the pinned digest (title, abstract or criteria changed), an owner exclusion, a work holding it
  (`project_candidates.held`), a decision whose run is this run's folder name, and with the default selection a
  decision under the current criteria digest taken since; the stage records bind the plan itself (`review_stages`), so
  a plan edited after a stage was recorded refuses with its chain. Then each accepted include or exclude becomes one
  `schema.Decision` (outcome and reasons of the verified value, the verified digest, the run, the worker and checker
  models, the arbiter's only when it decided), the candidate's new text that of `project_candidates.appended`; the
  journal (`screening` set) names only `candidates/<OpenAlex id>.yaml` targets, whose staged payload must load as a
  `schema.Candidate` of that id, and `recover` completes from the journal's bytes alone. The report names each unit's
  outcome; no check is written or withdrawn.

"""

import contextlib
import dataclasses
import hashlib
import os
import re
import stat
import threading
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from pathlib import Path, PurePosixPath
from types import MappingProxyType

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from pydantic_core import to_jsonable_python

from llm_literature_mapping import common, evidence
from llm_literature_mapping.extraction import extraction_inputs as inputs
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_ids
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.sources import sources_identify as identify

from . import review_gate, review_manifest, review_stages
from . import review_model as model

RUN_LOCK = ".apply.lock"  # the run's mutex, taken after the project's; a start of the runner holds it too (`hold_run`)
_RUN_HELD = "another start, apply or recover of the run runs"
_PROJECT_HELD = "another review apply or recover, identification or import runs on the project"
STAGING = "apply"
ABANDONED = re.compile(r"apply\.abandoned\.([0-9]+)")  # `<run>/apply.abandoned.<n>/`: an earlier attempt's staging and journal
JOURNAL = "apply.journal.json"
REPORT = "apply_report.md"
TEMPORARY = ".review.{}.tmp"  # the temporary file of a record replacement in the target's folder, by run and target
_RECORDS: Mapping[str, type[schema.Work] | type[schema.Resource]] = MappingProxyType({"works": schema.Work, "resources": schema.Resource})
_OUTCOMES: Mapping[str, str] = MappingProxyType({"keep": "confirmed", "correct": "corrected", "add": "added"})
_BIBLIOGRAPHIC = tuple(sorted(schema.BIBLIOGRAPHIC_PATHS))  # the checks a metadata unit writes or withdraws
_IN_PROCESS = threading.Lock()
_MANIFESTS = TypeAdapter(list[model.Manifest])
_VOCABULARY = TypeAdapter(list[schema.VocabularyEntry])  # a staged `taxonomy/<vocabulary>.yaml`
_CANDIDATE_FILE = re.compile(r"W[0-9]+\.yaml")  # a screening journal's one target name: `candidates/<OpenAlex id>.yaml`

type _Owner = schema.Work | schema.Resource
type _Texts = dict[str, evidence.text.PageTexts]
type _Layouts = dict[str, tuple[evidence.layout.PageLayout | None, ...]]
type _Payload = tuple[str, str, bool]  # a target's project path, its verified new text and whether it is still at old
type _Locks = tuple[os.stat_result, os.stat_result]  # the status of the project's and of the run's lock file, as locked
type _Planned = tuple[Sequence[str], model.RunPlan, Mapping[str, str | None]]  # groups, the plan, sha256 the plan check read


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class UnitReport(_Strict):
    """A unit of a group with its terminal state and reasons."""

    work: str
    item: str
    state: str
    reasons: list[str]


class GroupReport(_Strict):
    """The units of a group and the checks it wrote and withdrew (`<owner file>: <path> (<outcome>)`)."""

    group: str
    units: list[UnitReport]
    checks_written: list[str]
    checks_withdrawn: list[str]


class ApplyReport(_Strict):
    """What an apply did: per group its units and checks, the records replaced and the alternatives nothing reviewed."""

    run: str
    groups: list[GroupReport]
    replaced: list[str]
    not_reviewed: list[str]
    vocabulary: list[str] = []  # the entries accepted classifications added to the project's vocabularies (`<file>: <name>`)

    def markdown(self) -> str:
        """Return the report as Markdown, the units of each group by terminal state."""
        lines = [f"# Apply of review run {self.run}", ""]

        def listed(title: str, entries: Sequence[str]) -> None:
            lines.extend([title, "", *(f"- {entry}" for entry in entries or ["none"]), ""])

        for group in self.groups:
            lines.extend([f"## Group {group.group}", ""])
            for state in ("accepted", "declined", "refused", "unresolved"):
                units = [unit for unit in group.units if unit.state == state]
                if units:
                    listed(
                        f"### {state} ({len(units)})",
                        [" ".join([unit.work, unit.item, *(f"- {reason}" for reason in unit.reasons)]) for unit in units],
                    )
            listed("### Checks written", group.checks_written)
            listed("### Checks withdrawn", group.checks_withdrawn)
        listed("## Records replaced", self.replaced)
        listed("## Vocabulary entries added", self.vocabulary)
        listed("## Alternatives not reviewed", self.not_reviewed)
        return "\n".join(lines)


class _Entry(_Strict):
    """A replaced file: its path in the project, old and new sha256 and its staged payload's path in the run folder."""

    path: str
    old: schema.Sha256
    new: schema.Sha256
    staged: str


class _Staged(_Strict):
    staged: str
    sha256: schema.Sha256


class _Journal(_Strict):
    """Content of `<run>/apply.journal.json`."""

    project: str  # the real path of the project folder
    run: str
    files: list[_Entry]
    report: _Staged
    summary: ApplyReport
    screening: bool = Field(default=False, exclude_if=lambda value: not value)  # its targets are candidate files; written only when set


class _Marker(_Strict):
    """Content of the crash marker."""

    journal: str
    sha256: schema.Sha256


@dataclasses.dataclass(frozen=True, slots=True)
class _Run:
    """A verified run: project files at the load, the project, group outcomes, group files around each verification, stage records, plan."""

    snapshot: Mapping[str, str]  # sha256 of the project files by path, taken before the load
    loaded: store.Project
    outcomes: Mapping[str, model.GroupOutcome]
    files: Mapping[str, Mapping[str, str]]  # sha256 of every file of every group folder, read right before its verification and the same after it
    records: Sequence[model.StageRecord]  # the stage records among those files
    items: model.ItemMode  # the one pass every stage record and the plan name
    plan: str | None  # sha256 of `run.yaml` as the plan check read it (`_planned` refuses a run without one)
    screening: model.ScreeningPlan | None  # the selection a screening plan pinned
    reclassify: bool  # the plan's classification mode


@dataclasses.dataclass(slots=True)
class _Composition:
    """The run composed so far: the owner records by (kind, key), their new audit entries, their pending checks and the report lines.

    `layouts` are the page layouts a metadata unit's byline reads (review_gate, Layout view); `bindings` the binding of
    each work's page texts the chains bound, against which a failed image recheck keeps a current reading (`_withdraw`).
    """

    loaded: store.Project
    run: str
    layouts: _Layouts
    bindings: Mapping[str, schema.EvidenceBinding]
    records: dict[tuple[str, str], _Owner] = dataclasses.field(default_factory=dict)
    audit: dict[tuple[str, str], list[schema.AuditEntry]] = dataclasses.field(default_factory=dict)
    checks: dict[tuple[str, str], dict[str, tuple[str, schema.EvidenceBinding | schema.ImageBinding, model.ItemOutcome, str]]] = dataclasses.field(
        default_factory=dict
    )
    vocabulary: dict[str, dict[str, str]] = dataclasses.field(default_factory=dict)  # new entries by vocabulary, name to description

    def current(self, owner: tuple[str, str]) -> _Owner:
        """Return the owner's record as composed so far, the loaded one while no unit changed it."""
        kind, key = owner
        if owner in self.records:
            return self.records[owner]
        return self.loaded.works[key] if kind == "work" else self.loaded.resources[key]

    def record(self, owner: tuple[str, str]) -> _Owner:
        """Return the owner's record as composed so far, enlisting it for the run's writes: call it only for a change."""
        if owner not in self.records:
            self.records[owner] = self.current(owner)
            self.audit[owner], self.checks[owner] = [], {}
        return self.records[owner]


# ---------------------------------------------------------------- mutex and paths
def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@contextlib.contextmanager
def _in_process() -> Iterator[None]:
    """Hold the process lock: a second start, apply or recover in this process refuses."""
    if not _IN_PROCESS.acquire(blocking=False):
        msg = "a start, apply or recover already runs in this process"
        raise RuntimeError(msg)
    try:
        yield
    finally:
        _IN_PROCESS.release()


@contextlib.contextmanager
def _mutex(project: Path, run: Path) -> Iterator[_Locks]:
    """Hold the process lock, then the `flock` locks of `<project>/.review.lock` and `<run>/.apply.lock`, for the whole call.

    Both folders must lie on a local file system, and a held lock refuses; yields the status of both lock files.
    """
    common.locks.require_local(project)
    common.locks.require_local(run)
    with (
        _in_process(),
        common.locks.hold(project / common.locks.PROJECT_LOCK, _PROJECT_HELD) as project_lock,
        common.locks.hold(run / RUN_LOCK, _RUN_HELD) as run_lock,
    ):
        common.locks.clear_slot(project)  # what a killed writer of any kind left, before anything is loaded or written
        yield project_lock, run_lock


def _file(root: Path, path: str, locks: _Locks) -> Path:
    """Return a regular file below a resolved folder, reached by `lstat` per component without a symbolic link; a lock file's inode refuses."""
    current, found = root, None
    for part in PurePosixPath(path).parts:
        current /= part
        try:
            found = os.lstat(current)
        except FileNotFoundError:
            found = None
            break
        if stat.S_ISLNK(found.st_mode):
            msg = f"{current} is a symbolic link; apply and recover follow none below the project or run folder"
            raise ValueError(msg)
    if found is None or not stat.S_ISREG(found.st_mode):
        msg = f"{root / path} is missing or no regular file"
        raise ValueError(msg)
    if any(os.path.samestat(found, lock) for lock in locks):
        names = f"{common.locks.PROJECT_LOCK} or {RUN_LOCK}"
        msg = f"{root / path} is a lock file of the call ({names}) under another name; a lock file is never read or replaced as a record"
        raise ValueError(msg)
    return root / path


def _temporary(run: str, path: str) -> str:
    """Return the name of the temporary file of a target's replacement in the target's folder, owned by the run's transaction."""
    return TEMPORARY.format(_digest(f"{run}/{path}".encode())[:16])


# ---------------------------------------------------------------- composition
def _snapshot(project: Path, locks: _Locks, items: model.ItemMode) -> dict[str, str]:
    """Return the sha256 of `project.yaml` and of every YAML file of `taxonomy/`, `works/` and `resources/` by path, each checked by `_file` first.

    The screening pass adds every YAML file of `candidates/`, the owner's `exclusions.yaml` included, so one appearing
    there counts as a change.
    """
    folders = ("taxonomy", *_RECORDS, *([candidates.FOLDER] if items == "screening" else []))
    paths = ["project.yaml", *(f"{name}/{path.name}" for name in folders for path in sorted((project / name).glob("*.yaml")))]
    return {path: _digest(_file(project, path, locks).read_bytes()) for path in paths}


def _group_files(run: Path, group: str, locks: _Locks) -> dict[str, bytes]:
    """Return the bytes of every file of a group folder by group path, the whole inventory checked by `_file` before any is opened.

    An image reader's folder (`review_stages.place`), a real directory of the group named by its stage, adds its files;
    any other entry must be a regular file, so a link or another folder refuses.
    """
    folder = run / group
    entries = [(entry, entry.name in review_stages.IMAGE_STAGES and entry.is_dir() and not entry.is_symlink()) for entry in folder.iterdir()]
    names = sorted(path.relative_to(folder).as_posix() for entry, reader in entries for path in (entry.iterdir() if reader else [entry]))
    paths = [_file(run, f"{group}/{name}", locks) for name in names]
    return {name: path.read_bytes() for name, path in zip(names, paths, strict=True)}


def _unchanged(project: Path, run: Path, locks: _Locks, state: _Run) -> None:
    """Refuse a project file other than at the load or than any stage record saw, and group files other than right after their verification.

    `run.yaml` must still have the sha256 the plan check read (`_planned`), or still be missing.
    """
    now = _snapshot(project, locks, state.items)
    moved = {path for path in state.snapshot.keys() | now.keys() if state.snapshot.get(path) != now.get(path)}
    moved |= {path for record in state.records for path, sha256 in record.owners.items() if now.get(path) != sha256}
    if moved:
        msg = f"project records changed since the stages or this apply read them: {', '.join(sorted(moved))}"
        raise ValueError(msg)
    if {group: {name: _digest(data) for name, data in _group_files(run, group, locks).items()} for group in groups(run)} != state.files:
        msg = f"the group files of run {run} changed since their verification"
        raise ValueError(msg)
    plan = _file(run, model.PLAN, locks).read_bytes() if os.path.lexists(run / model.PLAN) else None
    if (None if plan is None else _digest(plan)) != state.plan:
        msg = f"{run / model.PLAN} changed since apply checked the groups of run {run} against it"
        raise ValueError(msg)


def _planned(run: Path, locks: _Locks) -> _Planned:
    """Return the groups of the run (`groups`), its plan and the sha256 of each file the check read; refuse a missing or mismatched plan.

    The plan and the group files the check reads are read through `_file`, and the plan must exist and load as
    `review_model.RunPlan` (it is never rebuilt from the groups that survive); a planned group without folder refuses,
    and so does a group that is no planned group, a planned one that is no real directory, or one that holds other
    works, another work order or another recorded pass (`unplanned`). The sha256 of each file read (None: missing), by
    path in the run folder, bind the check to the bytes `_verified` verifies and `_unchanged` compares.
    """
    names, seen = groups(run), dict[str, str | None]()

    def read(path: str) -> bytes | None:
        data = _file(run, path, locks).read_bytes() if os.path.lexists(run / path) else None
        seen[path] = None if data is None else _digest(data)
        return data

    if (data := read(model.PLAN)) is None:
        msg = f"{run} has no plan {model.PLAN}; apply never rebuilds it from the groups: restore the runner's plan, or start a new run"
        raise ValueError(msg)
    plan = model.RunPlan.model_validate(store.parse_yaml(data.decode("utf-8")))
    if missing := [group.name for group in plan.groups if group.name not in names]:
        msg = f"{run / model.PLAN} plans groups {missing} that have no folder; a run is applied once every planned group is finished"
        raise ValueError(msg)
    if mismatched := unplanned(run, plan, names, read):  # the groups `_verified` verifies, each planned one's files noted
        msg = f"group folders {mismatched} of {run} are no group of {model.PLAN} or hold other works, another work order or another pass than it"
        raise ValueError(msg)
    return names, plan, seen


def _verified(project: Path, run: Path, cache: Path, locks: _Locks, planned: _Planned) -> _Run:
    """Return the run with the project loaded and the chain of every group of `planned` (`_planned`) verified.

    A work in two groups refuses, and so do stage records of two passes or of another pass than the plan's. The files
    of a group are read right before its `verify_chain`, must hold every file the plan check read with the sha256 it
    read (or still miss it) and must be unchanged right after it, so the plan check decided on the bytes verified and
    the owner records and page-text bindings taken from the stage records among those bytes are those it verified; the
    project files, the files of every group and `run.yaml` are compared again last, so a group added or removed since
    `_planned` refuses.
    """
    names, plan, seen = planned
    items = plan.items
    if not names and items != "screening":  # a screening plan may select no candidate: its apply writes nothing
        msg = f"run folder {run} holds no group"
        raise ValueError(msg)
    snapshot = _snapshot(project, locks, items)
    loaded = store.load_project(project)
    outcomes: dict[str, model.GroupOutcome] = {}
    files: dict[str, dict[str, str]] = {}
    records: list[model.StageRecord] = []
    for group in names:
        found = _group_files(run, group, locks)  # so `verify_chain` opens no symbolic link and no alias of a lock file there
        files[group] = {name: _digest(data) for name, data in found.items()}
        if any(files[group].get(path.removeprefix(f"{group}/")) != sha256 for path, sha256 in seen.items() if path.startswith(f"{group}/")):
            msg = f"the files of group {group} of run {run} changed since apply checked them against its {model.PLAN}"
            raise ValueError(msg)
        outcomes[group] = review_stages.verify_chain(project, run, group, cache)
        if {name: _digest(data) for name, data in _group_files(run, group, locks).items()} != files[group]:
            msg = f"the files of group {group} of run {run} changed during its verification"
            raise ValueError(msg)
        records += [model.StageRecord.model_validate_json(data) for name, data in found.items() if name.endswith(".record.json")]
    keys = [key for outcome in outcomes.values() for key in outcome.keys]
    if repeated := sorted({key for key in keys if keys.count(key) > 1}):
        msg = f"works {repeated} are in more than one group of run {run}; a run reviews each work, so each path, once"
        raise ValueError(msg)
    passes: list[model.ItemMode] = sorted({record.items for record in records})
    if passes not in ([items], []):
        msg = f"the stage records of run {run} review {passes}, its plan {items}; a run reviews one pass, its plan's"
        raise ValueError(msg)
    state = _Run(snapshot, loaded, outcomes, files, records, items, seen[model.PLAN], plan.screening, plan.reclassify)
    _unchanged(project, run, locks, state)
    return state


def _texts(project: Path, loaded: store.Project, records: Iterable[model.StageRecord], cache: Path) -> _Texts:
    """Return the page texts every verified stage record binds, loaded again and equal to the binding; one that does not load refuses."""
    texts: _Texts = {}
    for record in records:
        for key, binding in record.bindings.items():
            if key not in texts:
                try:
                    texts[key] = inputs.pdf_pages(project, loaded.works[key], cache)[1]
                except (OSError, ValueError) as error:  # its PDF missing, or of other bytes than its record names
                    msg = f"the page texts of {key} the verified chain used do not load: {error}"
                    raise ValueError(msg) from error
            if checks.binding(texts[key]) != binding:
                msg = f"the page texts of {key} differ from those the verified chain used"
                raise ValueError(msg)
    return texts


def _layouts(project: Path, loaded: store.Project, texts: _Texts, items: model.ItemMode) -> _Layouts:
    """Return the layouts of the pages the metadata pass shows of the works the chain bound; none otherwise (review_gate, Layout view)."""
    if items != "metadata":
        return {}
    try:
        return {key: inputs.pdf_layouts(project, loaded.works[key], found, pages=identify.TEXT_PAGES) for key, found in texts.items()}
    except (OSError, ValueError) as error:  # its PDF missing, or of other bytes than the page texts the chain bound
        msg = f"the page layouts of the verified chain's page texts do not load: {error}"
        raise ValueError(msg) from error


def _owner_path(kind: str, key: str) -> str:
    return f"{'works' if kind == 'work' else 'resources'}/{key}.yaml"


def _unit_item(manifest: model.WorkManifest, unit: str) -> model.Item:
    """Return the manifest item of a unit: the item itself, or the completeness slot of an addition `<slot>+<proposal>`."""
    items = {item.id: item for item in manifest.items}
    item = items.get(unit) or items.get(unit.partition("+")[0])
    if item is None:
        msg = f"unit {unit!r} of {manifest.key} has no item in its manifest"
        raise ValueError(msg)
    return item


def _item_of(loaded: store.Project, manifest: model.WorkManifest, entry: model.ItemOutcome) -> model.Item:
    """Return a unit's manifest item; a work read on its page images, also one out of its manifest's scope, has its bibliography item."""
    if isinstance(entry.binding, schema.ImageBinding):
        return review_manifest.bibliography_item(loaded.works[entry.work])
    return _unit_item(manifest, entry.item)


def _decider(outcome: model.ItemOutcome) -> str:
    """Return `<role>:<model>` of the role that decided the unit: the arbiter if it decided, else the checker."""
    role: model.Role = "arbiter" if "arbiter" in outcome.decided else "checker"
    return f"{role}:{outcome.decided[role]}"


def _final_id(composition: _Composition, owner: tuple[str, str], item: model.Item) -> str:
    """Return the final id of an addition to the item's list: never one the record or its audit, new entries included, names."""
    data = composition.records[owner].model_dump(mode="json")
    data["audit"] += [entry.model_dump(mode="json") for entry in composition.audit[owner]]
    taken = project_ids.taken_ids(data, item.path)
    return project_ids.next_id(item.path, taken, owner=item.owner if item.path == project_ids.IMPLEMENTATIONS else None)


def _plain(value: object, *, addition: bool) -> str:
    """Return the canonical JSON of an item's value; an addition's without its id, which only apply allocates."""
    data = to_jsonable_python(value)
    if addition and isinstance(data, dict):
        data = {name: entry for name, entry in data.items() if name not in {"id", "legacy_id"}}
    return model.canonical_json(data)


def _bibliographic(
    composition: _Composition, group: str, new: _Owner, outcome: model.ItemOutcome, binding: schema.EvidenceBinding | schema.ImageBinding
) -> None:
    """Note the four bibliographic checks of an accepted unit on its binding, each confirmed when its exact JSON value stayed, else corrected."""
    owner = ("work", outcome.work)
    record = composition.records[owner]
    for path in _BIBLIOGRAPHIC:
        same = model.canonical_json(schema.resolve_field(record, path)) == model.canonical_json(schema.resolve_field(new, path))
        composition.checks[owner][path] = ("confirmed" if same else "corrected", binding, outcome, group)


def _accept_reading(composition: _Composition, group: str, owner: tuple[str, str], outcome: model.ItemOutcome, binding: schema.ImageBinding) -> None:
    """Write the bibliography two image readers agreed on, the verified outcome's value, auditing each changed field, and note its checks."""
    record = composition.record(owner)
    data = record.model_dump(mode="json")
    if not isinstance(outcome.value, dict):
        msg = f"{group} {outcome.work}: an accepted reading without its bibliography"
        raise ValueError(msg)  # noqa: TRY004 - a verified outcome of another shape is a contract violation, not a type error
    before = dict(data["metadata"])
    data["metadata"] |= outcome.value
    new = type(record).model_validate(data)
    reason = f"corrected by the agents' reading of {data['metadata']['pdf']['name']} pages {binding.pages}"
    for name in review_gate.corrected(before, new.model_dump(mode="json")["metadata"]):  # the gate's rule: a first bibliography is none
        entry = {"run": composition.run, "field": f"metadata.{name}", "action": "corrected", "previous": before[name], "reason": reason}
        composition.audit[owner].append(schema.AuditEntry.model_validate(entry | {"decided_by": _decider(outcome)}))
    _bibliographic(composition, group, new, outcome, binding)
    composition.records[owner] = new


def _accept(composition: _Composition, group: str, item: model.Item, outcome: model.ItemOutcome, texts: _Texts) -> None:
    """Apply an accepted unit to its owner's copy, which must give the value of its verified outcome, and note its check."""
    owner = (item.owner_kind, item.owner)
    if isinstance(outcome.binding, schema.ImageBinding):  # read on the page images: no candidate, its value verified by the replay
        _accept_reading(composition, group, owner, outcome, outcome.binding)
        return
    candidate = outcome.candidate
    if candidate is None or outcome.binding is None:
        msg = f"{group} {outcome.work} {outcome.item}: an accepted unit without candidate or binding"
        raise ValueError(msg)
    record = composition.record(owner)
    addition = candidate.action == "add" and item.kind in {"proposal", "completeness"}
    new_id = _final_id(composition, owner, item) if addition else None
    try:
        new, entries = review_gate.materialize(
            composition.loaded,
            item,
            record,
            candidate,
            texts,
            layouts=composition.layouts,
            run=composition.run,
            decided_by=_decider(outcome),
            reason="; ".join(outcome.reasons),
            new_id=new_id,
        )
    except ValueError as error:
        msg = f"{group} {outcome.work} {outcome.item} cannot be applied to {_owner_path(*owner)}: {error}"
        raise ValueError(msg) from error
    applied = review_gate.result(item, candidate, new)
    if _plain(applied, addition=addition) != _plain(outcome.value, addition=addition):
        msg = f"{group} {outcome.work} {outcome.item}: the value applied to {_owner_path(*owner)} differs from the verified outcome's"
        raise ValueError(msg)
    composition.audit[owner] += entries
    if item.kind == "metadata":  # the four fields, each confirmed when its exact JSON value stayed, else corrected
        _bibliographic(composition, group, new, outcome, outcome.binding)
    elif isinstance(new, schema.Work) and isinstance(record, schema.Work) and item.kind == "classification":
        before, after = record.classification, new.classification
        decided = review_gate.classification_outcome(before.model_dump(mode="json"), after.model_dump(mode="json"))
        composition.checks[owner][item.path] = (decided, outcome.binding, outcome, group)
        for field, description in model.ClassificationValue.model_validate(candidate.value).new.items():  # agreed new entries
            name, listed = str(getattr(after, field)), composition.vocabulary.setdefault(f"{field}s", {})
            if (first := listed.setdefault(name, description)) != description:
                msg = f"{group} {outcome.work} {outcome.item}: new {field} {name!r} is defined otherwise in the run: {first!r}, {description!r}"
                raise ValueError(msg)
    elif candidate.action in _OUTCOMES:
        composition.checks[owner][f"{item.path}[{new_id}]" if new_id else item.path] = (_OUTCOMES[candidate.action], outcome.binding, outcome, group)
    composition.records[owner] = new


def _withdraw(composition: _Composition, owner: tuple[str, str], paths: Collection[str], outcome: model.ItemOutcome, decided_by: str) -> list[str]:
    """Withdraw the checks of the paths of a declined, refused or unresolved unit, each with a `check_withdrawn` entry; return their report lines.

    After a failed image recheck (the outcome bound to page images) a check on page images still current against the
    binding of the work's PDF stays, which keeps the bibliography verified by agent (module notes, metadata pass); a
    classification check still current against it stays (a forced reclassification's). The record is enlisted only
    when a check goes.
    """
    record, binding = composition.current(owner), composition.bindings.get(outcome.work)
    images = isinstance(outcome.binding, schema.ImageBinding)
    kept = {
        check.field
        for check in record.checks
        if (check.field == review_manifest.CLASSIFICATION or (images and isinstance(check.evidence, schema.ImageBinding)))
        and checks.is_checked(record, check.field, binding)
    }
    removed = [check for check in record.checks if check.field in paths and check.field not in kept]
    if not removed:
        return []
    data = composition.record(owner).model_dump(mode="json")
    data["checks"] = [entry for entry in data["checks"] if entry["field"] not in paths or entry["field"] in kept]
    composition.records[owner] = type(record).model_validate(data)
    reason = f"{outcome.state} by the review of {outcome.item}" + "".join(f"; {entry}" for entry in outcome.reasons)
    for check in removed:
        entry = {"run": composition.run, "field": check.field, "action": "check_withdrawn", "previous": check.model_dump(mode="json")}
        composition.audit[owner].append(schema.AuditEntry.model_validate(entry | {"reason": reason, "decided_by": decided_by}))
    return [f"{_owner_path(*owner)}: {check.field} ({check.outcome})" for check in removed]


def _final(composition: _Composition, owner: tuple[str, str]) -> _Owner:
    """Return the owner record with its new audit entries and its new checks, each digested over this final record."""
    record = composition.records[owner]
    data = record.model_dump(mode="json")
    data["audit"] += [entry.model_dump(mode="json") for entry in composition.audit[owner]]
    audited = type(record).model_validate(data)
    pending = composition.checks[owner]
    written = []
    for field, (outcome, binding, found, _) in pending.items():
        decided = {"worker": found.decided["worker"], "checker": found.decided["checker"], "arbiter": found.decided.get("arbiter")}
        check = {"field": field, "outcome": outcome, "digest": checks.item_digest(audited, field, binding), "evidence": binding}
        written.append(schema.Check.model_validate(check | decided | {"run": composition.run}).model_dump(mode="json"))
    data["checks"] = [entry for entry in data["checks"] if entry["field"] not in pending] + written
    return type(record).model_validate(data)


def _endpoint_problems(project: store.Project) -> set[tuple[str, str]]:
    return {
        (work.key, reason)
        for work in project.works.values()
        for relation in work.relations
        for reason in review_gate.endpoints(project, work, relation)
    }


def _validated(loaded: store.Project, finals: Mapping[tuple[str, str], _Owner], taxonomy: store.Taxonomy) -> None:
    """Refuse a composed project and taxonomy the store's cross-file checks or the endpoint ownership rule refuse (new problems only)."""
    works = dict(loaded.works) | {key: record for (kind, key), record in finals.items() if kind == "work" and isinstance(record, schema.Work)}
    resources = dict(loaded.resources) | {key: record for (kind, key), record in finals.items() if isinstance(record, schema.Resource)}
    store.validate_records(loaded.settings, taxonomy, works, resources)
    composed = store.Project(
        loaded.settings, taxonomy, MappingProxyType(dict(sorted(works.items()))), MappingProxyType(dict(sorted(resources.items())))
    )
    new = sorted(_endpoint_problems(composed) - _endpoint_problems(loaded))
    if new:
        msg = "the composed project breaks the endpoint ownership of relations: " + "; ".join(f"{key}: {reason}" for key, reason in new)
        raise ValueError(msg)


def _not_reviewed(loaded: store.Project, manifests: Sequence[model.WorkManifest]) -> list[str]:
    """Return the `not_reviewed` lines of the run's manifests and every alternative no manifest of the project lists or covers.

    Those are a resource proposal naming no work of the project and, of a resource that names no work (no
    `described_by`, no work link), every other alternative that lies under no item path of a project work.
    """
    lines = [f"{manifest.key}: {line}" for manifest in manifests for line in manifest.not_reviewed]
    for resource in loaded.resources.values():
        if resource.described_by is None and not resource.work_links:
            lines += review_manifest.not_reviewed(resource, loaded.works.values())
        for index, alternative in enumerate(resource.alternatives):
            named = review_manifest.proposal_target(alternative)
            if named is not None and named not in loaded.works:
                lines.append(f"@{resource.key}:alternatives[{index}]: {alternative.field} (names {named!r}, no work of the project)")
    return list(dict.fromkeys(lines))


def _state(evidence: schema.EvidenceBinding | schema.ImageBinding | None) -> str:
    """Return the state of a bibliography checked on this evidence: verified by agent on page images, else evidenced by code."""
    return "verified by agent" if isinstance(evidence, schema.ImageBinding) else "evidenced by code"


def _stated(work: schema.Work, binding: schema.EvidenceBinding | None) -> str:
    """Return a work's PDF version and the state its record has (`bibliography_basis`): `<version>, <state>`, else `unverified`."""
    basis, bibliography = checks.bibliography_basis(work, binding), work.metadata.bibliography
    return "unverified" if basis is None or bibliography is None else f"{bibliography.version}, {_state(basis)}"


def _version(entry: model.ItemOutcome, versions: Mapping[str, str] | None) -> list[str]:
    """Return the version line of a work's unit in the metadata pass, its composed record's (none for another unit or pass)."""
    return [f"version {versions[entry.work]}"] if versions is not None and entry.path in {review_manifest.BIBLIOGRAPHY, ""} else []


def _group_report(
    group: str, outcome: model.GroupOutcome, composition: _Composition, withdrawn: Sequence[str], versions: Mapping[str, str] | None
) -> GroupReport:
    noted = [(owner, field, entry) for owner, found in composition.checks.items() for field, entry in found.items()]
    written = [f"{_owner_path(*owner)}: {field} ({entry[0]})" for owner, field, entry in noted if entry[3] == group]
    units = [
        UnitReport(work=entry.work, item=entry.item, state=entry.state, reasons=[*entry.reasons, *_version(entry, versions)])
        for entry in outcome.items
    ]
    identity = "identity proposal; apply writes no record"
    units += [UnitReport(work=entry.work, item=entry.item, state="accepted", reasons=[identity]) for entry in outcome.identity]
    return GroupReport(group=group, units=units, checks_written=written, checks_withdrawn=list(withdrawn))


def _compose(project: Path, run: Path, cache: Path, locks: _Locks, planned: _Planned) -> tuple[_Run, dict[str, tuple[str, str]], ApplyReport]:
    """Return the verified run of the `planned` groups, the new text of every changed record with its old sha256 by project path, and the report.

    Two units deciding the same owner path (an addition identified by its slot and proposal) refuse the run, whatever
    their states (module notes).
    """
    state = _verified(project, run, cache, locks, planned)
    if state.screening is not None:
        return state, *_screen(project, run.name, state, state.screening)
    loaded = state.loaded
    texts = _texts(project, loaded, state.records, cache)
    manifests = {group: _group_manifests(loaded, found.keys, texts, state, state.files[group]) for group, found in state.outcomes.items()}
    units = [
        (group, _item_of(loaded, manifests[group][entry.work], entry), entry)
        for group, outcome in state.outcomes.items()
        for entry in outcome.items
        if entry.state != "unresolved"
    ]
    decided = Counter((item.owner_kind, item.owner, entry.item.removeprefix(f"@{item.owner}:")) for _, item, entry in units)
    if twice := sorted(f"{_owner_path(kind, owner)}: {name}" for (kind, owner, name), count in decided.items() if count > 1):
        msg = f"the run decides {'; '.join(twice)} more than once; a run decides each owner path once"
        raise ValueError(msg)
    bindings = {key: checks.binding(found) for key, found in texts.items()}  # what keeps a current reading on page images
    composition = _Composition(loaded, run.name, _layouts(project, loaded, texts, state.items), bindings)
    withdrawn: dict[str, list[str]] = {group: [] for group in state.outcomes}
    for group, item, entry in units:
        if entry.state == "accepted":
            _accept(composition, group, item, entry, texts)
        elif entry.item == item.id and item.kind != "proposal":
            paths = _BIBLIOGRAPHIC if item.kind == "metadata" else (item.path,)
            withdrawn[group] += _withdraw(composition, (item.owner_kind, item.owner), paths, entry, _decider(entry))
    for group, outcome in state.outcomes.items():  # a work the metadata pass excludes loses its bibliographic checks, by the gate
        excluded = [entry for entry in outcome.items if entry.state == "unresolved" and state.items == "metadata"]
        withdrawn[group] += [line for entry in excluded for line in _withdraw(composition, ("work", entry.work), _BIBLIOGRAPHIC, entry, "gate")]
    finals = {owner: _final(composition, owner) for owner in composition.records}
    added = {
        name: [schema.VocabularyEntry(name=entry, description=text) for entry, text in found.items()]
        for name, found in composition.vocabulary.items()
    }
    taxonomy = dataclasses.replace(loaded.taxonomy, **{name: (*getattr(loaded.taxonomy, name), *entries) for name, entries in added.items()})
    _validated(loaded, finals, taxonomy)
    files: dict[str, tuple[str, str]] = {
        f"taxonomy/{name}.yaml": (state.snapshot[f"taxonomy/{name}.yaml"], store.dump_record(getattr(taxonomy, name))) for name in added
    }
    for owner, final in finals.items():
        path, text = _owner_path(*owner), store.dump_record(final)
        if _digest(text.encode("utf-8")) != state.snapshot[path]:
            files[path] = (state.snapshot[path], text)
    versions: dict[str, str] | None = None
    if state.items == "metadata":  # each work's composed record (the loaded one where no unit changed it), whose state its version line states
        works = {key: loaded.works[key] for outcome in state.outcomes.values() for key in outcome.keys}
        works |= {key: final for (_, key), final in finals.items() if isinstance(final, schema.Work)}
        versions = {key: _stated(work, bindings.get(key)) for key, work in works.items()}
    reports = [_group_report(group, outcome, composition, withdrawn[group], versions) for group, outcome in state.outcomes.items()]
    not_reviewed = _not_reviewed(loaded, [manifest for found in manifests.values() for manifest in found.values()])
    vocabulary = [f"taxonomy/{name}.yaml: {entry.name}" for name, entries in added.items() for entry in entries]
    return state, files, ApplyReport(run=run.name, groups=reports, replaced=sorted(files), not_reviewed=not_reviewed, vocabulary=vocabulary)


def _group_manifests(
    loaded: store.Project, keys: Sequence[str], texts: _Texts, state: _Run, files: Mapping[str, str]
) -> dict[str, model.WorkManifest]:
    """Return a verified group's manifests as its `manifest.yaml` holds them, built in the plan's classification mode (module notes)."""
    built = {key: review_manifest.build_manifest(loaded, key, texts.get(key), state.items, reclassify=state.reclassify) for key in keys}
    if _digest(store.dump_record(list(built.values())).encode("utf-8")) != files.get("manifest.yaml"):
        msg = f"the manifests of works {list(keys)} are not those of the verified chain"
        raise ValueError(msg)
    return built


def _screen(project: Path, run: str, state: _Run, pinned: model.ScreeningPlan) -> tuple[dict[str, tuple[str, str]], ApplyReport]:
    """Return the new text of every candidate an accepted include or exclude decides, with its old sha256 by path, and the report.

    The plan's criteria digest must be that of the current criteria, also with no planned candidate, and every planned
    candidate still what the run screened (module notes, screening preflight); declined, refused and unresolved units
    write nothing. Each text is the candidate as the ledger holds it with one decision appended
    (`project_candidates.appended`), rendered as `project_candidates.decide` writes it.
    """
    ledger, settings = candidates.load(project), state.loaded.settings
    excluded, digest = {exclusion.candidate for exclusion in ledger.exclusions}, candidates.criteria_sha256(settings)
    problems = [] if pinned.criteria_sha256 == digest else [f"the plan pins criteria {pinned.criteria_sha256}, the current ones are {digest}"]
    for key, sha256 in pinned.manifests.items():  # a manifest of its pinned digest carries the current criteria digest
        found = ledger.candidates.get(key)
        if found is None:
            problems.append(f"{key}: no candidate of the ledger")
            continue
        if review_manifest.manifest_sha256(review_manifest.build_screening_manifest(found, settings)) != sha256:
            problems.append(f"{key}: its title, abstract or criteria changed since the run pinned them")
        if key in excluded or candidates.held(found, state.loaded.works):
            problems.append(f"{key}: {'excluded by the owner' if key in excluded else 'held by a work'} since the run planned it")
        if any(decision.run == run for decision in found.decisions):
            problems.append(f"{key}: holds a decision of run {run} already")
        if pinned.policy == "default" and candidates.current(found, digest) is not None:
            problems.append(f"{key}: decided under the current criteria since the run planned it")
    if problems:
        msg = f"the screening run {run} cannot be applied; nothing was written: " + "; ".join(problems)
        raise ValueError(msg)
    files: dict[str, tuple[str, str]] = {}
    for entry in (entry for outcome in state.outcomes.values() for entry in outcome.items if entry.state == "accepted"):
        value = model.ScreeningValue.model_validate(entry.value).model_dump(mode="json")
        decided = {"worker": entry.decided["worker"], "checker": entry.decided["checker"], "arbiter": entry.decided.get("arbiter")}
        decision = schema.Decision.model_validate(value | {"criteria_sha256": digest, "run": run} | decided)
        path = f"{candidates.FOLDER}/{entry.work}.yaml"
        files[path] = (state.snapshot[path], store.dump_record(candidates.appended(ledger, entry.work, decision)))
    reports = [
        GroupReport(group=group, units=[_unit(unit) for unit in outcome.items], checks_written=[], checks_withdrawn=[])
        for group, outcome in state.outcomes.items()
    ]
    return files, ApplyReport(run=run, groups=reports, replaced=sorted(files), not_reviewed=[])


def _unit(entry: model.ItemOutcome) -> UnitReport:
    """Return a screening unit's report line: first the outcome its value names (also an unresolved insufficient_evidence), then its reasons."""
    named = [] if entry.value is None else [f"outcome {model.ScreeningValue.model_validate(entry.value).outcome}"]
    return UnitReport(work=entry.work, item=entry.item, state=entry.state, reasons=[*named, *entry.reasons])


# ---------------------------------------------------------------- staging, journal and replacement
def _target(project: Path, path: str, locks: _Locks, *, screening: bool) -> None:
    """Refuse a journal target that is not a `works/` or `resources/` YAML file of the project, spelled canonically (`_file`).

    A screening journal's target is only a candidate file `candidates/<OpenAlex id>.yaml`, never `exclusions.yaml` or a
    file of `candidates/runs/`.
    """
    parts = PurePosixPath(path).parts
    if screening:
        named = len(parts) == 2 and parts[0] == candidates.FOLDER and _CANDIDATE_FILE.fullmatch(parts[1]) is not None  # noqa: PLR2004 - folder and file
    else:
        vocabulary = parts[:1] == ("taxonomy",) and parts[1:] in [(f"{name}.yaml",) for name in store.VOCABULARIES]
        named = vocabulary or (len(parts) == 2 and parts[0] in _RECORDS and parts[1].endswith(".yaml") and not parts[1].startswith("."))  # noqa: PLR2004 - folder and file
    if not named or PurePosixPath(path).as_posix() != path:
        msg = f"journal target {path!r} is no record file inside the project folder {project}"
        raise ValueError(msg)
    _file(project, path, locks)


def _staged(run: Path, path: str, locks: _Locks) -> None:
    """Refuse a staged path of the journal that is not a file below `<run>/apply/`, spelled canonically (`_file`)."""
    parts = PurePosixPath(path).parts
    if parts[:1] != (STAGING,) or ".." in parts or PurePosixPath(path).as_posix() != path:
        msg = f"staged path {path!r} lies outside {run / STAGING}"
        raise ValueError(msg)
    _file(run, path, locks)


def _check_journal(project: Path, run: Path, journal: _Journal, locks: _Locks) -> None:
    """Refuse a journal of another run or project, a target named twice, and a target or staged path `_target` or `_staged` refuses."""
    if (journal.project, journal.run) != (str(project), run.name):
        msg = f"the journal is of run {journal.run!r} of {journal.project}, not of run {run.name!r} of {project}"
        raise ValueError(msg)
    paths = [entry.path for entry in journal.files]
    if len(set(paths)) != len(paths):
        msg = "the journal names a target twice"
        raise ValueError(msg)
    for entry in journal.files:
        _target(project, entry.path, locks, screening=journal.screening)
        _staged(run, entry.staged, locks)
    _staged(run, journal.report.staged, locks)


def _abandon(project: Path, run: Path, locks: _Locks) -> None:
    """Move an earlier attempt's staging and journal into a new `<run>/apply.abandoned.<n>/`; a journal of another project refuses.

    Called under both mutexes in a project that holds no marker, so no other call of the run runs and no `recover` needs
    them; they are renamed, never deleted.
    """
    if os.path.lexists(run / JOURNAL):
        named = _Journal.model_validate_json(_file(run, JOURNAL, locks).read_bytes()).project
        if named != str(project):
            msg = f"run {run} holds the staging of an apply to {named}; only the recover of that project reads it"
            raise RuntimeError(msg)
    taken = [int(found[1]) for entry in run.iterdir() if (found := ABANDONED.fullmatch(entry.name))]
    abandoned = run / f"apply.abandoned.{max(taken, default=0) + 1}"
    abandoned.mkdir()
    for name in (STAGING, JOURNAL):
        if os.path.lexists(run / name):
            (run / name).rename(abandoned / name)
    common.files.sync_folder(abandoned)
    common.files.sync_folder(run)


def _stage(project: Path, run: Path, files: Mapping[str, tuple[str, str]], report: ApplyReport, *, screening: bool) -> tuple[_Journal, str]:
    """Write the staged payloads, the staged report and the journal as new files, each durable with its folders (module notes).

    Returns the journal and the sha256 of its bytes.
    """
    staging = run / STAGING
    folders = [staging, *(staging / name for name in sorted({PurePosixPath(path).parts[0] for path in files}))]
    for folder in folders:
        folder.mkdir()  # new: apply moved an earlier attempt's staging aside
    entries = []
    for path, (old, text) in files.items():
        staged = f"{STAGING}/{path}.new"
        common.files.write_new_text(run / staged, text)
        entries.append(_Entry(path=path, old=old, new=_digest(text.encode("utf-8")), staged=staged))
    rendered = report.markdown()
    common.files.write_new_text(staging / REPORT, rendered)
    for folder in reversed(folders):  # each created folder's entries
        common.files.sync_folder(folder)
    common.files.sync_path(run)  # the run folder's own entry and those above it, on every attempt: the runner may have died before its sync
    staged_report = _Staged(staged=f"{STAGING}/{REPORT}", sha256=_digest(rendered.encode("utf-8")))
    journal = _Journal(project=str(project), run=run.name, files=entries, report=staged_report, summary=report, screening=screening)
    text = journal.model_dump_json(indent=2) + "\n"
    common.files.write_new_text(run / JOURNAL, text)
    return journal, _digest(text.encode("utf-8"))


def _preflight(project: Path, run: Path, journal: _Journal, locks: _Locks, *, started: bool) -> tuple[list[_Payload], str]:
    """Return every target with its verified new text and whether it is still at its old sha256, and the report's text.

    Every path is checked before a file is read (`_check_journal`); every staged payload must match its journaled
    sha256 and load as the record of its target, the staged report match its sha256 and be UTF-8 text, and every
    target be at its old sha256 or, once a replacement may have run (`started`, in `recover`), at its new one;
    otherwise nothing is replaced.
    """
    _check_journal(project, run, journal, locks)
    payloads: list[_Payload] = []
    for entry in journal.files:
        staged = run / entry.staged
        data = staged.read_bytes()
        if _digest(data) != entry.new:
            msg = f"staged payload {entry.staged} no longer matches its journaled sha256; nothing was replaced"
            raise ValueError(msg)
        folder, name = PurePosixPath(entry.path).parts
        try:
            text = data.decode("utf-8")
            parsed = store.parse_yaml(text)  # the bytes verified above
            record = (
                _VOCABULARY.validate_python(parsed)
                if folder == "taxonomy"
                else (schema.Candidate if journal.screening else _RECORDS[folder]).model_validate(parsed)
            )
        except (ValueError, yaml.YAMLError) as error:  # invalid UTF-8 and a schema violation are ValueErrors
            msg = f"staged payload {entry.staged} does not load as the record of {entry.path}: {error}; nothing was replaced"
            raise ValueError(msg) from error
        if not isinstance(record, list) and (record.id if isinstance(record, schema.Candidate) else record.key) != name.removesuffix(".yaml"):
            msg = f"staged payload {entry.staged} does not load as the record of {entry.path}: another key"
            raise ValueError(msg)
        current = _digest((project / entry.path).read_bytes())
        if current != entry.old and not (started and current == entry.new):
            msg = f"{entry.path} is {'neither at its old nor at its new' if started else 'not at its old'} sha256; nothing was replaced"
            raise ValueError(msg)
        payloads.append((entry.path, text, current == entry.old))
    data = (run / journal.report.staged).read_bytes()
    if _digest(data) != journal.report.sha256:
        msg = f"staged report {journal.report.staged} no longer matches its journaled sha256; nothing was replaced"
        raise ValueError(msg)
    try:
        report = data.decode("utf-8")
    except UnicodeDecodeError as error:
        msg = f"staged report {journal.report.staged} is no UTF-8 text: {error}; nothing was replaced"
        raise ValueError(msg) from error
    return payloads, report


def _complete(project: Path, run: Path, journal: _Journal, payloads: Sequence[_Payload], report: str) -> ApplyReport:
    """Replace every target still at its old sha256 by its verified text, publish the report and remove the marker (module notes)."""
    for path, text, pending in payloads:
        target = project / path
        temporary = target.parent / _temporary(run.name, path)
        temporary.unlink(missing_ok=True)  # what a killed replacement of this run left
        if pending:
            common.files.replace_text(target, text, temporary=temporary)
    common.files.replace_text(run / REPORT, report)
    for folder in sorted({(project / path).parent for path, _, _ in payloads}):  # every target's entry durable, one already new too
        common.files.sync_folder(folder)
    (project / f"{common.locks.PENDING}{run.name}").unlink()
    common.files.sync_folder(project)
    return journal.summary


# ---------------------------------------------------------------- public API
def groups(run: Path) -> list[str]:
    """Return the group folders of a run in name order: every folder but a hidden one (`.` first), `apply/` and `apply.abandoned.<n>/`."""
    return [
        entry.name
        for entry in sorted(run.iterdir())
        if entry.is_dir() and not entry.name.startswith(".") and entry.name != STAGING and not ABANDONED.fullmatch(entry.name)
    ]


def unplanned(run: Path, plan: model.RunPlan, names: Sequence[str], read: Callable[[str], bytes | None]) -> list[str]:
    """Return the listed group folders of a run that are no group of its plan or hold other works, order or recorded pass.

    The one check of the groups against a plan, for the runner's start and for apply, of exactly the groups the caller
    acts on. A planned group folder must be a real directory, no symbolic link (the stages' check), before any of its
    files is read. Works and their order come from `manifest.yaml` (a group without it holds other works), the recorded
    pass from `worker.record.json`; a group without that record is checked in its works only (its worker's ingest
    compares the prepared files with the pass). The models are not compared: each group keeps its own in `models.yaml`.

    Parameters
    ----------
    run : Path
        Run folder.
    plan : model.RunPlan
        The run's plan.
    names : Sequence[str]
        The group folders of the run (`groups`), as the caller listed them.
    read : Callable[[str], bytes | None]
        Returns the bytes of a group file from its path relative to the run folder, None when it is missing (apply reads
        it through `_file` and notes its sha256).

    Returns
    -------
    list[str]
        The names of the mismatched group folders, in name order.

    Raises
    ------
    ValueError
        If a planned group path exists but is no real directory directly in the run folder (a symbolic link to one, a
        dangling one or a file included).

    """
    planned = {group.name: group.works for group in plan.groups}
    for name in planned:  # a planned path `groups` does not list (a dangling symbolic link, a file) refuses as well
        if name not in names and os.path.lexists(run / name):
            review_stages._folder(run, name)  # noqa: SLF001 - the stages' one check of a group folder
    found = []
    for name in names:
        if name not in planned:
            found.append(name)
            continue
        review_stages._folder(run, name)  # noqa: SLF001 - the stages' one check of a group folder: a real directory, no symbolic link
        manifest, record = read(f"{name}/manifest.yaml"), read(f"{name}/worker.record.json")
        keys = None if manifest is None else [entry.key for entry in _MANIFESTS.validate_python(store.parse_yaml(manifest.decode("utf-8")))]
        if keys != planned[name] or (record is not None and model.StageRecord.model_validate_json(record).items != plan.items):
            found.append(name)
    return found


def version(entry: model.ItemOutcome) -> str:
    """Return the PDF version and state a unit of the metadata pass decided: `<version>, <state>` when accepted, else `unverified`.

    The state is `evidenced by code` for an accepted bundle, `verified by agent` for the page images' agreed reading.
    The runner's report states it; apply's report states the state of the composed record instead (module notes).
    """
    if entry.state != "accepted" or not isinstance(entry.value, dict) or not isinstance(found := entry.value.get("bibliography"), dict):
        return "unverified"
    return f"{found['version']}, {_state(entry.binding)}"


@contextlib.contextmanager
def hold_run(run: Path) -> Iterator[None]:
    """Hold the mutex of a run for a whole start of the runner: the process lock and the `flock` lock of `<run>/.apply.lock`.

    These are the locks `apply` and `recover` take, so no start, apply or recover of a run overlaps another.

    Raises
    ------
    RuntimeError
        If the run folder lies on a file system type outside `common.locks.LOCAL_TYPES`, or a start, apply or recover
        runs in this process or holds the run's lock in another one.

    """
    common.locks.require_local(run)
    with _in_process(), common.locks.hold(run / RUN_LOCK, _RUN_HELD):
        yield


def apply(project: Path, run: Path, cache: Path) -> ApplyReport:
    """Write the accepted outcomes of every group of a review run into the project's records, all or nothing.

    Parameters
    ----------
    project : Path
        Project folder on a local file system (`common.locks.LOCAL_TYPES`).
    run : Path
        Run folder outside every project; every folder in it but a hidden one, `apply/` and `apply.abandoned.<n>/` is a
        finished group (`review_stages.finish`), and the runner's plan `run.yaml` is required: every group it plans is
        one and every group one it plans.
    cache : Path
        Page-text cache folder outside every project.

    Returns
    -------
    ApplyReport
        Per group its units by terminal state and the checks written and withdrawn, the records replaced and the
        alternatives no manifest of the project covers; also published as Markdown in `<run>/apply_report.md`.

    Raises
    ------
    RuntimeError
        If the run or cache folder lies inside this or another project (`common.locks.require_outside`, before any lock
        file is created), the project or the run folder is on another file system type, an apply or recover runs on the
        project or a start, apply or recover of the run (in this or another process), a crash marker or a record's
        temporary file of any run exists (`recover` clears them), the project's write slot is no regular file
        (`common.locks.clear_slot`), or the run's journal names another project; nothing is written then.
    ValueError
        If the run's `run.yaml` is missing or no `review_model.RunPlan` (a group named twice included), plans a group that has no
        folder, has a planned group folder that is a symbolic link or does not plan a group folder with its works, work
        order and recorded pass (`unplanned`; nothing is written then), a file the call reads or replaces is reached
        through a symbolic link or is a lock file, the run's journal does not load, a chain is refused by `review_stages.verify_chain`, a
        project record or group file changed since the stages saw it or while the call read it, `run.yaml` or a file the
        plan check read changed since it read it, a work is in two groups
        or an owner path is decided twice in the run, the stage records name two passes or another than the plan, a
        page text a chain used no longer loads as it did, an accepted unit cannot be applied or gives another value than
        its verified outcome, or the composed project is invalid;
        nothing is replaced then, and an earlier attempt's staging and journal stay moved aside (module notes).
    yaml.YAMLError
        If the run's `run.yaml` is no YAML document; nothing is written then.

    """
    common.locks.require_outside(run, cache)
    project, run = project.resolve(), run.resolve()
    with _mutex(project, run) as locks:
        leftovers = [path for name in (*_RECORDS, candidates.FOLDER, "taxonomy") for path in (project / name).glob(TEMPORARY.format("*"))]
        if blocking := sorted(path.relative_to(project).as_posix() for path in [*project.glob(f"{common.locks.PENDING}*"), *leftovers]):
            msg = f"{', '.join(blocking)} exists in {project}: recover that run first"
            raise RuntimeError(msg)
        planned = _planned(run, locks)  # before anything is written
        if os.path.lexists(run / STAGING) or os.path.lexists(run / JOURNAL):
            _abandon(project, run, locks)
        state, files, report = _compose(project, run, cache, locks, planned)
        journal, sha256 = _stage(project, run, files, report, screening=state.items == "screening")
        _unchanged(project, run, locks, state)
        payloads, rendered = _preflight(project, run, journal, locks, started=False)
        marker = _Marker(journal=str(run / JOURNAL), sha256=sha256)
        common.files.write_new_text(
            project / f"{common.locks.PENDING}{run.name}", marker.model_dump_json() + "\n", temporary=project / common.locks.SLOT
        )
        return _complete(project, run, journal, payloads, rendered)


def recover(project: Path, run: Path) -> ApplyReport:
    """Complete the apply of a run a crash interrupted after its crash marker was written.

    Parameters
    ----------
    project, run : Path, Path
        As for `apply`.

    Returns
    -------
    ApplyReport
        The report of the interrupted apply, as its journal holds it; published in `<run>/apply_report.md`.

    Raises
    ------
    RuntimeError
        If the run folder lies inside this or another project (`common.locks.require_outside`), the project or the run
        folder is on another file system type, an apply or recover runs on the project or a start, apply or recover of
        the run, or no crash marker of this run exists.
    ValueError
        If the marker names another journal than `<run>/apply.journal.json`, the journal's bytes differ from the
        marker's sha256, the journal is invalid (another run or project, a target named twice or no record file of the
        project, a staged path outside `<run>/apply/`), a file it names is reached through a symbolic link or is a
        lock file, a staged payload or report no longer matches its sha256 or does not load (UTF-8, the record of its
        target), or a target is at neither its old nor its new sha256; nothing is replaced then.

    """
    common.locks.require_outside(run)
    project, run = project.resolve(), run.resolve()
    with _mutex(project, run) as locks:
        name = f"{common.locks.PENDING}{run.name}"
        if not os.path.lexists(project / name):
            msg = f"no crash marker {name} in {project}: nothing to recover"
            raise RuntimeError(msg)
        marker = _Marker.model_validate_json(_file(project, name, locks).read_bytes())
        common.files.sync_folder(project)  # the marker durable before any write: its apply may have died before syncing it
        if Path(marker.journal) != run / JOURNAL:
            msg = f"the marker names journal {marker.journal}, not {run / JOURNAL}"
            raise ValueError(msg)
        data = _file(run, JOURNAL, locks).read_bytes()
        if _digest(data) != marker.sha256:
            msg = f"{run / JOURNAL} differs from the sha256 its crash marker names"
            raise ValueError(msg)
        journal = _Journal.model_validate_json(data)
        return _complete(project, run, journal, *_preflight(project, run, journal, locks, started=True))
