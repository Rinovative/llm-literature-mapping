"""Tests of the review runner: agent calls through a fake launcher, parallel groups, resume from files, failures and the derived files.

Responsibilities:
  - Check a full run of two groups with overlapping calls that reaches the outcome in both, the exact argv of both
    CLIs, each call's stem reserved by its `.out` before the launch, the answer linked from the run folder, the call
    evidence and a skipped stage; a disputed unit that reaches correction with the worker's model and then the
    arbiter with its own; absolute codex paths for a relative run folder; the removal of exactly one enclosing fence
    (three backticks inside a content line are content, a line that starts with them keeps the message as it is)
  - Check each resume state (no folder, a stage's record, a gated file without record moved aside, an answer without
    gated file, a task without answer, no task after a done stage, an outcome without record, a finished group), the
    durable order of a move aside, a preparation interrupted before its group existed (prepared again, its hidden
    folder kept and listed), and the refusal of a start with other works or group size (other models alone are a
    resume), of a first plan in a run folder that holds a group and of a group whose work order differs from its plan
  - Check a resume with other models: a group whose worker call failed is moved aside whole into its hidden
    `.superseded-*` folder (every file kept, an answer not ingested included), prepared again and finished with the new
    worker, `run.yaml` kept, the report naming the models of both folders, and an apply taking the group alone; a group
    whose worker is recorded runs its checker with the model of its own `models.yaml`, and one whose `models.yaml` is
    not the file its worker record binds is refused before the call; a planned group folder that is a symbolic link is
    refused before anything moves
  - Check a failed call then success, a refused answer moved aside and retried with its reason, also after a restart,
    a project that stops loading during a call stopping the start, exhausted attempts in one group while the other
    finishes (the stopped group's works named as classification pending only where its manifest offers the item or
    leaves the work out of scope), a timeout, a codex call without final message and one whose message cannot be read, and SIGTERM between a
    launch and its registration, while a timed-out call is killed and while calls run (every call killed and recorded,
    no answer); a launch that fails while a SIGTERM is noted (the signal's exit chained from the failure, its message
    on stderr, the registered call killed and recorded); a SIGTERM noted while a call's evidence is written (one
    evidence per call), and a failed recording or a second SIGTERM at the end of a start (every other call still
    killed, reaped and recorded; a failed recording after the SIGTERM propagates instead of the signal's exit, also one
    raised as a `SystemExit` of an unhashable code and the writer's exit chained from a link that failed after a second
    SIGTERM); a failed recording that ended the start propagating over a SIGTERM or SIGINT noted while the end of the
    start records another call; an error that leaves the end of a start while a SIGINT is noted (a failing kill) ending
    it with the SIGINT's exit chained from that error, over the plain SIGTERM exit that ended the main loop, its
    traceback on stderr once; an unknown model id and a start off the main thread refused before anything is written
  - Check the run lock shared with apply (a start refuses while another process holds it; an apply in another process
    and in this one refuses while a start holds it), an apply after the runner finished every planned group, which
    applies them all, `identification_proposals.yaml` and `report.md` (exact sums, unknown and partial figures), an
    identity reject the checker confirms in either pass (no proposal, an accepted item named with its reason in the
    outcome and in both reports, in the metadata pass the work's version unresolved with its reasons, a restart that
    makes no call and an apply that replaces no record and writes no check), the classification sections of a
    statements run's report (each pending work with its state and reasons, each new value worker and checker agreed
    on), `read_proposals` refusing a repeated work and each malformed field, the replay of the proposals (after an
    apply of a mixed run without request, with the deciding models of the stage chain; a forged ref, value, owner or
    `decided`, a damaged upstream record and an outcome record that binds no files or another owner digest than the
    stages that decided, the export matching it, refused; a work changed since its review replayed from its chain alone
    as not replayed on it, as is one whose PDF was removed or cannot be read or whose page texts the cache refuses, the
    removed one then reported stale by the identification, which takes the work's usual route; a missing cache folder
    refused), and that `review run|apply|recover` parse and delegate, `--items`, `--rescreen`,
    `--rescreen-all` (the two refused together) and `--search-run` included, `--group-size` left to the pass's default;
    `review apply` applies a finished screening run, for which `screen` has no apply or recover
  - Check the metadata pass: a group without items finishes without a call, a work not identified gets its proposal
    while its metadata stays unresolved and a fresh run admits it once identified, an unchanged restart makes no call,
    another pass and a changed owner record are refused, and apply takes the pass from the plan
  - Check the screening pass: the default, forced and named selections (owner exclusion, a work holding a candidate by
    OpenAlex id and by DOI, awaiting abstracts, a current and a stale decision) pinned in the plan; a selection scoped
    to one search run (its hits alone, default and forced, by support with ties in ledger order, the run's result
    digest and each candidate's support pinned, none of them in an unscoped plan, the support named in the report, also
    as pinned after a later discovery on a resume), refused before the plan for an unknown or stopped run and one whose
    chain does not hold (its own result digest, or a round whose query run's folder is lost), and a resume with another
    or no search run refused; screening groups of ten by default and the maximum group size of each pass;
    the refusals of an unknown, repeated or no name, a search run with names, works, a selection outside screening
    and empty criteria before anything is written, and of a run folder inside another project before anything is
    created there; a
    run without unit reporting, resuming and applying without a call; both roles shown the frozen abstract and the
    criteria with no PDF read, the ledger written only by apply with quotes, digest, run and models (history kept), a
    candidate file byte-equal to what `project_candidates.decide` writes; a checker proposal accepted by the
    correction or by the arbiter, and a fresh correction answer the gate passes (the arbiter's choice) or refuses (no
    option); unresolved (agreed, or chosen by the arbiter), declined and refused units and a stopped group writing
    nothing, the stopped group reported with its candidates; a checker ok on a refused position and a worker key of no
    candidate of the group refused; a resume keeping its selection beside a later discovery and a new candidate,
    driving its frozen plan when an awaiting candidate is held by a work or removed, and refusing a changed abstract,
    title, criteria or selection before a launch; a task edited before its call (on a resume) and an abstract changed
    once the checker's task was prepared (within a start) refused before that call; each apply preflight refusal, a
    plan whose criteria digest or policy was edited after its stages were recorded, and changed criteria in a run
    without group; a crash after the marker, between replacements or between a temporary file and its rename
    recovered from the journal alone; recover refusing a journal target or payload outside the candidate files
  - Check that a metadata run sends a work without text to two blind image readers, Claude told to open the page
    images and Codex given them with `-i`, and that the report notes two readers of one model family, two Codex models
    without claiming that no Codex ran; that each reader,
    the third on a disagreement included, is launched in its own folder of the group holding only its task and its
    page images; that a resumed reader whose folder is a link or holds another reader's answer is refused before
    its launch; and that a temporary file a kill left in a reader's folder, in place of its task or beside it, is
    removed and the resumed run completes

Design principles:
  - The launcher runs a small Python fake that prints canned claude JSON or codex events and writes the final message;
    claude and codex never run
  - The answers are built from the tasks the stages wrote, as in test_review_stages; the demo project, its PDFs and
    page-text cache come from its `_write_project`
  - One full run is built once per module; each resume state is that run with the files of the later steps removed
  - The mount table is a test file naming the root as ext4 for the whole module, so the run lock's file system check
    passes wherever tests run

This module does NOT:
  - Check the stage functions or apply themselves (test_review_stages, test_review_apply)
"""

import concurrent.futures
import dataclasses
import errno
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import IO, Any, Literal

import pytest
import yaml
from test_common_locks import held
from test_review_manifest import BETA, EPSILON, GAMMA, ZETA
from test_review_stages import IDENTITY, WORKER, _retitle, _write_project

from llm_literature_mapping import cli
from llm_literature_mapping.common import common_files, common_locks
from llm_literature_mapping.evidence import evidence_ocr
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.review import review_apply, review_run
from llm_literature_mapping.review import review_manifest as manifest
from llm_literature_mapping.review import review_model as model
from llm_literature_mapping.review import review_stages as stages
from llm_literature_mapping.sources import sources_http
from llm_literature_mapping.sources import sources_identify as identify
from llm_literature_mapping.sources import sources_search as search

MODELS = {
    "worker": model.ModelConfig(model="claude-test-worker", effort="high"),
    "checker": model.ModelConfig(model="gpt-test-checker", effort="max"),
    "arbiter": model.ModelConfig(model="claude-test-arbiter", effort="high"),
}
CODEX_WORKER = {**MODELS, "worker": model.ModelConfig(model="gpt-test-worker", effort="high")}
OTHER = model.ModelConfig(model="claude-other", effort="high")
FAKE = """
import json, os, sys, time
spec = json.loads(open(sys.argv[1]).read())
cli = sys.argv[2:]
open(sys.argv[1] + ".pid", "w").write(str(os.getpid()))
start = time.time()
time.sleep(spec["sleep"])
if cli[0] == "claude":
    sys.stdin.read()
    print(json.dumps({"type": "result", "is_error": False, "result": spec["message"], "session_id": "s", **spec["claude"]}))
else:
    target = cli[cli.index("-o") + 1]
    if spec["folder"]:
        os.mkdir(target)
    elif spec["message"] is not None:
        open(target, "w").write(spec["message"])
    print(json.dumps({"type": "thread.started"}))
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 7}}))
open(sys.argv[1] + ".times", "w").write(json.dumps([start, time.time()]))
sys.exit(spec["exit"])
"""
USAGE = {"input_tokens": 10, "cache_read_input_tokens": 5, "cache_creation_input_tokens": 3, "output_tokens": 2}
CLAUDE_REPORT = {"total_cost_usd": 0.25, "usage": USAGE}  # what the fake claude reports besides its result
CLAUDE = ["claude", "-p", "--restricted", "--strict-mcp-config", "--tools", "Read,Grep,Glob"]
APPLY = (  # an apply in another process, with the test's mount table
    "import sys; from pathlib import Path; from llm_literature_mapping.common import common_locks; "
    "from llm_literature_mapping.review import review_apply; "
    "common_locks.MOUNTS = Path(sys.argv[1]); review_apply.apply(*map(Path, sys.argv[2:]))"
)


def _yaml(path: Path) -> Any:  # noqa: ANN401 - parsed YAML
    return store.read_yaml(path)


def _worker(folder: Path) -> dict[str, Any]:
    keys = [entry["key"] for entry in _yaml(folder / "manifest.yaml")]
    return {"candidates": {key: WORKER[key] for key in keys if key in WORKER}}


def _checker(folder: Path) -> dict[str, Any]:
    """Return ok for every position and complete slots for every in-scope work."""
    task, manifests = _yaml(folder / "checker.task.yaml"), _yaml(folder / "manifest.yaml")
    verdicts = [
        {"work": entry["work"], "item": entry["item"], "ref": entry["ref"], "verdict": "ok", "reason": "holds"} for entry in task["positions"]
    ]
    slots = [{"work": entry["key"], "slot": slot, "proposals": []} for entry in manifests if entry["in_scope"] for slot in manifest.SLOTS]
    return {"verdicts": verdicts, "completeness": slots}


def _objecting(folder: Path) -> dict[str, Any]:
    """Return the checker's answer with an objection without proposal to BETA's mass cell, which disputes it."""
    answer = _checker(folder)
    for verdict in answer["verdicts"]:
        if verdict["item"] == "matrix.cells.mass":
            verdict.update(verdict="objection", reason="the code is missing")
    return answer


def _correction(folder: Path) -> dict[str, Any]:
    """Return a keep of the worker's position for every dispute."""
    disputes = _yaml(folder / "correction.task.yaml")["disputes"]
    return {
        "replies": [
            {"work": entry["work"], "item": entry["item"], "ref": entry["worker"]["ref"], "reply": "keep", "reason": "no code fits"}
            for entry in disputes
        ]
    }


def _arbiter(folder: Path) -> dict[str, Any]:
    """Return a decline of every case."""
    cases = _yaml(folder / "arbiter.task.yaml")["cases"]
    return {"decisions": [{"work": entry["work"], "item": entry["item"], "choice": "decline", "reason": "no code fits"} for entry in cases]}


ANSWERS: dict[str, Callable[[Path], dict[str, Any]]] = {"worker": _worker, "checker": _checker, "correction": _correction, "arbiter": _arbiter}


@dataclasses.dataclass
class Fake:
    """The injected launcher: records each call and runs the fake with the default answer, changed per call by `change`."""

    folder: Path
    change: Callable[[str, str, int], Mapping[str, Any]] = lambda _group, _stage, _index: {}
    calls: list[tuple[str, str, list[str], str]] = dataclasses.field(default_factory=list)
    outs: list[str] = dataclasses.field(default_factory=list)  # the file name of each call's stdout
    places: list[tuple[Path, list[str]]] = dataclasses.field(default_factory=list)  # each call's working folder and its files at the launch

    def __call__(self, argv: Sequence[str], cwd: Path, stdin: IO[bytes] | int, stdout: IO[bytes], stderr: IO[bytes]) -> subprocess.Popen[bytes]:
        """Record the call, write its spec and start the fake with the CLI's argv in a new session."""
        if isinstance(stdin, int):
            prompt = argv[-1]
        else:
            prompt = stdin.read().decode("utf-8")
            stdin.seek(0)
        found = re.search(r"(\w+)\.task\.yaml", prompt)
        assert found is not None
        stage = found[1]
        group = cwd.parent.name if cwd.name in stages.IMAGE_STAGES else cwd.name  # an image reader runs in its own folder of the group
        index = sum(1 for done, called, *_ in self.calls if (done, called) == (group, stage))
        self.calls.append((group, stage, list(argv), prompt))
        self.outs.append(Path(stdout.name).name if isinstance(stdout.name, str) else "")
        self.places.append((cwd, sorted(path.name for path in cwd.iterdir())))
        changed = dict(self.change(group, stage, index))
        message = changed["message"] if "message" in changed else yaml.safe_dump(ANSWERS[stage](cwd), sort_keys=False)
        spec = {"message": message, "sleep": 0, "exit": 0, "claude": CLAUDE_REPORT, "folder": False} | changed
        path = self.folder / f"call-{len(self.calls)}.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        script = self.folder / "fake.py"
        return subprocess.Popen(  # noqa: S603 - the test's own fake script
            [sys.executable, str(script), str(path), *argv], cwd=cwd, stdin=stdin, stdout=stdout, stderr=stderr, start_new_session=True
        )

    def stages(self) -> list[tuple[str, str]]:
        """Return the group and stage of every call."""
        return [(group, stage) for group, stage, *_ in self.calls]


@dataclasses.dataclass(frozen=True)
class Root:
    """A project, its cache, a run folder and the fake's folder under one root."""

    path: Path

    @property
    def project(self) -> Path:
        """The project folder."""
        return self.path / "demo"

    @property
    def cache(self) -> Path:
        """The page-text cache folder."""
        return self.path / "cache"

    @property
    def run(self) -> Path:
        """The run folder."""
        return self.path / "runs" / "run-1"

    def fake(self, change: Callable[[str, str, int], Mapping[str, Any]] | None = None) -> Fake:
        """Return a fresh fake launcher writing its specs into the root."""
        return Fake(self.path / "fake") if change is None else Fake(self.path / "fake", change)

    def start(self, launcher: review_run.Launcher, **given: Any) -> review_run.RunResult:  # noqa: ANN401 - the keyword arguments of run
        """Start the runner on the root with the launcher and the test models unless given."""
        return review_run.run(self.project, self.run, self.cache, launcher=launcher, **({"models": MODELS} | given))


def _pid_gone(spec: Path) -> bool:
    try:
        os.kill(int(Path(f"{spec}.pid").read_text(encoding="utf-8")), 0)
    except ProcessLookupError:
        return True
    return False


def _evidence(root: Root, stem: str) -> dict[str, Any]:
    """Return the call evidence `<run>/<stem>.json`."""
    found = json.loads((root.run / f"{stem}.json").read_text(encoding="utf-8"))
    assert isinstance(found, dict)
    return found


@pytest.fixture(scope="module", autouse=True)
def local_mounts(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """Point the mount table at a test file naming the root as ext4, for the whole module."""
    mounts = tmp_path_factory.mktemp("mounts") / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(common_locks, "MOUNTS", mounts)
        yield mounts


@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Write the demo project, its cache and the fake once."""
    root = tmp_path_factory.mktemp("base")
    (root / "cache").mkdir()
    (root / "fake").mkdir()
    _write_project(root, root / "cache")
    (root / "fake" / "fake.py").write_text(FAKE, encoding="utf-8")
    return root


@pytest.fixture
def fresh(base: Path, tmp_path: Path) -> Root:
    """Copy the demo project without run."""
    return Root(shutil.copytree(base, tmp_path / "root"))


@pytest.fixture(scope="module")
def finished(base: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Root, Fake, review_run.RunResult]:
    """Run two groups once: g001 (BETA, EPSILON) through worker and checker, g002 (GAMMA, no items) through the worker only.

    Both worker calls sleep, so they overlap; g001's worker answer comes in a code fence and reports a large input count.
    """
    root = Root(shutil.copytree(base, tmp_path_factory.mktemp("finished") / "root"))

    def change(group: str, stage: str, _index: int) -> dict[str, Any]:
        if stage != "worker":
            return {}
        if group != "g001":
            return {"sleep": 0.5}
        fenced = f"```yaml\n{yaml.safe_dump(_worker(root.run / group), sort_keys=False)}```\n"
        return {"sleep": 0.5, "message": fenced, "claude": {**CLAUDE_REPORT, "usage": USAGE | {"input_tokens": 1234567}}}

    fake = root.fake(change)
    result = root.start(fake, works=[BETA, EPSILON, GAMMA], group_size=2)
    return root, fake, result


@pytest.fixture
def at(finished: tuple[Root, Fake, review_run.RunResult], tmp_path: Path) -> Root:
    """Copy the finished run."""
    return Root(shutil.copytree(finished[0].path, tmp_path / "root"))


# ---------------------------------------------------------------- a full run
def test_a_full_run_of_two_groups_reaches_the_outcome_with_overlapping_calls(finished: tuple[Root, Fake, review_run.RunResult]) -> None:
    root, fake, result = finished
    assert result.stopped == {}
    assert all((root.run / group / "outcome.record.json").is_file() for group in ("g001", "g002"))
    assert fake.stages() == [("g001", "worker"), ("g002", "worker"), ("g001", "checker")]
    assert fake.outs == ["g001.worker.call.1.out", "g002.worker.call.1.out", "g001.checker.call.1.out"]  # reserved before the launch
    first, second = (json.loads((root.path / "fake" / f"call-{n}.json.times").read_text(encoding="utf-8")) for n in (1, 2))
    assert second[0] < first[1]  # g002's worker started before g001's ended
    claude, codex = fake.calls[0], fake.calls[2]
    assert claude[2] == [*CLAUDE, "--model", "claude-test-worker", "--effort", "high", "--output-format", "json"]
    message = root.run / "g001.checker.call.1.message"
    expected = ["codex", "exec", "-m", "gpt-test-checker", "-c", "model_reasoning_effort=max", "--sandbox", "read-only", "--skip-git-repo-check"]
    assert codex[2] == [*expected, "--ephemeral", "-C", str(root.run / "g001"), "--json", "-o", str(message), codex[3]]
    assert ("worker.task.yaml" in claude[3], "write no file" in claude[3], "refused" in claude[3]) == (True, True, False)
    answer = root.run / "g001" / "worker.answer.yaml"
    assert answer.read_text(encoding="utf-8") == yaml.safe_dump(_worker(root.run / "g001"), sort_keys=False)  # the fence removed, nothing else
    assert (root.run / "g001.worker.call.1.answer.yaml").samefile(answer)  # written in the run folder, linked into the group
    evidence = _evidence(root, "g001.checker.call.1")
    assert (evidence["model"], evidence["effort"], evidence["attempt"], evidence["exit_status"], evidence["timed_out"], evidence["interrupted"]) == (
        "gpt-test-checker",
        "max",
        1,
        0,
        False,
        False,
    )
    assert evidence["tokens"] == {"input": 100, "cached_input": 40, "cache_creation": None, "output": 7, "cost_usd": None}
    assert _evidence(root, "g002.worker.call.1")["tokens"] == {"input": 10, "cached_input": 5, "cache_creation": 3, "output": 2, "cost_usd": 0.25}
    assert json.loads((root.run / "g001.worker.call.1.out").read_bytes())["result"].startswith("```yaml")


def test_a_skipped_stage_writes_nothing_and_the_group_goes_on(finished: tuple[Root, Fake, review_run.RunResult]) -> None:
    root = finished[0]
    names = {group: sorted(path.name for path in (root.run / group).iterdir()) for group in ("g001", "g002")}
    assert not any(name.startswith(("correction.", "arbiter.")) for name in names["g001"])  # no objection: both skipped
    assert not any(name.startswith(("checker.", "correction.", "arbiter.")) for name in names["g002"])  # no position: all skipped


def test_a_disputed_unit_reaches_correction_with_the_worker_model_and_then_the_arbiter(fresh: Root) -> None:
    fake = fresh.fake(
        lambda group, stage, _index: {"message": yaml.safe_dump(_objecting(fresh.run / group), sort_keys=False)} if stage == "checker" else {}
    )
    result = fresh.start(fake, works=[BETA])
    assert (result.stopped, fake.stages()) == ({}, [("g001", stage) for stage in ("worker", "checker", "correction", "arbiter")])
    chosen = [argv[argv.index("--model" if argv[0] == "claude" else "-m") + 1] for _, _, argv, _ in fake.calls]
    assert chosen == ["claude-test-worker", "gpt-test-checker", "claude-test-worker", "claude-test-arbiter"]
    outcome = model.GroupOutcome.model_validate(store.read_yaml(fresh.run / "g001" / "outcome.yaml"))
    assert [entry.state for entry in outcome.items if entry.item == "matrix.cells.mass"] == ["declined"]


def test_a_relative_run_folder_gives_the_codex_call_absolute_paths(fresh: Root, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(fresh.path)
    fake = fresh.fake()
    result = review_run.run(Path("demo"), Path("runs/run-1"), Path("cache"), works=[GAMMA], models=CODEX_WORKER, launcher=fake)
    assert result.stopped == {}
    argv, run = fake.calls[0][2], fresh.run.resolve()
    assert (argv[argv.index("-C") + 1], argv[argv.index("-o") + 1]) == (str(run / "g001"), str(run / "g001.worker.call.1.message"))


@pytest.mark.parametrize(
    ("message", "answer"),
    [
        pytest.param("```yaml\na: 1\n```", "a: 1\n", id="one-fence"),
        pytest.param("```\na: 1\n```\n", "a: 1\n", id="a-newline-after-the-closing-fence"),
        pytest.param("```yaml\n```", "", id="empty-and-no-newline-added"),
        pytest.param("```yaml\na: 1```", None, id="closing-fence-on-a-content-line"),
        pytest.param('```yaml\nquote: "a ``` b"\n```\n', 'quote: "a ``` b"\n', id="three-backticks-inside-a-content-line"),
        pytest.param("```yaml\n```quoted\n```", None, id="a-content-line-that-starts-with-three-backticks"),
        pytest.param("```yaml\na: 1\n```\nprose\n```yaml\nb: 2\n```", None, id="two-fenced-blocks"),
        pytest.param("a: 1\n", None, id="no-fence"),
    ],
)
def test_only_one_fence_around_the_whole_message_is_removed(message: str, answer: str | None) -> None:
    assert review_run._unfenced(message) == (message if answer is None else answer)


def test_the_proposals_and_report_list_one_accepted_identity_unit(finished: tuple[Root, Fake, review_run.RunResult]) -> None:
    root, _, result = finished
    outcome = model.GroupOutcome.model_validate(store.read_yaml(root.run / "g001" / "outcome.yaml"))
    proposals = store.read_yaml(result.proposals)
    record = model.StageRecord.model_validate_json((root.run / "g001" / "outcome.record.json").read_bytes())
    entry = {"work": EPSILON, "group": "g001", "ref": outcome.identity[0].ref, "owner": record.owners[f"works/{EPSILON}.yaml"]}
    entry |= {"binding": record.bindings[EPSILON].model_dump(mode="json"), "decided": "worker claude-test-worker, checker gpt-test-checker"}
    assert proposals == {"run": "run-1", "proposals": [entry | {"proposal": IDENTITY, "identity": None}]}
    report = result.report.read_text(encoding="utf-8")
    units = re.search(r"## Units by terminal state.*?\n\n(.*?)\n\n", report, re.DOTALL)
    assert units is not None
    rows = {line.split(" | ")[0].strip("| "): line for line in units[1].splitlines()[2:]}
    accepted = sum(entry.state == "accepted" for entry in outcome.items)
    assert rows["total"] == f"| total | {accepted} | 0 | 0 | 2 | 1 |"  # EPSILON and GAMMA unresolved, GAMMA in g002
    assert "| claude-test-worker | 2 | 1234577 | 10 | 6 | 4 | 0.50 |" in report  # exact integers and decimals
    assert "| gpt-test-checker | 1 | 100 | 40 | unknown | 7 | unknown |" in report  # a figure no call reported
    assert "## Stopped groups\n\nnone" in report
    assert "identity rejects" not in report  # the accepted proposal appears as no reject


@pytest.mark.parametrize("items", ["statements", "metadata"])
def test_an_identity_reject_the_checker_confirms_gives_no_proposal_and_both_reports_name_it(fresh: Root, items: model.ItemMode) -> None:
    reason = "page 1 shows no title block"
    answer = yaml.safe_dump({"candidates": {EPSILON: [{"item": manifest.IDENTITY, "action": "reject", "reason": reason}]}})
    fake = fresh.fake(lambda _group, stage, _index: {"message": answer} if stage == "worker" else {})
    result = fresh.start(fake, works=[EPSILON], items=items)
    assert (result.stopped, fake.stages()) == ({}, [("g001", "worker"), ("g001", "checker")])
    outcome = model.GroupOutcome.model_validate(store.read_yaml(fresh.run / "g001" / "outcome.yaml"))
    units = [("work", "unresolved", ["not identified"]), (manifest.IDENTITY, "accepted", [f"rejected: {reason}"])]
    assert ([(entry.item, entry.state, entry.reasons) for entry in outcome.items], outcome.identity) == (units, [])
    assert store.read_yaml(result.proposals) == {"run": "run-1", "proposals": []}
    report = result.report.read_text(encoding="utf-8")
    assert "| total | 1 | 0 | 0 | 1 | 0 |" in report  # the reject counts as accepted, not as an identity proposal
    versions = f"\n## Bibliographic versions\n\n- {EPSILON}: unverified; not identified\n" if items == "metadata" else ""  # the work's line only
    pending = f"\n## Classification pending (not accepted, or the work out of scope)\n\n- {EPSILON}: unresolved; not identified\n"
    agreed = "\n## New vocabulary values worker and checker agreed (apply adds them)\n\nnone\n"
    classifications = pending + agreed if items == "statements" else ""  # its classification pending: the work is out of scope
    assert report.endswith(f"## Accepted identity rejects (no proposal)\n\n- g001 {EPSILON}: rejected: {reason}\n{versions}{classifications}")
    restarted = fresh.fake()
    resumed = fresh.start(restarted, works=[EPSILON], items=items)
    assert (resumed.stopped, restarted.calls, result.report.read_text(encoding="utf-8")) == ({}, [], report)
    applied = review_apply.apply(fresh.project, fresh.run, fresh.cache)
    version = ["version unverified"] if items == "metadata" else []  # apply names the work's version in the metadata pass
    reported = [("work", "unresolved", ["not identified", *version]), units[1]]
    assert [(unit.item, unit.state, unit.reasons) for group in applied.groups for unit in group.units] == reported
    assert (applied.replaced, [group.checks_written for group in applied.groups]) == ([], [[]])  # no record replaced, no check written


def test_the_report_names_each_pending_classification_and_each_agreed_new_value(fresh: Root) -> None:
    store.write_record(fresh.project / "taxonomy" / "methods.yaml", [schema.VocabularyEntry(name="Contact models", description="contacts")])
    value = {"tier": None, "cluster": None, "also_clusters": [], "method_tags": [], "area": None, "contribution": "component", "core": True}
    value |= {"method": "Lattice flows", "method_short": None, "new": {"method": "lattice models of grain flow"}}
    classification = {"item": manifest.CLASSIFICATION, "action": "correct", "value": value}
    answer = yaml.safe_dump({"candidates": {BETA: [*WORKER[BETA], classification]}}, sort_keys=False)
    result = fresh.start(
        fresh.fake(lambda _group, stage, _index: {"message": answer} if stage == "worker" else {}), works=[BETA, GAMMA], reclassify=True
    )
    report = result.report.read_text(encoding="utf-8")
    assert result.stopped == {}
    assert f"## Classification pending (not accepted, or the work out of scope)\n\n- {GAMMA}: unresolved; no PDF\n" in report
    assert (
        f"## New vocabulary values worker and checker agreed (apply adds them)\n\n- {BETA}: method 'Lattice flows': lattice models of grain flow\n"
        in report
    )


def test_read_proposals_reads_what_the_run_wrote_and_refuses_a_repeated_work(
    finished: tuple[Root, Fake, review_run.RunResult], tmp_path: Path
) -> None:
    written = finished[2].proposals
    data = store.read_yaml(written)
    assert isinstance(data, dict)
    assert review_run.read_proposals(written) == {EPSILON: review_run.Proposal.model_validate(data["proposals"][0])}
    repeated = tmp_path / "repeated.yaml"
    repeated.write_text(yaml.safe_dump({**data, "proposals": data["proposals"] * 2}), encoding="utf-8")
    with pytest.raises(ValueError, match=rf"work keys repeated: \['{EPSILON}'\]"):
        review_run.read_proposals(repeated)


def test_a_mixed_run_applied_first_replays_its_proposal_without_any_request(at: Root, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_network(url: str) -> tuple[int, bytes]:
        msg = f"a replay or apply requested {url}"
        raise AssertionError(msg)

    monkeypatch.setattr(sources_http, "fetch", no_network)
    applied = review_apply.apply(at.project, at.run, at.cache)  # BETA's accepted items written, EPSILON's identity left alone
    assert applied.replaced
    replayed = review_run.accepted(at.run / review_run.PROPOSALS, at.project, at.cache)
    owner = hashlib.sha256((at.project / "works" / f"{EPSILON}.yaml").read_bytes()).hexdigest()
    assert {key: (entry.proposal, entry.identity, entry.owner, entry.run, entry.decided, entry.replayed) for key, entry in replayed.items()} == {
        EPSILON: (IDENTITY, None, owner, "run-1", "worker claude-test-worker, checker gpt-test-checker", True)
    }


def _damage(path: Path) -> None:
    path.write_bytes(path.read_bytes() + b"\n")


def _outcome_record(root: Root, change: Callable[[dict[str, Any]], object]) -> None:
    """Change g001's outcome record, the last of its chain, which no later record binds."""
    path = root.run / "g001" / "outcome.record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    change(record)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def _forged_owner(data: dict[str, Any], root: Root) -> None:
    """Give the outcome record and the export another owner digest of EPSILON, as an edit after the review would."""
    _outcome_record(root, lambda record: record["owners"].update({f"works/{EPSILON}.yaml": "0" * 64}))
    data["proposals"][0].update(owner="0" * 64)


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        (lambda data, _root: data["proposals"][0].update(ref="f" * 64), "its stage chain does not decide the identity unit"),
        (lambda data, _root: data["proposals"][0]["proposal"].update(title="A forged title"), "it differs from the unit its group's stage chain"),
        (lambda data, _root: data["proposals"][0].update(owner="0" * 64), "it differs from the unit its group's stage chain"),
        (lambda data, _root: data["proposals"][0].update(decided="worker m0, checker m0"), "it differs from the unit its group's stage chain"),
        (lambda _data, root: _damage(root.run / "g001" / "checker.record.json"), "does not bind the record before it"),
        (lambda _data, root: _outcome_record(root, lambda record: record.update(files={})), "does not bind the record before it and its files"),
        (_forged_owner, "do not agree on the owner record"),
    ],
    ids=["forged-ref", "forged-value", "forged-owner", "forged-decided", "damaged-upstream-record", "outcome-without-files", "outcome-owner"],
)
def test_a_forged_export_or_a_damaged_chain_is_refused_by_the_replay(at: Root, change: Callable[[dict[str, Any], Root], None], refusal: str) -> None:
    data = store.read_yaml(at.run / review_run.PROPOSALS)
    assert isinstance(data, dict)
    change(data, at)
    (at.run / review_run.PROPOSALS).write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError, match=refusal):
        review_run.accepted(at.run / review_run.PROPOSALS, at.project, at.cache)


def test_a_work_changed_since_its_review_is_replayed_from_its_chain_alone(at: Root) -> None:
    _retitle_record(at.project, EPSILON)  # its record is no longer the one the proposal was decided on
    (entry,) = review_run.accepted(at.run / review_run.PROPOSALS, at.project, at.cache).values()
    assert (entry.proposal, entry.replayed) == (IDENTITY, False)  # the identification reports it consumed or stale


@pytest.mark.parametrize("loss", ["removed-pdf", "unreadable-pdf", "refused-page-texts"])
def test_a_work_whose_current_pdf_or_page_texts_are_unavailable_is_replayed_as_stale(at: Root, loss: str) -> None:
    pdf = at.project / "pdfs" / f"{EPSILON}.pdf"
    cached = at.cache / f"{hashlib.sha256(pdf.read_bytes()).hexdigest()}.json"
    if loss == "removed-pdf":
        pdf.unlink()
    elif loss == "unreadable-pdf":  # no cached page texts for its fake bytes, so PDFium has to read them
        cached.unlink()
    else:
        cached.write_text("{}\n", encoding="utf-8")
    replayed = review_run.accepted(at.run / review_run.PROPOSALS, at.project, at.cache)
    assert (replayed[EPSILON].proposal, replayed[EPSILON].replayed) == (IDENTITY, False)  # its chain holds: stale, never raised
    if loss == "removed-pdf":  # the identification reports it stale and takes the work's usual route, a title search without rows
        (at.path / "identify").mkdir()
        (result,) = identify.identify_works(
            at.project, at.path / "identify", keys=[EPSILON], proposals=replayed, env={}, transport=lambda _url: (200, b'{"results": []}')
        ).works
        assert (result.route, result.found, result.pdf and result.pdf.status) == ("title_search", None, "missing")
        assert result.proposal.startswith(f"proposal {replayed[EPSILON].ref} stale, not applied: ")


def test_a_replay_without_its_page_text_cache_folder_is_refused(at: Root) -> None:
    with pytest.raises(FileNotFoundError, match="does not exist"):  # the caller's error, not page texts a work lost
        review_run.accepted(at.run / review_run.PROPOSALS, at.project, at.path / "no-cache")


def _retitle_record(project: Path, key: str) -> None:
    """Change the record's title, which the identity item's frozen input shows."""
    path = project / "works" / f"{key}.yaml"
    work = schema.Work.model_validate(store.read_yaml(path))
    store.write_record(path, work.model_copy(update={"metadata": work.metadata.model_copy(update={"title": "Another title"})}))


@pytest.mark.parametrize(("field", "value"), [("work", ""), ("group", "apply"), ("ref", "bogus")])
def test_read_proposals_refuses_each_malformed_field(
    finished: tuple[Root, Fake, review_run.RunResult], tmp_path: Path, field: str, value: str
) -> None:
    data = store.read_yaml(finished[2].proposals)
    assert isinstance(data, dict)
    data["proposals"][0][field] = value
    path = tmp_path / "malformed.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError, match=rf"proposals\.0\.{field}"):
        review_run.read_proposals(path)


# ---------------------------------------------------------------- resume
_LATER = ("g001/outcome.yaml", "g001/outcome.record.json")
# per state: the files removed from the finished run, the calls the restart makes and the group file it moves aside
RESUME: dict[str, tuple[tuple[str, ...], list[tuple[str, str]], str | None]] = {
    "no group folder: prepare the worker": (("g002",), [("g002", "worker")], None),
    "record present, task without answer: call the agent": (
        (*(f"g001/checker.{suffix}" for suffix in ("answer.yaml", "gated.yaml", "record.json")), *_LATER),
        [("g001", "checker")],
        None,
    ),
    "answer without gated file: ingest": (("g001/checker.gated.yaml", "g001/checker.record.json", *_LATER), [], None),
    "gated file without record: moved aside, ingested again": (("g001/checker.record.json", *_LATER), [], "checker.gated.yaml"),
    "no task after a done stage: prepare it": (
        (*(f"g001/checker.{suffix}" for suffix in ("task.yaml", "answer.yaml", "gated.yaml", "record.json")), *_LATER),
        [("g001", "checker")],
        None,
    ),
    "outcome without record: moved aside, finished again": (("g001/outcome.record.json",), [], "outcome.yaml"),
    "finished: nothing runs": ((), [], None),
}


@pytest.mark.parametrize(("removed", "expected", "moved"), list(RESUME.values()), ids=list(RESUME))
def test_a_restart_resumes_each_group_from_its_files(at: Root, removed: tuple[str, ...], expected: list[tuple[str, str]], moved: str | None) -> None:
    original = (at.run / "g001" / moved).read_bytes() if moved else b""
    for name in removed:
        path = at.run / name
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    fake = at.fake()
    result = at.start(fake, works=[BETA, EPSILON, GAMMA], group_size=2)
    assert (fake.stages(), result.stopped) == (expected, {})
    assert all((at.run / group / "outcome.record.json").is_file() for group in ("g001", "g002"))
    aside = {path.name: path.read_bytes() for path in at.run.glob("g001.*.gated.*.yaml")}
    assert aside == ({f"g001.{moved.split('.')[0]}.gated.1.yaml": original} if moved else {})


def test_a_file_moved_aside_is_linked_and_synced_before_its_old_name_goes(at: Root, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("g001/checker.record.json", *_LATER):
        (at.run / name).unlink()
    events: list[tuple[str, str]] = []
    link, unlink, sync = os.link, os.unlink, common_files.sync_folder

    def linked(source: Any, target: Any, **options: Any) -> None:  # noqa: ANN401 - os.link's arguments
        events.append(("link", Path(target).name))
        link(source, target, **options)

    def unlinked(path: Any, **options: Any) -> None:  # noqa: ANN401 - os.unlink's arguments
        events.append(("unlink", Path(path).name))
        unlink(path, **options)

    def synced(folder: Path) -> None:
        events.append(("sync", folder.name))
        sync(folder)

    monkeypatch.setattr(os, "link", linked)
    monkeypatch.setattr(os, "unlink", unlinked)
    monkeypatch.setattr(common_files, "sync_folder", synced)
    assert at.start(at.fake(), works=[BETA, EPSILON, GAMMA], group_size=2).stopped == {}
    index = events.index(("link", "g001.checker.gated.1.yaml"))
    assert events[index + 1 : index + 4] == [("sync", "run-1"), ("unlink", "checker.gated.yaml"), ("sync", "g001")]


def test_a_preparation_interrupted_before_its_group_existed_is_prepared_again_and_its_folder_kept(
    fresh: Root, monkeypatch: pytest.MonkeyPatch
) -> None:
    write = common_files.write_new_text

    def interrupted(path: Path, text: str) -> None:
        if path.name == "worker.task.yaml":
            raise SystemExit(128 + signal.SIGTERM)  # a cancellation while the preparation writes its last file
        write(path, text)

    with monkeypatch.context() as patch:
        patch.setattr(common_files, "write_new_text", interrupted)
        with pytest.raises(SystemExit):
            fresh.start(fresh.fake(), works=[GAMMA])
    leftovers = sorted(path.name for path in fresh.run.glob(".prepare-*"))
    assert (len(leftovers), (fresh.run / "g001").exists()) == (1, False)
    fake = fresh.fake()
    result = fresh.start(fake, works=[GAMMA])
    assert (result.stopped, fake.stages()) == ({}, [("g001", "worker")])
    assert sorted(path.name for path in fresh.run.glob(".prepare-*")) == leftovers  # kept, never deleted
    assert f"- {leftovers[0]}" in result.report.read_text(encoding="utf-8")


def test_a_start_with_other_works_is_refused(at: Root) -> None:
    plan = (at.run / model.PLAN).read_bytes()
    fake = at.fake()
    with pytest.raises(ValueError, match="plans other works, group size or groups"):
        at.start(fake, works=[BETA, EPSILON], group_size=2, models={**MODELS, "arbiter": OTHER})  # other models alone are a resume
    assert (fake.calls, (at.run / model.PLAN).read_bytes()) == ([], plan)


def test_a_start_with_another_group_size_and_the_same_groups_is_refused(fresh: Root) -> None:
    assert fresh.start(fresh.fake(), works=[GAMMA], group_size=1).stopped == {}
    plan = (fresh.run / model.PLAN).read_bytes()
    fake = fresh.fake()
    with pytest.raises(ValueError, match="plans other works, group size or groups"):
        fresh.start(fake, works=[GAMMA], group_size=2)
    assert (fake.calls, (fresh.run / model.PLAN).read_bytes()) == ([], plan)


def test_a_first_plan_in_a_run_folder_that_holds_a_group_is_refused(at: Root) -> None:
    (at.run / model.PLAN).unlink()
    fake = at.fake()
    with pytest.raises(ValueError, match="holds groups"):
        at.start(fake, works=[BETA, EPSILON, GAMMA], group_size=2)
    assert (fake.calls, (at.run / model.PLAN).exists()) == ([], False)


def test_a_first_plan_over_a_dangling_link_at_a_planned_group_path_is_refused(fresh: Root) -> None:
    fresh.run.mkdir(parents=True)
    (fresh.run / "g002").symlink_to(fresh.path / "gone")  # no folder `groups` lists, but the path of the second group
    fake = fresh.fake()
    with pytest.raises(ValueError, match="holds groups or entries at planned group paths"):
        fresh.start(fake, works=[BETA, EPSILON, GAMMA], group_size=2)
    assert (fake.calls, (fresh.run / model.PLAN).exists(), (fresh.run / "g001").exists()) == ([], False, False)


def test_a_group_whose_work_order_differs_from_its_plan_is_refused(at: Root) -> None:
    path = at.run / model.PLAN
    plan = store.read_yaml(path)
    assert isinstance(plan, dict)
    plan["groups"][0].update(works=[EPSILON, BETA])  # run.yaml rewritten to the start's plan, the group folders left as they are
    path.write_text(yaml.safe_dump(plan, sort_keys=False), encoding="utf-8")
    fake = at.fake()
    with pytest.raises(ValueError, match=r"group folders \['g001'\] .* hold other works, another work order"):
        at.start(fake, works=[EPSILON, BETA, GAMMA], group_size=2)
    assert fake.calls == []


def test_a_resume_with_another_worker_supersedes_a_group_whose_worker_call_failed(fresh: Root) -> None:
    """A group stopped at its failed worker call (no worker record) is moved aside whole and prepared again with the new worker."""
    assert list(fresh.start(fresh.fake(lambda _group, _stage, _index: {"exit": 1}), works=[GAMMA], attempts=1).stopped) == ["g001"]
    stale = "candidates: {}\n"  # a worker answer published but not ingested: it came from the old model and goes with the folder
    (fresh.run / "g001" / "worker.answer.yaml").write_text(stale, encoding="utf-8")
    before, plan = {path.name: path.read_bytes() for path in (fresh.run / "g001").iterdir()}, (fresh.run / model.PLAN).read_bytes()
    fake = fresh.fake()
    result = fresh.start(fake, works=[GAMMA], models={**MODELS, "worker": OTHER})
    assert (result.stopped, fake.stages(), fake.calls[0][2][fake.calls[0][2].index("--model") + 1]) == ({}, [("g001", "worker")], OTHER.model)
    aside = fresh.run / ".superseded-g001.1"
    assert ({path.name: path.read_bytes() for path in aside.iterdir()}, review_apply.groups(fresh.run)) == (before, ["g001"])
    assert ((fresh.run / "g001" / "outcome.record.json").is_file(), (fresh.run / model.PLAN).read_bytes()) == (True, plan)  # the first start's plan
    report = result.report.read_text(encoding="utf-8")
    assert "| g001 | claude-other:high | gpt-test-checker:max | claude-test-arbiter:high |" in report
    assert "| .superseded-g001.1 | claude-test-worker:high | gpt-test-checker:max | claude-test-arbiter:high |" in report
    assert [group.group for group in review_apply.apply(fresh.project, fresh.run, fresh.cache).groups] == ["g001"]  # the hidden folder is no group


def test_a_resume_with_another_checker_keeps_the_models_of_a_group_whose_worker_is_recorded(at: Root) -> None:
    for name in (*(f"g001/checker.{suffix}" for suffix in ("answer.yaml", "gated.yaml", "record.json")), *_LATER):
        (at.run / name).unlink()
    fake = at.fake()
    result = at.start(fake, works=[BETA, EPSILON, GAMMA], group_size=2, models={**MODELS, "checker": OTHER})
    argv = fake.calls[0][2]
    assert (result.stopped, fake.stages(), argv[0], argv[argv.index("-m") + 1]) == ({}, [("g001", "checker")], "codex", "gpt-test-checker")
    assert (list(at.run.glob(".superseded-*")), (at.run / "g001" / "outcome.record.json").is_file()) == ([], True)


def test_a_models_yaml_other_than_its_worker_record_binds_refuses_the_start_before_the_call(at: Root) -> None:
    for name in (*(f"g001/checker.{suffix}" for suffix in ("answer.yaml", "gated.yaml", "record.json")), *_LATER):
        (at.run / name).unlink()
    path = at.run / "g001" / "models.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("gpt-test-checker", "gpt-edited"), encoding="utf-8")  # after the worker's record
    fake = at.fake()
    with pytest.raises(ValueError, match=r"models\.yaml is not the file worker\.record\.json binds"):
        at.start(fake, works=[BETA, EPSILON, GAMMA], group_size=2)
    assert fake.calls == []


@pytest.mark.parametrize("dangling", [False, True], ids=["link", "dangling-link"])
def test_a_planned_group_folder_that_is_a_symbolic_link_is_refused_before_anything_moves(fresh: Root, dangling: bool) -> None:  # noqa: FBT001 - parametrised
    assert list(fresh.start(fresh.fake(lambda _group, _stage, _index: {"exit": 1}), works=[GAMMA], attempts=1).stopped) == ["g001"]
    target = (fresh.run / "g001").rename(fresh.path / "g001")  # the stopped group, reached through a link from now on
    (fresh.run / "g001").symlink_to(fresh.path / "gone" if dangling else target)  # a dangling link is no folder `groups` lists
    fake = fresh.fake()
    with pytest.raises(ValueError, match="must name a real directory"):
        fresh.start(fake, works=[GAMMA], models={**MODELS, "worker": OTHER})  # other models: the link would be moved aside
    assert (fake.calls, (fresh.run / "g001").is_symlink(), list(fresh.run.glob(".superseded-*"))) == ([], True, [])


# ---------------------------------------------------------------- failures
def test_a_failed_call_costs_an_attempt_and_the_retry_succeeds(fresh: Root) -> None:
    fake = fresh.fake(lambda _group, _stage, index: {"exit": 1, "claude": {}} if index == 0 else {})  # the failed call reports no usage
    result = fresh.start(fake, works=[GAMMA])
    assert (result.stopped, fake.stages()) == ({}, [("g001", "worker"), ("g001", "worker")])
    failed, counted = (_evidence(fresh, f"g001.worker.call.{n}") for n in (1, 2))
    assert (failed["exit_status"], failed["reason"], counted["exit_status"], counted["reason"]) == (1, "exited with status 1", 0, None)
    assert (fresh.run / "g001" / "outcome.record.json").is_file()
    partial = " (partial: 1 of 2 calls unknown)"
    report = result.report.read_text(encoding="utf-8")
    assert f"| claude-test-worker | 2 | 10{partial} | 5{partial} | 3{partial} | 2{partial} | 0.25{partial} |" in report


def test_a_refused_answer_is_moved_aside_and_retried_with_the_refusal(fresh: Root) -> None:
    invented = yaml.safe_dump({"candidates": {GAMMA: [{"item": "claims.result", "action": "keep", "search": "none"}]}})
    fake = fresh.fake(lambda _group, _stage, index: {"message": invented} if index == 0 else {})
    result = fresh.start(fake, works=[GAMMA])
    assert (result.stopped, fake.stages()) == ({}, [("g001", "worker"), ("g001", "worker")])
    assert (fresh.run / "g001.worker.answer.1.yaml").read_text(encoding="utf-8") == invented
    assert "Your previous answer was refused" not in fake.calls[0][3]
    assert re.search(r"Your previous answer was refused: .*unknown \[\('2019_Gamma_Flow', 'claims.result'\)\]", fake.calls[1][3])
    assert (fresh.run / "g001" / "outcome.record.json").is_file()


def test_a_restart_retries_a_refused_answer_with_the_reason_kept_beside_it(fresh: Root) -> None:
    invented = yaml.safe_dump({"candidates": {GAMMA: [{"item": "claims.result", "action": "keep", "search": "none"}]}})
    first = fresh.start(fresh.fake(lambda _group, _stage, _index: {"message": invented}), works=[GAMMA], attempts=1)
    assert first.stopped["g001"].startswith("worker: refused answer")
    reason = (fresh.run / "g001.worker.answer.1.reason.txt").read_text(encoding="utf-8")
    assert "unknown [('2019_Gamma_Flow', 'claims.result')]" in reason
    fake = fresh.fake()
    assert fresh.start(fake, works=[GAMMA], attempts=1).stopped == {}
    assert f"Your previous answer was refused: {reason}" in fake.calls[0][3]


def test_a_project_that_stops_loading_during_a_call_stops_the_start_and_keeps_the_answer(fresh: Root) -> None:
    def break_project(_group: str, _stage: str, _index: int) -> dict[str, Any]:
        (fresh.project / "project.yaml").write_text("{", encoding="utf-8")  # while the agent works
        return {}

    fake = fresh.fake(break_project)
    with pytest.raises(ValueError, match="project") as stopped:
        fresh.start(fake, works=[GAMMA])
    assert not isinstance(stopped.value, stages.AnswerRefusedError)
    assert (len(fake.calls), (fresh.run / "g001" / "worker.answer.yaml").is_file(), list(fresh.run.glob("g001.worker.answer.*"))) == (1, True, [])


def test_exhausted_attempts_stop_one_group_and_the_other_finishes(fresh: Root) -> None:
    fake = fresh.fake(lambda group, _stage, _index: {"exit": 3} if group == "g001" else {})
    result = fresh.start(fake, works=[GAMMA, EPSILON], group_size=1)
    assert result.stopped == {"g001": "worker: exited with status 3"}
    assert fake.stages().count(("g001", "worker")) == 2
    assert not (fresh.run / "g001" / "worker.answer.yaml").exists()
    assert (fresh.run / "g002" / "outcome.record.json").is_file()
    report = result.report.read_text(encoding="utf-8")
    assert "## Stopped groups\n\n- g001: worker: exited with status 3" in report
    stopped = f"- {GAMMA}: undecided, group g001 stopped: worker: exited with status 3"  # its manifest leaves it out of scope
    assert _pending(report) == [f"- {EPSILON}: unresolved; not identified", stopped]


def _pending(report: str) -> list[str]:
    """Return the lines of a report's section of pending classifications."""
    return report.split("## Classification pending (not accepted, or the work out of scope)\n\n", 1)[1].split("\n\n", 1)[0].splitlines()


@pytest.mark.parametrize("reclassify", [False, True], ids=["checked-left-out", "reclassified"])
def test_a_stopped_group_names_a_work_in_scope_only_when_its_manifest_offers_the_classification(fresh: Root, *, reclassify: bool) -> None:
    """BETA's classification is current: the default run's manifest leaves its item out, a reclassification offers it."""
    result = fresh.start(fresh.fake(lambda _group, _stage, _index: {"exit": 3}), works=[BETA], reclassify=reclassify)
    assert result.stopped == {"g001": "worker: exited with status 3"}
    named = [f"- {BETA}: undecided, group g001 stopped: worker: exited with status 3"] if reclassify else ["none"]
    assert _pending(result.report.read_text(encoding="utf-8")) == named


def test_a_call_beyond_its_time_limit_is_killed_and_fails(fresh: Root) -> None:
    fake = fresh.fake(lambda _group, _stage, _index: {"sleep": 30})
    result = fresh.start(fake, works=[GAMMA], attempts=1, timeout_min=0.01)
    assert result.stopped["g001"].startswith("worker: timed out")
    assert _pid_gone(fresh.path / "fake" / "call-1.json")
    evidence = _evidence(fresh, "g001.worker.call.1")
    assert (evidence["timed_out"], evidence["interrupted"], evidence["exit_status"]) == (True, False, -signal.SIGKILL)  # the reaped status
    assert evidence["tokens"]["input"] is None
    assert not (fresh.run / "g001" / "worker.answer.yaml").exists()


def test_a_codex_call_without_final_message_fails(fresh: Root) -> None:
    fake = fresh.fake(lambda _group, _stage, _index: {"message": None})
    result = fresh.start(fake, works=[GAMMA], attempts=1, models=CODEX_WORKER)
    assert result.stopped == {"g001": "worker: gave no final message"}


def test_a_codex_message_that_cannot_be_read_stops_the_start(fresh: Root) -> None:
    fake = fresh.fake(lambda _group, _stage, _index: {"folder": True})  # a folder where codex writes its final message
    with pytest.raises(IsADirectoryError):
        fresh.start(fake, works=[GAMMA], models=CODEX_WORKER)
    assert (len(fake.calls), _evidence(fresh, "g001.worker.call.1")["interrupted"]) == (1, True)


def test_sigterm_between_a_launch_and_its_registration_still_kills_the_call(fresh: Root) -> None:
    fake, launched = fresh.fake(lambda _group, _stage, _index: {"sleep": 30}), []

    def launcher(argv: Sequence[str], cwd: Path, stdin: IO[bytes] | int, stdout: IO[bytes], stderr: IO[bytes]) -> subprocess.Popen[bytes]:
        launched.append(fake(argv, cwd, stdin, stdout, stderr))
        signal.raise_signal(signal.SIGTERM)  # after the launch, before the runner registers the call
        return launched[-1]

    with pytest.raises(SystemExit) as stopped:
        fresh.start(launcher, works=[GAMMA])
    assert (stopped.value.code, launched[0].poll()) == (128 + signal.SIGTERM, -signal.SIGKILL)
    evidence = _evidence(fresh, "g001.worker.call.1")
    assert (evidence["interrupted"], evidence["timed_out"], evidence["exit_status"]) == (True, False, -signal.SIGKILL)
    assert (fresh.run / "g001.worker.call.1.out").is_file()
    assert not (fresh.run / "g001" / "worker.answer.yaml").exists()


def test_a_launch_that_fails_while_a_sigterm_is_noted_exits_with_the_signal_and_its_error_on_stderr(
    fresh: Root, capsys: pytest.CaptureFixture[str]
) -> None:
    fake, launched = fresh.fake(lambda _group, _stage, _index: {"sleep": 30}), []
    failure = OSError(errno.EIO, "launch failed")

    def launcher(argv: Sequence[str], cwd: Path, stdin: IO[bytes] | int, stdout: IO[bytes], stderr: IO[bytes]) -> subprocess.Popen[bytes]:
        if launched:  # the second launch notes a SIGTERM, then fails before its process exists
            signal.raise_signal(signal.SIGTERM)
            raise failure
        launched.append(fake(argv, cwd, stdin, stdout, stderr))
        return launched[-1]

    with pytest.raises(SystemExit) as stopped:
        fresh.start(launcher, works=[GAMMA, EPSILON], group_size=1)
    assert (stopped.value.code, stopped.value.__cause__, launched[0].poll()) == (128 + signal.SIGTERM, failure, -signal.SIGKILL)
    assert capsys.readouterr().err.count("OSError: [Errno 5] launch failed") == 1
    assert sorted(path.name for path in fresh.run.glob("*.call.*.json")) == ["g001.worker.call.1.json"]  # the registered call only
    evidence = _evidence(fresh, "g001.worker.call.1")
    assert (evidence["interrupted"], evidence["exit_status"]) == (True, -signal.SIGKILL)


def test_a_timed_out_call_stays_registered_until_it_is_killed_and_reaped(fresh: Root, monkeypatch: pytest.MonkeyPatch) -> None:
    killpg, signalled = os.killpg, []

    def terminating(group: int, number: int) -> None:  # SIGTERM reaches the runner as it kills the timed-out call
        if not signalled:
            signalled.append(group)
            signal.raise_signal(signal.SIGTERM)
        killpg(group, number)

    monkeypatch.setattr(os, "killpg", terminating)
    fake = fresh.fake(lambda _group, _stage, _index: {"sleep": 30})
    with pytest.raises(SystemExit):
        fresh.start(fake, works=[GAMMA], timeout_min=0.01)
    assert _pid_gone(fresh.path / "fake" / "call-1.json")
    evidence = _evidence(fresh, "g001.worker.call.1")
    assert (evidence["timed_out"], evidence["interrupted"], evidence["exit_status"]) == (True, True, -signal.SIGKILL)


def test_sigterm_kills_every_running_call_and_records_it_without_answer(fresh: Root, monkeypatch: pytest.MonkeyPatch) -> None:
    specs = [fresh.path / "fake" / f"call-{n}.json" for n in (1, 2)]
    killpg, reported = os.killpg, []

    def reporting(group: int, number: int) -> None:  # the first kill reports an error after it killed its group
        killpg(group, number)
        if not reported:
            reported.append(group)
            raise OSError(errno.EIO, "kill reported an error")

    def terminate() -> None:
        deadline = time.monotonic() + 20
        while not all(Path(f"{spec}.pid").exists() for spec in specs) and time.monotonic() < deadline:
            time.sleep(0.02)
        os.kill(os.getpid(), signal.SIGTERM)

    monkeypatch.setattr(os, "killpg", reporting)
    before = signal.getsignal(signal.SIGTERM)
    fake = fresh.fake(lambda _group, _stage, _index: {"sleep": 30})
    sender = threading.Thread(target=terminate)
    sender.start()
    with pytest.raises(SystemExit) as stopped:
        fresh.start(fake, works=[GAMMA, EPSILON], group_size=1)
    sender.join()
    assert stopped.value.code == 128 + signal.SIGTERM
    assert all(_pid_gone(spec) for spec in specs)
    for group in ("g001", "g002"):
        evidence = _evidence(fresh, f"{group}.worker.call.1")
        assert (evidence["interrupted"], evidence["exit_status"], evidence["reason"]) == (True, -signal.SIGKILL, "interrupted")
        assert (fresh.run / f"{group}.worker.call.1.out").is_file()
    assert not list(fresh.run.glob("*/*.answer.yaml"))
    assert signal.getsignal(signal.SIGTERM) == before


def test_sigterm_noted_while_a_call_evidence_is_written_leaves_one_evidence_per_call(fresh: Root, monkeypatch: pytest.MonkeyPatch) -> None:
    link = os.link

    def terminating(source: Any, target: Any, **options: Any) -> None:  # noqa: ANN401 - os.link's arguments
        link(source, target, **options)
        if Path(target).name == "g001.worker.call.1.json":
            signal.raise_signal(signal.SIGTERM)  # noted by the write, which ends the start right after it published the evidence

    monkeypatch.setattr(os, "link", terminating)
    fake = fresh.fake(lambda group, _stage, _index: {"sleep": 30} if group == "g002" else {})
    with pytest.raises(SystemExit) as stopped:
        fresh.start(fake, works=[GAMMA, EPSILON], group_size=1)
    assert stopped.value.code == 128 + signal.SIGTERM
    assert sorted(path.name for path in fresh.run.glob("*.call.*.json")) == ["g001.worker.call.1.json", "g002.worker.call.1.json"]
    ended, running = (_evidence(fresh, f"{group}.worker.call.1") for group in ("g001", "g002"))
    assert (ended["interrupted"], ended["exit_status"], running["interrupted"], running["exit_status"]) == (False, 0, True, -signal.SIGKILL)


@pytest.mark.parametrize("failure", ["recording", "unhashable-exit", "second-sigterm", "sigterm-then-recording", "sigterm-then-failed-link"])
def test_a_failure_at_the_end_of_a_start_still_kills_reaps_and_records_every_other_call(
    fresh: Root, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    fake, launched = fresh.fake(lambda _group, _stage, _index: {"sleep": 30}), []
    write, killpg, link = common_files.write_new_text, os.killpg, os.link
    first, second = "g001.worker.call.1.json", "g002.worker.call.1.json"
    failed = None if failure == "second-sigterm" else first if failure in {"recording", "unhashable-exit"} else second  # its recording fails
    injected = SystemExit([]) if failure == "unhashable-exit" else OSError(errno.EIO, "recording failed")  # an exit code no set can hold

    def launcher(argv: Sequence[str], cwd: Path, stdin: IO[bytes] | int, stdout: IO[bytes], stderr: IO[bytes]) -> subprocess.Popen[bytes]:
        launched.append(fake(argv, cwd, stdin, stdout, stderr))
        if len(launched) == 2:
            signal.raise_signal(signal.SIGTERM)  # the start ends with both calls registered
        return launched[-1]

    def failing(path: Path, text: str) -> None:  # the recording of one call fails
        if path.name == failed:
            raise injected
        write(path, text)

    def signalling(group: int, number: int) -> None:  # a second SIGTERM while the end of the start kills the first call
        if group == launched[0].pid:
            signal.raise_signal(signal.SIGTERM)
        killpg(group, number)

    def terminating(source: Any, target: Any, **options: Any) -> None:  # noqa: ANN401 - os.link's arguments
        link(source, target, **options)
        if Path(target).name == first:  # a second SIGTERM noted while the first call's evidence is written
            signal.raise_signal(signal.SIGTERM)

    def breaking(source: Any, target: Any, **options: Any) -> None:  # noqa: ANN401 - os.link's arguments
        if Path(target).name == failed:  # the real writer notes a second SIGTERM, then its link fails: SystemExit from the OSError
            signal.raise_signal(signal.SIGTERM)
            raise injected
        link(source, target, **options)

    patches: dict[str, list[tuple[object, str, Callable[..., None]]]] = {
        "recording": [(common_files, "write_new_text", failing)],
        "unhashable-exit": [(common_files, "write_new_text", failing)],
        "second-sigterm": [(os, "killpg", signalling)],
        "sigterm-then-recording": [(os, "link", terminating), (common_files, "write_new_text", failing)],
        "sigterm-then-failed-link": [(os, "link", breaking)],
    }
    for owner, name, patched in patches[failure]:
        monkeypatch.setattr(owner, name, patched)
    with pytest.raises(SystemExit if failure in {"second-sigterm", "sigterm-then-failed-link"} else type(injected)) as stopped:
        fresh.start(launcher, works=[GAMMA, EPSILON], group_size=1)
    assert [process.poll() for process in launched] == [-signal.SIGKILL, -signal.SIGKILL]  # both killed and reaped
    assert {path.name for path in fresh.run.glob("*.call.*.json")} == {first, second} - {failed}
    if failure == "sigterm-then-failed-link":  # an exit chained from a failure is a failure: it takes precedence over the signal's
        assert stopped.value.__cause__ is injected
    elif failure != "second-sigterm":  # the recording failure itself, never a signal's exit or a TypeError
        assert stopped.value is injected


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT], ids=["sigterm", "sigint"])
def test_a_failed_recording_that_ended_the_start_takes_precedence_over_a_signal_noted_while_the_other_calls_are_recorded(
    fresh: Root, monkeypatch: pytest.MonkeyPatch, number: signal.Signals
) -> None:
    fake, launched, failed = fresh.fake(lambda group, _stage, _index: {"sleep": 30} if group == "g002" else {}), [], []
    write, link = common_files.write_new_text, os.link

    def launcher(argv: Sequence[str], cwd: Path, stdin: IO[bytes] | int, stdout: IO[bytes], stderr: IO[bytes]) -> subprocess.Popen[bytes]:
        launched.append(fake(argv, cwd, stdin, stdout, stderr))
        return launched[-1]

    def failing(path: Path, text: str) -> None:  # the first recording of the call that ended fails, in the main loop
        if path.name == "g001.worker.call.1.json" and not failed:
            failed.append(path)
            raise OSError(errno.EIO, "recording failed")
        write(path, text)

    def signalling(source: Any, target: Any, **options: Any) -> None:  # noqa: ANN401 - os.link's arguments
        link(source, target, **options)
        if Path(target).name == "g002.worker.call.1.json":  # noted while the end of the start records the other call
            signal.raise_signal(number)

    monkeypatch.setattr(common_files, "write_new_text", failing)
    monkeypatch.setattr(os, "link", signalling)
    with pytest.raises(OSError, match="recording failed"):
        fresh.start(launcher, works=[GAMMA, EPSILON], group_size=1)
    assert [process.poll() for process in launched] == [0, -signal.SIGKILL]  # the ended call reaped, the other killed and reaped
    assert sorted(path.name for path in fresh.run.glob("*.call.*.json")) == ["g001.worker.call.1.json", "g002.worker.call.1.json"]


def test_an_error_that_leaves_the_end_of_a_start_while_a_signal_is_noted_ends_it_with_that_signal_chained_from_the_error(
    fresh: Root, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake, launched = fresh.fake(lambda _group, _stage, _index: {"sleep": 30}), []
    killpg, failure = os.killpg, RuntimeError("kill failed")  # no OSError, which `_kill` suppresses: it leaves the deferring block

    def launcher(argv: Sequence[str], cwd: Path, stdin: IO[bytes] | int, stdout: IO[bytes], stderr: IO[bytes]) -> subprocess.Popen[bytes]:
        launched.append(fake(argv, cwd, stdin, stdout, stderr))
        signal.raise_signal(signal.SIGTERM)  # the main loop ends with the plain SIGTERM exit, the call registered
        return launched[-1]

    def failing(group: int, number: int) -> None:  # the end of the start kills the call, a SIGINT is noted, then the kill fails
        killpg(group, number)
        signal.raise_signal(signal.SIGINT)
        raise failure

    monkeypatch.setattr(os, "killpg", failing)
    with pytest.raises(SystemExit) as stopped:
        fresh.start(launcher, works=[GAMMA])
    assert (stopped.value.code, stopped.value.__cause__) == (128 + signal.SIGINT, failure)  # a failure: before the SIGTERM exit
    assert capsys.readouterr().err.count("RuntimeError: kill failed") == 1
    assert launched[0].wait() == -signal.SIGKILL


def test_an_unknown_model_id_is_refused_before_anything_runs(fresh: Root) -> None:
    fake = fresh.fake()
    with pytest.raises(ValueError, match="must start with claude- or gpt-"):
        fresh.start(fake, models={**MODELS, "checker": model.ModelConfig(model="llama-3", effort="high")})
    assert (fake.calls, fresh.run.exists()) == ([], False)


def test_a_start_off_the_main_thread_is_refused_before_it_writes(fresh: Root) -> None:
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        error = pool.submit(fresh.start, fresh.fake(), works=[GAMMA]).exception()
    assert isinstance(error, RuntimeError)
    assert not fresh.run.exists()


# ---------------------------------------------------------------- the run lock
def test_a_start_refuses_while_another_process_holds_the_run_lock(fresh: Root) -> None:
    fresh.run.mkdir(parents=True)
    fake = fresh.fake()
    with held(fresh.run / review_apply.RUN_LOCK), pytest.raises(RuntimeError, match=r"\.apply\.lock is held"):
        fresh.start(fake, works=[GAMMA])
    assert (fake.calls, [path.name for path in fresh.run.iterdir()]) == ([], [review_apply.RUN_LOCK])


def test_an_apply_refuses_while_a_start_holds_the_run_lock(fresh: Root, local_mounts: Path) -> None:
    refusals: list[str] = []

    def apply_meanwhile(_group: str, _stage: str, _index: int) -> dict[str, Any]:
        other = subprocess.run(  # noqa: S603 - the test's own interpreter and code
            [sys.executable, "-c", APPLY, str(local_mounts), str(fresh.project), str(fresh.run), str(fresh.cache)],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        refusals.append(other.stderr)
        with pytest.raises(RuntimeError, match="already runs in this process"):
            review_apply.apply(fresh.project, fresh.run, fresh.cache)
        return {}

    assert fresh.start(fresh.fake(apply_meanwhile), works=[GAMMA]).stopped == {}
    assert re.search(r"\.apply\.lock is held", refusals[0])


def test_an_apply_after_the_runner_finished_every_planned_group_applies_them_all(at: Root) -> None:
    report = review_apply.apply(at.project, at.run, at.cache)
    assert [group.group for group in report.groups] == ["g001", "g002"]


# ---------------------------------------------------------------- the metadata pass
@pytest.fixture(scope="module")
def bibliographic(base: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Root, Fake, review_run.RunResult]:
    """Run the metadata pass once: g001 (GAMMA, no PDF, no item) and g002 (EPSILON, not identified: its identity item)."""
    root = Root(shutil.copytree(base, tmp_path_factory.mktemp("bibliographic") / "root"))
    fake = root.fake()
    return root, fake, root.start(fake, works=[GAMMA, EPSILON], group_size=1, items="metadata")


@pytest.fixture
def metadata_run(bibliographic: tuple[Root, Fake, review_run.RunResult], tmp_path: Path) -> Root:
    """Copy the finished metadata run."""
    return Root(shutil.copytree(bibliographic[0].path, tmp_path / "root"))


def test_a_metadata_group_without_items_finishes_without_a_call_and_an_identity_proposal_stays_apart(
    bibliographic: tuple[Root, Fake, review_run.RunResult],
) -> None:
    root, fake, result = bibliographic
    assert (result.stopped, fake.stages()) == ({}, [("g002", "worker"), ("g002", "checker")])  # none for g001
    assert (root.run / "g001" / "worker.answer.yaml").read_text(encoding="utf-8") == "candidates: {}\n"
    assert [entry["work"] for entry in _yaml(result.proposals)["proposals"]] == [EPSILON]
    outcome = model.GroupOutcome.model_validate(store.read_yaml(root.run / "g002" / "outcome.yaml"))
    assert [(entry.work, entry.state, entry.reasons) for entry in outcome.items] == [(EPSILON, "unresolved", ["not identified"])]
    report = result.report.read_text(encoding="utf-8")
    assert f"## Bibliographic versions\n\n- {GAMMA}: unverified; no PDF\n- {EPSILON}: unverified; not identified\n" in report


def test_a_work_identified_after_its_proposal_is_admitted_by_a_fresh_metadata_run(metadata_run: Root) -> None:
    path = metadata_run.project / "works" / f"{EPSILON}.yaml"
    work = _yaml(path)
    work["metadata"] |= {"title": IDENTITY["title"], "identified_from": {"artifact": "openalex", "ref": "W2"}}  # as the identification writes
    store.write_record(path, schema.Work.model_validate(work))
    fresh = metadata_run.path / "runs" / "run-2"
    failing = metadata_run.fake(lambda _group, _stage, _index: {"exit": 1})
    result = review_run.run(
        metadata_run.project, fresh, metadata_run.cache, works=[EPSILON], items="metadata", models=MODELS, launcher=failing, attempts=1
    )
    assert list(result.stopped) == ["g001"]
    found = model.WorkManifest.model_validate(_yaml(fresh / "g001" / "manifest.yaml")[0])
    assert (found.in_scope, [item.id for item in found.items]) == (True, [manifest.BIBLIOGRAPHY])


def test_a_metadata_run_resumes_unchanged_and_refuses_another_pass_or_a_changed_owner(metadata_run: Root) -> None:
    fake = metadata_run.fake()
    assert (metadata_run.start(fake, works=[GAMMA, EPSILON], group_size=1, items="metadata").stopped, fake.calls) == ({}, [])
    with pytest.raises(ValueError, match="or another pass"):
        metadata_run.start(fake, works=[GAMMA, EPSILON], group_size=1)
    _retitle(metadata_run.project, GAMMA)
    with pytest.raises(ValueError, match=f"owners differ.*works/{GAMMA}.yaml"):
        metadata_run.start(fake, works=[GAMMA, EPSILON], group_size=1, items="metadata")
    assert fake.calls == []


def test_an_apply_of_a_metadata_run_takes_its_pass_from_the_plan(metadata_run: Root) -> None:
    report = review_apply.apply(metadata_run.project, metadata_run.run, metadata_run.cache)
    units = [(unit.work, unit.reasons[-1]) for group in report.groups for unit in group.units]
    assert units == [(GAMMA, "version unverified"), (EPSILON, "version unverified"), (EPSILON, "identity proposal; apply writes no record")]


ZETA_READ = {"status": "read", "page": 1, "version": "other", "title": "Zeta scan", "names": [{"family": "Zeta", "given": "Zoe"}]}
ZETA_READ |= {"printed_byline": "Zoe Zeta", "byline": "compatible"}
ZETA_READ |= {"regions": {"title": "centre", "byline": "under the title", "version": "no journal header"}}


def _image_reader(stage: str) -> Callable[[Path], dict[str, Any]]:
    def answer(folder: Path) -> dict[str, Any]:
        works = _yaml(folder / f"{stage}.task.yaml")["works"]
        return {"readings": [{"work": entry["work"], "images": entry["binding"]["images_sha256"], **ZETA_READ} for entry in works]}

    return answer


ANSWERS |= {stage: _image_reader(stage) for stage in stages.IMAGE_STAGES}


@pytest.mark.parametrize("checker", [MODELS["checker"], OTHER], ids=["codex-checker", "claude-checker"])
def test_a_work_without_text_goes_to_two_blind_image_readers_in_the_same_run(
    fresh: Root, monkeypatch: pytest.MonkeyPatch, checker: model.ModelConfig
) -> None:
    monkeypatch.setattr(evidence_ocr, "render_pngs", lambda data, pages: tuple(b"PNG " + data + bytes([page]) for page in range(pages)))
    fake = fresh.fake()
    result = fresh.start(fake, works=[ZETA], group_size=1, items="metadata", models=MODELS | {"checker": checker})
    assert (result.stopped, fake.stages()) == ({}, [("g001", "image_worker"), ("g001", "image_checker")])  # no code stage: ZETA has no item
    folder = fresh.run / "g001"
    images = [str(stages.place(folder, "image_checker") / f"{ZETA}.page{page}.png") for page in (1, 2)]  # the checker's own copies
    (_, _, claude, prompt), (_, _, second, blind) = fake.calls
    assert (claude[: len(CLAUDE)], f"Open each page image with Read: {ZETA}.page1.png, {ZETA}.page2.png." in prompt) == (CLAUDE, True)
    assert "image_worker.answer" not in blind  # the second reader is told nothing of the first answer
    if checker == OTHER:
        assert second[: len(CLAUDE)] == CLAUDE
    else:
        assert second[: second.index("-m")][-4:] == ["-i", images[0], "-i", images[1]]
        assert "are attached in this order" in blind
    outcome = model.GroupOutcome.model_validate(_yaml(folder / "outcome.yaml"))
    assert [(entry.work, entry.state, entry.decided) for entry in outcome.items] == [
        (ZETA, "accepted", {"worker": "claude-test-worker", "checker": checker.model})
    ]
    note = "Image readers of one model family: claude-test-worker, claude-other."
    assert (note in result.report.read_text(encoding="utf-8")) is (checker == OTHER)


def test_two_codex_image_readers_get_the_same_family_note_without_a_no_codex_claim(fresh: Root, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evidence_ocr, "render_pngs", lambda data, pages: tuple(b"PNG " + data + bytes([page]) for page in range(pages)))
    result = fresh.start(fresh.fake(), works=[ZETA], group_size=1, items="metadata", models=CODEX_WORKER)  # two distinct gpt- models
    report = result.report.read_text(encoding="utf-8")
    assert ("Image readers of one model family: gpt-test-worker, gpt-test-checker." in report, "no Codex" in report) == (True, False)


def test_each_image_reader_runs_in_its_own_folder_holding_only_its_task_and_page_images(fresh: Root, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evidence_ocr, "render_pngs", lambda data, pages: tuple(b"PNG " + data + bytes([page]) for page in range(pages)))

    def differ(group: str, stage: str, _index: int) -> dict[str, Any]:  # the checker reads another title, so the third reader reads too
        if stage != "image_checker":
            return {}
        (task,) = (fresh.run / group).rglob(f"{stage}.task.yaml")
        answer = _image_reader(stage)(task.parent)
        answer["readings"][0]["title"] = "Zeta scan, revised"
        return {"message": yaml.safe_dump(answer, sort_keys=False)}

    fake = fresh.fake(differ)
    result = fresh.start(fake, works=[ZETA], group_size=1, items="metadata")
    assert (result.stopped, [stage for _, stage in fake.stages()]) == ({}, list(stages.IMAGE_STAGES))
    folder = fresh.run.resolve() / "g001"
    places = [place for place, _ in fake.places]
    assert (len(set(places)), folder in places, {place.parent for place in places}) == (3, False, {folder})
    for (_, files), stage in zip(fake.places, stages.IMAGE_STAGES, strict=True):  # no other reader's task or answer, no group file
        assert files == sorted([f"{stage}.task.yaml", f"{ZETA}.page1.png", f"{ZETA}.page2.png"])


@pytest.mark.parametrize("tamper", ["link", "extra"])
def test_a_resumed_image_launch_refuses_a_reader_folder_that_is_a_link_or_holds_another_file(
    fresh: Root, monkeypatch: pytest.MonkeyPatch, tamper: str
) -> None:
    monkeypatch.setattr(evidence_ocr, "render_pngs", lambda data, pages: tuple(b"PNG " + data + bytes([page]) for page in range(pages)))
    failing = fresh.fake(lambda _group, stage, _index: {"exit": 1} if stage == "image_checker" else {})
    assert list(fresh.start(failing, works=[ZETA], group_size=1, items="metadata", attempts=1).stopped) == ["g001"]  # its task prepared
    group = fresh.run / "g001"
    own = stages.place(group, "image_checker")
    if tamper == "link":  # the folder moved elsewhere and replaced by a link to it, its task and page images kept
        elsewhere = fresh.path / "elsewhere"
        own.rename(elsewhere)
        own.symlink_to(elsewhere, target_is_directory=True)
    shutil.copy(stages.place(group, "image_worker") / "image_worker.answer.yaml", own)  # the first reader's answer beside the task
    fake = fresh.fake()
    with pytest.raises(ValueError, match="must be a real folder"):
        fresh.start(fake, works=[ZETA], group_size=1, items="metadata")
    assert fake.calls == []


@pytest.mark.parametrize("task", ["unwritten", "linked"])
def test_a_temporary_file_a_kill_left_in_a_reader_folder_is_removed_and_the_resumed_run_completes(
    fresh: Root, monkeypatch: pytest.MonkeyPatch, task: str
) -> None:
    monkeypatch.setattr(evidence_ocr, "render_pngs", lambda data, pages: tuple(b"PNG " + data + bytes([page]) for page in range(pages)))
    failing = fresh.fake(lambda _group, stage, _index: {"exit": 1} if stage == "image_checker" else {})
    assert list(fresh.start(failing, works=[ZETA], group_size=1, items="metadata", attempts=1).stopped) == ["g001"]  # its task prepared
    own = stages.place(fresh.run / "g001", "image_checker")
    prepared, leftover = own / "image_checker.task.yaml", own / "tmpkilled.tmp"
    if task == "unwritten":  # killed while the task was written: part of it in the temporary file, no task
        leftover.write_bytes(prepared.read_bytes()[:10])
        prepared.unlink()
    else:  # killed after the task was linked, before its temporary file was removed: two names of one file
        os.link(prepared, leftover)
    fake = fresh.fake()
    assert (fresh.start(fake, works=[ZETA], group_size=1, items="metadata").stopped, fake.stages()) == ({}, [("g001", "image_checker")])
    assert {path.name for path in own.iterdir()} == {"image_checker.answer.yaml", "image_checker.task.yaml", f"{ZETA}.page1.png", f"{ZETA}.page2.png"}


# ---------------------------------------------------------------- the screening pass
CRITERIA = ["Uses a neural operator", "Conserves a physical quantity"]
ABSTRACTS: dict[str, str | None] = {
    "W1": "We learn a neural operator that conserves mass exactly.",
    "W2": "A survey of turbulence closures without learning.",
    "W3": None,
    "W4": " \n",
    "W5": "",
    "W6": "A neural operator for heat transfer.",  # decided under the current criteria
    "W7": "A neural operator for porous flow.",  # decided under earlier criteria only
    "W8": "A neural operator the owner excluded.",
    "W9": "A neural operator a work holds by its OpenAlex id.",
    "W10": "A neural operator a work holds by its DOI.",
}
SCREEN = manifest.SCREENING
INCLUDE = {"outcome": "include", "reasons": [{"criterion": 0, "text": "It learns an operator", "quote": "neural operator"}]}
EXCLUDE = {"outcome": "exclude", "reasons": [{"criterion": 0, "text": "It learns nothing", "quote": "without learning"}]}
UNSURE = {"outcome": "insufficient_evidence", "reasons": []}
MASS_ONLY = {"outcome": "exclude", "reasons": [{"criterion": 1, "text": "Only mass is named", "quote": "conserves mass exactly"}]}
UNQUOTED = {"outcome": "include", "reasons": [{"criterion": 0, "text": "It learns", "quote": "a learned surrogate"}]}  # in no abstract
VALUES = {"W1": INCLUDE, "W2": EXCLUDE, "W6": INCLUDE, "W7": INCLUDE}


def _discovery(run: str = "s1") -> dict[str, Any]:
    return {"run": run, "route": "seed", "level": 0}


def _decision(criteria: str, run: str = "old-run") -> dict[str, Any]:
    return INCLUDE | {"criteria_sha256": criteria, "run": run, "worker": "w", "checker": "c"}


def _rewrite_candidate(project: Path, key: str, **fields: Any) -> None:  # noqa: ANN401 - candidate fields
    path = project / "candidates" / f"{key}.yaml"
    store.write_record(path, schema.Candidate.model_validate(_yaml(path) | fields))


def _settings(project: Path, criteria: Sequence[str]) -> str:
    """Write the inclusion criteria into `project.yaml` and return their digest."""
    settings = schema.ProjectSettings.model_validate(_yaml(project / "project.yaml") | {"inclusion_criteria": list(criteria)})
    store.write_record(project / "project.yaml", settings)
    return candidates.criteria_sha256(settings)


def _ledger(project: Path, folder: str = "candidates") -> dict[str, bytes]:
    """Return the bytes of every file of a project folder (the candidate ledger by default) by name."""
    return {path.name: path.read_bytes() for path in sorted((project / folder).iterdir())}


def _decisions(project: Path, key: str) -> list[schema.Decision]:
    return schema.Candidate.model_validate(_yaml(project / "candidates" / f"{key}.yaml")).decisions


def _screener(  # noqa: PLR0913 - the root and one answer per stage
    root: Root,
    values: Mapping[str, Any] = VALUES,
    objections: Mapping[str, Any] | None = None,
    reply: str = "keep",
    choice: str = "decline",
    answer: Mapping[str, Any] | None = None,
) -> Callable[[str, str, int], dict[str, Any]]:
    """Return the fake's change answering each screening stage.

    The worker gives the values, the checker ok or an objection with its proposal (None: none), the correction the
    reply (`answer` with a candidate of that value), the arbiter the first option of the side `choice` names, else
    decline.
    """
    objected = objections or {}

    def verdict(position: Mapping[str, Any]) -> dict[str, Any]:
        found = {"work": position["work"], "item": position["item"], "ref": position["ref"], "verdict": "ok", "reason": "holds"}
        if position["work"] not in objected:
            return found
        proposal = objected[position["work"]]
        return (
            found
            | {"verdict": "objection", "reason": "the abstract says otherwise"}
            | ({} if proposal is None else {"proposal": {"item": SCREEN, "action": "correct", "value": proposal}})
        )

    def change(group: str, stage: str, _index: int) -> dict[str, Any]:
        folder = root.run / group
        task = _yaml(folder / f"{stage}.task.yaml")
        if stage == "worker":
            data: dict[str, Any] = {
                "candidates": {entry.key: [{"item": SCREEN, "action": "correct", "value": values[entry.key]}] for entry in _screened(folder)}
            }
        elif stage == "checker":
            data = {"verdicts": [verdict(position) for position in task["positions"]], "completeness": []}
        elif stage == "correction":
            reason = {} if reply == "adopt" else {"reason": "my reading holds"}
            own = {} if answer is None else {"candidate": {"item": SCREEN, "action": "correct", "value": answer}}
            data = {
                "replies": [
                    {"work": entry["work"], "item": entry["item"], "ref": entry["replies"][reply], "reply": reply} | reason | own
                    for entry in task["disputes"]
                ]
            }
        else:
            picked = {
                case["work"]: next((option["ref"] for option in case["options"] if option["role"] == choice), "decline") for case in task["cases"]
            }
            data = {
                "decisions": [
                    {"work": case["work"], "item": case["item"], "choice": picked[case["work"]], "reason": "decided"} for case in task["cases"]
                ]
            }
        return {"message": yaml.safe_dump(data, sort_keys=False)}

    return change


def _screened(folder: Path) -> list[model.ScreeningManifest]:
    return [model.ScreeningManifest.model_validate(entry) for entry in _yaml(folder / "manifest.yaml")]


@pytest.fixture(scope="module")
def screening_base(base: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Write the demo project with inclusion criteria, its candidate ledger and a work holding W9 (by id) and W10 (by DOI) once."""
    root = Path(shutil.copytree(base, tmp_path_factory.mktemp("screening") / "root"))
    project = root / "demo"
    digest = _settings(project, CRITERIA)
    (project / "candidates").mkdir()
    for key, abstract in ABSTRACTS.items():
        decisions = [_decision(digest)] if key == "W6" else [_decision("0" * 64)] if key == "W7" else []
        data = {"id": key, "title": f"Title {key}", "abstract": abstract, "discoveries": [_discovery()], "decisions": decisions}
        store.write_record(
            project / "candidates" / f"{key}.yaml", schema.Candidate.model_validate(data | ({"doi": "10.1/held"} if key == "W10" else {}))
        )
    store.write_record(project / "candidates" / "exclusions.yaml", [schema.CandidateExclusion(candidate="W8", reason="off topic")])
    work = _yaml(project / "works" / f"{GAMMA}.yaml")
    work["metadata"] |= {"openalex_id": "W9", "doi": "https://doi.org/10.1/HELD"}  # another spelling of W10's DOI
    store.write_record(project / "works" / f"{GAMMA}.yaml", schema.Work.model_validate(work))
    return root


@pytest.fixture
def screening(screening_base: Path, tmp_path: Path) -> Root:
    """Copy the screening project without run."""
    return Root(shutil.copytree(screening_base, tmp_path / "root"))


@pytest.fixture(scope="module")
def screened(screening_base: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Root, Fake, review_run.RunResult]:
    """Run the default screening once (W1 include, W2 exclude, W7 include; W3 to W5 await their abstract), no PDF readable."""
    root = Root(shutil.copytree(screening_base, tmp_path_factory.mktemp("screened") / "root"))
    fake = root.fake(_screener(root))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(stages.inputs, "pdf_pages", lambda *_: pytest.fail("the screening pass read a PDF"))
        result = root.start(fake, items="screening")
    return root, fake, result


@pytest.fixture
def screened_at(screened: tuple[Root, Fake, review_run.RunResult], tmp_path: Path) -> Root:
    """Copy the finished default screening run."""
    return Root(shutil.copytree(screened[0].path, tmp_path / "root"))


HELD = {"W8": "excluded by the owner", "W9": "held by a work", "W10": "held by a work"}
SELECTIONS = {  # rescreen: policy, planned groups, awaiting, skipped
    "default": (False, "default", [["W1", "W2", "W7"]], ["W3", "W4", "W5"], {}),
    "all": (True, "all", [["W1", "W2", "W6", "W7"]], ["W3", "W4", "W5"], {}),
    "named": (["W7", "W8", "W1", "W9", "W10", "W3"], "named", [["W7", "W1"]], ["W3"], HELD),
}


@pytest.mark.parametrize(("rescreen", "policy", "planned", "awaiting", "skipped"), list(SELECTIONS.values()), ids=list(SELECTIONS))
def test_a_screening_run_plans_its_selection_once(  # noqa: PLR0913 - the fixture and one selection case
    screening: Root,
    rescreen: Sequence[str] | bool,  # noqa: FBT001 - parametrised
    policy: str,
    planned: list[list[str]],
    awaiting: list[str],
    skipped: dict[str, str],
) -> None:
    fake = screening.fake(lambda _group, _stage, _index: {"exit": 1})
    screening.start(fake, items="screening", rescreen=rescreen, attempts=1)
    plan = model.RunPlan.model_validate(_yaml(screening.run / model.PLAN))
    assert plan.screening is not None
    assert ([group.works for group in plan.groups], list(plan.screening.awaiting), plan.screening.skipped) == (planned, awaiting, skipped)
    assert (plan.screening.policy, list(plan.screening.manifests), fake.stages()) == (policy, planned[0], [("g001", "worker")])
    assert not {"search_run", "search_result_sha256", "support"} & _yaml(screening.run / model.PLAN)["screening"].keys()  # unscoped as before


SCOPED = {  # the hits of search run r1: W2 from two includes, W6 from one, W7 from one by two routes, W1 a query hit
    "W1": [{"route": "query", "question": "Q1", "query": "neural operator", "level": 0}],
    "W2": [{"route": "reference", "parent": "W100", "level": 1}, {"route": "citation", "parent": "W200", "level": 1}],
    "W6": [{"route": "citation", "parent": "W300", "level": 1}],
    "W7": [{"route": "reference", "parent": "W100", "level": 1}, {"route": "citation", "parent": "W100", "level": 1}],
}
SUPPORT = {"W1": 0, "W2": 2, "W6": 1, "W7": 1}  # the distinct parents among each candidate's hits of r1


def _search_run(project: Path, status: Literal["complete", "stopped"] = "complete", result: str | None = None) -> None:
    """Add the hits of search run r1 to the ledger and write its record, its result digest the ledger's unless `result` is given."""
    for key, hits in SCOPED.items():
        _rewrite_candidate(project, key, discoveries=[_discovery(), *({"run": "r1"} | hit for hit in hits)])
    digest = result or search.result_sha256(search.run_discoveries(candidates.load(project), "r1"))
    complete = status == "complete"
    record = schema.SearchRun(
        run="r1",
        plan_sha256="0" * 64,
        settings=schema.SearchSettings(),
        status=status,
        reason=None if complete else "connection reset",
        result_sha256=digest if complete else None,
    )
    path = project / "candidates" / "runs" / "r1" / "run.yaml"
    path.parent.mkdir(parents=True)
    store.write_record(path, record)


def _lost_query_run(project: Path) -> None:
    """Write round r2 after search run r1, without a hit, so its own result holds and so does its chain; then remove r1's folder."""
    _search_run(project)
    runs = project / "candidates" / "runs"
    pin = {"level": 1, "predecessor": "r1", "predecessor_sha256": search.load_run(project, "r1").result_sha256, "screening": "rq1"}
    pin["predecessor_record_sha256"] = hashlib.sha256((runs / "r1" / "run.yaml").read_bytes()).hexdigest()
    pin |= {"includes": {}, "parents": [], "overflow": []}
    pin |= dict.fromkeys(["screening_plan_sha256", "screening_apply_sha256", "criteria_sha256"], "0" * 64)  # only a repeat of r2 checks them
    snowball, settings = schema.SnowballRound.model_validate(pin), schema.SearchSettings()
    record = schema.SearchRun(run="r2", snowball=snowball, settings=settings, status="complete", result_sha256=search.result_sha256([]))
    (runs / "r2").mkdir()
    store.write_record(runs / "r2" / "run.yaml", record)
    assert len(search.check_chain(project, record, candidates.load(project))) == 2  # the chain holds until r1's folder goes
    shutil.rmtree(runs / "r1")


@pytest.mark.parametrize(("rescreen", "planned"), [(False, ["W2", "W7", "W1"]), (True, ["W2", "W6", "W7", "W1"])], ids=["default", "all"])
def test_a_screening_scoped_to_a_search_run_plans_its_hits_alone_by_support(
    screening: Root,
    rescreen: bool,  # noqa: FBT001 - parametrised
    planned: list[str],
) -> None:
    _search_run(screening.project)
    fake = screening.fake(lambda _group, _stage, _index: {"exit": 1})
    result = screening.start(fake, items="screening", rescreen=rescreen, search_run="r1", attempts=1)
    plan = model.RunPlan.model_validate(_yaml(screening.run / model.PLAN))
    assert plan.screening is not None
    assert ([group.works for group in plan.groups], plan.screening.search_run, plan.screening.awaiting) == ([planned], "r1", {})
    pinned = _yaml(screening.run / model.PLAN)["screening"]  # the mapping a round reads (`sources_search`)
    scope = (pinned["search_result_sha256"], pinned["support"])
    assert scope == (search.load_run(screening.project, "r1").result_sha256, {key: SUPPORT[key] for key in planned})
    assert "- W2 (support 2): undecided, group g001 stopped" in result.report.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("change", "search_run", "message"),
    [
        pytest.param(lambda _project: None, "r9", "has no search run r9", id="unknown-run"),
        pytest.param(lambda project: _search_run(project, status="stopped"), "r1", "search run r1 of .* is stopped", id="stopped-run"),
        pytest.param(lambda project: _search_run(project, result="9" * 64), "r1", "do not give its result digest", id="chain-broken"),
        pytest.param(_lost_query_run, "r2", "run r2 pins predecessor run r1 by its record and result digest", id="query-run-lost"),
    ],
)
def test_a_screening_scoped_to_no_complete_search_run_whose_chain_holds_is_refused_before_the_plan(
    screening: Root, change: Callable[[Path], object], search_run: str, message: str
) -> None:
    change(screening.project)
    fake = screening.fake()
    with pytest.raises(ValueError, match=message):
        screening.start(fake, items="screening", search_run=search_run)
    assert (fake.calls, screening.run.exists()) == ([], False)


@pytest.mark.parametrize("other", [None, "r2"], ids=["missing", "another"])
def test_a_scoped_screening_resume_with_another_or_no_search_run_is_refused(screening: Root, other: str | None) -> None:
    _search_run(screening.project)
    screening.start(screening.fake(lambda _group, _stage, _index: {"exit": 1}), items="screening", search_run="r1", attempts=1)
    fake = screening.fake()
    with pytest.raises(ValueError, match="selection or search run than this start"):
        screening.start(fake, items="screening", search_run=other)
    assert fake.calls == []


def test_a_resumed_scoped_screening_reports_the_support_its_plan_pinned(screening: Root) -> None:
    _search_run(screening.project)
    failing = screening.fake(lambda _group, _stage, _index: {"exit": 1})
    screening.start(failing, items="screening", search_run="r1", attempts=1)
    hits = [*SCOPED["W2"], {"route": "citation", "parent": "W400", "level": 1}]  # a third include cites W2 after the plan: live support 3
    _rewrite_candidate(screening.project, "W2", discoveries=[_discovery(), *({"run": "r1"} | hit for hit in hits)])
    result = screening.start(failing, items="screening", search_run="r1", attempts=1)
    assert "- W2 (support 2): undecided, group g001 stopped" in result.report.read_text(encoding="utf-8")


def test_a_screening_run_takes_groups_of_ten_by_default(screening: Root) -> None:
    for number in range(11, 19):  # eight more units beside W1, W2 and W7
        data = {"id": f"W{number}", "title": f"Title W{number}", "abstract": "A neural operator.", "discoveries": [_discovery()]}
        store.write_record(screening.project / "candidates" / f"W{number}.yaml", schema.Candidate.model_validate(data))
    fake = screening.fake(lambda _group, _stage, _index: {"exit": 1})
    screening.start(fake, items="screening", attempts=1)
    plan = model.RunPlan.model_validate(_yaml(screening.run / model.PLAN))
    assert (plan.group_size, [len(group.works) for group in plan.groups]) == (10, [10, 1])
    assert fake.stages() == [("g001", "worker"), ("g002", "worker")]  # a group of ten is prepared and called


@pytest.mark.parametrize(("items", "size", "bound"), [("screening", 21, 20), ("metadata", 5, 4)])
def test_a_group_size_beyond_the_maximum_of_its_pass_is_refused(screening: Root, items: model.ItemMode, size: int, bound: int) -> None:
    fake = screening.fake()
    with pytest.raises(ValueError, match=f"group size 1 to {bound},"):
        screening.start(fake, items=items, group_size=size)
    assert (fake.calls, screening.run.exists()) == ([], False)


@pytest.mark.parametrize(
    ("given", "message"),
    [
        pytest.param({"rescreen": ["W1", "W99"]}, r"unknown \['W99'\]", id="unknown-name"),
        pytest.param({"rescreen": ["W1"], "search_run": "r1"}, "never the named candidates of --rescreen", id="search-run-with-names"),
        pytest.param({"rescreen": ["W1", "W1"]}, "distinct candidates", id="repeated-name"),
        pytest.param({"rescreen": []}, "distinct candidates", id="no-name"),
        pytest.param({"works": [GAMMA]}, "never works", id="works"),
        pytest.param({"items": "statements", "rescreen": True}, "only it selects candidates", id="rescreen-without-screening"),
        pytest.param({"criteria": []}, "no inclusion criterion", id="no-criteria"),
    ],
)
def test_a_screening_start_with_an_invalid_selection_is_refused_before_anything_is_written(
    screening: Root, given: dict[str, Any], message: str
) -> None:
    if "criteria" in given:
        _settings(screening.project, given.pop("criteria"))
    fake = screening.fake()
    with pytest.raises(ValueError, match=message):
        screening.start(fake, **({"items": "screening"} | given))
    assert (fake.calls, screening.run.exists()) == ([], False)


def test_a_screening_run_folder_inside_another_project_is_refused_before_anything_is_created(screening: Root) -> None:
    other = shutil.copytree(screening.project, screening.path / "other")  # another project, whose lock the run does not hold
    before, fake = sorted(other.rglob("*")), screening.fake()
    with pytest.raises(common_locks.LockError, match="inside the project folder"):
        review_run.run(screening.project, other / "reports" / "screen", screening.cache, launcher=fake, models=MODELS, items="screening")
    assert (fake.calls, sorted(other.rglob("*"))) == ([], before)


def test_a_screening_run_without_unit_reports_resumes_and_applies_without_a_call(screening: Root) -> None:
    before = _ledger(screening.project)
    fake = screening.fake()
    result = screening.start(fake, items="screening", rescreen=["W3", "W8"])
    report = result.report.read_text(encoding="utf-8")
    assert (fake.calls, result.stopped, review_apply.groups(screening.run)) == ([], {}, [])
    assert "## Awaiting an abstract (no unit, no call)\n\n- W3: Title W3\n" in report
    assert "## Named candidates skipped\n\n- W8: excluded by the owner\n" in report
    assert (screening.start(fake, items="screening", rescreen=["W3", "W8"]).stopped, fake.calls) == ({}, [])
    applied = review_apply.apply(screening.project, screening.run, screening.cache)
    assert (applied.groups, applied.replaced, _ledger(screening.project)) == ([], [], before)


def test_a_screening_run_shows_both_roles_the_frozen_abstract_and_writes_the_ledger_only_at_apply(
    screened: tuple[Root, Fake, review_run.RunResult], tmp_path: Path
) -> None:
    root, fake, result = screened
    assert (result.stopped, fake.stages()) == ({}, [("g001", "worker"), ("g001", "checker")])
    folder = root.run / "g001"
    tasks = [_yaml(folder / f"{stage}.task.yaml") for stage in ("worker", "checker")]
    for task in tasks:
        assert task["instructions"][-2:] == [f"Inclusion criterion {index}: {text}" for index, text in enumerate(CRITERIA)]
        assert [(entry["key"], entry["abstract"]) for entry in task["manifests"]] == [(key, ABSTRACTS[key]) for key in ("W1", "W2", "W7")]
        assert (task["pages"], task["vocabulary"], task["targets"]) == ({}, None, [])
    outcome = model.GroupOutcome.model_validate(_yaml(folder / "outcome.yaml"))
    assert [(entry.work, entry.state, entry.owner_kind, entry.binding) for entry in outcome.items] == [
        (key, "accepted", "candidate", None) for key in ("W1", "W2", "W7")
    ]
    report = result.report.read_text(encoding="utf-8")
    assert "- W2: accepted exclude; criterion 0: It learns nothing\n" in report
    assert "## Awaiting an abstract (no unit, no call)\n\n- W3: Title W3\n- W4: Title W4\n- W5: Title W5\n" in report
    assert "| claude-test-worker | 1 |" in report  # usage figures per model
    assert all(not _decisions(root.project, key) for key in ("W1", "W2"))  # nothing written before the apply
    at = Root(shutil.copytree(root.path, tmp_path / "root"))
    digest = candidates.criteria_sha256(store.load_project(at.project).settings)
    applied = review_apply.apply(at.project, at.run, at.cache)
    assert applied.replaced == ["candidates/W1.yaml", "candidates/W2.yaml", "candidates/W7.yaml"]
    expected = {"criteria_sha256": digest, "run": "run-1", "worker": "claude-test-worker", "checker": "gpt-test-checker", "arbiter": None}
    assert _decisions(at.project, "W2") == [schema.Decision.model_validate(EXCLUDE | expected)]
    assert [entry.criteria_sha256 for entry in _decisions(at.project, "W7")] == ["0" * 64, digest]  # appended as history
    first = applied.groups[0].units[0]
    assert (first.work, first.reasons) == ("W1", ["outcome include"])
    decided = Path(shutil.copytree(root.project, tmp_path / "decided"))  # the project before the apply, decided by the ledger's writer
    candidates.decide(decided, candidates.load(decided), "W7", _decisions(at.project, "W7")[-1])
    assert (decided / "candidates" / "W7.yaml").read_bytes() == (at.project / "candidates" / "W7.yaml").read_bytes()


ARBITER = "claude-test-arbiter"
EVERY_STAGE = ["worker", "checker", "correction", "arbiter"]
ANSWERED = {"outcome": "exclude", "reasons": [{"criterion": 1, "text": "Mass alone is conserved", "quote": "conserves mass"}]}


@pytest.mark.parametrize(
    ("reply", "answer", "choice", "stages_run", "decided"),
    [
        pytest.param("adopt", None, "decline", EVERY_STAGE[:3], ("exclude", "conserves mass exactly", None), id="correction-adopts"),
        pytest.param("keep", None, "checker", EVERY_STAGE, ("exclude", "conserves mass exactly", ARBITER), id="arbiter-chooses"),
        pytest.param("answer", ANSWERED, "worker", EVERY_STAGE, ("exclude", "conserves mass", ARBITER), id="fresh-answer-gated-and-chosen"),
        pytest.param("answer", UNQUOTED, "worker", EVERY_STAGE, ("include", "neural operator", ARBITER), id="fresh-answer-refused-by-the-gate"),
    ],
)
def test_a_checker_proposal_is_accepted_by_the_correction_or_the_arbiter_with_its_provenance(  # noqa: PLR0913 - the fixture and one case
    screening: Root, reply: str, answer: dict[str, Any] | None, choice: str, stages_run: list[str], decided: tuple[str, str, str | None]
) -> None:
    fake = screening.fake(_screener(screening, objections={"W1": MASS_ONLY}, reply=reply, choice=choice, answer=answer))
    result = screening.start(fake, items="screening", rescreen=["W1"])
    assert (result.stopped, fake.stages()) == ({}, [("g001", stage) for stage in stages_run])
    review_apply.apply(screening.project, screening.run, screening.cache)
    [decision] = _decisions(screening.project, "W1")  # a refused answer is no option: the arbiter's worker side is the first position
    assert (decision.outcome, decision.reasons[0].quote, decision.arbiter) == decided


def test_unresolved_declined_and_refused_units_stay_visible_and_write_nothing(screening: Root) -> None:
    values = {"W1": UNSURE, "W2": UNQUOTED, "W7": INCLUDE, "W6": INCLUDE}  # W2's quote stands in no abstract: the gate refuses it
    objections = {"W2": None, "W7": None, "W6": UNSURE}  # the arbiter chooses the checker's insufficient_evidence for W6
    fake = screening.fake(_screener(screening, values=values, objections=objections, choice="checker"))
    result = screening.start(fake, items="screening", rescreen=["W1", "W2", "W7", "W6"])
    assert (result.stopped, fake.stages()) == ({}, [("g001", stage) for stage in EVERY_STAGE])
    outcome = model.GroupOutcome.model_validate(_yaml(screening.run / "g001" / "outcome.yaml"))
    assert [(entry.work, entry.state, "arbiter" in entry.decided) for entry in outcome.items] == [
        ("W1", "unresolved", False),
        ("W2", "refused", False),
        ("W7", "declined", True),
        ("W6", "unresolved", True),
    ]
    assert "- W1: unresolved insufficient_evidence\n" in result.report.read_text(encoding="utf-8")
    before = _ledger(screening.project)
    applied = review_apply.apply(screening.project, screening.run, screening.cache)
    assert (applied.replaced, _ledger(screening.project)) == ([], before)
    assert [applied.groups[0].units[index].reasons[0] for index in (0, 3)] == ["outcome insufficient_evidence"] * 2


def _stray(root: Root) -> Callable[[str, str, int], dict[str, Any]]:
    """Return the screener whose worker answer adds an empty list under a key of no candidate of the group."""
    change = _screener(root)

    def stray(group: str, stage: str, index: int) -> dict[str, Any]:
        found = change(group, stage, index)
        if stage == "worker":
            data = yaml.safe_load(found["message"])
            data["candidates"]["W999"] = []
            found["message"] = yaml.safe_dump(data, sort_keys=False)
        return found

    return stray


@pytest.mark.parametrize(
    ("change", "message"),
    [
        pytest.param(lambda root: _screener(root, values={"W2": UNQUOTED}), "ok needs a gated position", id="checker-ok-for-a-refused-position"),
        pytest.param(_stray, r"keys \['W999'\] name no candidate of the group", id="worker-key-of-no-candidate"),
    ],
)
def test_a_screening_answer_outside_its_units_is_refused(
    screening: Root, change: Callable[[Root], Callable[[str, str, int], dict[str, Any]]], message: str
) -> None:
    fake = screening.fake(change(screening))
    result = screening.start(fake, items="screening", rescreen=["W2"], attempts=1)
    assert re.search(message, result.stopped["g001"]), result.stopped


def test_a_stopped_screening_group_refuses_the_apply_of_the_others(screening: Root) -> None:
    change = _screener(screening)
    fake = screening.fake(lambda group, stage, index: {"exit": 1} if group == "g002" else change(group, stage, index))
    result = screening.start(fake, items="screening", rescreen=["W1", "W2"], group_size=1, attempts=1)
    assert list(result.stopped) == ["g002"]
    assert "- W2: undecided, group g002 stopped: worker: exited with status 1\n" in result.report.read_text(encoding="utf-8")
    before = _ledger(screening.project)
    with pytest.raises(ValueError, match="a file of the chain is missing"):
        review_apply.apply(screening.project, screening.run, screening.cache)
    assert _ledger(screening.project) == before


_CHECKED = ("checker.answer.yaml", "checker.gated.yaml", "checker.record.json", "outcome.yaml", "outcome.record.json")


def test_a_screening_resume_keeps_its_selection_and_an_unrelated_discovery_refuses_nothing(screened_at: Root) -> None:
    plan = (screened_at.run / model.PLAN).read_bytes()
    shutil.rmtree(screened_at.run / "g001")  # interrupted before the group was prepared
    _rewrite_candidate(screened_at.project, "W1", discoveries=[_discovery(), _discovery("s2")])  # a later search hit
    store.write_record(
        screened_at.project / "candidates" / "W11.yaml",
        schema.Candidate.model_validate(
            {"id": "W11", "title": "New", "abstract": "A neural operator found later.", "discoveries": [_discovery("s2")]}
        ),
    )
    fake = screened_at.fake(_screener(screened_at))
    assert screened_at.start(fake, items="screening").stopped == {}
    assert (fake.stages(), (screened_at.run / model.PLAN).read_bytes()) == ([("g001", "worker"), ("g001", "checker")], plan)
    for name in _CHECKED:  # interrupted after the worker: only the checker runs again
        (screened_at.run / "g001" / name).unlink()
    again = screened_at.fake(_screener(screened_at))
    assert (screened_at.start(again, items="screening").stopped, again.stages()) == ({}, [("g001", "checker")])


@pytest.mark.parametrize(
    ("change", "given", "message"),
    [
        pytest.param(lambda project: _rewrite_candidate(project, "W2", abstract="A survey."), {}, "changed their title, abstract", id="abstract"),
        pytest.param(lambda project: _rewrite_candidate(project, "W2", title="Retitled"), {}, "changed their title, abstract", id="title"),
        pytest.param(lambda project: _settings(project, CRITERIA[:1]), {}, "changed their title, abstract or criteria", id="criteria"),
        pytest.param(lambda _project: None, {"rescreen": True}, "another project, group size, selection or search run", id="selection"),
    ],
)
def test_a_screening_resume_with_changed_input_or_selection_is_refused_before_a_launch(
    screened_at: Root, change: Callable[[Path], object], given: dict[str, Any], message: str
) -> None:
    for name in _CHECKED:
        (screened_at.run / "g001" / name).unlink()
    change(screened_at.project)
    fake = screened_at.fake(_screener(screened_at))
    with pytest.raises(ValueError, match=message):
        screened_at.start(fake, items="screening", **given)
    assert fake.calls == []


def test_a_screening_task_edited_before_its_call_is_refused_before_the_launch(screened_at: Root) -> None:
    for name in _CHECKED:  # interrupted after the checker's task was prepared
        (screened_at.run / "g001" / name).unlink()
    task = screened_at.run / "g001" / "checker.task.yaml"
    criterion = f"Inclusion criterion 1: {CRITERIA[1]}"
    task.write_text(task.read_text(encoding="utf-8").replace(criterion, "Inclusion criterion 1: Names any physics"), encoding="utf-8")
    fake = screened_at.fake(_screener(screened_at))
    with pytest.raises(ValueError, match=r"checker\.task\.yaml differs from its replay"):
        screened_at.start(fake, items="screening")
    assert fake.calls == []


def test_an_abstract_changed_after_the_worker_ingest_launches_no_checker(screening: Root, monkeypatch: pytest.MonkeyPatch) -> None:
    prepare = review_run._PREPARE["checker"]

    def prepared(project: Path, run: Path, group: str, cache: Path) -> Path | None:
        task = prepare(project, run, group, cache)
        _rewrite_candidate(screening.project, "W1", abstract="A neural operator, changed once its checker task was prepared.")
        return task

    monkeypatch.setattr(review_run, "_PREPARE", {**review_run._PREPARE, "checker": prepared})
    fake = screening.fake(_screener(screening))
    with pytest.raises(ValueError, match="changed their title, abstract or criteria"):
        screening.start(fake, items="screening", rescreen=["W1"])
    assert fake.stages() == [("g001", "worker")]


def _hold(project: Path, key: str = "W2") -> None:
    work = _yaml(project / "works" / f"{GAMMA}.yaml")
    work["metadata"] |= {"openalex_id": key}
    store.write_record(project / "works" / f"{GAMMA}.yaml", schema.Work.model_validate(work))


@pytest.mark.parametrize(
    "change", [lambda project: _hold(project, "W3"), lambda project: (project / "candidates" / "W3.yaml").unlink()], ids=["held", "removed"]
)
def test_a_screening_resume_drives_its_frozen_plan_without_a_live_selection(screening: Root, change: Callable[[Path], object]) -> None:
    failing = screening.fake(lambda _group, _stage, _index: {"exit": 1})
    screening.start(failing, items="screening", rescreen=["W1", "W3"], attempts=1)  # W3 awaits its abstract
    change(screening.project)
    fake = screening.fake(_screener(screening))
    result = screening.start(fake, items="screening", rescreen=["W1", "W3"])
    assert (result.stopped, fake.stages()) == ({}, [("g001", "worker"), ("g001", "checker")])
    assert "## Awaiting an abstract (no unit, no call)\n\n- W3: Title W3\n" in result.report.read_text(encoding="utf-8")


def test_a_screening_group_reads_only_its_own_candidate_files(screening: Root) -> None:
    failing = screening.fake(lambda _group, _stage, _index: {"exit": 1})
    screening.start(failing, items="screening", rescreen=["W1"], attempts=1)
    (screening.project / "candidates" / "W11.yaml").write_text("id: [unclosed", encoding="utf-8")  # no group's candidate
    fake = screening.fake(_screener(screening))
    assert (screening.start(fake, items="screening", rescreen=["W1"]).stopped, fake.stages()) == ({}, [("g001", "worker"), ("g001", "checker")])


def _exclude(project: Path) -> None:
    store.write_record(
        project / "candidates" / "exclusions.yaml",
        [schema.CandidateExclusion(candidate="W8", reason="off topic"), schema.CandidateExclusion(candidate="W2", reason="later")],
    )


def _decided(run: str, criteria: str | None = None) -> Callable[[Path], None]:
    def change(project: Path) -> None:
        digest = criteria or candidates.criteria_sha256(store.load_project(project).settings)
        _rewrite_candidate(project, "W2", decisions=[_decision(digest, run)])

    return change


@pytest.mark.parametrize(
    ("change", "message"),
    [
        pytest.param(lambda project: (project / "candidates" / "W2.yaml").unlink(), "candidates/W2.yaml: no candidate file", id="missing"),
        pytest.param(lambda project: _rewrite_candidate(project, "W2", abstract="A survey."), "differs from the manifests", id="abstract"),
        pytest.param(lambda project: _settings(project, CRITERIA[:1]), "differs from the manifests", id="criteria"),
        pytest.param(_exclude, "W2: excluded by the owner since", id="owner-exclusion"),
        pytest.param(_hold, "W2: held by a work since", id="held-by-a-work"),
        pytest.param(_decided("run-1", "0" * 64), "W2: holds a decision of run run-1", id="same-run-decision"),
        pytest.param(_decided("other-run"), "W2: decided under the current criteria since", id="later-current-decision"),
    ],
)
def test_a_screening_apply_whose_planned_candidate_changed_is_refused_whole(
    screened_at: Root, change: Callable[[Path], object], message: str
) -> None:
    change(screened_at.project)
    before = (_ledger(screened_at.project), _ledger(screened_at.project, "works"))
    with pytest.raises(ValueError, match=message):
        review_apply.apply(screened_at.project, screened_at.run, screened_at.cache)
    assert (_ledger(screened_at.project), _ledger(screened_at.project, "works")) == before  # W1 and W7 untouched too
    assert (list(screened_at.project.glob(f"{common_locks.PENDING}*")), (screened_at.run / "apply.journal.json").exists()) == ([], False)


@pytest.mark.parametrize("pinned", [{"criteria_sha256": "1" * 64}, {"policy": "all"}], ids=["criteria-digest", "policy-default-to-all"])
def test_a_screening_plan_edited_after_its_stages_were_recorded_refuses_the_apply(screened_at: Root, pinned: dict[str, str]) -> None:
    path = screened_at.run / model.PLAN
    plan = model.RunPlan.model_validate(_yaml(path))
    assert plan.screening is not None
    store.write_record(path, plan.model_copy(update={"screening": plan.screening.model_copy(update=pinned)}))
    before = _ledger(screened_at.project)
    with pytest.raises(ValueError, match="plan differ from the current state"):
        review_apply.apply(screened_at.project, screened_at.run, screened_at.cache)
    assert (_ledger(screened_at.project), list(screened_at.project.glob(f"{common_locks.PENDING}*"))) == (before, [])


def test_a_screening_apply_without_a_group_refuses_changed_criteria(screening: Root) -> None:
    screening.start(screening.fake(), items="screening", rescreen=["W3", "W8"])
    _settings(screening.project, CRITERIA[:1])
    before = _ledger(screening.project)
    with pytest.raises(ValueError, match="the plan pins criteria"):
        review_apply.apply(screening.project, screening.run, screening.cache)
    assert _ledger(screening.project) == before


def _crash_screening(root: Root, replaced: int) -> None:
    """Run the apply with a failure injected at the candidate replacement after `replaced` replacements."""
    replace, done = common_files.replace_text, []

    def failing(path: Path, text: str, **options: str | None) -> None:
        if path.parent.parent == root.project.resolve():
            if len(done) == replaced:
                msg = "injected crash"
                raise OSError(msg)
            done.append(path)
        replace(path, text, **options)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(common_files, "replace_text", failing)
        with pytest.raises(OSError, match="injected crash"):
            review_apply.apply(root.project, root.run, root.cache)


def _strand(root: Root) -> None:
    """Run the apply killed between the first candidate's temporary file and its rename; the ledger then does not load."""
    replace = os.replace

    def killed(source: str, target: str | Path) -> None:
        if Path(target).parent.parent == root.project.resolve():
            msg = "injected crash"
            raise OSError(msg)
        replace(source, target)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "replace", killed)
        patch.setattr(Path, "unlink", lambda *_, **__: None)  # a killed process removes nothing
        with pytest.raises(OSError, match="injected crash"):
            review_apply.apply(root.project, root.run, root.cache)
    assert [path.name for path in (root.project / "candidates").glob(review_apply.TEMPORARY.format("*"))]  # the temporary file stays
    with pytest.raises(ValueError, match="not a ledger entry"):
        candidates.load(root.project)


@pytest.mark.parametrize(
    ("crash", "first"),
    [
        pytest.param(lambda root: _crash_screening(root, 0), [0, 0, 1], id="after-the-marker"),
        pytest.param(lambda root: _crash_screening(root, 1), [1, 0, 1], id="between-replacements"),
        pytest.param(_strand, [0, 0, 1], id="between-a-temporary-file-and-its-rename"),
    ],
)
def test_a_crashed_screening_apply_is_recovered_from_its_journal_to_one_decision_per_candidate(
    screened_at: Root, monkeypatch: pytest.MonkeyPatch, crash: Callable[[Root], None], first: list[int]
) -> None:
    crash(screened_at)
    assert [len(_decisions(screened_at.project, key)) for key in ("W1", "W2", "W7")] == first
    monkeypatch.setattr(candidates, "appended", lambda *_: pytest.fail("recover composed again"))
    review_apply.recover(screened_at.project, screened_at.run)
    ledger = candidates.load(screened_at.project)  # no temporary file left in the ledger folder
    assert [len(ledger.candidates[key].decisions) for key in ("W1", "W2", "W7")] == [1, 1, 2]
    assert not list(screened_at.project.glob(f"{common_locks.PENDING}*"))


def _forge_screening(root: Root, change: Callable[[dict[str, Any]], object]) -> None:
    path = root.run / review_apply.JOURNAL
    journal = json.loads(path.read_text(encoding="utf-8"))
    change(journal)
    path.write_text(json.dumps(journal), encoding="utf-8")
    marker = {"journal": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (root.project / f"{common_locks.PENDING}run-1").write_text(json.dumps(marker), encoding="utf-8")


def _other_id(root: Root) -> None:
    data = (root.run / "apply" / "candidates" / "W1.yaml.new").read_bytes()  # a valid candidate of another id, staged for W2
    (root.run / "apply" / "candidates" / "W2.yaml.new").write_bytes(data)
    _forge_screening(root, lambda journal: journal["files"][1].update(new=hashlib.sha256(data).hexdigest()))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        pytest.param(
            lambda root: _forge_screening(root, lambda journal: journal["files"][0].update(path="candidates/exclusions.yaml")),
            "no record file",
            id="exclusions",
        ),
        pytest.param(
            lambda root: _forge_screening(root, lambda journal: journal["files"][0].update(path=f"works/{GAMMA}.yaml")), "no record file", id="a-work"
        ),
        pytest.param(_other_id, "does not load as the record of candidates/W2.yaml: another key", id="payload-of-another-id"),
    ],
)
def test_recover_refuses_a_screening_journal_target_or_payload_outside_the_candidate_files(
    screened_at: Root, change: Callable[[Root], object], message: str
) -> None:
    _crash_screening(screened_at, 0)
    before = _ledger(screened_at.project)
    change(screened_at)
    with pytest.raises(ValueError, match=message):
        review_apply.recover(screened_at.project, screened_at.run)
    assert _ledger(screened_at.project) == before


# ---------------------------------------------------------------- the script
def test_the_script_parses_its_three_subcommands_and_delegates(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
    report = tmp_path / "report.md"

    def record(name: str, result: object) -> Callable[..., object]:
        def called(*args: Any, **kwargs: Any) -> object:  # noqa: ANN401 - recorded as given
            seen.append((name, args, kwargs))
            return result

        return called

    monkeypatch.setattr(review_run, "run", record("run", review_run.RunResult(report=report, proposals=tmp_path / "p.yaml", stopped={})))
    monkeypatch.setattr(review_apply, "apply", record("apply", None))
    monkeypatch.setattr(review_apply, "recover", record("recover", None))
    places = ["--project", "P", "--run", "R"]
    assert cli.main(["review", "run", *places, "--cache", "C", "--works", "a", "b", "--group-size", "3", "--checker", "gpt-x:low"]) == 0
    assert cli.main(["review", "apply", *places, "--cache", "C"]) == 0
    assert cli.main(["review", "recover", *places]) == 0
    assert cli.main(["review", "run", *places, "--cache", "C", "--items", "metadata"]) == 0
    assert cli.main(["review", "run", *places, "--cache", "C", "--items", "screening", "--rescreen", "W2", "W1"]) == 0
    assert cli.main(["review", "run", *places, "--cache", "C", "--items", "screening", "--rescreen-all", "--search-run", "q1"]) == 0
    assert cli.main(["review", "run", *places, "--cache", "C", "--items", "statements", "--reclassify"]) == 0
    with pytest.raises(SystemExit):  # the two selections exclude each other
        cli.main(["review", "run", *places, "--cache", "C", "--items", "screening", "--rescreen-all", "--rescreen", "W1"])
    paths = (Path("P"), Path("R"), Path("C"))
    models = {**review_run.DEFAULT_MODELS, "checker": model.ModelConfig(model="gpt-x", effort="low")}
    options = {"works": ["a", "b"], "group_size": 3, "parallel": 2, "attempts": 2, "timeout_min": 60, "models": models, "items": "statements"}
    options |= {"rescreen": False, "search_run": None, "reclassify": False}
    metadata = options | {"works": None, "group_size": None, "models": review_run.DEFAULT_MODELS, "items": "metadata"}  # the pass's default
    named = metadata | {"items": "screening", "rescreen": ["W2", "W1"]}
    every = metadata | {"items": "screening", "rescreen": True, "search_run": "q1"}
    calls = [("run", paths, options), ("apply", paths, {}), ("recover", paths[:2], {}), ("run", paths, metadata)]
    again = metadata | {"items": "statements", "reclassify": True}
    assert seen == [*calls, ("run", paths, named), ("run", paths, every), ("run", paths, again)]


def test_review_apply_applies_a_screening_run_for_which_screen_has_no_apply(screened_at: Root, capsys: pytest.CaptureFixture[str]) -> None:
    places = ["--project", str(screened_at.project), "--run", str(screened_at.run)]
    for action in ("apply", "recover"):  # `review apply|recover` check the run's saved plan under its locks
        with pytest.raises(SystemExit) as refused:
            cli.main(["screen", action, *places])
        assert (refused.value.code, "invalid choice" in capsys.readouterr().err) == (2, True)
    assert cli.main(["review", "apply", *places, "--cache", str(screened_at.cache)]) == 0
    assert capsys.readouterr().out == f"{screened_at.run / review_apply.REPORT}\n"
    assert [decision.outcome for decision in _decisions(screened_at.project, "W2")] == ["exclude"]
