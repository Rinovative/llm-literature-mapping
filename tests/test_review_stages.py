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
    real folder directly in the run folder, of an existing group folder and of a run folder inside the project, and of
    a screening key that is no OpenAlex id (`../W1` beside a valid `W1.yaml` above the ledger) before that file is read
  - Check that a preparation becomes the group folder only complete: an interrupted one leaves no group folder and its
    files in a hidden folder
  - Check that an answer replaced during its parse and restored afterwards is parsed from the bytes its record binds
  - Check a metadata group: its first two pages each rendered alone, a task without vocabulary or targets, the refusal
    of the statement pass's ingest; records binding the seven taxonomy files and the vocabulary without its
    classification lists, as before the classification, so a vocabulary edit leaves the chain valid; worker, checker
    and correction tasks that state where quotes go and that a
    candidate's reason goes only with reject, and the checker's that a refused position gets an objection; that they
    exempt the byline quote from the minimum length, name the e-mail and IEEE annotations and the other version's name
    rule (only initials added), while the statement tasks keep the minimum; the refusal
    of a checker's ok for a position the gate refused; a checker's objection to a submission year, adopted without the
    arbiter; and the arbiter's choice of an offered bundle, its decline and the refusal of an unoffered ref
  - Check that `verify_chain` passes an untouched chain and refuses an edited task or outcome, a changed owner, target or
    taxonomy file, a changed PDF binding, a missing record, a file changed after the replay, and a task or gated file
    that differs from its replay (a task rewritten, a gated entry replaced under its ref, repeated, its binding or value
    replaced, a refusal turned into a gated result) even when every digest after them is updated
  - Check the image route: the closed admission list (its five codes spelt out and equal to the gate's), the page
    images bound to the PDF in the first reader's own folder, every rendered page bound also where the page texts list
    fewer, the blind identical tasks, agreement per compared field (not the region cues or the printed byline), the
    third reader and the open cases (bound to the readers' page images), the identity rule of a PDF without text (a
    surname in the title alone leaves it open), the gate's bundle rule on an agreed reading (a year of other than four
    digits, a title or a family blank once cleaned, a family with a digit or a separator leaving the work open with the
    gate's reason) and on both readings of the deciding pair (a line break in either reader's given name leaving it
    open), another version read as the identified authors but for case keeping the read names as the gate does
    (`Yaxin LI` read `Yaxin Li`), keeping the stored names of the identified authors, and without them splitting each
    at the printed family of its position, also one printed in another case or one into which accent folding joins
    two identified words (`O¨ ttinger` read `Öttinger`; another count of names, or a blank author, leaving it open),
    a `wrong` byline whose names still show the identified people keeping them (`K. Kappa`
    for `Karl Kappa`), the byline locator quoting the byline as the pair's first reading prints it (`Wang Wei`), the
    gate's casing of an agreed byline and title (all-capitals names stored as identified, a title alike but for case
    as the gate decides it), and the refusal of a changed or missing page image, the first reader's or a second
    reader's, before launch, at ingest, on resume and on replay, of a missing or replaced PDF before launch, at ingest
    and on resume, and of a page image substituted under a task edited to match, at ingest and by `verify_chain` over
    a chain forged alike; and the refusal of a further file in a reader's folder (the other reader's answer) at ingest
    and on replay, which removing it ends, also ahead of a malformed answer beside it (no `AnswerRefusedError`, the
    answer left in place), whose own refusal follows once the file is removed

Design principles:
  - The in-memory project of test_review_manifest written to a project folder, each PDF a few fake bytes whose page
    texts are served from a hand-written cache file, so no PDF is parsed; the PNG encoding is stubbed in every test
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
from test_review_manifest import ALPHA, BETA, DELTA, EPSILON, GAMMA, KAPPA, PAGES, PROJECT, ZETA

from llm_literature_mapping import common, evidence
from llm_literature_mapping.evidence import evidence_text as text
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.review import review_gate
from llm_literature_mapping.review import review_manifest as manifest
from llm_literature_mapping.review import review_model as model
from llm_literature_mapping.review import review_stages as stages

GROUP = "g1"
KEYS = [BETA, EPSILON, GAMMA]
MODELS = {role: model.ModelConfig(model=f"{role}-model", effort="high") for role in ("worker", "checker", "arbiter")}
CONTACT = {"page": 1, "place": "Abstract", "quote": "The contact model resolves every collision between two particles."}
TITLE = {"page": 1, "place": "Title", "quote": "Some unidentified paper title with several words"}
IDENTITY = {"branch": "lookup", "lookup": "title", "title": TITLE["quote"], "title_quote": TITLE}  # the query is the quote
SEARCH = "Pages 1 and 2 state nothing of it"
WORKER: dict[str, list[dict[str, Any]]] = {
    BETA: [
        *({"item": item, "action": "keep", "search": SEARCH} for item in ("claims.result", "claims.limit", "matrix.scope")),
        *({"item": item, "action": "keep", "search": SEARCH} for item in ("matrix.cells.mass", "matrix.cells.energy")),
        {"item": "implementations[B2]", "action": "keep", "quotes": [CONTACT]},
        *({"item": slot, "action": "keep"} for slot in manifest.SLOTS),
    ],
    EPSILON: [{"item": "identity", "action": "propose_identity", "value": IDENTITY}],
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
def _write_project(root: Path, cache: Path, *, classified: bool = True) -> Path:
    """Write the in-memory project; a work with page texts gets a fake PDF, a cache file and (`classified`) a current classification check."""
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
            if classified:  # a current classification check, so its item is offered only where a case removes it
                binding = schema.EvidenceBinding(pdf_sha256=sha256, pages_sha256=text._pages_sha256(PAGES[key]), extractor=text.TEXT_LAYER)
                digest = checks.item_digest(schema.Work.model_validate(data), "classification", binding)
                check = {"field": "classification", "outcome": "confirmed", "digest": digest, "evidence": binding.model_dump()}
                data["checks"] = [*data["checks"], check | {"worker": "w", "checker": "c", "run": "old"}]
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
        """Return the task a stage's prepare wrote, an image stage's in its reader's folder."""
        found = store.read_yaml(stages.place(self.folder, stage) / f"{stage}.task.yaml")
        assert isinstance(found, dict)
        return found

    def answer(self, stage: str, data: Mapping[str, Any]) -> None:
        """Write a stage's answer as a model would, an image stage's in its reader's folder."""
        text = yaml.safe_dump(dict(data), allow_unicode=True, sort_keys=False)
        (stages.place(self.folder, stage) / f"{stage}.answer.yaml").write_text(text, encoding="utf-8")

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
    assert [(entry.work, entry.item, entry.value) for entry in outcome.identity] == [(EPSILON, "identity", {"proposal": IDENTITY, "identity": None})]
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
    with pytest.raises(common.locks.LockError, match="inside the project folder"):
        stages.prepare_worker(chain.project, KEYS, chain.project / "runs", "g2", chain.cache, MODELS)
    with pytest.raises(ValueError, match="1 to 4 distinct works"):
        stages.prepare_worker(chain.project, [BETA, BETA], chain.run, "g2", chain.cache, MODELS)
    for name in ("../g2", "apply", "apply.abandoned.3"):  # the last two are the names apply reserves in a run folder
        with pytest.raises(ValueError, match="group name"):
            stages.prepare_worker(chain.project, KEYS, chain.run, name, chain.cache, MODELS)


def test_a_screening_key_that_is_no_openalex_id_is_refused_before_a_file_outside_the_ledger_is_read(
    at: Callable[[str], Chain], monkeypatch: pytest.MonkeyPatch
) -> None:
    chain = at("prepared")
    (chain.project / "candidates").mkdir()
    outside = chain.project / "W1.yaml"  # `candidates/../W1.yaml`: a valid W1 candidate above the ledger
    discovery = {"run": "r1", "route": "seed", "level": 0}
    store.write_record(outside, schema.Candidate.model_validate({"id": "W1", "title": "Title W1", "discoveries": [discovery]}))
    digest, noted = stages._digest, list[Path]()

    def noting(path: Path) -> str | None:  # every file a stage notes is hashed here
        noted.append(path.resolve())
        return digest(path)

    monkeypatch.setattr(stages, "_digest", noting)
    with pytest.raises(ValueError, match=r"candidate id '\.\./W1' does not match"):
        stages.prepare_worker(chain.project, ["../W1"], chain.run, "g2", chain.cache, MODELS, items="screening")
    assert outside.resolve() not in noted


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
        (_edit_pages, "manifest.yaml differs"),  # new page texts stale BETA's classification check: its item is offered now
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
    for stage in stages._STAGES:
        path = chain.folder / f"{stage}.record.json"
        if not path.exists():  # a skipped stage
            continue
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
    """Replace the title of the accepted identity lookup in its gated result and in the outcome alike."""

    def gated(entries: list[Any]) -> None:
        next(entry for entry in entries if entry["item"] == "identity")["result"]["value"]["proposal"]["title"] = "A forged title"

    _edit("worker.gated.yaml", gated)(chain)
    _edit("outcome.yaml", lambda outcome: outcome["identity"][0]["value"]["proposal"].update(title="A forged title"))(chain)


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


# what a metadata record bound before the classification: the seven taxonomy files and the vocabulary's fields then
SEVEN = ["guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "physics", "keywords"]
SHOWN = {"tiers", "clusters", "questions", "blocks", "physics", "method_tags", "matrix", "roles"}


def test_a_metadata_record_binds_what_it_bound_before_the_classification_so_a_vocabulary_edit_leaves_it_valid(
    bibliographic: Mapping[str, Path], tmp_path: Path
) -> None:
    """A metadata chain recorded before the classification replays; a statements chain binds the vocabularies (test_review_classification)."""
    chain = Chain(shutil.copytree(bibliographic["correcting"], tmp_path / "correcting"))
    whole = json.loads(model.canonical_json(model.vocabulary(store.load_project(chain.project), stages._RELATION_ROLES)))  # as it was digested
    vocabulary = hashlib.sha256(model.canonical_json({field: whole[field] for field in SHOWN}).encode("utf-8")).hexdigest()
    records = [model.StageRecord.model_validate_json((chain.folder / f"{stage}.record.json").read_bytes()) for stage in ("worker", "checker")]
    assert [(sorted(record.taxonomy), record.vocabulary) for record in records] == [(sorted(f"{name}.yaml" for name in SEVEN), vocabulary)] * 2
    store.write_record(chain.project / "taxonomy" / "methods.yaml", [schema.VocabularyEntry(name="Lattice flows", description="d")])
    _settle_dispute(chain, "adopt")  # its ingest replays the worker and checker records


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


# ---------------------------------------------------------------- the image route
def _outcome(item: str, state: str, *reasons: str) -> model.ItemOutcome:
    unit = {"work": KAPPA, "item": item, "owner_kind": "work", "owner": KAPPA, "path": item}
    return model.ItemOutcome.model_validate(unit | {"state": state, "reasons": list(reasons)})


ADMITTED = ("quote_not_verified", "title_not_attested", "byline_not_attested", "year_not_attested", "insufficient_evidence")


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        *((_outcome(manifest.BIBLIOGRAPHY, "refused", f"worker: {code}: d"), True) for code in ADMITTED),
        (_outcome(manifest.BIBLIOGRAPHY, "refused", "worker: title_not_attested: d", "checker: year_not_attested: d"), True),
        *(
            (_outcome(manifest.BIBLIOGRAPHY, "refused", f"worker: {code}: d"), False)
            for code in ("invalid_bundle", "invalid_evidence_page", "other_changes_publication", "invalid_citation_label", "invalid_record")
        ),
        (_outcome(manifest.BIBLIOGRAPHY, "refused", "worker: title_not_attested: d", "checker: invalid_bundle: d"), False),  # a mix
        (_outcome(manifest.BIBLIOGRAPHY, "refused"), False),
        (_outcome(manifest.BIBLIOGRAPHY, "declined", "worker: title_not_attested: d"), False),
        (_outcome("claims.result", "refused", "worker: quote_not_verified: d"), False),  # only the bibliography
        *((_outcome("work", "unresolved", scope), True) for scope in ("no_text", "mismatch")),
        *((_outcome("work", "unresolved", scope), False) for scope in ("not identified", "no PDF", "PDF not filed")),
    ],
)
def test_only_the_admitted_code_refusals_and_scopes_go_to_the_image_readers(outcome: model.ItemOutcome, *, expected: bool) -> None:
    assert frozenset(ADMITTED) == review_gate.IMAGE_ROUTE  # the closed list, spelt out
    assert stages.admitted(outcome) is expected


REGIONS = {"title": "centre, large type", "byline": "under the title", "version": "journal header"}
KAPPA_READ = {
    "status": "read",
    "page": 1,
    "version": "published",
    "title": "Lattice Models of Granular Flow: A Review",
    "names": [{"family": "Kappa", "given": "Karl"}, {"family": "Lambda", "given": "Lena"}, {"family": "Mu", "given": "Mia"}],
    "printed_byline": "Karl Kappa1, Lena Lambda2 and Mia Mu*",
    "year": 2004,
    "year_kind": "publication",
    "regions": REGIONS | {"year": "journal header"},
}
ZETA_READ = {"status": "read", "page": 1, "version": "other", "title": "Zeta scan", "names": [{"family": "Zeta", "given": "Zoe"}]}
ZETA_READ |= {"printed_byline": "Zoe Zeta", "byline": "compatible", "regions": REGIONS}
INSUFFICIENT = {"status": "insufficient_evidence", "reason": "the page shows no title"}
SHARED = MODELS | {"arbiter": MODELS["worker"]}  # the third reader would run a reader's model


def _fake_pngs(data: bytes, pages: int) -> tuple[bytes, ...]:
    return tuple(b"PNG " + data + f" page {page}".encode() for page in range(1, pages + 1))


@pytest.fixture(autouse=True)
def stubbed_render(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub the PNG encoding in every test: every call that builds or replays an image task renders the PDF again."""
    monkeypatch.setattr(evidence.ocr, "render_pngs", _fake_pngs)


def _imaging(root: Path, models: Mapping[str, model.ModelConfig], kappa: tuple[str, ...] = PAGES[KAPPA]) -> Chain:
    """Build a metadata group of KAPPA (refused: the worker rejects), ZETA (no text) and GAMMA (no PDF) up to the first reader's task.

    `kappa` are the page texts KAPPA's cache entry lists.
    """
    chain = Chain(root)
    chain.cache.mkdir(parents=True)
    _write_project(chain.root, chain.cache)
    _cache(chain.cache, _sha256(chain.project / "pdfs" / f"{KAPPA}.pdf"), kappa)
    stages.prepare_worker(chain.project, [KAPPA, ZETA, GAMMA], chain.run, GROUP, chain.cache, models, items="metadata")
    chain.answer("worker", {"candidates": {KAPPA: [{"item": manifest.BIBLIOGRAPHY, "action": "reject", "reason": "no year legible"}]}})
    stages.ingest_worker(chain.project, chain.run, GROUP, chain.cache, models, items="metadata")
    chain.call(stages.prepare_checker)
    (position,) = chain.task("checker")["positions"]
    objection = {"work": KAPPA, "item": position["item"], "ref": position["ref"], "verdict": "objection", "reason": "unread"}
    chain.answer("checker", {"verdicts": [objection], "completeness": []})
    chain.ingest("checker")
    assert (chain.call(stages.prepare_correction), chain.call(stages.prepare_arbiter)) == (None, None)
    task = stages.prepare_image(chain.project, chain.run, GROUP, chain.cache, "image_worker")
    assert task == chain.folder / "image_worker" / "image_worker.task.yaml"  # in the first reader's own folder
    return chain


@pytest.fixture(scope="module")
def imaging(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Build the image route once with distinct models and once with the arbiter on the worker's model, PNG encoding stubbed."""
    base = tmp_path_factory.mktemp("imaging")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(evidence.ocr, "render_pngs", _fake_pngs)
        return {name: _imaging(base / name, models).root for name, models in (("distinct", MODELS), ("shared", SHARED))}


def _image(chain: Chain, stage: str) -> Path | None:
    return stages.prepare_image(chain.project, chain.run, GROUP, chain.cache, stage)


def _read(chain: Chain, stage: str, readings: Mapping[str, Mapping[str, Any]]) -> None:
    """Answer an image stage with a reading per work, each of the image set its task binds, and ingest it."""
    bound = {entry["work"]: entry["binding"]["images_sha256"] for entry in chain.task(stage)["works"]}
    chain.answer(stage, {"readings": [{"work": key, "images": bound[key], **reading} for key, reading in readings.items()]})
    stages.ingest_image(chain.project, chain.run, GROUP, chain.cache, stage)


def _readers(chain: Chain, first: Mapping[str, Any], second: Mapping[str, Any], third: Mapping[str, Any] | None) -> model.ItemOutcome:
    """Run the readers on KAPPA (ZETA read alike by both) and return KAPPA's outcome, the chain replayed equal."""
    _read(chain, "image_worker", {KAPPA: first, ZETA: ZETA_READ})
    _image(chain, "image_checker")
    _read(chain, "image_checker", {KAPPA: second, ZETA: ZETA_READ})
    assert (_image(chain, "image_arbiter") is not None) == (third is not None)
    if third is not None:
        assert [entry["work"] for entry in chain.task("image_arbiter")["works"]] == [KAPPA]
        _read(chain, "image_arbiter", {KAPPA: third})
    outcome = chain.call(stages.finish)
    assert chain.call(stages.verify_chain) == outcome
    return next(entry for entry in outcome.items if entry.work == KAPPA)


def test_the_first_reader_gets_the_page_images_of_each_admitted_work_bound_to_its_pdf(imaging: Mapping[str, Path]) -> None:
    chain = Chain(imaging["distinct"])  # read only
    works, folder = {entry["work"]: entry for entry in chain.task("image_worker")["works"]}, chain.folder / "image_worker"
    assert {key: entry["images"] for key, entry in works.items()} == {key: [f"{key}.page1.png", f"{key}.page2.png"] for key in (KAPPA, ZETA)}
    pdf = (chain.project / "pdfs" / f"{KAPPA}.pdf").read_bytes()
    digests = "\n".join(_sha256(folder / name) for name in works[KAPPA]["images"])
    binding = schema.ImageBinding.model_validate(works[KAPPA]["binding"])
    assert (folder / f"{KAPPA}.page2.png").read_bytes() == _fake_pngs(pdf, 2)[1]
    assert binding == schema.ImageBinding(
        pdf_sha256=hashlib.sha256(pdf).hexdigest(),
        pages=[1, 2],
        images_sha256=hashlib.sha256(digests.encode()).hexdigest(),
        render=evidence.ocr.RENDER,
    )


def test_a_text_cache_of_fewer_pages_than_the_render_binds_every_rendered_page(tmp_path: Path) -> None:
    chain = _imaging(tmp_path / "chain", MODELS, PAGES[KAPPA][:1])  # the page texts list one page, the PDF renders two
    kappa = next(entry for entry in chain.task("image_worker")["works"] if entry["work"] == KAPPA)
    assert (kappa["images"], kappa["binding"]["pages"]) == ([f"{KAPPA}.page1.png", f"{KAPPA}.page2.png"], [1, 2])


YEAR_2003 = KAPPA_READ | {"year": 2003}


@pytest.mark.parametrize(
    ("first", "second", "third", "expected"),
    [
        (KAPPA_READ, KAPPA_READ, None, ("worker", "checker")),
        (YEAR_2003, KAPPA_READ, KAPPA_READ, ("checker", "arbiter")),
        (KAPPA_READ, YEAR_2003, KAPPA_READ, ("worker", "arbiter")),
        (YEAR_2003, KAPPA_READ, KAPPA_READ | {"year": 2005}, "the third reading agrees with neither"),
        (INSUFFICIENT, KAPPA_READ, KAPPA_READ, ("checker", "arbiter")),  # exactly one insufficient: the third decides
        (INSUFFICIENT, KAPPA_READ, INSUFFICIENT, "the third reading agrees with neither"),
        (INSUFFICIENT, INSUFFICIENT, None, "both readers insufficient_evidence"),
    ],
)
def test_two_agreeing_readings_decide_and_a_third_reads_only_when_the_two_differ(  # noqa: PLR0913 - the fixtures and one case
    imaging: Mapping[str, Path],
    tmp_path: Path,
    first: Mapping[str, Any],
    second: Mapping[str, Any],
    third: Mapping[str, Any] | None,
    expected: tuple[str, str] | str,
) -> None:
    kappa = _readers(Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain")), first, second, third)
    if isinstance(expected, str):  # open: a failed image recheck, bound to the readers' page images
        assert (kappa.state, isinstance(kappa.binding, schema.ImageBinding), expected in kappa.reasons[-1]) == ("refused", True, True)
        return
    decided = {"worker": f"{expected[0]}-model", "checker": f"{expected[1]}-model"} | ({"arbiter": "arbiter-model"} if third else {})
    shown = (kappa.state, kappa.item, kappa.decided, kappa.reasons[0])
    assert shown == ("accepted", manifest.BIBLIOGRAPHY, decided, "verified by agent on the title-page images")
    assert isinstance(kappa.binding, schema.ImageBinding)
    assert isinstance(kappa.value, dict)
    assert (kappa.value["authors"], kappa.value["year"], kappa.value["title"]) == (
        ["Karl Kappa", "Lena Lambda", "Mia Mu"],
        2004,
        "Lattice Models of Granular Flow: A Review",
    )


def test_readers_that_differ_get_no_third_reading_on_a_reader_s_model(imaging: Mapping[str, Path], tmp_path: Path) -> None:
    kappa = _readers(Chain(shutil.copytree(imaging["shared"], tmp_path / "chain")), YEAR_2003, KAPPA_READ, None)
    assert (kappa.state, "the arbiter's model is a reader's" in kappa.reasons[-1]) == ("refused", True)


@pytest.mark.parametrize("broken", ["worker", "checker"])
def test_a_pair_agreeing_once_cleaned_stays_open_when_either_reading_breaks_the_gate_s_bundle_rule(
    imaging: Mapping[str, Path], tmp_path: Path, broken: str
) -> None:
    plain, wrapped = ([{"family": "Kappa", "given": given}, *KAPPA_READ["names"][1:]] for given in ("Karl Heinz", "Karl\nHeinz"))
    first, second = (KAPPA_READ | {"names": names} for names in ((wrapped, plain) if broken == "worker" else (plain, wrapped)))
    kappa = _readers(Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain")), first, second, None)  # cleaned alike: they agree
    assert (kappa.state, "holds a line break" in kappa.reasons[-1]) == ("refused", True)


def test_a_work_without_text_read_alike_keeps_its_identified_title_and_authors(imaging: Mapping[str, Path], tmp_path: Path) -> None:
    chain = Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain"))
    _readers(chain, KAPPA_READ, KAPPA_READ, None)
    tasks = [(stages.place(chain.folder, stage) / f"{stage}.task.yaml").read_bytes() for stage in ("image_worker", "image_checker")]
    assert tasks[0] == tasks[1]  # blind: the second reader's task holds nothing of the first reading, its copies the same images
    outcome = model.GroupOutcome.model_validate(store.read_yaml(chain.folder / "outcome.yaml"))
    zeta, gamma = (next(entry for entry in outcome.items if entry.work == key) for key in (ZETA, GAMMA))
    assert (zeta.state, zeta.item, gamma.state, gamma.reasons) == ("accepted", manifest.BIBLIOGRAPHY, "unresolved", ["no PDF"])
    assert isinstance(zeta.value, dict)
    assert (zeta.value["title"], zeta.value["authors"], zeta.value["bibliography"]["version"]) == ("Zeta scan", ["Zoe Zeta"], "other")


def _reading(**fields: object) -> model.ImageReading:
    return model.ImageReading.model_validate({"work": KAPPA, "images": "a" * 64, **KAPPA_READ, **fields})


@pytest.mark.parametrize(
    ("base", "changed", "fields"),
    [
        ({}, {}, []),
        ({}, {"regions": REGIONS | {"year": "footer"}}, []),  # where a reader saw it does not count
        ({}, {"printed_byline": "Karl Kappa, Lena Lambda, Mia Mu"}, []),  # nor how a reader transcribed the byline
        ({}, {"page": 2}, ["page"]),
        ({}, {"version": "other"}, ["version"]),
        ({}, {"title": "Lattice Models of Granular Flows: A Review"}, ["title"]),
        ({}, {"names": [schema.AuthorName(family=family, given="K.") for family in ("Kappa", "Lambda", "Mu")]}, ["names"]),
        ({}, {"year": 2003}, ["year"]),
        ({}, {"year_kind": "online_first"}, ["year_kind"]),
        ({"version": "other", "byline": "compatible"}, {"year": 2003, "year_kind": "online_first"}, []),  # another keeps the identified year
        ({}, {"doi": "10.1/kappa"}, ["doi"]),
        ({}, {"byline": "compatible"}, ["byline"]),
    ],
)
def test_two_readings_agree_only_in_every_compared_field(base: Mapping[str, object], changed: Mapping[str, object], fields: list[str]) -> None:
    reading = _reading(**base)
    assert stages._differ(reading, reading.model_copy(update=dict(changed))) == fields


ZOE = [{"family": "Zeta", "given": "Zoe"}]  # ZETA's identified author


@pytest.mark.parametrize(
    ("record", "printed", "title", "names", "problem"),
    [
        ("10.1/zeta", "10.1/zeta", "Unrelated words entirely", ZOE, ""),  # the DOI both read identifies it
        ("10.1/zeta", "10.1/other", "Zeta scan", ZOE, "the page prints DOI 10.1/other"),  # a conflicting DOI refuses
        (None, None, "Zeta scan", ZOE, ""),  # the title with an identified surname in the byline
        (None, None, "Another paper on something else", ZOE, "neither the record's DOI nor its title"),
        (None, None, "Zeta scan", [{"family": "Smith", "given": "John"}], "neither the record's DOI nor its title"),  # the surname in the title alone
    ],
)
def test_a_pdf_without_usable_text_needs_a_positive_identity_from_the_reading(
    record: str | None, printed: str | None, title: str, names: list[dict[str, str]], problem: str
) -> None:
    work = PROJECT.works[ZETA]
    work = work.model_copy(update={"metadata": work.metadata.model_copy(update={"doi": record})})
    reading = {"work": ZETA, "images": "a" * 64, **ZETA_READ, "title": title, "doi": printed, "names": names}
    found = stages._agreed(work, [model.ImageReading.model_validate(reading)] * 2, unread=True)  # out of scope: open with the reason
    assert (isinstance(found, str), problem in (found if isinstance(found, str) else "")) == (bool(problem), True)


def _identified_as(**fields: object) -> schema.Work:
    """Return KAPPA with its identified metadata fields replaced."""
    work = PROJECT.works[KAPPA]
    return work.model_copy(update={"metadata": work.metadata.model_copy(update=fields)})


def test_a_byline_read_in_capitals_is_stored_in_the_identified_casing() -> None:
    identified = ["Karl Kappa", "Lena Lambda", "Mia Mu"]
    shouted = [{"family": family.upper(), "given": given.upper()} for given, family in (name.split() for name in identified)]
    value = stages._agreed(_identified_as(authors=identified), [_reading(names=shouted)] * 2, unread=False)
    assert isinstance(value, dict)
    assert (value["authors"], value["bibliography"]["names"][0]) == (identified, {"family": "Kappa", "given": "Karl"})


@pytest.mark.parametrize(
    ("printed", "identified", "stored"),
    [
        ("LATTICE MODELS OF GRANULAR FLOW", "Lattice models of granular flow", "Lattice models of granular flow"),  # the identified casing
        ("Lattice Models of Granular Flow", "LATTICE MODELS OF GRANULAR FLOW", None),  # the gate refuses the identified capitals: open
    ],
)
def test_a_title_read_alike_but_for_case_is_handled_as_the_gate_handles_it(printed: str, identified: str, stored: str | None) -> None:
    value = stages._agreed(_identified_as(title=identified), [_reading(title=printed)] * 2, unread=False)
    assert (value["title"] if isinstance(value, dict) else None, isinstance(value, str) and "all-capitals" in value) == (stored, stored is None)


def test_the_byline_locator_quotes_the_byline_as_the_first_reading_of_the_pair_prints_it() -> None:
    first = _reading(names=[{"family": "Wang", "given": "Wei"}], printed_byline="Wang Wei")  # the family printed first
    value = stages._agreed(_identified_as(), [first, first.model_copy(update={"printed_byline": "WANG Wei"})], unread=False)
    assert isinstance(value, dict)
    assert (value["authors"], value["bibliography"]["byline"]["quote"]) == (["Wei Wang"], "Wang Wei")


def test_two_readers_agreeing_on_a_year_of_other_than_four_digits_leave_the_work_open() -> None:
    value = stages._agreed(_identified_as(), [_reading(year=24)] * 2, unread=False)
    assert isinstance(value, str)
    assert "four-digit" in value


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        pytest.param({"title": "&nbsp;"}, "a published version needs its title", id="title-blank-once-cleaned"),
        pytest.param({"names": [{"family": "&nbsp;", "given": "Karl"}]}, "a name part is blank", id="family-blank-once-cleaned"),
        pytest.param({"names": [{"family": "Kappa1", "given": "Karl"}]}, "a name part is blank", id="family-with-a-digit"),
        pytest.param({"names": [{"family": "Kappa; Lambda", "given": "Karl"}]}, "a name part is blank", id="family-with-a-separator"),
    ],
)
def test_an_agreed_reading_the_gate_s_bundle_rule_refuses_leaves_the_work_open_with_its_reason(fields: Mapping[str, object], reason: str) -> None:
    value = stages._agreed(_identified_as(), [_reading(**fields)] * 2, unread=False)
    assert isinstance(value, str)
    assert f"invalid_bundle: {reason}" in value


def _other(work: schema.Work, names: list[dict[str, str]], **fields: object) -> dict[str, Any] | str:
    """Return the agreed outcome of another version read with the names on the work's title page, its byline compatible unless given."""
    reading = model.ImageReading.model_validate({"work": KAPPA, "images": "a" * 64, **ZETA_READ, "names": names, **fields})
    return stages._agreed(work, [reading] * 2, unread=False)


def test_another_version_read_as_the_identified_authors_but_for_case_keeps_the_read_names_as_the_gate_does() -> None:
    value = _other(_identified_as(authors=["Yaxin LI"]), [{"family": "Li", "given": "Yaxin"}])  # the identified casing is all capitals
    assert isinstance(value, dict)
    assert (value["authors"], value["bibliography"]["names"]) == (["Yaxin Li"], [{"family": "Li", "given": "Yaxin"}])


CRUZ = ["Ana Cruz", "Maria de la Cruz"]
OTTINGER = "O\N{DIAERESIS} ttinger"  # a spacing accent of legacy data: two words that fold into the one printed


@pytest.mark.parametrize(
    ("identified", "printed", "expected"),
    [
        (CRUZ, [{"family": "Cruz", "given": "A."}, {"family": "de la Cruz", "given": "M."}], ["Cruz", "de la Cruz"]),
        (CRUZ, [{"family": "Cruz", "given": "A."}, {"family": "De la Cruz", "given": "M."}], ["Cruz", "de la Cruz"]),  # case aside, as identified
        ([f"Maria {OTTINGER}"], [{"family": "\N{LATIN CAPITAL LETTER O WITH DIAERESIS}ttinger", "given": "M."}], [OTTINGER]),  # accents aside
        (CRUZ, [{"family": "Cruz", "given": "A."}], "the reading prints 1 names for their 2"),
    ],
)
def test_another_version_without_stored_names_splits_each_identified_author_at_the_printed_family_of_its_position(
    identified: list[str], printed: list[dict[str, str]], expected: list[str] | str
) -> None:
    value = _other(_identified_as(authors=identified), printed)
    if isinstance(expected, str):  # another count of names: no position to split at
        assert isinstance(value, str)
        assert expected in value
        return
    assert isinstance(value, dict)
    assert ([name["family"] for name in value["bibliography"]["names"]], value["authors"]) == (expected, identified)  # given: the rest of each


def test_another_version_keeps_the_stored_names_of_the_identified_authors() -> None:
    names = [{"family": "de la Cruz", "given": "Maria"}]
    byline = {"status": "unverified", "source": {"artifact": "pdf", "ref": f"{KAPPA}.pdf"}}
    bibliography = schema.BibliographicEvidence.model_validate({"version": "other", "names": names, "byline": byline})
    work = _identified_as(authors=["Maria de la Cruz"], citation_label="de la Cruz (2003)", bibliography=bibliography)
    value = _other(work, [{"family": "Cruz", "given": "M. de la"}])  # a compatible byline whose split and initial differ
    assert isinstance(value, dict)
    assert (value["bibliography"]["names"], value["citation_label"]) == (names, "de la Cruz (2003)")


def test_a_wrong_byline_whose_names_still_show_the_identified_people_keeps_the_identified_authors() -> None:
    value = _other(_identified_as(), [{"family": "Kappa", "given": "K."}], byline="wrong", discrepancy="only an initial is printed")
    assert isinstance(value, dict)
    assert (value["authors"], value["bibliography"]["names"]) == (["Karl Kappa"], [{"family": "Kappa", "given": "Karl"}])


BLANK = schema.Work.model_validate(_identified_as(authors=["Karl Kappa", ""]).model_dump(mode="json"))  # the schema admits a blank author


def test_a_published_reading_takes_the_printed_names_beside_a_blank_identified_author() -> None:
    value = stages._agreed(BLANK, [_reading()] * 2, unread=False)
    assert isinstance(value, dict)
    assert value["authors"] == ["Karl Kappa", "Lena Lambda", "Mia Mu"]


def test_another_version_keeping_a_blank_identified_author_stays_open_with_the_reason() -> None:
    value = _other(BLANK, [{"family": "Kappa", "given": "Karl"}, {"family": "Lambda", "given": "Lena"}])  # one printed name per author
    assert isinstance(value, str)
    assert "splits into no valid name" in value


def _swap_png(chain: Chain, stage: str) -> None:
    (stages.place(chain.folder, stage) / f"{KAPPA}.page1.png").write_bytes(b"PNG another")


def _drop_png(chain: Chain, stage: str) -> None:
    (stages.place(chain.folder, stage) / f"{KAPPA}.page2.png").unlink()


def _drop_pdf(project: Path, _cache: Path) -> None:
    (project / "pdfs" / f"{KAPPA}.pdf").unlink()


def _swap_pdf(project: Path, cache: Path) -> None:
    """Replace KAPPA's filed PDF by another whose page texts load (cached as KAPPA's), so only its bytes differ from what its record names."""
    pdf = project / "pdfs" / f"{KAPPA}.pdf"
    pdf.write_bytes(b"%PDF fake replacement")
    _cache(cache, _sha256(pdf), PAGES[KAPPA])


# KAPPA's filed PDF lost or replaced, and the refusal each meets: its manifest rebuilt without page texts, or their sha256
PDF_TAMPERS = pytest.mark.parametrize(
    ("tamper", "refusal"),
    [(_drop_pdf, "differs from the manifests of the current project"), (_swap_pdf, "the record names")],
    ids=["missing", "replaced"],
)


def _prepared(chain: Chain, stage: str) -> Chain:
    """Return the chain with the image stage prepared: the second reader's, with its page images, after the first reader's reading."""
    if stage == "image_checker":
        _read(chain, "image_worker", {KAPPA: KAPPA_READ, ZETA: ZETA_READ})
        _image(chain, "image_checker")
    return chain


def _substitute(chain: Chain) -> str:
    """Replace the first reader's first page image of KAPPA and edit its task to bind it, as a forger would; return the new image digest."""
    folder = stages.place(chain.folder, "image_worker")
    (folder / f"{KAPPA}.page1.png").write_bytes(b"PNG substituted")
    images = hashlib.sha256("\n".join(_sha256(folder / f"{KAPPA}.page{page}.png") for page in (1, 2)).encode()).hexdigest()
    path = folder / "image_worker.task.yaml"
    task = store.read_yaml(path)
    next(entry for entry in task["works"] if entry["work"] == KAPPA)["binding"]["images_sha256"] = images
    path.write_text(store.dump_record(model.ImageTask.model_validate(task)), encoding="utf-8")  # as its prepare would write it
    return images


def test_a_page_image_substituted_under_a_task_edited_to_match_is_refused_at_ingest(imaging: Mapping[str, Path], tmp_path: Path) -> None:
    chain = Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain"))
    _substitute(chain)
    with pytest.raises(ValueError, match="not what its PDF renders"):
        _read(chain, "image_worker", {KAPPA: KAPPA_READ, ZETA: ZETA_READ})  # the answer names the edited task's digest
    assert chain.written("image_worker") == [False, False]


def test_a_finished_chain_with_a_page_image_substituted_alike_is_refused_by_verify_chain(imaging: Mapping[str, Path], tmp_path: Path) -> None:
    """The image, the task, the answer and the outcome edited alike and every record rehashed, as a forger of the whole chain would."""
    chain = Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain"))
    _readers(chain, KAPPA_READ, KAPPA_READ, None)
    images = _substitute(chain)
    _edit("image_worker/image_worker.answer.yaml", lambda answer: answer["readings"][0].update(images=images))(chain)  # KAPPA's reading
    outcome = store.read_yaml(chain.folder / "outcome.yaml")
    next(entry for entry in outcome["items"] if entry["work"] == KAPPA)["binding"]["images_sha256"] = images
    (chain.folder / "outcome.yaml").write_text(store.dump_record(model.GroupOutcome.model_validate(outcome)), encoding="utf-8")
    _rehash(chain)
    with pytest.raises(ValueError, match="not what its PDF renders"):
        chain.call(stages.verify_chain)


READERS = pytest.mark.parametrize("stage", ["image_worker", "image_checker"])  # the first reader's page images and the second reader's


@READERS
@pytest.mark.parametrize("tamper", [_swap_png, _drop_png])
def test_a_changed_or_missing_page_image_is_refused_before_launch_and_at_ingest(
    imaging: Mapping[str, Path], tmp_path: Path, tamper: Callable[[Chain, str], None], stage: str
) -> None:
    chain = _prepared(Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain")), stage)
    readings = {KAPPA: KAPPA_READ, ZETA: ZETA_READ}
    bound = {entry["work"]: entry["binding"]["images_sha256"] for entry in chain.task(stage)["works"]}
    chain.answer(stage, {"readings": [{"work": key, "images": bound[key], **reading} for key, reading in readings.items()]})
    tamper(chain, stage)
    with pytest.raises(ValueError, match=re.escape(str(chain.folder))):
        stages.verify_task(chain.project, chain.run, GROUP, chain.cache, stage, MODELS, items="metadata")
    with pytest.raises(ValueError, match=re.escape(str(chain.folder))):
        stages.ingest_image(chain.project, chain.run, GROUP, chain.cache, stage)
    assert chain.written(stage) == [False, False]


@READERS
def test_a_resumed_reader_refuses_a_page_image_other_than_its_pdf_renders(imaging: Mapping[str, Path], tmp_path: Path, stage: str) -> None:
    chain = _prepared(Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain")), stage)
    task = stages.place(chain.folder, stage) / f"{stage}.task.yaml"
    task.unlink()  # a preparation interrupted after the images
    assert _image(chain, stage) == task  # the same images are kept
    _swap_png(chain, stage)
    task.unlink()
    with pytest.raises(ValueError, match="differs from the page image its PDF renders"):
        _image(chain, stage)


@PDF_TAMPERS
def test_a_missing_or_replaced_pdf_is_refused_before_launch_and_at_ingest(
    imaging: Mapping[str, Path], tmp_path: Path, tamper: Callable[[Path, Path], None], refusal: str
) -> None:
    chain = Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain"))
    bound = {entry["work"]: entry["binding"]["images_sha256"] for entry in chain.task("image_worker")["works"]}
    readings = {KAPPA: KAPPA_READ, ZETA: ZETA_READ}
    chain.answer("image_worker", {"readings": [{"work": key, "images": bound[key], **reading} for key, reading in readings.items()]})
    tamper(chain.project, chain.cache)
    with pytest.raises(ValueError, match=refusal):
        stages.verify_task(chain.project, chain.run, GROUP, chain.cache, "image_worker", MODELS, items="metadata")
    with pytest.raises(ValueError, match=refusal):
        stages.ingest_image(chain.project, chain.run, GROUP, chain.cache, "image_worker")
    assert chain.written("image_worker") == [False, False]


@PDF_TAMPERS
def test_a_resumed_reader_refuses_a_missing_or_replaced_pdf(
    imaging: Mapping[str, Path], tmp_path: Path, tamper: Callable[[Path, Path], None], refusal: str
) -> None:
    chain = Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain"))
    task = stages.place(chain.folder, "image_worker") / "image_worker.task.yaml"
    task.unlink()  # a preparation interrupted after the images
    tamper(chain.project, chain.cache)
    with pytest.raises(ValueError, match=refusal):
        _image(chain, "image_worker")
    assert not task.exists()


@READERS
def test_a_finished_image_route_refuses_a_page_image_changed_afterwards(imaging: Mapping[str, Path], tmp_path: Path, stage: str) -> None:
    chain = Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain"))
    _readers(chain, KAPPA_READ, KAPPA_READ, None)
    _swap_png(chain, stage)
    with pytest.raises(ValueError, match=r"page1\.png|image_\w+\.task\.yaml"):
        chain.call(stages.verify_chain)


@pytest.mark.parametrize("when", ["ingest", "replay"])
def test_a_further_file_in_a_reader_folder_refuses_the_answer_at_ingest_and_on_replay_until_it_is_removed(
    imaging: Mapping[str, Path], tmp_path: Path, when: str
) -> None:
    chain = Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain"))
    if when == "replay":  # a finished chain
        _readers(chain, KAPPA_READ, KAPPA_READ, None)
    else:  # the second reader's answer published, not ingested yet
        _prepared(chain, "image_checker")
        readings = {KAPPA: KAPPA_READ, ZETA: ZETA_READ}
        bound = {entry["work"]: entry["binding"]["images_sha256"] for entry in chain.task("image_checker")["works"]}
        chain.answer("image_checker", {"readings": [{"work": key, "images": bound[key], **reading} for key, reading in readings.items()]})
    stray = stages.place(chain.folder, "image_checker") / "image_worker.answer.yaml"
    shutil.copy(stages.place(chain.folder, "image_worker") / "image_worker.answer.yaml", stray)  # the first reader's answer beside the second's

    def read() -> object:  # ingest and the replay of a stage done read its answer on one path
        if when == "replay":
            return chain.call(stages.verify_chain)
        return stages.ingest_image(chain.project, chain.run, GROUP, chain.cache, "image_checker")

    with pytest.raises(ValueError, match="must be a real folder that holds only"):
        read()
    assert chain.written("image_checker") == [when == "replay"] * 2  # nothing published at ingest
    stray.unlink()  # the recovery: no record edited
    read()


def test_a_further_file_in_a_reader_folder_refuses_before_a_malformed_answer_beside_it_is_parsed(imaging: Mapping[str, Path], tmp_path: Path) -> None:
    """The folder's refusal is no answer refusal, which the runner would move aside at an attempt's cost: the answer stays in place."""
    chain = _prepared(Chain(shutil.copytree(imaging["distinct"], tmp_path / "chain")), "image_checker")
    chain.answer("image_checker", {"readings": [{"work": KAPPA, "status": "read"}]})  # no `ImageAnswer`: no image set, nothing read
    folder = stages.place(chain.folder, "image_checker")
    answer, stray = folder / "image_checker.answer.yaml", folder / "notes.txt"
    stray.write_text("left beside the answer", encoding="utf-8")
    with pytest.raises(ValueError, match="must be a real folder that holds only") as refused:
        stages.ingest_image(chain.project, chain.run, GROUP, chain.cache, "image_checker")
    assert not isinstance(refused.value, stages.AnswerRefusedError)
    assert answer.is_file()
    stray.unlink()  # the recovery: the answer's own refusal follows
    with pytest.raises(stages.AnswerRefusedError):
        stages.ingest_image(chain.project, chain.run, GROUP, chain.cache, "image_checker")
