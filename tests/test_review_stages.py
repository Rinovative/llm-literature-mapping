"""Tests of the review stages: the file protocol of a group, the transition table, the stage records and the chain check.

Responsibilities:
  - Check one case per row of the transition table (no verdict yet, W gated and ok, W gated with a gated or without a
    gated proposal, W refused with or without a gated proposal, a checker-only addition, the arbiter's choice and decline)
  - Check a whole chain through worker, checker, correction and arbiter with every terminal state, the identity proposal
    apart and the unresolved works, a record binding the upstream files its stage read (and no screening plan), an
    arbiter case carrying the worker's reply, and a chain whose correction and arbiter stages are skipped
  - Check per refusal branch that a stage refuses its answer with `AnswerRefusedError` and publishes neither its gated file
    nor its record (a schema violation, an invented, missing or repeated unit, a slot answered otherwise than keep, a
    repeated verdict, a ref not the worker's, a missing or repeated completeness verdict, a reused proposal id, an
    addition proposed or answered through its bare slot, a missing or repeated reply, a reply naming a ref not offered,
    a missing or repeated decision, a choice not offered), and the refusal with a plain ValueError of an answer replaced
    while its stage runs and of a recorded answer refused on replay; the refusal of an input changed after the gated
    file but before the record (no record is published), of models other than the prepared ones, of a group that is no
    real folder directly in the run folder, of an existing group folder and of a run folder inside the project
  - Check that a preparation becomes the group folder only complete: an interrupted one leaves no group folder and its
    files in a hidden folder
  - Check that an answer replaced during its parse and restored afterwards is parsed from the bytes its record binds
  - Check a metadata group: its first two pages each rendered alone, a task without vocabulary or targets, the refusal
    of the statement pass's ingest; worker, checker and correction tasks that state where quotes go and that a
    candidate's reason goes only with reject, and the checker's that a refused position gets an objection; that they
    exempt the byline quote from the minimum length, name the e-mail and IEEE annotations and the other version's name
    rule (only initials added), while the statement tasks keep the minimum; the refusal
    of a checker's ok for a position the gate refused; a checker's objection to a submission year, adopted without the
    arbiter; and the arbiter's choice of an offered bundle, its decline and the refusal of an unoffered ref
  - Check that `verify_chain` passes an untouched chain and refuses an edited task or outcome, a changed owner, target or
    taxonomy file, a changed PDF binding, a missing record, a file changed after the replay, and a task or gated file
    that differs from its replay (a task rewritten, a gated entry replaced under its ref, repeated, its binding or value
    replaced, a refusal turned into a gated result) even when every digest after them is updated

Design principles:
  - The in-memory project of test_review_manifest written to a project folder, each PDF a few fake bytes whose page
    texts are served from a hand-written cache file, so no PDF is parsed
  - The chains are built once per module and copied at each stage boundary, so a test runs only the stages it checks
  - The answers are built from the tasks the stages wrote, so the refs are the ones a model would copy

This module does NOT:
  - Judge candidates (test_review_gate) or build manifests (test_review_manifest)
"""

import dataclasses
import hashlib
import json
import re
import shutil
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel, TypeAdapter
from test_review_gate import PUBLISHED, TITLE_PAGE, correct
from test_review_manifest import ALPHA, BETA, DELTA, EPSILON, GAMMA, KAPPA, PAGES, PROJECT

from src import common, evidence
from src.evidence import evidence_text as text
from src.project import project_schema as schema
from src.project import project_store as store
from src.review import review_gate
from src.review import review_manifest as manifest
from src.review import review_model as model
from src.review import review_stages as stages

GROUP = "g1"
KEYS = [BETA, EPSILON, GAMMA]
MODELS = {role: model.ModelConfig(model=f"{role}-model", effort="high") for role in ("worker", "checker", "arbiter")}
CONTACT = {"page": 1, "place": "Abstract", "quote": "The contact model resolves every collision between two particles."}
TITLE = {"page": 1, "place": "Title", "quote": "Some unidentified paper title with several words."}
IDENTITY = {"doi": "10.1/x", "title": "Some unidentified paper title with several words"}
SEARCH = "Pages 1 and 2 state nothing of it"
WORKER: dict[str, list[dict[str, Any]]] = {
    BETA: [
        *({"item": item, "action": "keep", "search": SEARCH} for item in ("claims.result", "claims.limit", "matrix.scope")),
        *({"item": item, "action": "keep", "search": SEARCH} for item in ("matrix.cells.mass", "matrix.cells.energy")),
        {"item": "implementations[B2]", "action": "keep", "quotes": [CONTACT]},
        *({"item": slot, "action": "keep"} for slot in manifest.SLOTS),
    ],
    EPSILON: [{"item": "identity", "action": "propose_identity", "value": IDENTITY, "quotes": [TITLE]}],
}
# The worker's answer of the disputed chain: matrix.scope kept without its search, which the gate refuses
SCOPE_REFUSED = {
    BETA: [entry if entry["item"] != "matrix.scope" else {"item": "matrix.scope", "action": "keep"} for entry in WORKER[BETA]],
    EPSILON: WORKER[EPSILON],
}
ADDITION = {
    "item": "relations",
    "action": "add",
    "proposal": "n1",
    "value": {"role": "uses", "target": ALPHA, "detail": "uses it"},
    "quotes": [CONTACT],
}
OBJECTIONS = {
    "claims.result": {
        "verdict": "objection",
        "proposal": {"item": "claims.result", "action": "add", "value": {"text": "Contacts resolved"}, "quotes": [CONTACT]},
    },
    "matrix.cells.mass": {"verdict": "objection", "reason": "the code is missing"},
    "matrix.scope": {"verdict": "objection", "proposal": {"item": "matrix.scope", "action": "keep", "search": SEARCH}},
    "implementations": {"verdict": "objection", "reason": "an implementation is missing"},
}
OWN_ANSWER = {"item": "claims.result", "action": "add", "value": {"text": "Every collision resolved"}, "quotes": [CONTACT]}
# The worker's answer with another search for claims.result, written while a call runs
REPLACED = {BETA: [{**WORKER[BETA][0], "search": "Replaced while the stage ran"}, *WORKER[BETA][1:]], EPSILON: WORKER[EPSILON]}


# ---------------------------------------------------------------- the transition table
def _judged(mark: str, *, gated: bool = True) -> model.Judged:
    candidate = model.Candidate(item="claims.result", action="keep", search=f"search {mark}")
    binding = schema.EvidenceBinding(pdf_sha256="a" * 64, pages_sha256="b" * 64, extractor="x")
    result: model.Gated | model.Refused = (
        model.Gated(item="claims.result", ref=mark * 64, candidate=candidate, value=None, binding=binding)
        if gated
        else model.Refused(item="claims.result", ref=mark * 64, reasons=[f"refused {mark}"])
    )
    return model.Judged(work=BETA, item="claims.result", candidate=candidate, result=result)


W, W_REFUSED, C, C_REFUSED, OWN, OWN_REFUSED = (_judged(mark, gated=gated) for mark, gated in zip("123456", [True, False] * 3, strict=True))
ITEM = model.Item(
    id="claims.result", owner_kind="work", owner=BETA, path="claims.result", kind="statement", value=None, quote_required=False, cites=BETA
)
OK = model.Verdict(work=BETA, item="claims.result", ref="1" * 64, verdict="ok", reason="holds")
OBJECTION = model.Verdict(work=BETA, item="claims.result", ref="1" * 64, verdict="objection", reason="wrong")


def _reply(kind: model.ReplyKind, mark: str) -> model.Reply:
    return model.Reply(work=BETA, item="claims.result", ref=mark * 64, reply=kind, reason=None if kind == "adopt" else "because")


def _route(**given: model.Judged | model.Verdict | model.Reply | model.Decision | None) -> tuple[str, list[str]]:
    """Return the state or waited-for stage and the marks of the accepted ref or the arbiter's options."""
    result = stages.transition(stages.Facts(BETA, "claims.result", ITEM, model.Models.model_validate(MODELS), **given))
    if isinstance(result, stages.Pending):
        return result.stage, [option.ref[0] for option in result.options]
    return result.state, [result.ref[0]] if result.ref else []


def test_a_worker_position_without_verdict_waits_for_the_checker() -> None:
    assert _route(worker=W) == ("checker", [])


def test_a_gated_worker_position_the_checker_confirms_is_accepted() -> None:
    assert _route(worker=W, verdict=OK) == ("accepted", ["1"])


@pytest.mark.parametrize(
    ("reply", "answer", "route"),
    [
        (None, None, ("correction", [])),
        (_reply("adopt", "3"), None, ("accepted", ["3"])),
        (_reply("answer", "1"), OWN, ("arbiter", ["5", "3"])),
        (_reply("answer", "1"), OWN_REFUSED, ("arbiter", ["1", "3"])),
        (_reply("keep", "1"), None, ("arbiter", ["1", "3"])),
    ],
)
def test_an_objection_with_a_gated_proposal_goes_to_the_correction_round(
    reply: model.Reply | None, answer: model.Judged | None, route: tuple[str, list[str]]
) -> None:
    assert _route(worker=W, verdict=OBJECTION, checker=C, reply=reply, answer=answer) == route


@pytest.mark.parametrize(
    ("proposal", "reply", "answer", "route"),
    [
        (C_REFUSED, _reply("keep", "1"), None, ("arbiter", ["1"])),
        (None, _reply("answer", "1"), OWN, ("arbiter", ["5"])),
        (None, _reply("answer", "1"), OWN_REFUSED, ("arbiter", ["1"])),
    ],
)
def test_an_objection_without_a_gated_proposal_offers_the_worker_or_decline(
    proposal: model.Judged | None,
    reply: model.Reply,
    answer: model.Judged | None,
    route: tuple[str, list[str]],
) -> None:
    assert _route(worker=W, verdict=OBJECTION, checker=proposal, reply=reply, answer=answer) == route


@pytest.mark.parametrize(
    ("reply", "answer", "route"),
    [
        (_reply("adopt", "3"), None, ("accepted", ["3"])),
        (_reply("answer", "2"), OWN, ("arbiter", ["5", "3"])),
        (_reply("answer", "2"), OWN_REFUSED, ("arbiter", ["3"])),
    ],
)
def test_a_refused_worker_position_with_a_gated_proposal_goes_to_the_correction_round(
    reply: model.Reply,
    answer: model.Judged | None,
    route: tuple[str, list[str]],
) -> None:
    assert _route(worker=W_REFUSED, verdict=OBJECTION, checker=C, reply=reply, answer=answer) == route


@pytest.mark.parametrize(("verdict", "proposal"), [(OBJECTION, C_REFUSED), (OK, None)])
def test_a_refused_worker_position_without_a_gated_proposal_is_refused(verdict: model.Verdict, proposal: model.Judged | None) -> None:
    result = stages.transition(stages.Facts(BETA, "claims.result", ITEM, model.Models.model_validate(MODELS), W_REFUSED, verdict, proposal))
    assert isinstance(result, model.ItemOutcome)
    assert (result.state, result.reasons[0]) == ("refused", "worker: refused 2")


@pytest.mark.parametrize(
    ("reply", "route"),
    [(None, ("correction", [])), (_reply("adopt", "3"), ("accepted", ["3"])), (_reply("reject", "3"), ("arbiter", ["3"]))],
)
def test_a_checker_only_addition_is_adopted_or_goes_to_the_arbiter(reply: model.Reply | None, route: tuple[str, list[str]]) -> None:
    assert _route(checker=C, reply=reply) == route


@pytest.mark.parametrize(("choice", "route"), [("3" * 64, ("accepted", ["3"])), ("decline", ("declined", []))])
def test_the_arbiter_accepts_an_offered_ref_or_declines(choice: str, route: tuple[str, list[str]]) -> None:
    decision = model.Decision(work=BETA, item="claims.result", choice=choice, reason="decided")
    assert _route(worker=W, verdict=OBJECTION, checker=C, reply=_reply("keep", "1"), decision=decision) == route
    result = stages.transition(
        stages.Facts(BETA, "claims.result", ITEM, model.Models.model_validate(MODELS), W, OBJECTION, C, _reply("keep", "1"), None, decision)
    )
    assert isinstance(result, model.ItemOutcome)
    assert (result.decided, result.reasons) == ({"worker": "worker-model", "checker": "checker-model", "arbiter": "arbiter-model"}, ["decided"])


# ---------------------------------------------------------------- the file protocol
def _write_project(root: Path, cache: Path) -> Path:
    """Write the in-memory project to a folder; a work with page texts gets a PDF of fake bytes and a cache file for them."""
    project = root / "demo"
    for name in ("taxonomy", "works", "resources", "pdfs"):
        (project / name).mkdir(parents=True)
    store.write_record(project / "project.yaml", PROJECT.settings)
    for field in dataclasses.fields(store.Taxonomy):
        store.write_record(project / "taxonomy" / f"{field.name}.yaml", list(getattr(PROJECT.taxonomy, field.name)))
    for key, work in PROJECT.works.items():
        data = work.model_dump(mode="json")
        if key in PAGES:
            pdf = f"%PDF fake {key}".encode()
            data["metadata"]["pdf"]["sha256"] = sha256 = hashlib.sha256(pdf).hexdigest()
            (project / "pdfs" / f"{key}.pdf").write_bytes(pdf)
            _cache(cache, sha256, PAGES[key])
        store.write_record(project / "works" / f"{key}.yaml", schema.Work.model_validate(data))
    for key, resource in PROJECT.resources.items():
        store.write_record(project / "resources" / f"{key}.yaml", resource)
    return project


def _cache(cache: Path, sha256: str, pages: tuple[str, ...]) -> None:
    record = {"sha256": sha256, "extractor": text.TEXT_LAYER, "pages_sha256": text._pages_sha256(pages), "pages": list(pages)}
    (cache / f"{sha256}.json").write_text(json.dumps(record), encoding="utf-8")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclasses.dataclass(frozen=True)
class Chain:
    """A group of the demo project: the project, cache and run folders under one root."""

    root: Path

    @property
    def project(self) -> Path:
        """The project folder."""
        return self.root / "demo"

    @property
    def cache(self) -> Path:
        """The page-text cache folder."""
        return self.root / "cache"

    @property
    def run(self) -> Path:
        """The run folder."""
        return self.root / "runs" / "run-1"

    @property
    def folder(self) -> Path:
        """The group folder."""
        return self.run / GROUP

    def call[T](self, step: Callable[[Path, Path, str, Path], T]) -> T:
        """Run a stage function on the group."""
        return step(self.project, self.run, GROUP, self.cache)

    def ingest(self, stage: str) -> None:
        """Ingest a stage's answer, the worker's with the prepared models."""
        if stage == "worker":
            stages.ingest_worker(self.project, self.run, GROUP, self.cache, MODELS)
        else:
            self.call(getattr(stages, f"ingest_{stage}"))

    def task(self, stage: str) -> dict[str, Any]:
        """Return the task a stage's prepare wrote."""
        found = store.read_yaml(self.folder / f"{stage}.task.yaml")
        assert isinstance(found, dict)
        return found

    def answer(self, stage: str, data: Mapping[str, Any]) -> None:
        """Write a stage's answer as a model would."""
        (self.folder / f"{stage}.answer.yaml").write_text(yaml.safe_dump(dict(data), allow_unicode=True, sort_keys=False), encoding="utf-8")

    def written(self, stage: str) -> list[bool]:
        """Whether the stage's gated file and record exist."""
        return [(self.folder / f"{stage}.{suffix}").exists() for suffix in ("gated.yaml", "record.json")]


def _checker_answer(chain: Chain, objections: Mapping[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Return verdicts ok for every position but the objected ones, and the completeness verdicts of BETA."""
    verdicts = [
        {"work": entry["work"], "item": entry["item"], "ref": entry["ref"], "verdict": "ok", "reason": "holds"}
        | (objections or {}).get(entry["item"], {})
        for entry in chain.task("checker")["positions"]
    ]
    additions = [ADDITION] if objections else []
    return {
        "verdicts": verdicts,
        "completeness": [{"work": BETA, "slot": slot, "proposals": additions if slot == "relations" else []} for slot in manifest.SLOTS],
    }


def _replies(chain: Chain) -> list[dict[str, Any]]:
    """Return a reply of every kind but one keep per dispute: an answer, an adoption, two keeps and a rejection."""
    disputes = {entry["item"]: entry for entry in chain.task("correction")["disputes"]}
    assert list(disputes["relations+n1"]["replies"]) == ["adopt", "reject"]

    def ref(item: str, side: str) -> str:
        return disputes[item][side]["ref"]

    return [
        {"work": BETA, "item": "claims.result", "ref": ref("claims.result", "worker"), "reply": "answer", "candidate": OWN_ANSWER, "reason": "own"},
        {"work": BETA, "item": "matrix.scope", "ref": ref("matrix.scope", "checker"), "reply": "adopt"},
        {"work": BETA, "item": "matrix.cells.mass", "ref": ref("matrix.cells.mass", "worker"), "reply": "keep", "reason": "no code fits"},
        {"work": BETA, "item": "implementations", "ref": ref("implementations", "worker"), "reply": "keep", "reason": "all are listed"},
        {"work": BETA, "item": "relations+n1", "ref": ref("relations+n1", "checker"), "reply": "reject", "reason": "not used"},
    ]


def _decisions(chain: Chain) -> list[dict[str, Any]]:
    """Return decisions for the checker's proposals and the worker's slot, and a decline of the cell."""
    cases = {entry["item"]: entry["options"] for entry in chain.task("arbiter")["cases"]}

    def ref(item: str, role: str) -> str:
        return next(option["ref"] for option in cases[item] if option["role"] == role)

    return [
        {"work": BETA, "item": "claims.result", "choice": ref("claims.result", "checker"), "reason": "the quote supports it"},
        {"work": BETA, "item": "matrix.cells.mass", "choice": "decline", "reason": "no code fits"},
        {"work": BETA, "item": "implementations", "choice": ref("implementations", "worker"), "reason": "complete"},
        {"work": BETA, "item": "relations+n1", "choice": ref("relations+n1", "checker"), "reason": "the method is used"},
    ]


ANSWERS: dict[str, Callable[[Chain], dict[str, Any]]] = {
    "worker": lambda _: {"candidates": json.loads(json.dumps(WORKER))},
    "checker": _checker_answer,
    "correction": lambda chain: {"replies": _replies(chain)},
    "arbiter": lambda chain: {"decisions": _decisions(chain)},
}
BEFORE = {"worker": "prepared", "checker": "checking", "correction": "correcting", "arbiter": "arbitrating"}  # the copy each answer needs


@pytest.fixture(scope="module")
def templates(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Build the chains once and keep a copy of their folders before each stage's answer and when finished.

    `checking` follows the worker's plain answer; `correcting`, `arbitrating` and `finished` follow the answer whose
    matrix.scope the gate refuses, the checker's objections, the replies and the decisions above.
    """
    base = tmp_path_factory.mktemp("templates")
    saved: dict[str, Path] = {}
    built = Chain(base / "build")
    built.cache.mkdir(parents=True)
    _write_project(built.root, built.cache)
    assert stages.prepare_worker(built.project, KEYS, built.run, GROUP, built.cache, MODELS) == built.folder
    saved["prepared"] = shutil.copytree(built.root, base / "prepared")
    plain = Chain(shutil.copytree(built.root, base / "plain"))
    plain.answer("worker", {"candidates": WORKER})
    plain.ingest("worker")
    assert plain.call(stages.prepare_checker) == plain.folder / "checker.task.yaml"
    saved["checking"] = shutil.copytree(plain.root, base / "checking")
    built.answer("worker", {"candidates": SCOPE_REFUSED})
    built.ingest("worker")
    built.call(stages.prepare_checker)
    built.answer("checker", _checker_answer(built, OBJECTIONS))
    built.ingest("checker")
    assert built.call(stages.prepare_correction) == built.folder / "correction.task.yaml"
    saved["correcting"] = shutil.copytree(built.root, base / "correcting")
    built.answer("correction", {"replies": _replies(built)})
    built.ingest("correction")
    assert built.call(stages.prepare_arbiter) == built.folder / "arbiter.task.yaml"
    saved["arbitrating"] = shutil.copytree(built.root, base / "arbitrating")
    built.answer("arbiter", {"decisions": _decisions(built)})
    built.ingest("arbiter")
    built.call(stages.finish)
    saved["finished"] = shutil.copytree(built.root, base / "finished")
    return saved


@pytest.fixture
def at(templates: Mapping[str, Path], tmp_path: Path) -> Callable[[str], Chain]:
    """Return a function that copies the chain kept at a stage boundary into the test's own folder."""
    return lambda name: Chain(shutil.copytree(templates[name], tmp_path / name))


def test_a_chain_through_every_stage_gives_every_terminal_state(at: Callable[[str], Chain]) -> None:
    prepared = at("prepared")
    assert sorted(path.name for path in prepared.folder.iterdir()) == [
        f"{EPSILON}.pages.txt",  # the identity item reads it; the work without PDF has none
        f"{BETA}.pages.txt",
        "manifest.yaml",
        "models.yaml",
        "worker.task.yaml",
    ]
    assert [path.name for path in prepared.run.iterdir()] == [GROUP]  # the preparation's hidden folder became the group
    chain = at("finished")
    outcome = chain.call(stages.verify_chain)
    assert model.GroupOutcome.model_validate(store.read_yaml(chain.folder / "outcome.yaml")) == outcome
    states = [(entry.work, entry.item, entry.state) for entry in outcome.items]
    accepted = ["claims.result", "claims.limit", "matrix.scope"]
    assert states == [
        *((BETA, item, "accepted") for item in accepted),
        (BETA, "matrix.cells.mass", "declined"),
        *((BETA, item, "accepted") for item in ("matrix.cells.energy", "implementations[B2]", "implementations", "relations", "relations+n1")),
        (BETA, "application_evidence", "accepted"),
        (EPSILON, "work", "unresolved"),
        (GAMMA, "work", "unresolved"),
    ]
    items = {entry.item: entry for entry in outcome.items}
    chosen = items["claims.result"].value
    assert isinstance(chosen, dict)
    assert chosen["text"] == "Contacts resolved"  # the checker's proposal, chosen by the arbiter
    assert items["claims.result"].decided == {"worker": "worker-model", "checker": "checker-model", "arbiter": "arbiter-model"}
    assert (items["matrix.scope"].candidate, items["claims.limit"].decided) == (
        model.Candidate.model_validate(OBJECTIONS["matrix.scope"]["proposal"]),
        {"worker": "worker-model", "checker": "checker-model"},
    )
    assert [(entry.work, entry.item, entry.value) for entry in outcome.identity] == [(EPSILON, "identity", IDENTITY)]
    assert [entry.reasons for entry in outcome.items if entry.state == "unresolved"] == [["not identified"], ["no PDF"]]
    record = model.StageRecord.model_validate_json((chain.folder / "checker.record.json").read_bytes())
    assert (sorted(record.bindings), record.upstream) == (sorted([ALPHA, BETA, EPSILON]), "worker")  # ALPHA: the added relation's target


def test_a_stage_record_binds_the_upstream_files_its_stage_read(at: Callable[[str], Chain]) -> None:
    data = (at("correcting").folder / "checker.record.json").read_bytes()
    record = model.StageRecord.model_validate_json(data)
    assert {"models.yaml", "worker.answer.yaml", "worker.gated.yaml", "worker.record.json", "checker.answer.yaml"} <= record.files.keys()
    assert "plan" not in json.loads(data)  # only a screening record binds a plan: the record of another pass keeps its format


def test_an_arbiter_case_carries_the_worker_reply_with_its_reason(at: Callable[[str], Chain]) -> None:
    cases = {case["item"]: case for case in at("arbitrating").task("arbiter")["cases"]}
    assert [option["role"] for option in cases["claims.result"]["options"]] == ["worker", "checker"]
    rejected = cases["relations+n1"]  # a checker-only addition the worker rejected: no objection, one option
    assert (rejected["objection"], rejected["reply"], rejected["reply_reason"], len(rejected["options"])) == (None, "reject", "not used", 1)


def test_a_chain_without_objection_skips_the_correction_and_arbiter_stages(at: Callable[[str], Chain]) -> None:
    chain = at("checking")
    chain.answer("checker", _checker_answer(chain))
    chain.ingest("checker")
    assert (chain.call(stages.prepare_correction), chain.call(stages.prepare_arbiter)) == (None, None)
    outcome = chain.call(stages.finish)
    assert {entry.state for entry in outcome.items if entry.work == BETA} == {"accepted"}
    record = model.StageRecord.model_validate_json((chain.folder / "outcome.record.json").read_bytes())
    others = sorted(path.name for path in chain.folder.iterdir() if path.name != "outcome.record.json")
    assert (record.upstream, sorted(record.files)) == ("checker", others)  # the outcome binds every file it read or wrote
    assert chain.call(stages.verify_chain) == outcome


def _slot_proposal(answer: dict[str, Any]) -> None:
    """Object to the kept relations slot with the addition the completeness verdict also proposes."""
    verdict = next(entry for entry in answer["verdicts"] if entry["item"] == "relations")
    verdict.update(verdict="objection", reason="a relation is missing", proposal=ADDITION)
    answer["completeness"][1]["proposals"] = [ADDITION]


def _reused_proposal(answer: dict[str, Any]) -> None:
    evidence = {"item": "application_evidence", "action": "add", "proposal": "n1", "value": {"role": "Test", "description": "d"}}
    answer["completeness"][1]["proposals"] = [ADDITION]
    answer["completeness"][2]["proposals"] = [evidence | {"quotes": [CONTACT]}]


def _slot_answer(answer: dict[str, Any]) -> None:
    """Answer the disputed implementations slot with an addition instead of a keep."""
    answer["replies"][3].update(reply="answer", candidate={"item": "implementations", "action": "add", "proposal": "n2"})


def _set(entries: str, index: int, **fields: object) -> Callable[[dict[str, Any]], object]:
    return lambda answer: answer[entries][index].update(fields)


def _drop(entries: str) -> Callable[[dict[str, Any]], object]:
    return lambda answer: answer[entries].pop(0)


def _repeat(entries: str) -> Callable[[dict[str, Any]], object]:
    return lambda answer: answer[entries].append(answer[entries][0])


def _work_entries(change: Callable[[list[dict[str, Any]]], object]) -> Callable[[dict[str, Any]], object]:
    """Return the change applied to BETA's candidates of the worker's answer."""
    return lambda answer: change(answer["candidates"][BETA])


@pytest.mark.parametrize(
    ("stage", "change", "message"),
    [
        pytest.param(
            "worker", _work_entries(lambda entries: entries.append({"item": "claims.x", "action": "keep"})), "unknown", id="worker-invented"
        ),
        pytest.param(
            "worker", _work_entries(lambda entries: entries.pop(0)), r"missing \[\('2021_Beta_Contact', 'claims.result'\)\]", id="worker-missing"
        ),
        pytest.param("worker", _work_entries(lambda entries: entries.append(entries[0])), r"repeated \[\(", id="worker-repeated"),
        pytest.param("worker", lambda answer: answer.update(notes="x"), "Extra inputs are not permitted", id="worker-schema"),
        pytest.param(
            "worker", _work_entries(lambda entries: entries[-2].update(action="remove")), "does not fit its unit", id="worker-slot-not-kept"
        ),
        pytest.param("checker", _repeat("verdicts"), r"verdicts missing \[\], unknown \[\], repeated", id="checker-repeated"),
        pytest.param("checker", _set("verdicts", 0, ref="0" * 64), "is not the worker's", id="checker-ref"),
        pytest.param("checker", _drop("completeness"), r"completeness verdicts missing \[\(", id="checker-completeness-missing"),
        pytest.param(
            "checker", _repeat("completeness"), r"completeness verdicts missing \[\], unknown \[\], repeated", id="checker-completeness-repeated"
        ),
        pytest.param("checker", _reused_proposal, "proposal ids repeated", id="checker-reused-proposal"),
        pytest.param("checker", _slot_proposal, "does not fit its unit", id="checker-slot-addition"),
        pytest.param("correction", _drop("replies"), r"replies missing \[\(", id="correction-missing"),
        pytest.param("correction", _repeat("replies"), r"replies missing \[\], unknown \[\], repeated", id="correction-repeated"),
        pytest.param(
            "correction", lambda answer: answer["replies"][2].update(ref=answer["replies"][0]["ref"]), "is not offered", id="correction-ref"
        ),
        pytest.param("correction", _slot_answer, "does not fit its unit", id="correction-slot-addition"),
        pytest.param("arbiter", _drop("decisions"), r"decisions missing \[\(", id="arbiter-missing"),
        pytest.param("arbiter", _repeat("decisions"), r"decisions missing \[\], unknown \[\], repeated", id="arbiter-repeated"),
        pytest.param("arbiter", _set("decisions", 0, choice="0" * 64), "is not offered", id="arbiter-choice"),
    ],
)
def test_a_stage_refuses_an_invalid_answer_and_publishes_nothing(
    at: Callable[[str], Chain], stage: str, change: Callable[[dict[str, Any]], object], message: str
) -> None:
    chain = at(BEFORE[stage])
    answer = ANSWERS[stage](chain)
    change(answer)
    chain.answer(stage, answer)
    with pytest.raises(stages.AnswerRefusedError, match=message):
        chain.ingest(stage)
    assert chain.written(stage) == [False, False]


def test_an_answer_replaced_while_its_stage_runs_is_refused(at: Callable[[str], Chain], monkeypatch: pytest.MonkeyPatch) -> None:
    chain = at("prepared")
    chain.answer("worker", {"candidates": WORKER})
    gate = review_gate.gate

    def replacing(*args: object, **kwargs: object) -> model.Gated | model.Refused:
        chain.answer("worker", {"candidates": REPLACED})  # between the parse of the answer and the record
        return gate(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(review_gate, "gate", replacing)
    with pytest.raises(ValueError, match=r"changed while.*worker\.answer\.yaml") as refused:
        chain.ingest("worker")
    assert not isinstance(refused.value, stages.AnswerRefusedError)  # a changed file, not the answer's content
    assert chain.written("worker") == [False, False]


def test_a_recorded_answer_refused_on_replay_is_no_answer_refusal(at: Callable[[str], Chain], monkeypatch: pytest.MonkeyPatch) -> None:
    def refusing(*_args: object) -> None:
        msg = "refused on replay"
        raise stages.AnswerRefusedError(msg)

    chain = at("finished")
    monkeypatch.setattr(stages, "_worker_units", refusing)  # as a stricter validation would refuse the recorded worker answer
    with pytest.raises(ValueError, match="refused on replay") as refused:
        chain.call(stages.verify_chain)
    assert not isinstance(refused.value, stages.AnswerRefusedError)


def test_an_answer_replaced_during_its_parse_is_parsed_from_the_bytes_its_record_binds(
    at: Callable[[str], Chain], monkeypatch: pytest.MonkeyPatch
) -> None:
    chain = at("prepared")
    chain.answer("worker", {"candidates": WORKER})
    path, read = chain.folder / "worker.answer.yaml", store.read_yaml
    recorded = path.read_bytes()

    def replacing(target: Path) -> object:
        if target != path:
            return read(target)
        chain.answer("worker", {"candidates": REPLACED})  # replaced while the store reads it, restored afterwards
        try:
            return read(target)
        finally:
            path.write_bytes(recorded)

    with monkeypatch.context() as patch:
        patch.setattr(store, "read_yaml", replacing)
        chain.ingest("worker")
    assert chain.call(stages.prepare_checker) == chain.folder / "checker.task.yaml"  # the gated file equals the replay of the recorded answer


def test_an_input_changed_before_the_record_is_published_is_refused(at: Callable[[str], Chain], monkeypatch: pytest.MonkeyPatch) -> None:
    chain = at("prepared")
    chain.answer("worker", {"candidates": WORKER})
    write = common.files.write_new_text

    def changing(path: Path, text: str) -> None:
        write(path, text)
        if path.name == "worker.gated.yaml":  # after the last read of the owner record, before the record is published
            _retitle(chain.project, BETA)

    monkeypatch.setattr(common.files, "write_new_text", changing)
    with pytest.raises(ValueError, match=rf"changed while.*works/{BETA}\.yaml"):
        chain.ingest("worker")
    assert chain.written("worker") == [True, False]  # a gated file without its record: the stage did not happen


def test_a_worker_ingest_with_models_other_than_prepared_is_refused(at: Callable[[str], Chain]) -> None:
    chain = at("prepared")
    chain.answer("worker", {"candidates": WORKER})
    other = model.Models.model_validate(MODELS | {"worker": model.ModelConfig(model="other-model", effort="high")})
    store.write_record(chain.folder / "models.yaml", other)
    with pytest.raises(ValueError, match=r"models\.yaml differs"):
        chain.ingest("worker")
    assert chain.written("worker") == [False, False]


@pytest.mark.parametrize("kind", ["absolute", "parent", "symlink"])
def test_a_group_that_is_no_real_folder_directly_in_the_run_folder_is_refused(at: Callable[[str], Chain], kind: str) -> None:
    chain = at("prepared")
    chain.answer("worker", {"candidates": WORKER})
    (chain.run / "linked").symlink_to(chain.folder, target_is_directory=True)
    group = {"absolute": str(chain.folder), "parent": f"../{chain.run.name}/{GROUP}", "symlink": "linked"}[kind]
    with pytest.raises(ValueError, match="real directory directly in the run folder"):
        stages.ingest_worker(chain.project, chain.run, group, chain.cache, MODELS)
    assert chain.written("worker") == [False, False]


def test_an_existing_group_and_a_run_folder_inside_the_project_are_refused(at: Callable[[str], Chain]) -> None:
    chain = at("prepared")
    with pytest.raises(FileExistsError, match="exists"):
        stages.prepare_worker(chain.project, KEYS, chain.run, GROUP, chain.cache, MODELS)
    with pytest.raises(ValueError, match="outside the project folder"):
        stages.prepare_worker(chain.project, KEYS, chain.project / "runs", "g2", chain.cache, MODELS)
    with pytest.raises(ValueError, match="1 to 4 distinct works"):
        stages.prepare_worker(chain.project, [BETA, BETA], chain.run, "g2", chain.cache, MODELS)
    for name in ("../g2", "apply", "apply.abandoned.3"):  # the last two are the names apply reserves in a run folder
        with pytest.raises(ValueError, match="group name"):
            stages.prepare_worker(chain.project, KEYS, chain.run, name, chain.cache, MODELS)


def test_an_interrupted_preparation_leaves_no_group_and_its_files_in_a_hidden_folder(
    at: Callable[[str], Chain], monkeypatch: pytest.MonkeyPatch
) -> None:
    chain = at("prepared")
    write = common.files.write_new_text

    def interrupted(path: Path, text: str) -> None:
        if path.name == "worker.task.yaml":
            raise SystemExit(128 + 15)  # a cancellation while the preparation writes its last file
        write(path, text)

    monkeypatch.setattr(common.files, "write_new_text", interrupted)
    with pytest.raises(SystemExit):
        stages.prepare_worker(chain.project, KEYS, chain.run, "g2", chain.cache, MODELS)
    hidden = [path for path in chain.run.iterdir() if path.name.startswith(stages.PREPARING)]
    assert not (chain.run / "g2").exists()
    assert [sorted(path.name for path in folder.iterdir()) for folder in hidden] == [
        [f"{EPSILON}.pages.txt", f"{BETA}.pages.txt", "manifest.yaml", "models.yaml"]
    ]


def _retitle(project: Path, key: str) -> None:
    path = project / "works" / f"{key}.yaml"
    work = schema.Work.model_validate(store.read_yaml(path))
    store.write_record(path, work.model_copy(update={"display": work.display.model_copy(update={"title": "Changed"})}))


def _edit_pages(chain: Chain) -> None:
    sha256 = hashlib.sha256((chain.project / "pdfs" / f"{BETA}.pdf").read_bytes()).hexdigest()
    _cache(chain.cache, sha256, (PAGES[BETA][0], "Second page, extracted again."))


def _append_blocks(chain: Chain) -> None:
    """Mark the block as appended: a taxonomy edit the vocabulary does not show."""
    path = chain.project / "taxonomy" / "building_blocks.yaml"
    blocks = TypeAdapter(list[schema.BuildingBlock]).validate_python(store.read_yaml(path))
    store.write_record(path, [block.model_copy(update={"appended": True}) for block in blocks])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda chain: (chain.folder / "worker.task.yaml").write_text("instructions: []\n"), "files differ.*worker.task.yaml"),
        (lambda chain: (chain.folder / "outcome.yaml").write_text("run: edited\n"), "files differ.*outcome.yaml"),
        (lambda chain: _retitle(chain.project, BETA), f"owners differ.*works/{BETA}.yaml"),
        (lambda chain: _retitle(chain.project, DELTA), f"targets differ.*works/{DELTA}.yaml"),
        (_edit_pages, f"bindings differ.*{BETA}"),
        (_append_blocks, "taxonomy differ.*building_blocks.yaml"),
        (lambda chain: (chain.folder / "outcome.record.json").unlink(), "missing.*outcome.record.json"),
    ],
    ids=["task", "outcome", "owner", "target", "binding", "taxonomy", "record"],
)
def test_verify_chain_refuses_a_changed_or_missing_file_record_or_pdf_binding(
    at: Callable[[str], Chain], change: Callable[[Chain], object], message: str
) -> None:
    chain = at("finished")
    change(chain)
    with pytest.raises(ValueError, match=message):
        chain.call(stages.verify_chain)


def test_verify_chain_refuses_a_file_changed_after_the_replay(at: Callable[[str], Chain], monkeypatch: pytest.MonkeyPatch) -> None:
    chain = at("finished")
    dump = store.dump_record

    def changing(record: BaseModel | Sequence[BaseModel]) -> str:
        if isinstance(record, model.GroupOutcome):  # the outcome rebuilt after the replay of every stage
            chain.answer("worker", {"candidates": REPLACED})
        return dump(record)

    monkeypatch.setattr(store, "dump_record", changing)
    with pytest.raises(ValueError, match=r"changed while.*worker\.answer\.yaml"):
        chain.call(stages.verify_chain)


def _rehash(chain: Chain) -> None:
    """Rewrite every record's file digests and upstream digest from the current files, as a forger of the whole chain would."""
    upstream = None
    for stage in ("worker", "checker", "correction", "arbiter", "outcome"):
        path = chain.folder / f"{stage}.record.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        record["files"] = {name: _sha256(chain.folder / name) for name in record["files"]}
        record["upstream_sha256"] = upstream
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        upstream = _sha256(path)


def _edit(name: str, change: Callable[[Any], object]) -> Callable[[Chain], None]:
    """Return a rewrite of a group file with the change applied to its YAML data."""

    def edit(chain: Chain) -> None:
        path = chain.folder / name
        data = store.read_yaml(path)
        change(data)
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")

    return edit


def _instruct(task: dict[str, Any]) -> None:
    """Give a task another first instruction."""
    task["instructions"][0] = "Keep every item as it is."


def _forge(entries: list[Any]) -> None:
    """Replace the worker's candidate of claims.result, which the arbiter overruled, under its old ref."""
    for candidate in (entries[0]["candidate"], entries[0]["result"]["candidate"]):
        candidate["search"] = "A forged search"


def _forge_doi(chain: Chain) -> None:
    """Replace the DOI of the accepted identity proposal in its gated result and in the outcome alike."""

    def gated(entries: list[Any]) -> None:
        next(entry for entry in entries if entry["item"] == "identity")["result"]["value"]["doi"] = "10.9/forged"

    _edit("worker.gated.yaml", gated)(chain)
    _edit("outcome.yaml", lambda outcome: outcome["identity"][0]["value"].update(doi="10.9/forged"))(chain)


def _gate_refusal(entries: list[Any]) -> None:
    """Turn the gate's refusal of the worker's matrix.scope, which the checker's adopted proposal replaced, into a gated result."""
    refused = next(entry for entry in entries if entry["item"] == "matrix.scope")
    binding = next(entry["result"]["binding"] for entry in entries if entry["work"] == BETA and "binding" in entry["result"])
    result = refused["result"]
    refused["result"] = {"item": result["item"], "ref": result["ref"], "candidate": refused["candidate"], "value": None, "binding": binding}


@pytest.mark.parametrize(
    ("change", "name"),
    [
        (_edit("worker.task.yaml", _instruct), "worker.task.yaml"),
        (_edit("checker.task.yaml", _instruct), "checker.task.yaml"),
        (_edit("worker.gated.yaml", _forge), "worker.gated.yaml"),
        (_edit("worker.gated.yaml", lambda entries: entries.append(entries[0])), "worker.gated.yaml"),
        (_edit("worker.gated.yaml", lambda entries: entries[0]["result"]["binding"].update(pages_sha256="0" * 64)), "worker.gated.yaml"),
        (_forge_doi, "worker.gated.yaml"),
        (_edit("worker.gated.yaml", _gate_refusal), "worker.gated.yaml"),
    ],
    ids=["worker-task", "checker-task", "replaced", "repeated", "binding", "value", "refusal-gated"],
)
def test_verify_chain_refuses_a_task_or_gated_file_that_differs_from_its_replay(
    at: Callable[[str], Chain], change: Callable[[Chain], object], name: str
) -> None:
    chain = at("finished")
    change(chain)
    _rehash(chain)
    with pytest.raises(ValueError, match=rf"{re.escape(name)} differs from its replay"):
        chain.call(stages.verify_chain)


# ---------------------------------------------------------------- the metadata pass
# The worker's bundle: the submission year as publication year, which the gate passes (not a byline quote that leaves out an author)
INCOMPLETE = PUBLISHED | {
    "year": 2003,
    "year_quote": TITLE_PAGE | {"quote": "Published online 12 March 2004, received 3 May 2003"},
}


def _bibliographic_checker(chain: Chain) -> dict[str, Any]:
    """Return the checker's objection to the incomplete bundle with the complete one as its proposal, and no completeness verdict."""
    (position,) = chain.task("checker")["positions"]
    objection = {"verdict": "objection", "reason": "2003 is the submission year", "proposal": correct(PUBLISHED)}
    return {"verdicts": [{"work": KAPPA, "item": position["item"], "ref": position["ref"]} | objection], "completeness": []}


@pytest.fixture(scope="module")
def bibliographic(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Build a metadata group of KAPPA and GAMMA (no PDF) up to its correction round; keep it prepared and before the replies."""
    base = tmp_path_factory.mktemp("bibliographic")
    built = Chain(base / "build")
    built.cache.mkdir(parents=True)
    _write_project(built.root, built.cache)
    stages.prepare_worker(built.project, [KAPPA, GAMMA], built.run, GROUP, built.cache, MODELS, items="metadata")
    saved = {"prepared": shutil.copytree(built.root, base / "prepared")}
    built.answer("worker", {"candidates": {KAPPA: [correct(INCOMPLETE)]}})
    stages.ingest_worker(built.project, built.run, GROUP, built.cache, MODELS, items="metadata")
    built.call(stages.prepare_checker)
    built.answer("checker", _bibliographic_checker(built))
    built.ingest("checker")
    built.call(stages.prepare_correction)
    saved["correcting"] = shutil.copytree(built.root, base / "correcting")
    return saved


def _settle_dispute(chain: Chain, reply: str) -> None:
    """Reply to the one dispute, adopting the checker's bundle or keeping the worker's, and ingest it."""
    (dispute,) = chain.task("correction")["disputes"]
    side = "checker" if reply == "adopt" else "worker"
    chain.answer("correction", {"replies": [{"work": KAPPA, "item": dispute["item"], "ref": dispute[side]["ref"], "reply": reply, "reason": "r"}]})
    chain.ingest("correction")


def test_a_metadata_group_shows_the_first_two_pages_each_alone_and_no_vocabulary(bibliographic: Mapping[str, Path], tmp_path: Path) -> None:
    chain = Chain(shutil.copytree(bibliographic["prepared"], tmp_path / "prepared"))
    assert sorted(path.name for path in chain.folder.iterdir()) == [f"{KAPPA}.pages.txt", "manifest.yaml", "models.yaml", "worker.task.yaml"]
    pages = (chain.folder / f"{KAPPA}.pages.txt").read_text(encoding="utf-8")
    assert (pages.count("=== page "), "=== page 2 ===\nLattice models are reviewed" in pages, "References" in pages) == (2, True, False)
    task = chain.task("worker")
    assert (task["vocabulary"], task["targets"], task["instructions"][0].startswith("Decide the title-page bibliography")) == (None, [], True)
    chain.answer("worker", {"candidates": {KAPPA: [correct(PUBLISHED)]}})
    with pytest.raises(ValueError, match="differs"):  # the statement pass's ingest of a metadata group
        chain.ingest("worker")


def test_the_metadata_tasks_state_where_quotes_and_reasons_go_and_that_a_refused_position_gets_an_objection(
    bibliographic: Mapping[str, Path],
) -> None:
    chain = Chain(bibliographic["correcting"])  # read only
    tasks = [chain.task(stage)["instructions"] for stage in ("worker", "checker", "correction")]
    value = "The quotes stand only in the value (title_quote, byline_quote, year_quote); quotes, cited, premise and search stay out."
    reason = "In a candidate, reason goes only with reject; every verdict gives its reason."  # a verdict's reason is required
    refused = "A position the gate refused gets an objection, with a proposal where you can, never ok."
    assert [(value in task, reason in task) for task in tasks] == [(True, True)] * 3
    assert refused in tasks[1]


def test_the_metadata_tasks_state_the_byline_rules_the_gate_applies_and_the_statement_tasks_keep_the_minimum(
    bibliographic: Mapping[str, Path], templates: Mapping[str, Path]
) -> None:
    minimum = f"at least {evidence.quotes.MIN_QUOTE_CHARS} letters and digits"  # the title and year quotes keep it
    metadata = [" ".join(Chain(bibliographic["correcting"]).task(stage)["instructions"]) for stage in ("worker", "checker", "correction")]
    tokens = ("byline_quote no minimum", minimum, "IEEE", "e-mail", "starting with the same letter", "only initials added", "another script")
    assert [[token in task for token in tokens] for task in metadata] == [[True] * len(tokens)] * 3
    statements = [" ".join(Chain(templates["correcting"]).task(stage)["instructions"]) for stage in ("worker", "checker", "correction")]
    assert [(minimum in task, "no minimum" in task) for task in statements] == [(True, False)] * 3


def test_a_checker_ok_for_a_refused_metadata_position_is_refused(bibliographic: Mapping[str, Path], tmp_path: Path) -> None:
    chain = Chain(shutil.copytree(bibliographic["prepared"], tmp_path / "prepared"))
    chain.answer("worker", {"candidates": {KAPPA: [{"item": manifest.BIBLIOGRAPHY, "action": "reject", "reason": "no byline"}]}})
    stages.ingest_worker(chain.project, chain.run, GROUP, chain.cache, MODELS, items="metadata")
    chain.call(stages.prepare_checker)
    (position,) = chain.task("checker")["positions"]
    assert position["state"] == "refused"
    ok = {"work": KAPPA, "item": position["item"], "ref": position["ref"], "verdict": "ok", "reason": "holds"}
    chain.answer("checker", {"verdicts": [ok], "completeness": []})
    with pytest.raises(stages.AnswerRefusedError, match="ok needs a gated position"):
        chain.ingest("checker")
    assert chain.written("checker") == [False, False]


def test_the_correction_adopts_the_checker_bundle_without_the_arbiter(bibliographic: Mapping[str, Path], tmp_path: Path) -> None:
    chain = Chain(shutil.copytree(bibliographic["correcting"], tmp_path / "correcting"))
    _settle_dispute(chain, "adopt")
    assert chain.call(stages.prepare_arbiter) is None
    outcome = chain.call(stages.finish)
    assert chain.call(stages.verify_chain) == outcome
    accepted, unresolved = outcome.items
    assert (accepted.work, accepted.state, accepted.decided, unresolved.work, unresolved.reasons) == (
        KAPPA,
        "accepted",
        {"worker": "worker-model", "checker": "checker-model"},
        GAMMA,
        ["no PDF"],
    )
    assert isinstance(accepted.value, dict)
    assert (accepted.value["authors"], accepted.value["year"]) == (["Karl Kappa", "Lena Lambda", "Mia Mu"], 2004)
    record = model.StageRecord.model_validate_json((chain.folder / "outcome.record.json").read_bytes())
    assert record.items == "metadata"


@pytest.mark.parametrize("choice", ["worker", "decline", "unoffered"])
def test_the_arbiter_selects_an_offered_bundle_or_declines(bibliographic: Mapping[str, Path], tmp_path: Path, choice: str) -> None:
    chain = Chain(shutil.copytree(bibliographic["correcting"], tmp_path / "correcting"))
    _settle_dispute(chain, "keep")
    chain.call(stages.prepare_arbiter)
    (case,) = chain.task("arbiter")["cases"]
    refs = {option["role"]: option["ref"] for option in case["options"]}
    chosen = {"worker": refs["worker"], "decline": "decline", "unoffered": "0" * 64}[choice]
    chain.answer("arbiter", {"decisions": [{"work": KAPPA, "item": case["item"], "choice": chosen, "reason": "decided"}]})
    if choice == "unoffered":
        with pytest.raises(stages.AnswerRefusedError, match="is not offered"):
            chain.ingest("arbiter")
        return
    chain.ingest("arbiter")
    accepted = chain.call(stages.finish).items[0]
    assert accepted.state == ("accepted" if choice == "worker" else "declined")
    assert accepted.candidate == (model.Candidate.model_validate(correct(INCOMPLETE)) if choice == "worker" else None)
