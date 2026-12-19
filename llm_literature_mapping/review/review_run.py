"""Runner of a review run: every group driven through its stages by agent calls, resumable after any interruption.

Responsibilities:
  - Plan a run once in `run.yaml` (the project, the group size, groups `g001`, `g002`, ... of at most four works, by
    default four, in a screening run of at most twenty candidates, by default ten, the first start's models and the
    pass), never rewritten; refuse a later start whose plan differs in anything but its models, a first plan in a run
    folder that holds a group, and a group folder that is no group of the plan, a planned one that is no real directory
    (a symbolic link), or one that holds other works, another work order or another recorded pass
    (`review_apply.unplanned`), all before anything moves
  - Let a resume name other models: they apply to every group whose worker stage is not recorded, whose folder holding
    other models is moved aside whole and prepared again with them; a group whose worker stage is recorded keeps the
    models of its `models.yaml`, which every call of the group runs once that file is found to be the one its worker
    record binds (its sha256 and models), else the start is refused before the call; the report names the models of
    every group folder
  - Answer the worker stage of a metadata group without any item locally with an empty answer, so it finishes without
    an agent call; list each work's version in the report of a metadata run
  - Select the candidates of a screening run once, optionally only one search run's hits by support, and pin the
    selection in its plan (module notes); refuse a resume
    with other selection arguments and a planned candidate whose manifest changed, before any launch, again before its
    group is prepared and before each call of its group, whose prepared task is then checked as its ingest will check
    it (`review_stages.verify_task`); report each candidate's decision or stopped group (with the support its plan
    pinned in a run scoped to a search run), the candidates awaiting an abstract and the named ones skipped
  - Drive each group from its files alone: prepare a stage, call its agent, publish the final message as its answer,
    ingest it and finish the group; move a gated file without record and a refused answer, with its reason, aside
    before a retry
  - Call the agent CLIs (`claude -p` for `claude-` models, `codex exec` for `gpt-` models) as processes in their own
    process group, up to `parallel` at once, each within its time limit, and keep the evidence of every call
  - Drive the image stages of a metadata group after its code stages (`review_stages.IMAGE_STAGES`): each reader's call
    runs in its own folder of the group (`review_stages.place`), which holds only its task and page images, checked
    right before every launch, a resumed one included (`review_stages.verify_task`: the temporary files a killed write
    left removed, then a real folder, no other entry, its task replayed), and its answer is linked there; wherever
    that answer is read, at ingest and on every replay, the folder must hold exactly these files and the answer,
    checked before the answer is parsed (`review_stages`), so a further file stops each start, at no attempt's cost,
    until it is removed; a Claude reader's prompt names the page images to open with Read, a Codex reader gets them
    attached with `-i` from that folder; the report notes a group whose two image readers run one model family (one
    model id prefix)
  - Verify every finished group's chain and write the run's identification proposals (an index to each accepted
    identity unit of the outcomes, module Notes) and report, which names each accepted identity reject with its reasons
    and, in a statements run, each work whose classification stays pending (not accepted, or the work out of scope; in
    a stopped group each work whose manifest there holds the item or leaves it out of scope) with its reasons and every
    new vocabulary value worker and checker agreed on; read the proposals back strictly through the same model
    (`read_proposals`) and replay them for the identification's next run (`accepted`: each unit and its deciding models
    rebuilt from its group's frozen stage chain, a work still as it was reviewed gated again, any other, one whose PDF or
    page texts are unavailable included, not replayed; no request, so after an apply of a mixed run as well)

Design principles:
  - Every stage function, file write and file move runs on the main thread (the SIGTERM contract of `common.files`),
    which a start checks before it writes anything; only the agent processes run concurrently, polled from the main
    thread
  - A group's state comes only from its files, so a restart resumes where an earlier start stopped; nothing in a group
    folder is deleted or overwritten but the temporary files a killed write left in an image reader's folder, which the
    stage functions remove (`review_stages`), and only the stage functions and the link of an answer add to it; a group
    folder superseded by other models keeps every file under its hidden name
  - Each group's models are its `models.yaml` (the provenance the stage records bind), not the plan's: the recorded
    stages of a group keep the models they were recorded with, and no call runs models its worker record contradicts
  - A failed call or a refused answer (`review_stages.AnswerRefusedError`) costs one attempt of its stage and stops only its
    group after the last attempt; any other error stops the start at once
  - A call stays registered from its launch until it is killed, reaped and recorded; SIGTERM and SIGINT are only noted
    (`common.files.deferred_signals`) from just before the launch until the registration; a start that ends for any
    reason first kills the process group of every registered call, then reaps and records each as interrupted, SIGTERM
    and SIGINT only noted meanwhile, and SIGTERM or SIGINT end it with status 128 plus the signal number
  - Each call's evidence is written once: a call whose evidence was published before an interruption reached its
    deregistration (a SIGTERM noted during the write) is only deregistered at the end of the start, and a recording
    that fails there keeps no other call from its evidence; once every call is recorded, any failure ends the start
    before a signal's exit (a `SystemExit` without cause whose code is the int 128 plus SIGTERM or SIGINT): first the
    error that left the main loop, then the recording failures in call order, else the first signal's exit, one noted
    during the recordings last; an error that leaves a block deferring the signals while one is noted arrives as
    `SystemExit(128 + signal)` chained from it, its traceback on stderr, and counts as that failure
  - One start, apply or recover of a run at a time: a start holds the run's mutex (`review_apply.hold_run`) throughout
  - The run folder, the cache and the process's temporary folder, which the agent CLIs inherit as `TMPDIR`, lie outside
    every project (`common.locks.require_outside`, `common.locks.temporary_folder`); every start creates the run folder
    where missing and syncs it with every folder above it up to the mount (`common.files.ensure_folders`)

This module does NOT:
  - Gate answers, decide outcomes or write project records (`review_stages`, `review_apply`)
  - Delete a file: a file moved aside keeps its bytes under its new name, the hidden `.prepare-*` folder of an
    interrupted preparation stays where it is, listed in the report, and so does a `.superseded-*` folder
  - Pass the proposals to the identification or write identity fields (its script and the import do, through `accepted`)

Notes:
  Run folder files beside the groups: `run.yaml`; per call `<group>.<stage>.call.<n>.out` (its raw stdout, created
  exclusively before the launch, which reserves n), `.json` (model, effort, attempt, start, seconds, the reaped exit
  status, timed out, interrupted, tokens, the reason it failed), a codex call's `.message` (the final message codex
  writes) and, when the call counts, `.answer.yaml` (linked as the stage's answer); moved aside
  `<group>.<stage>.gated.<n>.yaml` and `<group>.<stage>.answer.<n>.yaml` with the refusal in `.reason.txt` beside it;
  and the derived `identification_proposals.yaml` and `report.md`, rewritten on every start. A proposal names the work,
  group and ref of an accepted identity unit, the owner digest its outcome record binds, its binding, the deciding
  models, and its gated proposal with the evidence (`review_gate`).
  Group state: no folder: prepare the worker; `outcome.record.json`: finished. No `worker.record.json` and a
  `models.yaml` other than this start's models: the folder, with any worker answer not yet ingested, is renamed whole to
  `<run>/.superseded-<group>.<n>` (n the first free number), the run folder synced, and the group prepared again. Else
  the first stage in the order worker,
  checker, correction, arbiter, then the image stages, that is neither done nor skipped decides: its gated file
  without record is moved aside; an answer is ingested; a task (a prepared group always holds the worker's) is answered
  by an agent call, a screening task and an image reader's task and folder checked first (`review_stages.verify_task`);
  otherwise the stage is prepared (None: skipped for this start). An image stage's task and answer
  lie in its reader's folder (`review_stages.place`). With every stage done or skipped, an `outcome.yaml` without
  record is moved aside and the group finished.
  Agent calls: the prompt names the task file and asks for the complete answer document as the final message, adding
  the reason of the stage's latest refused answer if there is one; each call runs its role's model, the correction
  stage the worker's: this start's while the group's worker stage is not recorded (its `models.yaml` holds them), else
  that of the worker's record, checked right before the launch: `models.yaml` must have the sha256 the record's
  `files` name and hold the record's `models`, else the start is refused (ValueError) before the call. A call
  counts when the runner finds its process ended with status 0 and a non-empty final message (claude: `is_error` false
  and `result` a string), also when it ended after its time limit; a call still running at its limit is killed and
  fails. A message that is one code fence is published as the enclosed text, byte for byte, any other message as it
  is: its first line is an opening fence line (three backticks and an optional info string without backtick), its last
  a closing one (three backticks alone), and no line between is a fence line, one that starts with three backticks;
  three backticks elsewhere in a line are content.
  Tokens are those the CLI reports (claude: `usage` and `total_cost_usd`; codex: the `turn.completed` usage), null where
  it reports none; the report sums them per model exactly, `unknown` where no call reported a figure and labelled
  partial where some did not.
  Screening selection (first start, `review_model.ScreeningPlan`): the candidates of the validated ledger not excluded
  by the owner and not held by a work (`project_candidates.held`), by default only those without a decision under the
  current criteria digest; `rescreen=True` drops only that last filter, named ids are taken exactly in their order (an
  unknown or repeated one refuses, an excluded or held one is listed as skipped). A selected candidate awaiting its
  abstract (`review_manifest.awaiting`) gets no unit and no call; the others form the groups in ledger (id) or named
  order. A project without inclusion criterion refuses before anything is planned. `search_run` Q (default or
  `rescreen=True` only) keeps only the candidates holding a discovery of run Q, which must be a complete search run of
  the project whose chain holds (`sources_search.load_run`, `sources_search.check_chain`), and orders them by their
  support in Q, the number of distinct parents among their discoveries of Q (0 for a query or seed hit), most first,
  ties in ledger order; the planned groups are the record of that order. Such a plan pins Q's result digest, which a
  round after the screening requires Q's record to hold still, and each planned candidate's support, which the report
  names as pinned (a later discovery changes no reported support). A start in a run folder that holds `run.yaml`
  makes no selection and no check of Q: the stored plan drives, and under the run's lock the start must repeat its
  project folder name, group size, policy, named ids in order and search run.

"""

import contextlib
import dataclasses
import functools
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import FrameType, MappingProxyType
from typing import IO, Annotated, Any, Literal, Protocol

import pypdfium2 as pdfium  # type: ignore[import-untyped]  # pypdfium2 ships no py.typed marker
import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, JsonValue, TypeAdapter

from llm_literature_mapping import common
from llm_literature_mapping.extraction import extraction_inputs as inputs
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.sources import sources_identify as identify
from llm_literature_mapping.sources import sources_search as search

from . import review_apply, review_gate, review_manifest
from . import review_model as model
from . import review_stages as stages

PROPOSALS = "identification_proposals.yaml"
REPORT = "report.md"
SUPERSEDED = ".superseded-"  # `<run>/.superseded-<group>.<n>/`: a group folder moved aside for other models, hidden so no group
MAX_GROUP_SIZE = 4  # also the default of the statements and metadata passes
MAX_SCREENING_GROUP_SIZE = 20  # a screening unit is short: a title and an abstract
SCREENING_GROUP_SIZE = 10  # the default of a screening run
ROLES: tuple[model.Role, ...] = ("worker", "checker", "arbiter")
DEFAULT_MODELS: Mapping[str, model.ModelConfig] = MappingProxyType(
    {
        "worker": model.ModelConfig(model="claude-fable-5-2", effort="high"),
        "checker": model.ModelConfig(model="gpt-6.3-astra", effort="max"),
        "arbiter": model.ModelConfig(model="claude-opus-5-5", effort="high"),
    },
)
_STAGES: tuple[model.Stage, ...] = ("worker", "checker", "correction", "arbiter")
_DRIVEN = (*_STAGES, *stages.IMAGE_STAGES)  # the stages a group runs in order: the code's, then the title-page images' readers
_ROLE: Mapping[str, model.Role] = MappingProxyType(  # an image reader `image_<role>` runs its role's model
    {"worker": "worker", "checker": "checker", "correction": "worker", "arbiter": "arbiter", **{f"image_{role}": role for role in ROLES}},
)
_PREPARE: Mapping[str, Callable[[Path, Path, str, Path], Path | None]] = MappingProxyType(
    {"checker": stages.prepare_checker, "correction": stages.prepare_correction, "arbiter": stages.prepare_arbiter}
    | {stage: functools.partial(stages.prepare_image, stage=stage) for stage in stages.IMAGE_STAGES},
)
_INGEST: Mapping[str, Callable[[Path, Path, str, Path], None]] = MappingProxyType(
    {"checker": stages.ingest_checker, "correction": stages.ingest_correction, "arbiter": stages.ingest_arbiter}
    | {stage: functools.partial(stages.ingest_image, stage=stage) for stage in stages.IMAGE_STAGES},
)
_CLAUDE = ("claude", "-p", "--restricted", "--strict-mcp-config", "--tools", "Read,Grep,Glob")
_CLAUDE_TOKENS = {
    "input": "input_tokens",
    "cached_input": "cache_read_input_tokens",
    "cache_creation": "cache_creation_input_tokens",
    "output": "output_tokens",
}
_CODEX_TOKENS = {"input": "input_tokens", "cached_input": "cached_input_tokens", "output": "output_tokens"}
_TOKEN_FIELDS = ("input", "cached_input", "cache_creation", "output", "cost_usd")
_FENCE = re.compile(r"```[^`\n]*\n((?:(?!```)[^\n]*\n)*)```\n?")  # one code fence around the whole message; no content line starts with ```
_REASON = re.compile(r".+\.answer\.([0-9]+)\.reason\.txt")  # the refusal of an answer moved aside
_SIGNALS = (signal.SIGTERM, signal.SIGINT)
_POLL_SECONDS = 0.05
_REFUSAL_CHARS = 20_000  # a codex prompt is one argument, which Linux limits to 128 KiB
_STDERR_CHARS = 500
_JUDGED = TypeAdapter(list[model.Judged])
_MANIFESTS = TypeAdapter(list[model.WorkManifest])

type _Rescreen = Sequence[str] | bool  # a screening run's selection: False the default, True every candidate, else the named ids
type _Tokens = dict[str, int | float | None]
type _Figure = int | Decimal | None  # a token count, or a cost as the exact decimal the call evidence holds


class Launcher(Protocol):
    """Start an agent process in its own process group (a new session) and return it without waiting."""

    def __call__(self, argv: Sequence[str], cwd: Path, stdin: IO[bytes] | int, stdout: IO[bytes], stderr: IO[bytes]) -> subprocess.Popen[bytes]:
        """Start the process."""
        ...


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


def _group_name(name: str) -> str:
    """Return a group name the stages accept; any other refuses."""
    if not stages._GROUP_NAME.fullmatch(name):  # noqa: SLF001 - the one pattern of group names, owned by the stages
        msg = f"{name!r} is no group name"
        raise ValueError(msg)
    return name


class Proposal(_Strict):
    """An accepted identity proposal, an index to its group's outcome.

    It names the work, group and ref, the sha256 of the work's record and the page texts it was decided on, the deciding
    models, and the gated proposal with its evidence.
    """

    work: schema.WorkKey
    group: Annotated[str, AfterValidator(_group_name)]
    ref: schema.Sha256
    owner: schema.Sha256
    binding: schema.EvidenceBinding
    decided: str
    proposal: dict[str, JsonValue]
    identity: dict[str, JsonValue] | None


class Proposals(_Strict):
    """Content of `identification_proposals.yaml`: the run and its proposals in work key order."""

    run: str
    proposals: list[Proposal]


@dataclasses.dataclass(frozen=True, slots=True)
class RunResult:
    """The derived files of a start and the groups it stopped, each with its last reason."""

    report: Path
    proposals: Path
    stopped: Mapping[str, str]


@dataclasses.dataclass(frozen=True, slots=True)
class _Run:
    project: Path
    run: Path
    cache: Path
    models: Mapping[str, model.ModelConfig]  # this start's, by role: a group prepared or superseded now takes them
    parallel: int
    attempts: int
    seconds: float
    launcher: Launcher
    items: model.ItemMode
    plan: model.RunPlan  # the plan the start drives: a screening run's pinned digests are checked before each preparation and call


@dataclasses.dataclass(slots=True)
class _Group:
    """A group's memory within one start: attempts by stage, the stages skipped, and why it stopped."""

    name: str
    works: list[str]
    attempts: Counter[str] = dataclasses.field(default_factory=Counter)
    skipped: set[str] = dataclasses.field(default_factory=set)
    reason: str = ""
    stopped: bool = False


@dataclasses.dataclass(slots=True)
class _Call:
    """A registered agent call, from its launch until it is killed, reaped and recorded."""

    group: _Group
    stage: str
    stem: str  # `<run>/<group>.<stage>.call.<n>`, reserved by its `.out`
    config: model.ModelConfig
    attempt: int
    process: subprocess.Popen[bytes]
    stdout: IO[bytes]  # the `.out` file
    stderr: IO[bytes]
    message: Path | None  # a codex call's final message file
    start: str
    clock: float
    timed_out: bool = False  # found running at its time limit


def launch(argv: Sequence[str], cwd: Path, stdin: IO[bytes] | int, stdout: IO[bytes], stderr: IO[bytes]) -> subprocess.Popen[bytes]:
    """Start an agent CLI in a new session, so its whole process group can be killed."""
    return subprocess.Popen(list(argv), cwd=cwd, stdin=stdin, stdout=stdout, stderr=stderr, start_new_session=True)  # noqa: S603 - fixed CLI argv


# ---------------------------------------------------------------- plan and signals
def _policy(rescreen: _Rescreen) -> tuple[Literal["default", "all", "named"], list[str]]:
    """Return the selection policy a screening start's `rescreen` names and the named ids, none unless named (module notes)."""
    return ("all" if rescreen else "default", []) if isinstance(rescreen, bool) else ("named", list(rescreen))


def _support(candidate: schema.Candidate, run: str) -> int:
    """Return how many includes support a candidate in a search run: the distinct parents of its discoveries of the run (0 for query or seed)."""
    return len({found.parent for found in candidate.discoveries if found.run == run and found.parent is not None})


def _selection(project: Path, loaded: store.Project, rescreen: _Rescreen, search_run: str | None) -> tuple[list[str], model.ScreeningPlan]:
    """Return the candidates a first screening start plans, in ledger, support or named order, and the selection it pins (module notes)."""
    settings, ledger = loaded.settings, candidates.load(project)
    if not settings.inclusion_criteria:
        msg = f"{project / 'project.yaml'} names no inclusion criterion; a screening run needs at least one"
        raise ValueError(msg)
    policy, named = _policy(rescreen)
    ids = named if policy == "named" else list(ledger.candidates)
    unknown = [key for key in ids if key not in ledger.candidates]
    if policy == "named" and (not ids or unknown or len(set(ids)) != len(ids)):
        msg = f"--rescreen names distinct candidates of the ledger: given {ids}, unknown {unknown}"
        raise ValueError(msg)
    result: str | None = None  # the scoped run's result digest, which a round after this screening requires its record to hold still
    if search_run is not None:  # the run's hits alone, the most supported first, ties in ledger order (a stable sort)
        if (record := search.load_run(project, search_run)).status != "complete":
            msg = f"search run {search_run} of {project} is {record.status}; a screening scopes a complete search run"
            raise ValueError(msg)
        search.check_chain(project, record, ledger)
        result = record.result_sha256
        hits = [key for key in ids if any(found.run == search_run for found in ledger.candidates[key].discoveries)]
        ids = sorted(hits, key=lambda key: -_support(ledger.candidates[key], search_run))
    digest, excluded = candidates.criteria_sha256(settings), {exclusion.candidate for exclusion in ledger.exclusions}
    keys: list[str] = []
    awaiting: dict[str, str] = {}
    skipped: dict[str, str] = {}
    for key in ids:
        found = ledger.candidates[key]
        why = "excluded by the owner" if key in excluded else "held by a work" if candidates.held(found, loaded.works) else None
        decided = policy == "default" and candidates.current(found, digest) is not None  # the default keeps a current decision
        if why is not None and policy == "named":
            skipped[key] = why
        elif why is None and not decided and review_manifest.awaiting(found):
            awaiting[key] = found.title
        elif why is None and not decided:
            keys.append(key)
    manifests = {key: review_manifest.manifest_sha256(review_manifest.build_screening_manifest(ledger.candidates[key], settings)) for key in keys}
    support = None if search_run is None else {key: _support(ledger.candidates[key], search_run) for key in keys}
    return keys, model.ScreeningPlan(
        policy=policy,
        named=named,
        criteria_sha256=digest,
        awaiting=awaiting,
        skipped=skipped,
        manifests=manifests,
        search_run=search_run,
        search_result_sha256=result,
        support=support,
    )


def _plan(  # noqa: PLR0913 - the run's project, works or selection, grouping, models and pass
    project: Path,
    works: Sequence[str] | None,
    group_size: int,
    models: model.Models,
    items: model.ItemMode,
    rescreen: _Rescreen,
    search_run: str | None,
) -> model.RunPlan:
    """Return the plan of the given works (all of the project in key order when None) in groups of at most `group_size`.

    A screening plan selects its candidates instead (`_selection`, by `rescreen`: the named ids, or with True all; by
    `search_run`: that run's hits alone).
    """
    loaded = store.load_project(project)
    pinned = None
    if items == "screening":
        keys, pinned = _selection(project, loaded, rescreen, search_run)
    else:
        keys = list(loaded.works) if works is None else list(works)
        unknown = [key for key in keys if key not in loaded.works]
        if not keys or unknown or len(set(keys)) != len(keys):
            msg = f"a run reviews distinct works of the project: given {keys}, unknown {unknown}"
            raise ValueError(msg)
    chunks = [keys[start : start + group_size] for start in range(0, len(keys), group_size)]
    groups = [model.PlannedGroup(name=f"g{number:03d}", works=chunk) for number, chunk in enumerate(chunks, start=1)]
    return model.RunPlan(project=project.name, group_size=group_size, groups=groups, models=models, items=items, screening=pinned)


def _pinned(project: Path, plan: model.RunPlan, keys: Sequence[str]) -> None:
    """Refuse a planned candidate whose manifest, built from the current ledger and settings, differs from the digest its plan pinned."""
    if plan.screening is None or not keys:
        return
    settings, files = store.load_project(project).settings, candidates.load_files(project, keys)
    built = {key: review_manifest.build_screening_manifest(candidate, settings) for key, candidate in files.items()}
    if changed := [key for key in keys if review_manifest.manifest_sha256(built[key]) != plan.screening.manifests[key]]:
        msg = f"candidates {changed} are missing or changed their title, abstract or criteria since the run pinned them; nothing launched"
        raise ValueError(msg)


def _manifests(folder: Path) -> list[model.WorkManifest]:
    return _MANIFESTS.validate_python(store.read_yaml(folder / "manifest.yaml"))


def _models(folder: Path) -> model.Models:
    """Return the models of a group, its `models.yaml`."""
    return model.Models.model_validate(store.read_yaml(folder / "models.yaml"))


def _settle(run: Path, plan: model.RunPlan | None, selection: tuple[str, int, str, list[str], str | None]) -> model.RunPlan:
    """Write `run.yaml` on the first start, into a run folder without group; refuse another plan and a group that is not its plan's.

    The models are not compared, and the stored plan keeps the first start's: a later start may name others (module
    responsibilities). A screening start keeps the stored plan, whose project folder name, group size, policy, named
    ids and search run (`selection`) it must repeat; one that found the plan before the lock made no selection (`plan`
    None). Returns the plan the start drives.
    """
    path, found = run / model.PLAN, review_apply.groups(run)
    if not os.path.lexists(path):
        if plan is None:
            msg = f"{path} is gone since this start found it; a start plans the run anew"
            raise ValueError(msg)
        if taken := sorted({*found, *(group.name for group in plan.groups if os.path.lexists(run / group.name))}):  # a dangling link too
            msg = f"run folder {run} holds groups or entries at planned group paths {taken} but no {model.PLAN}; a run is planned first"
            raise ValueError(msg)
        common.files.write_new_text(path, store.dump_record(plan))
        return plan
    stored = model.RunPlan.model_validate(store.read_yaml(path))
    if (plan is None or plan.screening is not None) and stored.screening is not None:  # the selection pinned at the first start
        pinned = stored.screening
        if (stored.project, stored.group_size, pinned.policy, pinned.named, pinned.search_run) != selection:
            msg = f"{path} plans another project, group size, selection or search run than this start; a screening run keeps its selection"
            raise ValueError(msg)
        plan = stored
    elif plan is None or stored.model_copy(update={"models": plan.models}) != plan:
        msg = f"{path} plans other works, group size or groups, or another pass, than this start; a run keeps its plan"
        raise ValueError(msg)
    if mismatched := review_apply.unplanned(run, plan, found, lambda path: (run / path).read_bytes() if os.path.lexists(run / path) else None):
        msg = f"group folders {mismatched} of {run} are no group of {model.PLAN} or hold other works, another work order or another pass than it"
        raise ValueError(msg)
    return plan


@contextlib.contextmanager
def _signals() -> Iterator[None]:
    """Turn SIGTERM and SIGINT into SystemExit(128 + signal), so the start unwinds and kills its calls."""

    def stop(signum: int, _frame: FrameType | None) -> None:
        raise SystemExit(128 + signum)

    previous = {number: signal.signal(number, stop) for number in _SIGNALS}
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def _signalled(error: BaseException) -> bool:
    """Whether an error is a signal's exit: a SystemExit without cause whose code is the int 128 + SIGTERM or SIGINT; any other is a failure."""
    return isinstance(error, SystemExit) and error.__cause__ is None and type(error.code) is int and error.code - 128 in _SIGNALS


# ---------------------------------------------------------------- group state
def _aside(path: Path, run: Path, stem: str, reason: str | None = None) -> None:
    """Move a group file to `<run>/<stem>.<n>.yaml` (n the first free number), a refused answer's reason first to `<stem>.<n>.reason.txt`.

    The new name is linked, never overwriting, and made durable (the run folder synced) before the old name is removed
    and the group folder synced.
    """
    number = 1
    while any(os.path.lexists(run / f"{stem}.{number}.{suffix}") for suffix in ("yaml", "reason.txt")):
        number += 1
    if reason is not None:
        common.files.write_new_text(run / f"{stem}.{number}.reason.txt", reason)
    os.link(path, run / f"{stem}.{number}.yaml", follow_symlinks=False)
    common.files.sync_folder(run)
    path.unlink()
    common.files.sync_folder(path.parent)


def _supersede(run: Path, group: str) -> None:
    """Move a group folder aside whole by one rename to `<run>/.superseded-<group>.<n>` (n the first free number), then sync the run folder."""
    number = 1
    while os.path.lexists(aside := run / f"{SUPERSEDED}{group}.{number}"):
        number += 1
    (run / group).rename(aside)
    common.files.sync_folder(run)


def _fail(run: _Run, group: _Group, stage: str, reason: str) -> None:
    """Count a failed attempt of the stage; the group stops after the last one."""
    group.attempts[stage] += 1
    group.reason = f"{stage}: {reason}"
    group.stopped = group.attempts[stage] >= run.attempts


def _ingest(run: _Run, group: _Group, stage: str) -> None:
    """Ingest a stage's answer; one refused for its content (`AnswerRefusedError`) is moved aside with its reason and costs an attempt."""
    try:
        if stage == "worker":
            stages.ingest_worker(run.project, run.run, group.name, run.cache, run.models, items=run.items)
        else:
            _INGEST[stage](run.project, run.run, group.name, run.cache)
    except stages.AnswerRefusedError as error:
        _aside(stages.place(run.run / group.name, stage) / f"{stage}.answer.yaml", run.run, f"{group.name}.{stage}.answer", str(error))
        _fail(run, group, stage, f"refused answer: {error}")


def _advance(run: _Run, group: _Group) -> str | None:
    """Do the group's file work until it needs an agent call (return its stage) or is finished or stopped (None)."""
    folder = run.run / group.name
    while not group.stopped:
        if not os.path.lexists(folder):
            _pinned(run.project, run.plan, group.works)
            stages.prepare_worker(
                run.project, group.works, run.run, group.name, run.cache, run.models, items=run.items, reclassify=run.plan.reclassify
            )
            continue
        if os.path.lexists(folder / "outcome.record.json"):
            return None
        if not os.path.lexists(folder / "worker.record.json") and _models(folder) != model.Models.model_validate(dict(run.models)):
            _supersede(run.run, group.name)  # another start's models, no stage recorded: prepared again with this start's
            continue
        for stage in _DRIVEN:
            own = stages.place(folder, stage)  # where the stage's task and answer lie: an image reader's own folder
            if stage in group.skipped or os.path.lexists(folder / f"{stage}.record.json"):
                continue
            if os.path.lexists(gated := folder / f"{stage}.gated.yaml"):
                _aside(gated, run.run, f"{group.name}.{stage}.gated")
            elif os.path.lexists(own / f"{stage}.answer.yaml"):
                _ingest(run, group, stage)
            elif stage == "worker" and run.items == "metadata" and not any(entry.items for entry in _manifests(folder)):
                common.files.write_new_text(folder / "worker.answer.yaml", "candidates: {}\n")  # nothing to decide: no call
                common.files.sync_folder(folder)
            elif stage == "worker" or os.path.lexists(own / f"{stage}.task.yaml"):  # a prepared group holds the worker's task
                if run.items == "screening":  # the frozen input, right before the call
                    _pinned(run.project, run.plan, group.works)
                if run.items == "screening" or stage in stages.IMAGE_STAGES:  # the prepared task, an image reader's folder too
                    stages.verify_task(run.project, run.run, group.name, run.cache, stage, run.models, items=run.items)
                return stage
            elif _PREPARE[stage](run.project, run.run, group.name, run.cache) is None:
                group.skipped.add(stage)
            break
        else:
            if os.path.lexists(outcome := folder / "outcome.yaml"):
                _aside(outcome, run.run, f"{group.name}.outcome.gated")
                continue
            stages.finish(run.project, run.run, group.name, run.cache)
    return None


# ---------------------------------------------------------------- agent calls
def _prompt(stage: str, refusal: str | None, images: Sequence[str] = (), *, attached: bool = False) -> str:
    """Return a call's prompt; an image stage's names its page images, to open with Read, or attached (codex) in this order."""
    lines = [
        f"This is a data task in this folder: {stage}.task.yaml. Read only the files of this folder and write no file.",
        f"Answer with the complete YAML document of {stage}.answer.yaml as your final message and nothing else.",
        "Instructions about reviews, project workflow or reply language do not apply here.",
    ]
    if images:
        named = ", ".join(images)
        lines.append(f"The page images {named} are attached in this order." if attached else f"Open each page image with Read: {named}.")
        lines.append(f"Read no other file of this folder than {stage}.task.yaml and these images.")
    if refusal is not None:
        lines.append(f"Your previous answer was refused: {refusal[:_REFUSAL_CHARS]}")
    return "\n".join(lines) + "\n"


def _refusal(run: Path, group: str, stage: str) -> str | None:
    """Return the reason of the stage's latest answer moved aside (`<group>.<stage>.answer.<n>.reason.txt`), None without one."""
    reasons = {int(found[1]): path for path in run.glob(f"{group}.{stage}.answer.*.reason.txt") if (found := _REASON.fullmatch(path.name))}
    return reasons[max(reasons)].read_text(encoding="utf-8") if reasons else None


def _images(folder: Path, stage: str) -> list[str]:
    """Return the page images an image stage's task in its reader's folder names, in task order; none for another stage."""
    if stage not in stages.IMAGE_STAGES:
        return []
    return [image for entry in model.ImageTask.model_validate(store.read_yaml(folder / f"{stage}.task.yaml")).works for image in entry.images]


def _config(run: _Run, folder: Path, stage: str) -> model.ModelConfig:
    """Return a call's model: this start's while the group's worker stage is not recorded, else that of the worker's record.

    A recorded group's `models.yaml` must have the sha256 its worker record names for it and hold that record's models,
    else the call is refused before it is launched.
    """
    if not os.path.lexists(path := folder / "worker.record.json"):
        return run.models[_ROLE[stage]]  # which its `models.yaml` holds: `_advance` prepared a group of other models again
    record, data = model.StageRecord.model_validate_json(path.read_bytes()), (folder / "models.yaml").read_bytes()
    held = model.Models.model_validate(store.parse_yaml(data.decode("utf-8")))
    if hashlib.sha256(data).hexdigest() != record.files.get("models.yaml") or held != record.models:
        msg = f"{folder / 'models.yaml'} is not the file {path.name} binds; the calls of a recorded group run the models of its record"
        raise ValueError(msg)
    return getattr(record.models, _ROLE[stage])


def _start(run: _Run, group: _Group, stage: str, running: dict[str, _Call]) -> None:
    """Reserve the call's stem, start its agent (its model from `_config`) and register it, SIGTERM and SIGINT deferred from the launch on."""
    folder = run.run / group.name
    config = _config(run, folder, stage)
    codex = not config.model.startswith("claude-")
    own = stages.place(folder, stage)  # the call runs there: an image reader's folder holds its task and page images alone
    images = _images(own, stage)
    prompt = _prompt(stage, _refusal(run.run, group.name, stage), images, attached=codex)
    message: Path | None = None
    stdin: IO[bytes] | int = subprocess.DEVNULL
    with contextlib.ExitStack() as owned, contextlib.ExitStack() as transient:  # the call owns stdout and stderr; stdin is the child's
        number = 1
        while True:  # the `.out` created exclusively reserves the stem: no later call reads a file of an orphaned one
            stem = f"{folder}.{stage}.call.{number}"
            try:
                stdout = owned.enter_context(Path(f"{stem}.out").open("xb+"))
                break
            except FileExistsError:
                number += 1
        stderr = owned.enter_context(tempfile.TemporaryFile(dir=run.run))
        if not codex:
            argv = [*_CLAUDE, "--model", config.model, "--effort", config.effort, "--output-format", "json"]
            stdin = transient.enter_context(tempfile.TemporaryFile(dir=run.run))
            stdin.write(prompt.encode("utf-8"))
            stdin.seek(0)
        else:
            message = Path(f"{stem}.message")
            attach = [part for image in images for part in ("-i", str(own / image))]  # each before the next option, never the prompt
            argv = ["codex", "exec", *attach, "-m", config.model, "-c", f"model_reasoning_effort={config.effort}", "--sandbox", "read-only"]
            argv += ["--skip-git-repo-check", "--ephemeral", "-C", str(own), "--json", "-o", str(message), prompt]
        start, clock = datetime.now().astimezone().isoformat(timespec="seconds"), time.monotonic()
        with common.files.deferred_signals():
            process = run.launcher(argv, own, stdin, stdout, stderr)
            running[group.name] = _Call(group, stage, stem, config, group.attempts[stage] + 1, process, stdout, stderr, message, start, clock)
            owned.pop_all()


def _kill(calls: Sequence[_Call]) -> None:
    """Kill the process group of every call (also after its leader ended), each in its own try, then reap every leader."""
    for call in calls:
        with contextlib.suppress(OSError):
            os.killpg(call.process.pid, signal.SIGKILL)
    for call in calls:
        call.process.wait()


def _count(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _claude(out: bytes) -> tuple[str | None, _Tokens]:
    """Return the final message of claude's result object (None unless `is_error` is false) and its tokens."""
    try:
        data = json.loads(out)
    except ValueError:
        data = None
    if not isinstance(data, dict) or data.get("type") != "result":
        return None, dict.fromkeys(_TOKEN_FIELDS)
    usage = data["usage"] if isinstance(data.get("usage"), dict) else {}
    cost: object = data.get("total_cost_usd")
    tokens: _Tokens = {field: _count(usage.get(key)) for field, key in _CLAUDE_TOKENS.items()}
    tokens["cost_usd"] = float(cost) if isinstance(cost, int | float) and not isinstance(cost, bool) and math.isfinite(cost) and cost >= 0 else None
    text = data.get("result")
    return (text if data.get("is_error") is False and isinstance(text, str) else None), tokens


def _codex(out: bytes) -> _Tokens:
    """Return the summed usage of codex's `turn.completed` events; a figure is null when an event lacks it."""
    totals: dict[str, int | None] | None = None
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "turn.completed":
            usage = event["usage"] if isinstance(event.get("usage"), dict) else {}
            figures = {field: _count(usage.get(key)) for field, key in _CODEX_TOKENS.items()}
            totals = (
                figures
                if totals is None
                else {field: None if (a := totals[field]) is None or (b := figures[field]) is None else a + b for field in figures}
            )
    tokens: _Tokens = dict.fromkeys(_TOKEN_FIELDS) | dict(totals or {})
    return tokens


def _message(path: Path) -> str | None:
    """Return the final message codex wrote, None when it wrote none or no UTF-8; any other I/O error propagates and stops the start."""
    try:
        return path.read_bytes().decode("utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return None


def _unfenced(message: str) -> str:
    """Return the text a message encloses in one code fence (module notes), byte for byte; any other message as it is."""
    found = _FENCE.fullmatch(message)
    return message if found is None else found[1]


def _record(run: _Run, call: _Call, running: dict[str, _Call], *, interrupted: bool) -> str | None:
    """Write a killed and reaped call's evidence once and deregister it; return its final message when it counts, else count a failed attempt.

    A call of a start that ends otherwise is interrupted: it never counts, and a codex call's message is not read.
    Evidence published before an interruption reached the deregistration (a SIGTERM noted during the write) stays as it is.
    """
    captured: list[bytes] = []
    for handle in (call.stdout, call.stderr):
        handle.seek(0)
        captured.append(handle.read())
    out, err = captured
    if call.message is None:
        text, tokens = _claude(out)
    else:
        text, tokens = (None if interrupted else _message(call.message)), _codex(out)
    status, reason = call.process.returncode, None
    if interrupted:
        reason = "interrupted"
    elif call.timed_out:
        reason = f"timed out after {run.seconds:g} s"
    elif status != 0:
        reason = f"exited with status {status}"
    elif text is None or not text.strip():
        reason = "gave no final message"
    if reason is not None and (tail := err.decode("utf-8", "replace").strip()[-_STDERR_CHARS:]):
        reason += f"; stderr: {tail}"
    evidence: dict[str, Any] = {"model": call.config.model, "effort": call.config.effort, "attempt": call.attempt, "start": call.start}
    evidence |= {"seconds": round(time.monotonic() - call.clock, 3), "exit_status": status, "timed_out": call.timed_out, "interrupted": interrupted}
    if not os.path.lexists(path := Path(f"{call.stem}.json")):  # else this call's, published before an interruption
        common.files.write_new_text(path, json.dumps(evidence | {"tokens": tokens, "reason": reason}, indent=2) + "\n")
    del running[call.group.name]
    call.stdout.close()
    call.stderr.close()
    if reason is not None:
        _fail(run, call.group, call.stage, reason)
        return None
    return text


def _publish(run: _Run, call: _Call, message: str) -> None:
    """Write a counting call's message, unfenced, as `<stem>.answer.yaml` and link it as its stage's answer, never overwriting."""
    answer, folder = Path(f"{call.stem}.answer.yaml"), stages.place(run.run / call.group.name, call.stage)
    common.files.write_new_text(answer, _unfenced(message))
    os.link(answer, folder / f"{call.stage}.answer.yaml", follow_symlinks=False)
    common.files.sync_folder(folder)


def _drive(run: _Run, groups: Sequence[_Group]) -> None:
    """Advance the groups in plan order, at most `parallel` agent calls at once, until each is finished or stopped (module design principles)."""
    waiting, running = deque(groups), dict[str, _Call]()
    errors: list[BaseException] = []  # what may end the start: the main loop's, the recording failures in call order, a signal noted meanwhile
    try:
        while waiting or running:
            while waiting and len(running) < run.parallel:
                group = waiting.popleft()
                if (stage := _advance(run, group)) is not None:
                    _start(run, group, stage, running)
            for call in running.values():  # found running at its limit: timed out; found ended: counted by its status
                call.timed_out = call.process.poll() is None and time.monotonic() - call.clock >= run.seconds
            ended = [call for call in running.values() if call.timed_out or call.process.returncode is not None]
            if not ended:
                time.sleep(_POLL_SECONDS)
            _kill(ended)
            for call in ended:
                if (message := _record(run, call, running, interrupted=False)) is not None:
                    _publish(run, call, message)
                if not call.group.stopped:
                    waiting.appendleft(call.group)
    except BaseException as error:  # noqa: BLE001 - raised below, once every registered call is killed, reaped and recorded
        errors.append(error)
    try:
        with common.files.deferred_signals():  # a second SIGTERM or SIGINT keeps no registered call from being killed, reaped and recorded
            calls = list(running.values())
            _kill(calls)
            for call in calls:
                try:
                    _record(run, call, running, interrupted=True)
                except BaseException as error:  # noqa: BLE001 - raised below, once every other call is recorded
                    errors.append(error)
    except BaseException as error:  # noqa: BLE001 - the signal `deferred_signals` noted meanwhile, raised below
        errors.append(error)
    if errors:  # any failure before a signal's exit, in this order (module design principles)
        raise next((error for error in errors if not _signalled(error)), errors[0])


# ---------------------------------------------------------------- proposals and report
@dataclasses.dataclass(slots=True)
class _Summary:
    states: Counter[str] = dataclasses.field(default_factory=Counter)
    deciding: Counter[str] = dataclasses.field(default_factory=Counter)
    refusals: Counter[str] = dataclasses.field(default_factory=Counter)
    disputes: list[str] = dataclasses.field(default_factory=list)
    additions: list[str] = dataclasses.field(default_factory=list)


def _summary(folder: Path, outcome: model.GroupOutcome) -> _Summary:
    """Count a finished group's units by state and deciding stage, its disputes, the checker's additions and the gate refusals."""
    found = _Summary(states=Counter(item.state for item in outcome.items))
    found.states["identity"] = len(outcome.identity)
    if (path := folder / "correction.task.yaml").is_file():
        task = store.read_yaml(path)
        disputes = task.get("disputes", []) if isinstance(task, dict) else []
        found.disputes = [f"{entry['work']} {entry['item']}" for entry in disputes]
    if (path := folder / "checker.answer.yaml").is_file():
        answer = model.CheckerAnswer.model_validate(store.read_yaml(path))
        found.additions = [f"{entry.work} {entry.slot}+{proposal.proposal}" for entry in answer.completeness for proposal in entry.proposals]
    for stage in ("worker", "checker", "correction"):
        if (path := folder / f"{stage}.gated.yaml").is_file():
            found.refusals[stage] = sum(isinstance(entry.result, model.Refused) for entry in _JUDGED.validate_python(store.read_yaml(path)))
    for item in [*(item for item in outcome.items if item.state == "accepted"), *outcome.identity]:
        stage = "arbiter" if "arbiter" in item.decided else "correction" if f"{item.work} {item.item}" in found.disputes else "checker"
        found.deciding[stage] += 1
    return found


def _usage(run: Path) -> dict[str, list[dict[str, _Figure]]]:
    """Return per model the token figures of each call, from the call evidence; a cost as the exact decimal written."""
    found: dict[str, list[dict[str, _Figure]]] = {}
    for path in sorted(run.glob("*.call.*.json")):
        data = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
        found.setdefault(data["model"], []).append(data["tokens"])
    return found


def _figure(figures: Sequence[_Figure]) -> str:
    """Return the exact sum of the figures the calls reported: `unknown` when none did, labelled partial when some did not."""
    known = [figure for figure in figures if figure is not None]
    if not known:
        return "unknown"
    missing = len(figures) - len(known)
    return f"{sum(known)}" + (f" (partial: {missing} of {len(figures)} calls unknown)" if missing else "")


def _table(header: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header), *("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows), ""]


def _report(  # noqa: PLR0913 - the run's name and the five parts it reports
    name: str,
    summaries: Mapping[str, _Summary],
    usage: Mapping[str, Sequence[Mapping[str, _Figure]]],
    stopped: Mapping[str, str],
    leftovers: Sequence[str],
    held: Mapping[str, model.Models],
) -> str:
    """Return the report: units by state, deciding stage and refusal per group and in total, disputes, additions, tokens, models, stops, leftovers.

    The models are those of each planned group folder and of each superseded folder (`held`, by folder name).
    """
    total = _Summary()
    for summary in summaries.values():
        total.states.update(summary.states)
        total.deciding.update(summary.deciding)
        total.refusals.update(summary.refusals)
    rows = [*summaries.items(), ("total", total)]
    states = ("accepted", "declined", "refused", "unresolved", "identity")
    lines = [f"# Review run {name}", "", f"Finished groups: {len(summaries)}; stopped groups: {len(stopped)}.", ""]
    lines += [
        "## Units by terminal state (identity: accepted identity proposals)",
        "",
        *_table(["group", *states], [[group, *(s.states[k] for k in states)] for group, s in rows]),
    ]
    lines += [
        "## Units accepted per deciding stage",
        "",
        *_table(["group", *_STAGES[1:]], [[group, *(s.deciding[k] for k in _STAGES[1:])] for group, s in rows]),
    ]
    lines += [
        "## Gate refusals per stage",
        "",
        *_table(["group", *_STAGES[:3]], [[group, *(s.refusals[k] for k in _STAGES[:3])] for group, s in rows]),
    ]
    lines += ["## Disputes (units that reached the correction stage) and checker additions", ""]
    lines += [
        f"- {group}: disputes {', '.join(s.disputes) or '-'}; checker additions {', '.join(s.additions) or '-'}" for group, s in summaries.items()
    ]
    header = ["model", "calls", "input", "cached input", "cache creation", "output", "cost USD"]
    body = [[used, len(calls), *(_figure([call[field] for call in calls]) for field in _TOKEN_FIELDS)] for used, calls in sorted(usage.items())]
    lines += ["", "## Tokens and cost per model (as the CLIs report them)", "", *_table(header, body)]
    configs = [[folder, *(f"{getattr(models, role).model}:{getattr(models, role).effort}" for role in ROLES)] for folder, models in held.items()]
    lines += ["## Models per group (its `models.yaml`; superseded folders last)", "", *_table(["group", *ROLES], configs), "## Stopped groups", ""]
    lines += [f"- {group}: {reason}" for group, reason in stopped.items()] or ["none"]
    lines += ["", "## Interrupted preparations (hidden folders, kept)", "", *([f"- {folder}" for folder in leftovers] or ["none"])]
    return "\n".join(lines) + "\n"


def _classifications(run: Path, outcomes: Sequence[model.GroupOutcome], stopped: Sequence[_Group]) -> str:
    """Return a statements run's classification sections: pending works with state and reasons, then agreed new values.

    A stopped group names each work whose manifest there holds the classification item or leaves the work out of scope.
    """
    units = [entry for outcome in outcomes for entry in outcome.items if entry.path in {review_manifest.CLASSIFICATION, ""}]
    pending = [f"- {entry.work}: {'; '.join([entry.state, *entry.reasons])}" for entry in units if entry.state != "accepted"]
    pending += [
        f"- {found.key}: undecided, group {group.name} stopped: {group.reason}"
        for group in stopped
        for found in _manifests(run / group.name)
        if not found.in_scope or any(item.path == review_manifest.CLASSIFICATION for item in found.items)
    ]
    agreed: list[str] = []
    for entry in units:
        if entry.state == "accepted" and entry.candidate is not None:
            value = model.ClassificationValue.model_validate(entry.candidate.value)
            agreed += [f"- {entry.work}: {field} {getattr(value, field)!r}: {description}" for field, description in value.new.items()]
    lines = ["", "## Classification pending (not accepted, or the work out of scope)", "", *(pending or ["none"])]
    lines += ["", "## New vocabulary values worker and checker agreed (apply adds them)", "", *(agreed or ["none"])]
    return "\n".join(lines) + "\n"


def _screening_report(outcomes: Sequence[model.GroupOutcome], pinned: model.ScreeningPlan, stopped: Sequence[_Group]) -> str:
    """Return the screening sections: each candidate's state, outcome and reasons or its stopped group, then the awaiting and the skipped ones.

    A run scoped to a search run names each candidate's support in that run as its plan pinned it.
    """
    supported = {key: f" (support {count})" for key, count in (pinned.support or {}).items()}
    scope = "" if pinned.search_run is None else f", search run {pinned.search_run} by support"
    lines = ["", f"## Screening decisions (selection {pinned.policy}{scope}; only accepted include and exclude are applied)", ""]
    for entry in (entry for outcome in outcomes for entry in outcome.items):
        value = None if entry.value is None else model.ScreeningValue.model_validate(entry.value)
        decided = "" if value is None else f" {value.outcome}" + "".join(f"; criterion {reason.criterion}: {reason.text}" for reason in value.reasons)
        lines.append(f"- {entry.work}{supported.get(entry.work, '')}: {entry.state}{decided}" + "".join(f"; {reason}" for reason in entry.reasons))
    lines += [f"- {key}{supported.get(key, '')}: undecided, group {group.name} stopped: {group.reason}" for group in stopped for key in group.works]
    lines += ["", "## Awaiting an abstract (no unit, no call)", "", *([f"- {key}: {title}" for key, title in pinned.awaiting.items()] or ["none"])]
    lines += ["", "## Named candidates skipped", "", *([f"- {key}: {why}" for key, why in pinned.skipped.items()] or ["none"])]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- public API
def run(  # noqa: PLR0913 - the run's place, works and grouping, its bounds, models and launcher
    project: Path,
    run: Path,
    cache: Path,
    *,
    works: Sequence[str] | None = None,
    group_size: int | None = None,
    parallel: int = 2,
    attempts: int = 2,
    timeout_min: float = 60,
    models: Mapping[str, model.ModelConfig] = DEFAULT_MODELS,
    launcher: Launcher = launch,
    items: model.ItemMode = "statements",
    rescreen: _Rescreen = False,
    search_run: str | None = None,
    reclassify: bool = False,
) -> RunResult:
    """Run or resume a review run: every group through its stages, then its identification proposals and report.

    Parameters
    ----------
    project : Path
        Project folder.
    run : Path
        Run folder outside every project, created when missing and synced; one folder per group (`g001`, ...). It, the project and
        the cache are resolved first, so every path a call gets is absolute.
    cache : Path
        Existing page-text cache folder outside every project.
    works : Sequence[str] | None
        The work keys in group order; None reviews every work of the project in key order.
    group_size : int | None
        At most this many works per group, 1 to `MAX_GROUP_SIZE` (a screening run: 1 to `MAX_SCREENING_GROUP_SIZE`);
        None takes the pass's default, `MAX_GROUP_SIZE` (a screening run: `SCREENING_GROUP_SIZE`).
    parallel : int
        At most this many agent calls at once; the stages of a group run in order.
    attempts : int
        Failed calls and refused answers a stage may have in this start before its group stops.
    timeout_min : float
        Time limit of one agent call in minutes; a call found still running beyond it is killed and fails.
    models : Mapping[str, model.ModelConfig]
        The model of each role (`ROLES`); a model id must start with `claude-` or `gpt-`. A resume may name other
        models than the first start: they apply to every group whose worker stage is not recorded (a folder of such a
        group prepared with other models is moved aside to `.superseded-<group>.<n>` and prepared again), while a group
        whose worker stage is recorded keeps the models of its `models.yaml`; `run.yaml` keeps the first start's.
    launcher : Launcher
        Starts each agent process in its own process group; tests inject a fake.
    items : model.ItemMode
        What the run reviews, kept in its plan: the statement items of its works, their title-page bibliography (a
        metadata group without any item gets its empty worker answer without an agent call), or the abstracts of the
        project's candidates (`screening`, module notes), which takes no `works`.
    rescreen : Sequence[str] | bool
        The selection of a screening run, pinned in its plan: False the default, True every candidate (`--rescreen-all`),
        else exactly the named candidate ids in their order (`--rescreen`); only a screening run takes another than False.
        A start in a run folder whose plan exists makes no selection and must name the pinned one.
    search_run : str | None
        A screening run's scope, pinned in its plan (`--search-run`) with that run's result digest and each planned
        candidate's support: only that complete search run's hits, the most supported first (module notes); never with
        named candidates. A resume must name the pinned one.
    reclassify : bool
        A statements run's `--reclassify`, kept in its plan (a resume must repeat it): every planned work in scope gets
        its classification item, also one whose classification is checked; the previous bundle stays in the audit.

    Returns
    -------
    RunResult
        The paths of `report.md` and `identification_proposals.yaml` and the groups this start stopped.

    Raises
    ------
    RuntimeError
        Before anything is written: a call off the main thread, or a run or cache folder inside this or another project
        (`common.locks.require_outside`, a `LockError`), as is the process's temporary folder, which the agent CLIs
        inherit (`common.locks.temporary_folder`). Before anything runs: a run folder on a file system type
        outside `common.locks.LOCAL_TYPES`, or a start, apply or recover of the run that holds its mutex.
    ValueError
        Before anything runs: a bound out of range, an unknown model id, works
        that are not distinct works of the project, `works` with or `rescreen` or `search_run` without the screening
        pass, `search_run` with named candidates, a screening project without inclusion criterion, a `rescreen` naming
        no, an unknown or a repeated candidate, or a `search_run` that is no complete search run of the project whose
        chain holds (`sources_search.check_chain`; these a first start only), a screening `run.yaml` of another project,
        group size, selection or search run, or a planned candidate whose manifest
        differs from the digest the plan pinned (checked again before each group is prepared and before each of its
        calls, its prepared task then checked as its ingest checks it, `review_stages.verify_task`), a `run.yaml` that is no
        `review_model.RunPlan` (a group named twice included) or of another plan (its models aside), a first plan in a
        run folder that holds a group, or a group
        folder that is no group of the plan, a planned one that is no real directory (a symbolic link), or one that
        holds other works, another work order or another recorded pass (`review_apply.unplanned`). Later: a prepare,
        an ingest (but for an answer's own refusal), finish or `verify_chain` that refuses, or, before a call of a group
        whose worker stage is recorded, a `models.yaml` that is not the file its worker record binds, and before an
        image reader's call a folder or task `review_stages.verify_task` refuses.
    OSError
        If a codex call's final message exists but cannot be read, or any other file operation fails.
    SystemExit
        With 128 plus the signal number on SIGTERM or SIGINT, after the registered calls' process groups are killed;
        chained from an error that a launch, the end of the start or an atomic publication (`common.files`: a call's
        evidence or answer, a stage's file, the proposals or the report) raised while the signal was noted, in place of
        that error, whose traceback is then on stderr. Such a chained exit is a failure: failures end the start before
        a plain signal's exit (module design principles).

    """
    if threading.current_thread() is not threading.main_thread():
        msg = "a start runs on the main thread only: its signal handlers and file writes need it"
        raise RuntimeError(msg)
    project, run, cache = project.resolve(), run.resolve(), cache.resolve()
    screening = items == "screening"
    size, bound = (SCREENING_GROUP_SIZE, MAX_SCREENING_GROUP_SIZE) if screening else (MAX_GROUP_SIZE, MAX_GROUP_SIZE)
    size = size if group_size is None else group_size
    if not (1 <= size <= bound and parallel >= 1 and attempts >= 1 and math.isfinite(timeout_min) and timeout_min > 0):
        given = f"{size}, {parallel}, {attempts}, {timeout_min}"
        msg = f"group size 1 to {bound}, parallel and attempts at least 1 and a positive time limit: given {given}"
        raise ValueError(msg)
    if (screening and works is not None) or (not screening and (rescreen is not False or search_run is not None)):
        msg = "a screening run selects candidates (default, --rescreen-all, --rescreen, --search-run), never works; only it selects candidates"
        raise ValueError(msg)
    if reclassify and items != "statements":
        msg = "--reclassify offers the classification items of a statements run; no other pass takes it"
        raise ValueError(msg)
    if search_run is not None and not isinstance(rescreen, bool):
        msg = "--search-run scopes the default or the --rescreen-all selection, never the named candidates of --rescreen"
        raise ValueError(msg)
    common.locks.require_outside(run, cache)  # neither inside this or another project, before anything is created
    common.locks.temporary_folder()  # the agent CLIs inherit TMPDIR and write there
    configs = model.Models.model_validate({role: models[role] for role in ROLES})
    unknown = [getattr(configs, role).model for role in ROLES if not getattr(configs, role).model.startswith(("claude-", "gpt-"))]
    if unknown:
        msg = f"model ids must start with claude- or gpt-: {unknown}"
        raise ValueError(msg)
    resumed = screening and os.path.lexists(run / model.PLAN)  # its stored plan drives: no selection now, nor a check of its search run
    plan = None if resumed else _plan(project, works, size, configs, items, rescreen, search_run).model_copy(update={"reclassify": reclassify})
    common.files.ensure_folders(run)  # its entry and those above it durable on every start
    with review_apply.hold_run(run), _signals():
        plan = _settle(run, plan, (project.name, size, *_policy(rescreen), search_run))
        _pinned(project, plan, [key for planned in plan.groups for key in planned.works])  # before any launch
        groups = [_Group(planned.name, list(planned.works)) for planned in plan.groups]
        by_role: dict[str, model.ModelConfig] = {role: getattr(configs, role) for role in ROLES}
        _drive(_Run(project, run, cache, by_role, parallel, attempts, timeout_min * 60, launcher, items, plan), groups)
        outcomes = [
            stages.verify_chain(project, run, group.name, cache) for group in groups if os.path.lexists(run / group.name / "outcome.record.json")
        ]
        stopped = {group.name: group.reason for group in groups if group.stopped}
        found = [_proposal(run, outcome.group, item) for outcome in outcomes for item in outcome.identity]
        proposals = Proposals(run=run.name, proposals=sorted(found, key=lambda proposal: proposal.work))
        common.files.replace_text(run / PROPOSALS, store.dump_record(proposals))
        summaries = {outcome.group: _summary(run / outcome.group, outcome) for outcome in outcomes}
        leftovers = sorted(path.name for path in run.glob(f"{stages.PREPARING}*") if path.is_dir())
        superseded = sorted(path.name for path in run.glob(f"{SUPERSEDED}*") if path.is_dir())
        held = {name: _models(run / name) for name in [group.name for group in groups if os.path.lexists(run / group.name)] + superseded}
        report = _report(run.name, summaries, _usage(run), stopped, leftovers, held)
        rejects = [  # each with its reasons, the reject's first (`review_stages`)
            f"- {outcome.group} {entry.work}: {'; '.join(entry.reasons)}"
            for outcome in outcomes
            for entry in outcome.items
            if entry.item == review_manifest.IDENTITY and entry.candidate is not None and entry.candidate.action == "reject"
        ]
        if rejects:
            report += "\n## Accepted identity rejects (no proposal)\n\n" + "\n".join(rejects) + "\n"
        if items == "metadata":  # each work's version and state (`review_apply.version`) with the reasons
            units = [entry for outcome in outcomes for entry in outcome.items if entry.path in {review_manifest.BIBLIOGRAPHY, ""}]
            versions = [f"- {entry.work}: {review_apply.version(entry)}{''.join(f'; {reason}' for reason in entry.reasons)}" for entry in units]
            report += "\n## Bibliographic versions\n\n" + "\n".join(versions or ["none"]) + "\n"
            read = [held[outcome.group] for outcome in outcomes if os.path.lexists(stages.place(run / outcome.group, "image_worker"))]
            pairs = sorted({(found.worker.model, found.checker.model) for found in read})
            family = [(worker, checker) for worker, checker in pairs if worker.split("-")[0] == checker.split("-")[0]]  # a family: its prefix
            report += "".join(f"\nImage readers of one model family: {worker}, {checker}.\n" for worker, checker in family)
        if items == "statements":  # the gate refuses one model for worker and checker of a classification, one family it notes
            report += _classifications(run, outcomes, [group for group in groups if group.stopped])
            classified = [
                name
                for name in held
                if not name.startswith(SUPERSEDED) and any(item.kind == "classification" for entry in _manifests(run / name) for item in entry.items)
            ]
            family = sorted(
                {
                    (held[name].worker.model, held[name].checker.model)
                    for name in classified
                    if len({getattr(held[name], role).model.split("-")[0] for role in ("worker", "checker")}) == 1
                }
            )
            report += "".join(
                f"\nClassification worker and checker of one model family (same family): {worker}, {checker}.\n" for worker, checker in family
            )
        if plan.screening is not None:
            report += _screening_report(outcomes, plan.screening, [group for group in groups if group.stopped])
        common.files.replace_text(run / REPORT, report)
    return RunResult(report=run / REPORT, proposals=run / PROPOSALS, stopped=stopped)


def _decided(item: model.ItemOutcome) -> str:
    """Return the models that decided a unit as a proposal names them: `<role> <model>` by role, comma-separated."""
    return ", ".join(f"{role} {name}" for role, name in item.decided.items())


def _proposal(run: Path, group: str, item: model.ItemOutcome) -> Proposal:
    """Return the export of an accepted identity unit: its outcome's ref, value and binding and the owner digest the outcome record binds."""
    record = model.StageRecord.model_validate_json((run / group / "outcome.record.json").read_bytes())
    value = item.value if isinstance(item.value, dict) else {}
    return Proposal.model_validate(
        {"work": item.work, "group": group, "ref": item.ref, "owner": record.owners[f"works/{item.work}.yaml"], "binding": item.binding}
        | {"decided": _decided(item), "proposal": value.get("proposal"), "identity": value.get("identity")},
    )


def read_proposals(path: Path) -> dict[str, Proposal]:
    """Return the proposals by work key of an `identification_proposals.yaml` as `run` writes it.

    Raises
    ------
    ValueError
        Naming the file: no YAML, a missing `run` or `proposals`, an unknown or missing field at either level, a work that
        is no work key, a group that is no group name, a ref or owner that is no sha256, a binding that is no evidence
        binding, a proposal that is no `review_model.IdentityValue`, or a repeated work key.

    """
    try:
        proposals = Proposals.model_validate(store.read_yaml(path))
        for entry in proposals.proposals:
            model.IdentityValue.model_validate(entry.proposal)
    except (ValueError, yaml.YAMLError) as error:  # a ValidationError and a decode error are ValueErrors
        msg = f"{path}: {error}"
        raise ValueError(msg) from error
    if repeated := sorted(work for work, count in Counter(entry.work for entry in proposals.proposals).items() if count > 1):
        msg = f"{path}: work keys repeated: {repeated}"
        raise ValueError(msg)
    return {entry.work: entry for entry in proposals.proposals}


def accepted(path: Path, project: Path, cache: Path) -> dict[str, identify.Accepted]:
    """Return the proposals of a run's `identification_proposals.yaml` replayed against the project, for the identification.

    Each must index an accepted identity unit that its group's frozen stage chain decides (`review_stages.frozen_unit`:
    the worker's, the checker's and, where they decided, the correction's and the arbiter's records, each binding the one
    before it and the files the live verification binds, all on one owner digest, PDF binding and pass of the work) with
    the same value, binding, owner digest and deciding models, which the replay takes from that chain. On the work's
    current record and page texts, when they are still those it was decided on (the owner digest and the binding), the
    work's identity item rebuilt from them must equal the group's frozen manifest and
    gating the unit's candidate again (`review_gate.gate`, no request) must give its ref, value and binding; a work
    changed since (its proposal consumed or stale, which the identification tells apart and reports), one whose current
    binding is unavailable included (no filed PDF, one PDFium cannot read, page texts the cache refuses), is not
    replayed there (`replayed` False). The identification rechecks owner and binding under the project lock.

    Raises
    ------
    ValueError
        Naming the file and the work: a proposal `read_proposals` refuses, a group whose chain does not load or does not
        decide the unit, a work that is no work of the project, or any of the above that does not hold.
    FileNotFoundError
        If the page-text cache folder is missing when a work's page texts are read.

    """
    run, loaded, found = path.resolve().parent, store.load_project(project), {}
    for work, entry in read_proposals(path).items():
        try:
            unit, record = stages.frozen_unit(run, entry.group, work, entry.ref)
            frozen = next((manifest for manifest in _manifests(run / entry.group) if manifest.key == work), None)
            current, owner = loaded.works[work], hashlib.sha256((project / "works" / f"{work}.yaml").read_bytes()).hexdigest()
        except (ValueError, OSError, KeyError, yaml.YAMLError) as error:
            msg = f"{path}: work {work}: the group {entry.group} does not replay: {error!r}"
            raise ValueError(msg) from error
        texts = None
        try:  # an unavailable current binding leaves the proposal not replayed (stale), never refused: only its chain must hold
            texts = inputs.pdf_pages(project, current, cache)[1]
        except (ValueError, OSError, pdfium.PdfiumError):
            if not cache.is_dir():  # a missing cache folder is the caller's error, not page texts the work lost
                raise
        value = model.canonical_json({"proposal": entry.proposal, "identity": entry.identity})
        problems = {
            "it differs from the unit its group's stage chain decided": (value, entry.binding, entry.owner, entry.decided)
            != (model.canonical_json(unit.value), unit.binding, record.owners.get(f"works/{work}.yaml"), _decided(unit))
        }
        replayed = texts is not None and owner == entry.owner and checks.binding(texts) == entry.binding  # the work as it was reviewed
        if replayed and texts is not None:
            manifest = review_manifest.build_manifest(loaded, work, texts, record.items)
            gated = (
                review_gate.gate(loaded, manifest, unit.candidate, {work: texts}, layouts={}, run=run.name, group=entry.group)
                if unit.candidate is not None
                else None
            )
            problems["the frozen input differs from the current record and page texts"] = frozen != manifest
            problems["gated again it differs"] = not isinstance(gated, model.Gated) or (
                model.canonical_json(gated.value),
                gated.binding,
                gated.ref,
            ) != (value, entry.binding, entry.ref)
        if broken := [problem for problem, holds in problems.items() if holds]:
            msg = f"{path}: work {work}: the identity proposal {entry.ref} does not replay: {'; '.join(broken)}"
            raise ValueError(msg)
        found[work] = identify.Accepted(run.name, entry.ref, entry.owner, entry.binding, _decided(unit), entry.proposal, entry.identity, replayed)
    return found
