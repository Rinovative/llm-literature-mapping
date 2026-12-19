"""Tests of the apply of a review run: composition, checks and audit, the mutex, the crash marker, the journal and recover.

Responsibilities:
  - Check the apply of a chain with an accepted keep, a correction, an addition (its final id after a removed id), a
    removal, a declined unit with an earlier check (withdrawn) and a refused unit: records, checks, audit and report,
    that the report lists the alternatives of a resource that names no work, and that a hidden folder in the run folder
    (an interrupted preparation's) is no group
  - Check that apply refuses, writing nothing: a work in two groups of the run, an owner path decided twice, an owner
    record or a group file changed during the verification, the stage records of two groups that saw an owner record
    at different sha256 while the project files are at the load again (each before any staging), a group file aliasing
    the project or the run lock file (before `verify_chain` runs), an edited outcome, a target, another record or a
    group file changed during the staging, a page text the chain used that no longer loads, an applied value other than the
    verified one, a project lock held by another process or by a call in the same process, a run lock held by another
    process (apply and recover, the staging untouched), a file system type outside the list (of the project or only of
    the run folder), an existing crash marker or temporary file, a journal of the run that names another project
    (that staging kept), a run whose plan is lost and a plan of the runner that names a group without folder (each
    with an earlier attempt's staging not moved aside), a plan that does not name a group folder or names it with
    other works or another work order, and a group file or plan that changes right after the plan check (a manifest
    back in its chain's order, the plan edited); and that an apply after an attempt that died before its marker moves that attempt's staging
    and journal aside into `<run>/apply.abandoned.1/` and completes, while a further apply moves the completed staging
    into `<run>/apply.abandoned.2/` and is refused, the records left as applied
  - Check the apply of a metadata group: a correction, a confirmation and another version each write the four
    bibliographic checks (confirmed or corrected per field) with one binding and audit each changed field with its
    previous value, the legacy label included, while a refused and an out-of-scope work lose their earlier checks with
    a `check_withdrawn` entry each and the report names every work's version; a plan of the other pass refuses (its
    recorded pass is not the plan's, `review_apply.unplanned`); a crash
    after one replacement is recovered once, without a second audit; an arbiter's decline withdraws exactly the four
    checks of its work, each audited with the whole check and the reason, while its other check stays, the group's
    accepted work gets its four and a work outside the run keeps its own; a byline whose persons a PDF's title page
    sets apart by gutters alone is gated on the page's layout at the worker's ingest and again at the apply's replay,
    which writes its three authors, while the same page texts served as an OCR entry, without layout, refuse it
  - Check the durable order of apply and of a recover that finds a target already new (the marker's folder synced
    before the first replacement, every target's folder after its replacement and before the marker's removal, the run
    folder and each folder above it up to one that already existed before the marker); that a
    crash after the marker, before any replacement, after one of two or between a temporary file and its rename, leaves
    every record at its old or new content and the marker, and that `recover` completes the run into a project that loads;
    that a pending apply refuses another writer of the project (`common_locks.hold_project`), the slot left as it is,
    and its `recover` clears the slot and completes
  - Check that `recover` refuses before any replacement: a journal whose sha256 differs from the marker's or that names
    another project, a target outside the project or aliasing the lock file (symbolic or hard link), a staged path
    outside `<run>/apply/` or a staging reached through a symbolic link, and a staged payload that no longer matches
    its journaled sha256, is no UTF-8, is no record or is the record of another key
  - Check the apply of an agreed image reading: four checks on the page images per version policy (a published
    version without visible issue year stays open), a later code check superseding them, a failed recheck keeping
    them, its report stating the bibliography verified by agent with the attempt's reasons, while a work the gate
    excludes (no longer identified) loses them as it would checks by code, and the refusal of a page image, a second
    reader's, changed after the readers, and of a filed PDF missing or replaced after them

Design principles:
  - The project and page cache of test_review_stages (fake PDFs, hand-written page texts), with a claim to correct, a
    relation to remove, an earlier check of a cell and a resource link of the reviewed work added before the chains;
    the layout case gives KAPPA a PDF that test_evidence_layout's builder writes, its page texts read by pypdfium2
  - The chains are built once per module through the stage functions; each test copies them, and the test of two
    groups owning one resource adds a group over ALPHA to its copy; the plan the runner would write for the groups
    (`planned`) is written with the chains, or by `Root.apply` for a run without one, as apply requires it
  - The mount table is a test file naming the root as ext4, so the local file system check passes wherever tests run
  - A crash is an exception injected at a publication step; a killed process is one whose cleanup is suppressed as well

This module does NOT:
  - Judge candidates (test_review_gate) or test the stages and `verify_chain` themselves (test_review_stages)
"""

import hashlib
import json
import os
import re
import shutil
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_common_locks import held
from test_evidence_layout import _pdf
from test_review_gate import OTHER, PREPRINT, PUBLISHED, correct
from test_review_manifest import ALPHA, BETA, BINDING, GAMMA, GRAPH, KAPPA, MU, UNVERIFIED
from test_review_stages import ADDITION, CONTACT, MODELS, PDF_TAMPERS, SEARCH, _write_project

from llm_literature_mapping.common import common_files, common_locks
from llm_literature_mapping.evidence import evidence_ocr as ocr
from llm_literature_mapping.evidence import evidence_text as text
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.review import review_apply, review_gate
from llm_literature_mapping.review import review_manifest as manifest
from llm_literature_mapping.review import review_model as model
from llm_literature_mapping.review import review_stages as stages

RUN = "run-1"
SLOTS = [{"item": slot, "action": "keep"} for slot in manifest.SLOTS]
DISPUTED: list[dict[str, Any]] = [
    {"item": "claims.result", "action": "correct", "value": {"text": "Every collision resolved"}, "quotes": [CONTACT]},
    {"item": "claims.limit", "action": "keep", "search": SEARCH},
    {"item": "matrix.scope", "action": "keep"},  # refused: an absence needs its search; the checker has no proposal
    *({"item": item, "action": "keep", "search": SEARCH} for item in ("matrix.cells.mass", "matrix.cells.energy")),
    {"item": "implementations[B2]", "action": "keep", "quotes": [CONTACT]},
    {"item": "relations[r1]", "action": "remove"},
    {"item": "@rig:work_links[l2]", "action": "keep", "quotes": [CONTACT]},
    *SLOTS,
]
PLAIN: list[dict[str, Any]] = [
    {"item": "claims.result", "action": "keep", "quotes": [CONTACT]},
    *({"item": item, "action": "keep", "search": SEARCH} for item in ("claims.limit", "matrix.scope", "matrix.cells.mass", "matrix.cells.energy")),
    *({"item": item, "action": "keep", "quotes": [CONTACT]} for item in ("implementations[B2]", "relations[r1]", "@rig:work_links[l2]")),
    *SLOTS,
]
OLD_CHECK = {"field": "matrix.cells.mass", "outcome": "confirmed", "digest": "d" * 64, "evidence": BINDING.model_dump(), "worker": "w"}
TARGETS = [f"works/{BETA}.yaml", "resources/rig.yaml"]  # in journal order


class Root:
    """A test root: the project, page cache and run folders under one folder."""

    def __init__(self, root: Path) -> None:
        """Name the folders under the root."""
        self.root = root
        self.project, self.cache, self.run = root / "demo", root / "cache", root / "runs" / RUN

    def apply(self) -> review_apply.ApplyReport:
        """Apply the run, after writing the runner's plan of its groups where it holds none (`planned`)."""
        if not (self.run / model.PLAN).exists():
            planned(self.run, self.project.name)
        return review_apply.apply(self.project, self.run, self.cache)

    def recover(self) -> review_apply.ApplyReport:
        """Recover the run."""
        return review_apply.recover(self.project, self.run)

    def records(self) -> list[bytes]:
        """Return the bytes of the records the run replaces, in journal order."""
        return [(self.project / path).read_bytes() for path in TARGETS]

    def staged(self) -> list[bytes]:
        """Return the staged payloads of the records the run replaces, in journal order."""
        return [(self.run / "apply" / f"{path}.new").read_bytes() for path in TARGETS]

    def marker(self) -> Path:
        """Return the crash marker of the run."""
        return self.project / f"{common_locks.PENDING}{RUN}"

    def stage(self, group: str, stage: str, answer: Callable[[Mapping[str, Any]], dict[str, Any]], works: Sequence[str] = (BETA,)) -> None:
        """Prepare a stage of the group (of the works, for the worker), write the answer built from its task and ingest it."""
        folder = self.run / group
        if stage == "worker":
            stages.prepare_worker(self.project, works, self.run, group, self.cache, MODELS)
        else:
            getattr(stages, f"prepare_{stage}")(self.project, self.run, group, self.cache)
        task = store.read_yaml(folder / f"{stage}.task.yaml")
        assert isinstance(task, dict)
        (folder / f"{stage}.answer.yaml").write_text(yaml.safe_dump(answer(task), allow_unicode=True, sort_keys=False), encoding="utf-8")
        if stage == "worker":
            stages.ingest_worker(self.project, self.run, group, self.cache, MODELS)
        else:
            getattr(stages, f"ingest_{stage}")(self.project, self.run, group, self.cache)


def planned(run: Path, project: str, *, reclassify: bool = False) -> None:
    """Write the plan the runner would have written for the run's groups: their works in manifest order and their recorded pass."""
    groups, passes = [], set()
    for name in review_apply.groups(run):
        entries = store.read_yaml(run / name / "manifest.yaml")
        assert isinstance(entries, list)
        groups.append({"name": name, "works": [entry["key"] for entry in entries]})
        if (record := run / name / "worker.record.json").exists():
            passes.add(model.StageRecord.model_validate_json(record.read_bytes()).items)
    fields = {"project": project, "group_size": 1, "groups": groups, "models": MODELS, "items": min(passes, default="statements")}
    plan = model.RunPlan.model_validate(fields | {"reclassify": reclassify})
    (run / model.PLAN).write_text(store.dump_record(plan), encoding="utf-8")


def _edit_project(project: Path) -> None:
    """Give BETA a claim to correct, a relation to remove and a checked empty cell, and the rig a link to BETA."""
    path = project / "works" / f"{BETA}.yaml"
    work = store.read_yaml(path)
    assert isinstance(work, dict)
    work["claims"]["result"] = {"text": "Contacts", "locator": UNVERIFIED}
    work["matrix"]["cells"] = {"mass": None}
    work["relations"] = [{"id": "r1", "role": "uses", "target": ALPHA, "detail": "uses it", "citing": UNVERIFIED}]
    work["checks"] = [*work["checks"], OLD_CHECK | {"checker": "c", "run": "old"}]  # its classification check kept
    store.write_record(path, schema.Work.model_validate(work))
    path = project / "resources" / "rig.yaml"
    rig = store.read_yaml(path)
    assert isinstance(rig, dict)
    rig["work_links"].append({"id": "l2", "work": BETA, "role": "uses", "reason": "uses it", "locator": UNVERIFIED})
    store.write_record(path, schema.Resource.model_validate(rig))


def _verdicts(task: Mapping[str, Any], objected: str | None, additions: list[dict[str, Any]], work: str = BETA) -> dict[str, Any]:
    verdicts = [
        {"work": entry["work"], "item": entry["item"], "ref": entry["ref"], "verdict": "ok", "reason": "holds"}
        | ({"verdict": "objection", "reason": "the code is missing"} if entry["item"] == objected else {})
        for entry in task["positions"]
    ]
    completeness = [{"work": work, "slot": slot, "proposals": additions if slot == "relations" else []} for slot in manifest.SLOTS]
    return {"verdicts": verdicts, "completeness": completeness}


def _keep_every_item(folder: Path) -> dict[str, Any]:
    """Return the worker answer that keeps every item of the group's manifests and rejects every proposal (it takes no keep)."""
    manifests = store.read_yaml(folder / "manifest.yaml")
    assert isinstance(manifests, list)
    rejected = {"action": "reject", "reason": "not reviewed here"}
    return {
        "candidates": {
            entry["key"]: [{"item": item["id"]} | (rejected if item["kind"] == "proposal" else {"action": "keep"}) for item in entry["items"]]
            for entry in manifests
        },
    }


def _replies(task: Mapping[str, Any]) -> dict[str, Any]:
    disputes = {entry["item"]: entry for entry in task["disputes"]}
    cell, added = disputes["matrix.cells.mass"]["worker"]["ref"], disputes["relations+n1"]["checker"]["ref"]
    return {
        "replies": [
            {"work": BETA, "item": "matrix.cells.mass", "ref": cell, "reply": "keep", "reason": "no code fits"},
            {"work": BETA, "item": "relations+n1", "ref": added, "reply": "adopt"},
        ],
    }


def _decline(_task: Mapping[str, Any]) -> dict[str, Any]:
    return {"decisions": [{"work": BETA, "item": "matrix.cells.mass", "choice": "decline", "reason": "no code fits"}]}


@pytest.fixture(scope="module")
def templates(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Build the disputed chain `g1` (`single`) and add the plain chain `g2` over the same works (`double`)."""
    base = tmp_path_factory.mktemp("apply")
    built = Root(base / "build")
    built.cache.mkdir(parents=True)
    _write_project(built.root, built.cache)
    _edit_project(built.project)
    built.stage("g1", "worker", lambda _: {"candidates": {BETA: DISPUTED}})
    built.stage("g1", "checker", lambda task: _verdicts(task, "matrix.cells.mass", [ADDITION]))
    built.stage("g1", "correction", _replies)
    built.stage("g1", "arbiter", _decline)
    stages.finish(built.project, built.run, "g1", built.cache)
    planned(built.run, built.project.name)
    saved = {"single": shutil.copytree(built.root, base / "single")}
    built.stage("g2", "worker", lambda _: {"candidates": {BETA: PLAIN}})
    built.stage("g2", "checker", lambda task: _verdicts(task, None, []))
    stages.finish(built.project, built.run, "g2", built.cache)
    planned(built.run, built.project.name)
    saved["double"] = shutil.copytree(built.root, base / "double")
    return saved


@pytest.fixture
def at(templates: Mapping[str, Path], tmp_path: Path) -> Callable[[str], Root]:
    return lambda name: Root(shutil.copytree(templates[name], tmp_path / name))


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the mount table at a test file naming the root as ext4."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common_locks, "MOUNTS", mounts)
    return mounts


def _unchanged(root: Root, before: list[bytes]) -> None:
    assert root.records() == before
    assert not list(root.project.glob(f"{common_locks.PENDING}*"))


def _after_verification(monkeypatch: pytest.MonkeyPatch, change: Callable[[model.GroupOutcome], model.GroupOutcome]) -> list[bool]:
    """Let every `verify_chain` return its outcome through the change; the list returned holds one entry per call done."""
    verify, done = stages.verify_chain, []

    def verified(*args: Path | str) -> model.GroupOutcome:
        found = change(verify(*args))  # type: ignore[arg-type]
        done.append(True)
        return found

    monkeypatch.setattr(stages, "verify_chain", verified)
    return done


# ---------------------------------------------------------------- the apply
def test_apply_writes_the_accepted_outcomes_with_checks_audit_and_report(at: Callable[[str], Root]) -> None:
    root = at("single")
    report = root.apply()
    assert report.replaced == sorted(TARGETS)
    project = store.load_project(root.project)
    beta, rig = project.works[BETA], project.resources["rig"]
    classified = [check for check in beta.checks if check.field == manifest.CLASSIFICATION]  # the fixture's, kept: no item offered
    assert [check.run for check in classified] == ["old"]
    beta = beta.model_copy(update={"checks": [check for check in beta.checks if check not in classified]})
    written = {check.field: check.outcome for check in beta.checks}
    assert written == {
        "claims.result": "corrected",
        "claims.limit": "confirmed",
        "matrix.cells.energy": "confirmed",
        "implementations[B2]": "confirmed",
        "relations[r2]": "added",  # r1 was removed in the same run and is never reused
        "implementations": "confirmed",
        "relations": "confirmed",
        "application_evidence": "confirmed",
    }
    assert {check.field: check.outcome for check in rig.checks} == {"work_links[l2]": "confirmed"}
    for owner in (beta, rig):
        assert all(check.digest == checks.item_digest(owner, check.field, check.evidence) for check in owner.checks)
        assert all((check.worker, check.checker, check.arbiter, check.run) == ("worker-model", "checker-model", None, RUN) for check in owner.checks)
    assert ([relation.id for relation in beta.relations], beta.claims.result and beta.claims.result.text) == (["r2"], "Every collision resolved")
    audit = [(entry.field, entry.action, entry.decided_by) for entry in beta.audit]
    assert audit == [
        ("claims.result", "corrected", "checker:checker-model"),
        ("matrix.cells.mass", "check_withdrawn", "arbiter:arbiter-model"),
        ("implementations[B2]", "corrected", "checker:checker-model"),  # kept, its evidence replaced by the verified quote
        ("relations[r1]", "removed", "checker:checker-model"),
    ]
    assert beta.audit[1].previous == OLD_CHECK | {"checker": "c", "run": "old", "arbiter": None}
    (group,) = report.groups
    states = {unit.item: unit.state for unit in group.units}
    assert (states["matrix.scope"], states["matrix.cells.mass"], states["relations+n1"]) == ("refused", "declined", "accepted")
    assert group.checks_withdrawn == [f"works/{BETA}.yaml: matrix.cells.mass (confirmed)"]
    assert "resources/rig.yaml: work_links[l2] (confirmed)" in group.checks_written
    assert (root.run / "apply_report.md").read_text(encoding="utf-8") == report.markdown()
    assert not root.marker().exists()
    assert (root.project / ".review.lock").exists()  # permanent


def test_the_report_lists_the_alternatives_of_a_resource_that_names_no_work(at: Callable[[str], Root]) -> None:
    root = at("single")
    path = root.project / "resources" / "shop-rig.yaml"  # no describing work, no work link: in no manifest
    shop = store.read_yaml(path)
    assert isinstance(shop, dict)
    shop["alternatives"] = [{"field": "name", "value": "Shop", "source": GRAPH}]
    store.write_record(path, schema.Resource.model_validate(shop))
    assert "@shop-rig:alternatives[0]: name" in root.apply().not_reviewed


def test_a_hidden_folder_in_the_run_folder_is_no_group(at: Callable[[str], Root]) -> None:
    root = at("single")
    hidden = root.run / ".prepare-left"  # what an interrupted preparation leaves
    hidden.mkdir()
    (hidden / "manifest.yaml").write_text("[]\n", encoding="utf-8")
    assert [group.group for group in root.apply().groups] == ["g1"]
    assert (hidden / "manifest.yaml").read_text(encoding="utf-8") == "[]\n"


def test_a_work_in_two_groups_refuses_the_run(at: Callable[[str], Root]) -> None:
    root = at("double")
    before = root.records()
    with pytest.raises(ValueError, match=r"are in more than one group of run"):
        root.apply()
    _unchanged(root, before)


def test_an_owner_path_decided_twice_refuses_the_run(at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch) -> None:
    """Two units deciding one owner path, as two works' manifests sharing a resource setup by a PDF name would give."""
    root = at("single")
    before = root.records()

    def twice(outcome: model.GroupOutcome) -> model.GroupOutcome:
        unit = next(entry for entry in outcome.items if entry.item == "claims.result")
        declined = unit.model_copy(update={"state": "declined", "ref": None, "candidate": None, "value": None, "binding": None, "reasons": ["no"]})
        return outcome.model_copy(update={"items": [*outcome.items, declined]})

    _after_verification(monkeypatch, twice)
    with pytest.raises(ValueError, match=rf"decides works/{BETA}\.yaml: claims\.result more than once"):
        root.apply()
    _unchanged(root, before)


def _edit(path: str, old: str, new: str) -> Callable[[Root], None]:
    """Return a change that replaces a text in a file below the test root."""

    def change(root: Root) -> None:
        file = root.root / path
        text = file.read_text(encoding="utf-8")
        assert old in text
        file.write_text(text.replace(old, new), encoding="utf-8")

    return change


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_edit("demo/resources/rig.yaml", "name: Rig", "name: Changed"), r"changed since the stages.*resources/rig\.yaml"),
        (_edit(f"runs/{RUN}/g1/worker.answer.yaml", SEARCH, f"{SEARCH} again"), r"files of group g1 .* changed during its verification"),
    ],
    ids=["owner-record", "group-file"],
)
def test_a_file_changed_during_the_verification_refuses_before_the_staging(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch, change: Callable[[Root], None], message: str
) -> None:
    """The change follows the real `verify_chain` of the group: an owner record the stages saw, or a file of that group."""
    root = at("single")
    verify, changed = stages.verify_chain, []

    def changing(*args: Path | str) -> object:
        found = verify(*args)  # type: ignore[arg-type]
        change(root)
        changed.append(root.records())
        return found

    monkeypatch.setattr(stages, "verify_chain", changing)
    with pytest.raises(ValueError, match=message):
        root.apply()
    assert (root.records(), root.marker().exists(), list(root.run.glob("apply*"))) == (changed[0], False, [])


def test_stage_records_that_saw_an_owner_record_at_different_sha256_refuse_before_the_staging(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch
) -> None:
    """g1 (BETA) and g2 (ALPHA) both own the rig; g2's stages saw it renamed, back at g1's state only while g1 is verified.

    Every chain verifies and the project files are at the load again after the verification: only the sha256 the stage
    records saw tell the two states apart.
    """
    root, rig = at("single"), "demo/resources/rig.yaml"
    rename, restore = _edit(rig, "name: Rig", "name: Bench"), _edit(rig, "name: Bench", "name: Rig")
    rename(root)
    root.stage("g2", "worker", lambda _: _keep_every_item(root.run / "g2"), [ALPHA])
    root.stage("g2", "checker", lambda task: _verdicts(task, None, [], ALPHA))
    stages.finish(root.project, root.run, "g2", root.cache)
    planned(root.run, root.project.name)  # g2 planned as well
    before, verify = root.records(), stages.verify_chain

    def verifying(project: Path, run: Path, group: str, cache: Path) -> model.GroupOutcome:
        if group == "g1":
            restore(root)
        found = verify(project, run, group, cache)
        if group == "g1":
            rename(root)
        return found

    monkeypatch.setattr(stages, "verify_chain", verifying)
    with pytest.raises(ValueError, match=r"changed since the stages or this apply read them: resources/rig\.yaml"):
        root.apply()
    assert (root.records(), root.marker().exists(), list(root.run.glob("apply*"))) == (before, False, [])


@pytest.mark.parametrize(
    "change",
    [
        _edit("demo/resources/rig.yaml", "name: Rig", "name: Changed"),
        _edit(f"demo/works/{ALPHA}.yaml", "Graph network for granular flow", "Graph network changed"),
        _edit(f"runs/{RUN}/g1/worker.answer.yaml", SEARCH, f"{SEARCH} again"),
    ],
    ids=["target", "other-record", "group-answer"],
)
def test_a_file_changed_during_the_staging_refuses_before_the_marker(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch, change: Callable[[Root], None]
) -> None:
    root = at("single")
    stage, changed = review_apply._stage, []

    def staging(*args: object, **options: bool) -> object:
        staged = stage(*args, **options)  # type: ignore[arg-type]
        change(root)
        changed.append(root.records())
        return staged

    monkeypatch.setattr(review_apply, "_stage", staging)
    with pytest.raises(ValueError, match="changed since"):
        root.apply()
    assert (root.records(), root.marker().exists()) == (changed[0], False)


def test_a_page_text_the_chain_used_that_no_longer_loads_refuses(at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch) -> None:
    root = at("single")
    before = root.records()

    def removed(outcome: model.GroupOutcome) -> model.GroupOutcome:
        (root.project / "pdfs" / f"{ALPHA}.pdf").unlink()  # the PDF of the target of the relations the chain judged
        return outcome

    _after_verification(monkeypatch, removed)
    with pytest.raises(ValueError, match=f"page texts of {ALPHA}"):
        root.apply()
    _unchanged(root, before)


def test_an_applied_value_other_than_the_verified_one_refuses(at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch) -> None:
    root = at("single")
    before, materialize = root.records(), review_gate.materialize
    verified = _after_verification(monkeypatch, lambda outcome: outcome)

    def tampered(
        project: store.Project, item: model.Item, record: object, candidate: model.Candidate, *rest: object, **options: str | None
    ) -> object:
        if verified and item.id == "claims.result":  # only the apply's materialization, after the chain's
            candidate = candidate.model_copy(update={"value": {"text": "Tampered result"}})
        return materialize(project, item, record, candidate, *rest, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(review_gate, "materialize", tampered)
    with pytest.raises(ValueError, match="differs from the verified outcome"):
        root.apply()
    _unchanged(root, before)


@pytest.mark.parametrize("lock", ["project", "run"], ids=["symbolic-link-to-the-project-lock", "hard-link-to-the-run-lock"])
def test_a_group_file_aliasing_a_lock_file_refuses_before_its_chain_is_verified(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch, lock: str
) -> None:
    root = at("single")
    before, verify, verified = root.records(), stages.verify_chain, []
    alias = root.run / "g1" / "manifest.yaml"
    alias.unlink()
    if lock == "project":
        alias.symlink_to(root.project / ".review.lock")  # the call's project lock file under another name
    else:
        (root.run / ".apply.lock").touch()
        os.link(root.run / ".apply.lock", alias)
    monkeypatch.setattr(stages, "verify_chain", lambda *args: verified.append(args) or verify(*args))
    with pytest.raises(ValueError, match="symbolic link" if lock == "project" else r"is a lock file .* under another name"):
        root.apply()
    assert verified == []
    _unchanged(root, before)


def test_an_edited_outcome_refuses_the_run(at: Callable[[str], Root]) -> None:
    root = at("single")
    before = root.records()
    outcome = root.run / "g1" / "outcome.yaml"
    outcome.write_text(outcome.read_text(encoding="utf-8").replace("state: refused", "state: declined"), encoding="utf-8")
    with pytest.raises(ValueError, match=r"outcome\.yaml"):
        root.apply()
    _unchanged(root, before)


def test_a_lock_held_by_another_process_refuses(at: Callable[[str], Root]) -> None:
    root = at("single")
    before = root.records()
    with held(root.project / ".review.lock"), pytest.raises(RuntimeError, match=r"\.review\.lock is held"):
        root.apply()
    _unchanged(root, before)


@pytest.mark.parametrize("call", ["apply", "recover"])
def test_a_run_lock_held_by_another_process_refuses_before_the_staging_is_touched(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch, call: str
) -> None:
    root = at("single")
    if call == "apply":
        _die_at(root, monkeypatch, common_locks.PENDING)  # a staging this apply would otherwise move aside
    else:
        _crash(root, monkeypatch, 0)  # a staging this recover would otherwise replace the records from
    with held(root.run / ".apply.lock"):
        before = (root.records(), _files(root.run), root.marker().exists())
        with pytest.raises(RuntimeError, match=r"\.apply\.lock is held"):
            getattr(root, call)()
        assert (root.records(), _files(root.run), root.marker().exists()) == before


def test_a_second_call_in_the_same_process_refuses(at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch) -> None:
    root = at("single")
    verify, refused = stages.verify_chain, []

    def nested(*args: Path | str) -> object:
        with pytest.raises(RuntimeError, match="already runs in this process"):
            root.recover()
        refused.append(True)
        return verify(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(stages, "verify_chain", nested)
    root.apply()
    assert refused == [True]


@pytest.mark.parametrize("remote", ["", "runs"], ids=["project-and-run", "run-only"])
def test_a_file_system_type_outside_the_list_refuses(at: Callable[[str], Root], local_mounts: Path, remote: str) -> None:
    root = at("single")
    before = root.records()
    local_mounts.write_text(f"rootfs / ext4 rw 0 0\nserver:/share {(root.root / remote).resolve()} nfs4 rw 0 0\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="nfs4"):
        root.apply()
    _unchanged(root, before)
    assert not (root.project / ".review.lock").exists()
    assert not (root.run / ".apply.lock").exists()


@pytest.mark.parametrize("name", [f"{common_locks.PENDING}other-run", "works/.review.0123456789abcdef.tmp"], ids=["marker", "temporary-file"])
def test_an_existing_marker_or_temporary_file_refuses_the_apply(at: Callable[[str], Root], name: str) -> None:
    root = at("single")
    before = root.records()
    (root.project / name).write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match=rf"{re.escape(name)} exists"):
        root.apply()
    assert root.records() == before


def _files(folder: Path) -> dict[str, bytes]:
    """Return the bytes of every file below a folder, by path relative to it."""
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


def _die_at(root: Root, monkeypatch: pytest.MonkeyPatch, failing: str) -> None:
    """Run the apply with a failure injected at the first new file whose name starts with `failing`."""
    write = common_files.write_new_text

    def dying(path: Path, text: str, **options: Path | None) -> None:
        if path.name.startswith(failing):
            msg = "injected crash"
            raise OSError(msg)
        write(path, text, **options)

    with monkeypatch.context() as patch:
        patch.setattr(common_files, "write_new_text", dying)
        with pytest.raises(OSError, match="injected crash"):
            root.apply()


@pytest.mark.parametrize(
    ("failing", "left"),
    [("apply.journal.json", ["apply"]), (common_locks.PENDING, ["apply", "apply.journal.json"])],
    ids=["before-the-journal", "before-the-marker"],
)
def test_an_apply_moves_aside_the_staging_of_an_attempt_that_died_before_its_marker(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch, failing: str, left: list[str]
) -> None:
    root = at("single")
    _die_at(root, monkeypatch, failing)
    staged = {name: data for name, data in _files(root.run).items() if name.startswith("apply")}
    assert (sorted({name.partition("/")[0] for name in staged}), root.marker().exists()) == (left, False)
    report = root.apply()
    assert _files(root.run / "apply.abandoned.1") == staged  # renamed aside, never deleted
    assert (root.records(), report.replaced, root.marker().exists()) == (root.staged(), sorted(TARGETS), False)
    applied, completed = root.records(), {name: data for name, data in _files(root.run).items() if name.startswith(("apply/", "apply.journal"))}
    with pytest.raises(ValueError, match="differ"):
        root.apply()  # the completed staging moves aside as well; the chains no longer verify against the records it replaced
    assert (root.records(), _files(root.run / "apply.abandoned.2")) == (applied, completed)


def test_a_plan_naming_a_group_without_folder_refuses_the_apply_before_it_writes(at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch) -> None:
    """A start that stopped before it prepared its second planned group: not even an earlier attempt's staging moves aside."""
    root = at("single")
    _die_at(root, monkeypatch, common_locks.PENDING)
    groups = [{"name": "g1", "works": [BETA]}, {"name": "g2", "works": [ALPHA]}]
    plan = model.RunPlan.model_validate({"project": root.project.name, "group_size": 1, "groups": groups, "models": MODELS})
    (root.run / model.PLAN).write_text(store.dump_record(plan), encoding="utf-8")
    before = (root.records(), _files(root.run), root.marker().exists())
    with pytest.raises(ValueError, match=r"plans groups \['g2'\]"):
        root.apply()
    assert (root.records(), _files(root.run), root.marker().exists()) == before


def test_a_run_whose_plan_is_lost_refuses_the_apply_before_it_moves_or_stages_anything(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch
) -> None:
    """g1 finished while the plan of a larger run is gone: apply never takes the surviving groups for the run."""
    root = at("single")
    _die_at(root, monkeypatch, common_locks.PENDING)  # an earlier attempt's staging, which a planned apply would move aside
    (root.run / model.PLAN).unlink()
    before = (root.records(), _files(root.run), root.marker().exists())
    with pytest.raises(ValueError, match=r"has no plan run\.yaml; apply never rebuilds it"):
        review_apply.apply(root.project, root.run, root.cache)
    assert (root.records(), _files(root.run), root.marker().exists()) == before


def test_a_pending_apply_refuses_other_writers_and_its_recover_clears_the_slot_and_completes(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = at("single")
    _crash(root, monkeypatch, 1)
    slot = root.project / common_locks.SLOT
    slot.write_text("what a killed writer left", encoding="utf-8")
    with pytest.raises(common_locks.LockError, match="complete the pending review apply"), common_locks.hold_project(root.project, "a writer"):
        pass
    assert slot.exists()
    root.recover()
    assert (slot.exists(), root.marker().exists(), root.records()) == (False, False, root.staged())


def test_a_journal_naming_another_project_refuses_the_apply_and_keeps_that_staging(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = at("single")
    copy = shutil.copytree(root.project, root.root / "copy" / root.project.name)  # the same folder name: its chain verifies
    _crash(root, monkeypatch, 0)

    def staging() -> list[tuple[str, int, bytes]]:
        files = [root.run / "apply.journal.json", *sorted((root.run / "apply").rglob("*"))]
        return [(path.name, path.stat().st_ino, path.read_bytes()) for path in files if path.is_file()]

    first = staging()
    with pytest.raises(RuntimeError, match="holds the staging of an apply to"):
        review_apply.apply(copy, root.run, root.cache)
    assert (staging(), list(root.run.glob("apply.abandoned.*"))) == (first, [])
    root.recover()
    assert root.records() == root.staged()


# ---------------------------------------------------------------- crash and recover
def _crash(root: Root, monkeypatch: pytest.MonkeyPatch, replaced: int) -> None:
    """Run the apply with a failure injected at the record replacement after `replaced` replacements."""
    replace, done = common_files.replace_text, []

    def failing(path: Path, text: str, **options: Path | None) -> None:
        if path.parent.parent == root.project.resolve():
            if len(done) == replaced:
                msg = "injected crash"
                raise OSError(msg)
            done.append(path)
        replace(path, text, **options)

    with monkeypatch.context() as patch:
        patch.setattr(common_files, "replace_text", failing)
        with pytest.raises(OSError, match="injected crash"):
            root.apply()


@pytest.mark.parametrize("crashed", [False, True], ids=["apply", "recover-with-a-target-already-new"])
def test_the_marker_and_every_target_folder_are_synced_in_durable_order(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch, *, crashed: bool
) -> None:
    root = at("single")
    if crashed:
        _crash(root, monkeypatch, 1)  # the first target replaced with its folder synced, the second still old
    base, events = root.root.resolve(), []
    sync, replace, link, unlink = common_files.sync_folder, os.replace, os.link, Path.unlink

    def note(kind: str, path: str | Path) -> None:
        found = Path(path).resolve()
        if found.is_relative_to(base):
            events.append((kind, found.relative_to(base).as_posix()))

    def synced(folder: Path) -> None:
        note("sync", folder)
        sync(folder)

    def renamed(source: str, target: str | Path) -> None:
        note("rename", target)
        replace(source, target)

    def linked(source: str, target: str | Path) -> None:
        note("link", target)
        link(source, target)

    def unlinked(self: Path, *, missing_ok: bool = False) -> None:
        if self.name.startswith(common_locks.PENDING):
            note("unlink", self)
        unlink(self, missing_ok=missing_ok)

    for owner, name, spy in ((common_files, "sync_folder", synced), (os, "replace", renamed), (os, "link", linked), (Path, "unlink", unlinked)):
        monkeypatch.setattr(owner, name, spy)
    root.recover() if crashed else root.apply()
    marker, targets = f"demo/{common_locks.PENDING}{RUN}", [f"demo/{path}" for path in TARGETS]
    first = min(index for index, (kind, path) in enumerate(events) if kind == "rename" and path in targets)
    cleared = events.index(("unlink", marker))
    assert events.index(("sync", "demo")) < first  # the marker durable before the first replacement, also in recover
    if not crashed:
        assert events.index(("link", marker)) < events.index(("sync", "demo"))
    for target in targets:
        replaced = [index for index, event in enumerate(events) if event == ("rename", target)]
        assert ("sync", target.rpartition("/")[0]) in events[replaced[-1] if replaced else 0 : cleared]
    assert events[cleared:] == [("unlink", marker), ("sync", "demo")]


def test_the_run_folder_and_every_folder_above_it_are_synced_before_the_marker(at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch) -> None:
    root, synced, sync = at("single"), [], common_files.sync_folder  # the runner created `runs/` and the run folder in it

    def noted(folder: Path) -> None:
        synced.append((Path(folder).resolve(), root.marker().exists()))
        sync(folder)

    monkeypatch.setattr(common_files, "sync_folder", noted)
    root.apply()
    run = root.run.resolve()
    assert {(folder, False) for folder in (run, run.parent, run.parent.parent)} <= set(synced)  # up to the first folder that existed


@pytest.mark.parametrize("replaced", [0, 1])
def test_a_crash_after_the_marker_leaves_old_or_new_records_and_recover_completes_the_run(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch, replaced: int
) -> None:
    root = at("single")
    before = root.records()
    _crash(root, monkeypatch, replaced)
    staged = root.staged()
    assert root.records() == staged[:replaced] + before[replaced:]
    assert root.marker().exists()
    assert not (root.run / "apply_report.md").exists()
    with pytest.raises(RuntimeError, match="recover that run first"):
        root.apply()
    report = root.recover()
    assert root.records() == staged
    assert (root.run / "apply_report.md").read_text(encoding="utf-8") == report.markdown()
    assert (not root.marker().exists(), report.replaced) == (True, sorted(TARGETS))
    with pytest.raises(RuntimeError, match="nothing to recover"):
        root.recover()


def test_a_crash_between_a_temporary_file_and_its_rename_leaves_a_project_recover_makes_loadable(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = at("single")
    before, replace = root.records(), os.replace

    def killed(source: str, target: str | Path) -> None:
        if Path(target).parent.parent == root.project.resolve():
            msg = "injected crash"
            raise OSError(msg)
        replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", killed)
        patch.setattr(Path, "unlink", lambda *_, **__: None)  # a killed process removes nothing
        with pytest.raises(OSError, match="injected crash"):
            root.apply()
    assert root.records() == before
    assert [path for path in (root.project / "works").iterdir() if path.suffix == ".tmp"]  # the temporary file stays
    root.recover()
    store.load_project(root.project)
    assert root.records() == root.staged()


def _forge(root: Root, change: Callable[[dict[str, Any]], object]) -> None:
    """Change the journal and write the marker that names its new sha256, as a forger of both would."""
    path = root.run / "apply.journal.json"
    journal = json.loads(path.read_text(encoding="utf-8"))
    change(journal)
    path.write_text(json.dumps(journal), encoding="utf-8")
    marker = {"journal": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    root.marker().write_text(json.dumps(marker), encoding="utf-8")


def _edit_journal(root: Root) -> None:
    path = root.run / "apply.journal.json"
    path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")  # still valid JSON, other bytes


def _edit_staged(root: Root) -> None:
    path = root.run / "apply" / f"{TARGETS[1]}.new"
    path.write_text(path.read_text(encoding="utf-8").replace("name: Rig", "name: Forged"), encoding="utf-8")


def _alias_lock(link: Callable[[Path, Path], object]) -> Callable[[Root], None]:
    """Return a change that journals an alias of the lock file, made by `link(lock, alias)`, as the first target."""

    def change(root: Root) -> None:
        link(root.project / ".review.lock", root.project / "works" / "lock.yaml")
        _forge(root, lambda journal: journal["files"][0].update(path="works/lock.yaml"))

    return change


def _staging_elsewhere(root: Root) -> None:
    """Move the staging out of the run folder and leave a symbolic link to it in its place."""
    elsewhere = (root.run / "apply").rename(root.root / "elsewhere")
    (root.run / "apply").symlink_to(elsewhere)


def _second_payload(data: bytes) -> Callable[[Root], None]:
    """Return a change that stages the bytes for the second target and journals their sha256."""

    def change(root: Root) -> None:
        (root.run / "apply" / f"{TARGETS[1]}.new").write_bytes(data)
        _forge(root, lambda journal: journal["files"][1].update(new=hashlib.sha256(data).hexdigest()))

    return change


def _other_key(root: Root) -> None:
    """Stage the project's shop-rig record, a valid resource of another key, for the second target (the rig), its sha256 journaled."""
    _second_payload((root.project / "resources" / "shop-rig.yaml").read_bytes())(root)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_edit_journal, "differs from the sha256 its crash marker names"),
        (lambda root: _forge(root, lambda journal: journal.update(project="/elsewhere/demo")), "the journal is of run"),
        (lambda root: _forge(root, lambda journal: journal["files"][0].update(path="../outside.yaml")), "no record file inside the project"),
        (_alias_lock(lambda lock, alias: alias.symlink_to(lock)), "symbolic link"),
        (_alias_lock(os.link), "lock file"),
        (lambda root: _forge(root, lambda journal: journal["files"][0].update(staged="g1/outcome.yaml")), r"lies outside .*apply"),
        (_staging_elsewhere, "symbolic link"),
        (_edit_staged, "no longer matches its journaled sha256"),
        (_second_payload(b"\xff\xfe no UTF-8"), "does not load as the record"),
        (_second_payload(b"key: rig\n"), "does not load as the record"),
        (_other_key, "does not load as the record of resources/rig.yaml: another key"),
    ],
    ids=[
        "journal-sha256",
        "journal-project",
        "target-outside",
        "target-symlink-to-lock",
        "target-hard-link-to-lock",
        "staged-outside",
        "staging-symlink",
        "staged-changed",
        "payload-no-utf8",
        "payload-no-record",
        "payload-of-another-key",
    ],
)
def test_recover_refuses_a_journal_or_payload_that_is_not_the_marked_one(
    at: Callable[[str], Root], monkeypatch: pytest.MonkeyPatch, change: Callable[[Root], object], message: str
) -> None:
    root = at("single")
    before = root.records()
    _crash(root, monkeypatch, 0)
    change(root)
    with pytest.raises(ValueError, match=message):
        root.recover()
    assert root.records() == before
    assert root.marker().exists()


# ---------------------------------------------------------------- the metadata pass
BIBLIOGRAPHIC = sorted(schema.BIBLIOGRAPHIC_PATHS)
FIELDS = ("title", "authors", "year", "citation_label")
FINAL = {
    "title": PUBLISHED["title"],
    "authors": ["Karl Kappa", "Lena Lambda", "Mia Mu"],
    "year": 2004,
    "citation_label": "Kappa, Lambda et al. (2004)",
}
EARLIER = [OLD_CHECK | {"field": field, "checker": "c", "run": "old"} for field in ("metadata.title", "metadata.year")]


def _rewrite(project: Path, key: str, change: Callable[[dict[str, Any]], object]) -> None:
    path = project / "works" / f"{key}.yaml"
    work = store.read_yaml(path)
    assert isinstance(work, dict)
    change(work)
    store.write_record(path, schema.Work.model_validate(work))


@pytest.fixture(scope="module")
def bibliographic(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Write the demo project with earlier checks of title and year on BETA and GAMMA."""
    root = tmp_path_factory.mktemp("bibliographic")
    (root / "cache").mkdir()
    _write_project(root, root / "cache", classified=False)
    for key in (BETA, GAMMA):
        _rewrite(root / "demo", key, lambda work: work.update(checks=EARLIER))
    return root


def _task(root: Root, stage: str) -> dict[str, Any]:
    """Return the task of a stage of the metadata group m1, an image stage's in its reader's folder."""
    task = store.read_yaml(stages.place(root.run / "m1", stage) / f"{stage}.task.yaml")
    assert isinstance(task, dict)
    return task


def _answer(root: Root, stage: str, data: Mapping[str, Any]) -> None:
    """Write a stage's answer into the metadata group m1, an image stage's into its reader's folder."""
    text = yaml.safe_dump(dict(data), allow_unicode=True, sort_keys=False)
    (stages.place(root.run / "m1", stage) / f"{stage}.answer.yaml").write_text(text, encoding="utf-8")


def _metadata_verdicts(root: Root, objected: Mapping[str, str]) -> dict[str, Any]:
    """Return the checker's ok for every position of m1, an objection without proposal (with its reason) for the works named."""
    verdicts = [
        {"work": entry["work"], "item": entry["item"], "ref": entry["ref"], "verdict": "ok", "reason": "holds"}
        | ({"verdict": "objection", "reason": objected[entry["work"]]} if entry["work"] in objected else {})
        for entry in _task(root, "checker")["positions"]
    ]
    return {"verdicts": verdicts, "completeness": []}


def _metadata_run(base: Path, tmp_path: Path, bundle: dict[str, Any], kappa: Mapping[str, Any]) -> Root:
    """Copy the project with KAPPA's metadata fields replaced and finish the metadata group m1.

    KAPPA's bundle is accepted by the checker, BETA's worker gives a bundle without byline quote (refused as invalid, so
    no image reader takes it; the checker objects without proposal) and GAMMA has no PDF (unresolved).
    """
    root = Root(shutil.copytree(base, tmp_path / "root"))
    _rewrite(root.project, KAPPA, lambda work: work["metadata"].update(kappa))
    stages.prepare_worker(root.project, [KAPPA, BETA, GAMMA], root.run, "m1", root.cache, MODELS, items="metadata")
    invalid = {"version": "other", "names": [{"family": "Beta", "given": "Bea"}], "title": "Learned contact models", "year": None}
    _answer(root, "worker", {"candidates": {KAPPA: [correct(bundle)], BETA: [correct(invalid)]}})
    stages.ingest_worker(root.project, root.run, "m1", root.cache, MODELS, items="metadata")
    stages.prepare_checker(root.project, root.run, "m1", root.cache)
    _answer(root, "checker", _metadata_verdicts(root, {BETA: "the byline is too short to decide"}))
    stages.ingest_checker(root.project, root.run, "m1", root.cache)
    stages.finish(root.project, root.run, "m1", root.cache)
    return root


@pytest.mark.parametrize(
    ("bundle", "kappa", "outcomes", "version"),
    [
        pytest.param(PUBLISHED, {}, dict.fromkeys(BIBLIOGRAPHIC, "corrected"), "published", id="correction"),
        pytest.param(PUBLISHED, FINAL, dict.fromkeys(BIBLIOGRAPHIC, "confirmed"), "published", id="confirmation"),
        pytest.param(
            OTHER,
            {},
            dict.fromkeys(BIBLIOGRAPHIC, "corrected") | {"metadata.title": "confirmed", "metadata.year": "confirmed"},
            "other",
            id="other-version",
        ),
    ],
)
def test_a_metadata_apply_writes_each_bundle_with_four_checks_and_withdraws_the_others(  # noqa: PLR0913 - the fixtures and one case
    bibliographic: Path, tmp_path: Path, bundle: dict[str, Any], kappa: dict[str, Any], outcomes: dict[str, str], version: str
) -> None:
    root = _metadata_run(bibliographic, tmp_path, bundle, kappa)
    before = store.load_project(root.project).works[KAPPA].metadata.model_dump(mode="json")
    report = root.apply()
    project = store.load_project(root.project)
    work = project.works[KAPPA]
    assert {check.field: check.outcome for check in work.checks} == outcomes
    (binding,) = {check.evidence for check in work.checks}
    assert all(checks.is_checked(work, path, binding) for path in BIBLIOGRAPHIC)
    changed = [(f"metadata.{name}", before[name]) for name in FIELDS if outcomes[f"metadata.{name}"] == "corrected"]
    assert [(entry.field, entry.previous) for entry in work.audit] == changed  # the legacy label kept as it was
    assert {(entry.action, entry.decided_by, f"{KAPPA}.pdf page 1" in entry.reason) for entry in work.audit} <= {
        ("corrected", "checker:checker-model", True)
    }
    assert work.metadata.bibliography is not None
    assert (work.metadata.bibliography.version, work.metadata.citation_label) == (
        version,
        f"Kappa, Lambda et al. ({FINAL['year'] if version == 'published' else 2003})",
    )
    for key, decided in ((BETA, "checker:checker-model"), (GAMMA, "gate")):  # refused, and out of scope
        audit = [(entry.field, entry.action, entry.decided_by) for entry in project.works[key].audit]
        assert (project.works[key].checks, audit) == ([], [(check["field"], "check_withdrawn", decided) for check in EARLIER])
    (group,) = report.groups
    assert {unit.work: unit.reasons[-1] for unit in group.units} == {
        KAPPA: f"version {version}, evidenced by code",
        BETA: "version unverified",
        GAMMA: "version unverified",
    }


def test_a_plan_of_another_pass_refuses_the_metadata_apply(bibliographic: Path, tmp_path: Path) -> None:
    root = _metadata_run(bibliographic, tmp_path, PUBLISHED, {})
    plan = model.RunPlan.model_validate(
        {"project": "demo", "group_size": 3, "groups": [{"name": "m1", "works": [KAPPA, BETA, GAMMA]}], "models": MODELS}
    )
    (root.run / model.PLAN).write_text(store.dump_record(plan), encoding="utf-8")  # the statement pass
    with pytest.raises(ValueError, match=r"group folders \['m1'\] .* or another pass"):
        root.apply()


@pytest.mark.parametrize(
    ("works", "outside"),
    [
        pytest.param([KAPPA, BETA, GAMMA], "m2", id="a-group-folder-outside-the-plan"),
        pytest.param([KAPPA, BETA], None, id="other-works"),
        pytest.param([BETA, KAPPA, GAMMA], None, id="another-work-order"),
    ],
)
def test_a_group_folder_the_plan_does_not_match_refuses_the_apply_before_it_writes(
    bibliographic: Path, tmp_path: Path, works: list[str], outside: str | None
) -> None:
    root = _metadata_run(bibliographic, tmp_path, PUBLISHED, {})
    if outside is not None:
        shutil.copytree(root.run / "m1", root.run / outside)  # a group only a hand call of the stage functions makes
    groups = [{"name": "m1", "works": works}]
    plan = model.RunPlan.model_validate({"project": "demo", "group_size": 3, "groups": groups, "models": MODELS, "items": "metadata"})
    (root.run / model.PLAN).write_text(store.dump_record(plan), encoding="utf-8")
    records, files = root.records(), _files(root.run)
    with pytest.raises(ValueError, match=rf"group folders \['{outside or 'm1'}'\] .* are no group of run\.yaml or hold other works"):
        root.apply()
    _unchanged(root, records)
    assert {name: data for name, data in _files(root.run).items() if name != review_apply.RUN_LOCK} == files


@pytest.mark.parametrize("swapped", ["m1/manifest.yaml", model.PLAN], ids=["a-group-file", "the-plan"])
def test_a_group_file_or_plan_that_changes_right_after_the_plan_check_refuses_the_apply_before_it_writes(
    bibliographic: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, swapped: str
) -> None:
    """The check sees m1 and its plan in one order; right after it, m1's manifest is back in its chain's order or the plan in another."""
    root = _metadata_run(bibliographic, tmp_path, PUBLISHED, {})
    manifest, plan, path = root.run / "m1" / "manifest.yaml", root.run / model.PLAN, root.run / swapped
    entries = store.read_yaml(manifest)
    assert isinstance(entries, list)
    fields = {"project": "demo", "group_size": 3, "models": MODELS, "items": "metadata"}
    built, other = (
        store.dump_record(model.RunPlan.model_validate(fields | {"groups": [{"name": "m1", "works": works}]})).encode()
        for works in ([KAPPA, BETA, GAMMA], [BETA, KAPPA, GAMMA])  # the order m1 was built in, and another
    )
    after = {manifest: manifest.read_bytes(), plan: other}  # a valid chain its plan does not match
    seen = {manifest: yaml.safe_dump([entries[1], entries[0], entries[2]], sort_keys=False).encode(), plan: built}
    for file, data in after.items():
        file.write_bytes(seen[file] if file == path else data)
    check, records = review_apply.unplanned, root.records()

    def checked(*args: object) -> list[str]:
        found = check(*args)  # type: ignore[arg-type]
        path.write_bytes(after[path])
        return found

    monkeypatch.setattr(review_apply, "unplanned", checked)
    with pytest.raises(ValueError, match="changed since apply checked"):
        root.apply()
    _unchanged(root, records)
    assert list(root.run.glob("apply*")) == []


def test_a_crash_in_a_metadata_apply_is_recovered_once(bibliographic: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _metadata_run(bibliographic, tmp_path, PUBLISHED, {})
    _crash(root, monkeypatch, 1)
    journal = json.loads((root.run / "apply.journal.json").read_text(encoding="utf-8"))
    staged = {entry["path"]: (root.run / entry["staged"]).read_bytes() for entry in journal["files"]}
    assert sorted(staged) == sorted(f"works/{key}.yaml" for key in (KAPPA, BETA, GAMMA))
    assert sum((root.project / path).read_bytes() == data for path, data in staged.items()) == 1  # one replaced, two at their old bytes
    report = root.recover()
    assert all((root.project / path).read_bytes() == data for path, data in staged.items())
    project = store.load_project(root.project)
    assert [entry.action for entry in project.works[KAPPA].audit] == ["corrected"] * 4  # once, not again by the recover
    assert (root.run / "apply_report.md").read_text(encoding="utf-8") == report.markdown()


def test_an_arbiter_decline_withdraws_the_four_checks_of_its_work_and_no_other_check(bibliographic: Path, tmp_path: Path) -> None:
    """KAPPA's bundle is disputed, kept and declined by the arbiter while MU's is accepted in the same group."""
    root = Root(shutil.copytree(bibliographic, tmp_path / "root"))
    earlier = [OLD_CHECK | {"field": field, "checker": "c", "run": "old"} for field in (*BIBLIOGRAPHIC, "display.title")]
    _rewrite(root.project, KAPPA, lambda work: work.update(checks=earlier))
    places = (root.project, root.run, "m1", root.cache)
    stages.prepare_worker(root.project, [KAPPA, MU], root.run, "m1", root.cache, MODELS, items="metadata")
    _answer(root, "worker", {"candidates": {KAPPA: [correct(PUBLISHED)], MU: [correct(PREPRINT)]}})
    stages.ingest_worker(*places, MODELS, items="metadata")
    stages.prepare_checker(*places)
    _answer(root, "checker", _metadata_verdicts(root, {KAPPA: "2004 is the online date"}))
    stages.ingest_checker(*places)
    stages.prepare_correction(*places)
    (dispute,) = _task(root, "correction")["disputes"]
    keep = {"work": KAPPA, "item": dispute["item"], "ref": dispute["worker"]["ref"], "reply": "keep", "reason": "it is the publication"}
    _answer(root, "correction", {"replies": [keep]})
    stages.ingest_correction(*places)
    stages.prepare_arbiter(*places)
    _answer(root, "arbiter", {"decisions": [{"work": KAPPA, "item": dispute["item"], "choice": "decline", "reason": "the date is ambiguous"}]})
    stages.ingest_arbiter(*places)
    stages.finish(*places)
    root.apply()
    project = store.load_project(root.project)
    kappa, previous = project.works[KAPPA], [schema.Check.model_validate(check).model_dump(mode="json") for check in earlier]
    assert [check.model_dump(mode="json") for check in kappa.checks] == previous[-1:]  # its other check stays
    assert [(entry.field, entry.action, entry.previous, entry.decided_by, entry.reason) for entry in kappa.audit] == [
        (check["field"], "check_withdrawn", check, "arbiter:arbiter-model", "declined by the review of metadata.bibliography; the date is ambiguous")
        for check in previous[:-1]
    ]
    assert sorted(check.field for check in project.works[MU].checks) == BIBLIOGRAPHIC  # the accepted work of the group
    assert [check.field for check in project.works[BETA].checks] == [check["field"] for check in EARLIER]  # outside the run


LAID_OUT: list[list[tuple[str, float, float, float, str]]] = [  # KAPPA's title page, its persons apart by gutters alone, a second page
    [
        ("F2", 9, 20, 260, "LATTICE MODELS OF GRANULAR FLOW: A REVIEW"),
        *(("F2", 10, x, 230, person) for x, person in ((20, "Karl Kappa"), (140, "Lena Lambda"), (270, "Mia Mu"))),
        ("F1", 8, 20, 200, "Published online 12 March 2004, received 3 May 2003."),
    ],
    [("F1", 10, 20, 230, "Lattice models are reviewed in the second section of this paper.")],
]
APART = "Karl Kappa Lena Lambda Mia Mu"  # the byline as the page's text prints it, no separator between the persons


def _laid_out_run(base: Path, tmp_path: Path, extractor: str) -> Root:
    """Give KAPPA the laid-out PDF, its page texts cached under the extractor, and ingest the worker's bundle quoting the byline."""
    root = Root(shutil.copytree(base, tmp_path / "root"))
    pdf = root.project / "pdfs" / f"{KAPPA}.pdf"
    pdf.write_bytes(_pdf(LAID_OUT))
    texts = text.read_page_texts(pdf)
    assert APART in texts.pages[0].splitlines()
    _rewrite(root.project, KAPPA, lambda work: work["metadata"]["pdf"].update(sha256=texts.sha256))
    entry = {"sha256": texts.sha256, "extractor": extractor, "pages_sha256": texts.pages_sha256, "pages": list(texts.pages)}
    (root.cache / f"{texts.sha256}.json").write_text(json.dumps(entry), encoding="utf-8")
    stages.prepare_worker(root.project, [KAPPA], root.run, "m1", root.cache, MODELS, items="metadata")
    _answer(root, "worker", {"candidates": {KAPPA: [correct(PUBLISHED, byline_quote=PUBLISHED["byline_quote"] | {"quote": APART})]}})
    stages.ingest_worker(root.project, root.run, "m1", root.cache, MODELS, items="metadata")
    stages.prepare_checker(root.project, root.run, "m1", root.cache)
    return root


def test_a_byline_apart_at_gutters_alone_is_gated_on_its_layout_at_the_ingest_and_the_apply(bibliographic: Path, tmp_path: Path) -> None:
    root = _laid_out_run(bibliographic, tmp_path, text.TEXT_LAYER)
    (position,) = _task(root, "checker")["positions"]
    assert position["state"] == "gated"
    _answer(root, "checker", _metadata_verdicts(root, {}))
    stages.ingest_checker(root.project, root.run, "m1", root.cache)
    stages.finish(root.project, root.run, "m1", root.cache)
    root.apply()  # its replay gates the bundle again, on the layout
    work = store.load_project(root.project).works[KAPPA]
    assert (work.metadata.authors, work.metadata.citation_label) == (FINAL["authors"], FINAL["citation_label"])
    assert sorted(check.field for check in work.checks) == BIBLIOGRAPHIC


def test_a_byline_apart_at_gutters_alone_is_refused_without_layout(bibliographic: Path, tmp_path: Path) -> None:
    root = _laid_out_run(bibliographic, tmp_path, ocr.EXTRACTOR)  # the same page texts as an OCR entry, which has no layout
    (position,) = _task(root, "checker")["positions"]
    assert position["state"] == "refused"
    assert [reason.partition(":")[0] for reason in position["reasons"]] == ["byline_not_attested"]


# ---------------------------------------------------------------- the image route of the metadata pass
REGIONS = {"title": "centre", "byline": "under the title", "version": "journal header"}
READ_PUBLISHED = {
    "status": "read",
    "page": 1,
    "version": "published",
    "title": PUBLISHED["title"],
    "names": PUBLISHED["names"],
    "printed_byline": PUBLISHED["byline_quote"]["quote"],
    "year": 2004,
    "year_kind": "publication",
    "regions": REGIONS | {"year": "journal header"},
}
READ_OTHER = {"status": "read", "page": 1, "version": "other", "title": "Lattice models", "names": PUBLISHED["names"], "regions": REGIONS}
READ_OTHER |= {"printed_byline": READ_PUBLISHED["printed_byline"]}
INSUFFICIENT = {"status": "insufficient_evidence", "reason": "the page is blank"}
IDENTIFIED = {"title": "Lattice models of granular flow", "authors": ["Karl Kappa"], "year": 2003, "citation_label": "Kappa (2003)"}


def _fake_pngs(data: bytes, pages: int) -> tuple[bytes, ...]:
    return tuple(b"PNG " + data + f" page {page}".encode() for page in range(1, pages + 1))


def _image_run(root: Root, monkeypatch: pytest.MonkeyPatch, reading: Mapping[str, Any], bundle: dict[str, Any] | None = None) -> Root:
    """Finish the metadata group m1 of KAPPA: the worker's bundle accepted, or rejected and read alike by both image readers."""
    monkeypatch.setattr(ocr, "render_pngs", _fake_pngs)
    places = (root.project, root.run, "m1", root.cache)
    stages.prepare_worker(root.project, [KAPPA], root.run, "m1", root.cache, MODELS, items="metadata")
    rejected = {"item": manifest.BIBLIOGRAPHY, "action": "reject", "reason": "no year legible"}
    _answer(root, "worker", {"candidates": {KAPPA: [correct(bundle) if bundle else rejected]}})
    stages.ingest_worker(*places, MODELS, items="metadata")
    stages.prepare_checker(*places)
    _answer(root, "checker", _metadata_verdicts(root, {} if bundle else {KAPPA: "unread"}))
    stages.ingest_checker(*places)
    for stage in ("image_worker", "image_checker") if bundle is None else ():
        stages.prepare_image(*places, stage)
        images = _task(root, stage)["works"][0]["binding"]["images_sha256"]
        _answer(root, stage, {"readings": [{"work": KAPPA, "images": images, **reading}]})
        stages.ingest_image(*places, stage)
    stages.finish(*places)
    return root


def _pdf_binding(root: Root) -> schema.EvidenceBinding:
    return checks.binding(text.load_page_texts(root.project / "pdfs" / f"{KAPPA}.pdf", root.cache))


@pytest.mark.parametrize(
    ("reading", "fields", "version"),
    [
        pytest.param(READ_PUBLISHED, FINAL, "published", id="published-with-its-publication-year"),
        pytest.param(  # one printed name per identified author, here with an initial
            READ_OTHER | {"byline": "compatible", "names": [{"family": "Kappa", "given": "K."}]},
            IDENTIFIED,
            "other",
            id="other-keeps-the-identified-authors",
        ),
        pytest.param(
            READ_OTHER | {"byline": "wrong", "discrepancy": "two authors missing"},
            IDENTIFIED | {"authors": FINAL["authors"], "citation_label": "Kappa, Lambda et al. (2003)"},
            "other",
            id="other-corrects-wrong-authors",
        ),
        pytest.param(READ_PUBLISHED | {"year_kind": "online_first"}, None, "unverified", id="published-without-a-visible-issue-year"),
    ],
)
def test_an_agreed_reading_is_applied_with_four_checks_on_the_page_images(  # noqa: PLR0913 - the fixtures and one case
    bibliographic: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reading: dict[str, Any], fields: dict[str, Any] | None, version: str
) -> None:
    root = _image_run(Root(shutil.copytree(bibliographic, tmp_path / "root")), monkeypatch, reading)
    report = root.apply()
    work = store.load_project(root.project).works[KAPPA]
    (unit,) = report.groups[0].units
    if fields is None:  # it stays open: no check, the record as it was
        assert (work.checks, work.metadata.bibliography, unit.reasons[-1]) == ([], None, "version unverified")
        return
    assert {name: getattr(work.metadata, name) for name in FIELDS} == fields
    assert unit.reasons[-1] == f"version {version}, verified by agent"
    evidence = work.checks[0].evidence
    assert isinstance(evidence, schema.ImageBinding)
    assert all(check.evidence == evidence for check in work.checks)
    assert (sorted(check.field for check in work.checks), evidence.pages) == (BIBLIOGRAPHIC, [1, 2])
    assert checks.bibliography_basis(work, _pdf_binding(root)) == evidence
    assert work.metadata.bibliography is not None
    assert (work.metadata.bibliography.version, work.metadata.bibliography.byline.status) == (version, "unverified")
    assert {(entry.decided_by, "agents' reading" in entry.reason) for entry in work.audit} <= {("checker:checker-model", True)}  # changed fields only


@pytest.mark.parametrize(("bundle", "reading", "basis"), [(PUBLISHED, {}, "text"), (None, INSUFFICIENT, "images")])
def test_a_later_code_check_supersedes_the_image_checks_and_a_failed_recheck_keeps_them(  # noqa: PLR0913 - the fixtures and one case
    bibliographic: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bundle: dict[str, Any] | None, reading: dict[str, Any], basis: str
) -> None:
    root = _image_run(Root(shutil.copytree(bibliographic, tmp_path / "root")), monkeypatch, READ_PUBLISHED)
    root.apply()
    later = Root(root.root)
    later.run = root.root / "runs" / "run-2"
    _image_run(later, monkeypatch, reading, bundle)
    (unit,) = later.apply().groups[0].units
    work = store.load_project(root.project).works[KAPPA]
    found = checks.bibliography_basis(work, _pdf_binding(root))
    assert isinstance(found, schema.EvidenceBinding if basis == "text" else schema.ImageBinding)
    assert {check.run for check in work.checks} == {"run-2" if basis == "text" else RUN}
    state = "evidenced by code" if basis == "text" else "verified by agent"  # the state the composed record has, the attempt's reasons kept
    kept = any(reason.startswith("image readers: ") for reason in unit.reasons)
    assert (unit.reasons[-1], kept) == (f"version published, {state}", basis == "images")


def test_a_work_the_gate_excludes_loses_its_current_image_checks_as_it_would_its_code_checks(
    bibliographic: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _image_run(Root(shutil.copytree(bibliographic, tmp_path / "root")), monkeypatch, READ_PUBLISHED)
    root.apply()
    _rewrite(root.project, KAPPA, lambda work: work["metadata"].update(identified_from=None))  # no longer identified: out of scope
    later = Root(root.root)
    later.run = root.root / "runs" / "run-2"
    places = (later.project, later.run, "m1", later.cache)
    stages.prepare_worker(later.project, [KAPPA], later.run, "m1", later.cache, MODELS, items="metadata")
    _answer(later, "worker", {"candidates": {KAPPA: [{"item": manifest.IDENTITY, "action": "reject", "reason": "no DOI printed"}]}})
    stages.ingest_worker(*places, MODELS, items="metadata")
    stages.prepare_checker(*places)
    _answer(later, "checker", _metadata_verdicts(later, {}))
    stages.ingest_checker(*places)
    stages.finish(*places)
    later.apply()
    work = store.load_project(root.project).works[KAPPA]
    withdrawn = [(entry.field, entry.action, entry.decided_by) for entry in work.audit if entry.run == "run-2"]
    assert (work.checks, withdrawn) == ([], [(path, "check_withdrawn", "gate") for path in BIBLIOGRAPHIC])


def test_a_page_image_changed_after_the_readers_refuses_the_apply(bibliographic: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _image_run(Root(shutil.copytree(bibliographic, tmp_path / "root")), monkeypatch, READ_PUBLISHED)
    (stages.place(root.run / "m1", "image_checker") / f"{KAPPA}.page2.png").write_bytes(b"PNG another")  # the second reader's copy
    records = (root.project / "works" / f"{KAPPA}.yaml").read_bytes()
    with pytest.raises(ValueError, match=r"page2\.png|image_\w+\.task\.yaml"):
        root.apply()
    assert (root.project / "works" / f"{KAPPA}.yaml").read_bytes() == records


@PDF_TAMPERS
def test_a_filed_pdf_missing_or_replaced_after_the_readers_refuses_the_apply(
    bibliographic: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: Callable[[Path, Path], None], refusal: str
) -> None:
    root = _image_run(Root(shutil.copytree(bibliographic, tmp_path / "root")), monkeypatch, READ_PUBLISHED)
    tamper(root.project, root.cache)
    records = (root.project / "works" / f"{KAPPA}.yaml").read_bytes()
    with pytest.raises(ValueError, match=refusal):
        root.apply()
    assert (root.project / "works" / f"{KAPPA}.yaml").read_bytes() == records
