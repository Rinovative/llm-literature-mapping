"""Tests of a work's classification: its review item, the gate's admitted domain, the chain and apply, the outputs and the installer.

Responsibilities:
  - Check the manifest scope of the classification item: offered while unchecked or stale and with `reclassify`, omitted
    while checked, absent from the metadata pass and from an out-of-scope work
  - Check the gate's closed list, one case per branch: every refused bundle field, a new name the vocabulary entry
    refuses, the method_short quote (a name that normalises to nothing or stands only inside a word refused, one in
    parentheses admitted), surplus candidate fields, a missing or unknown key, the same model or none, a reject; and the
    admitted bundles with tiers, without tiers, a retired value the work stores and a new value marked as such, each
    storing the verified method_short locator; a list of retired entries alone taking null and the value the work
    keeps, and refusing another retired value and a new one
  - Check a chain through apply per outcome: an empty bundle added, a stored one confirmed, relocated (its evidence
    replaced) or corrected, with the audit of the whole previous bundle and the deciding reason, the checker's proposal
    adopted or chosen by the arbiter, a decline and a refusal that write nothing (the next run offers the item again), the
    same model refused, a new value agreed and added to the vocabulary, one the arbiter chose refused; a checker's ok for
    a refused position refused, a vocabulary changed after the stages and a group built in another classification mode
    than its plan refused by the replay and by apply before any write, a refusal that keeps a current check, withdraws a
    stale one and rewrites no unchanged record (one written before the contribution type included), and two groups
    defining one new value otherwise refused before apply writes; an apply cut after its vocabulary was published and
    before the work's record, completed by recover with one bundle and one check and the vocabulary left as published;
    the inclusion criteria at the end of every task of a group with a classification item, none in a group without
  - Check the outputs' label of an unchecked classification: the xlsx status cell with the build summary's reason, and
    the legacy page's title
  - Check the vocabulary installer: approved entries current, a dropped one retired, a repeated name refused, the
    temporary file a killed installation left removed before it installs again, and a taxonomy folder that is a
    symbolic link refused before anything behind it is touched

Design principles:
  - The demo project of test_review_manifest: in memory for manifest and gate, written once with tiers, clusters and
    vocabularies for the chains and copied per case

This module does NOT:
  - Test the other item kinds (test_review_gate, test_review_stages) or the apply's crash safety beyond a vocabulary
    target (test_review_apply, whose crash injection it reuses)
"""

import dataclasses
import hashlib
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_outputs_xlsx import ALPHA as XLSX_ALPHA
from test_outputs_xlsx import BETA as XLSX_BETA
from test_outputs_xlsx import _check, _edit_work, _marked, _overview
from test_outputs_xlsx import _write_project as _xlsx_project
from test_review_apply import Root as ApplyRoot
from test_review_apply import _crash, planned
from test_review_manifest import BETA, BINDING, GAMMA, PAGES, PROJECT, SHA, texts
from test_review_stages import CONTACT, WORKER, _cache, _write_project

from llm_literature_mapping.common import common_locks as locks
from llm_literature_mapping.evidence import evidence_text as text
from llm_literature_mapping.extraction import extraction_inputs as inputs
from llm_literature_mapping.outputs import outputs_checks as output_checks
from llm_literature_mapping.outputs import outputs_legacy_dataset as legacy_dataset
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.project import project_vocabulary as vocabulary
from llm_literature_mapping.review import review_apply, review_gate
from llm_literature_mapping.review import review_manifest as manifest
from llm_literature_mapping.review import review_model as model
from llm_literature_mapping.review import review_stages as stages

ITEM = manifest.CLASSIFICATION
MODELS = {role: model.ModelConfig(model=f"{role}-model", effort="high") for role in ("worker", "checker", "arbiter")}
SAME = MODELS | {"checker": MODELS["worker"]}
TIERS = [schema.Tier(key="K1", label="Core", description="d", core=True), schema.Tier(key="V", label="Compare", description="d", core=False)]
CLUSTERS = (schema.TopicCluster(key="grain", label="Grain", short="G"), schema.TopicCluster(key="fluid", label="Fluid", short="F"))
AREAS = (
    schema.VocabularyEntry(name="Granular mechanics", description="grains"),
    schema.VocabularyEntry(name="Old area", description="d", retired=True),
)
METHODS = (schema.VocabularyEntry(name="Learned contacts", description="d"), schema.VocabularyEntry(name="Old method", description="d", retired=True))
BUNDLE: dict[str, Any] = {
    "tier": "K1",
    "cluster": "grain",
    "also_clusters": ["fluid"],
    "method_tags": ["GNN"],
    "area": "Granular mechanics",
    "contribution": "component",
    "method": "Learned contacts",
    "method_short": "contact model",
    "core": True,
}
LOCATOR = {"page": 1, "place": "Abstract", "quote": CONTACT["quote"], "status": "verified", "source": {"artifact": "pdf", "ref": f"{BETA}.pdf"}}
STORED = BUNDLE | {"method_short_locator": LOCATOR}  # what the gate stores: the bundle with the verified locator of its method_short
TIERLESS = BUNDLE | {"tier": None, "area": None, "core": False}  # a project without tiers and areas (B)
LEGACY = {"tier": "V", "core": False, "area": "Kornbewegung", "method": "GNN", "method_short": None, "cluster": "grain"}  # unchecked input
TWIN = "2021_Beta_Twin"  # a second work in scope: BETA's record and pages under its own key and PDF
_DROP = object()  # a field left out of the bundle


def _classified(*, tiers: bool = True, stored: Mapping[str, Any] | None = None) -> store.Project:
    """Return the demo project with tiers (or none), clusters, and areas (none without tiers) and methods; BETA storing a bundle."""
    settings = PROJECT.settings.model_copy(update={"tiers": TIERS if tiers else []})
    taxonomy = dataclasses.replace(PROJECT.taxonomy, topic_clusters=CLUSTERS, areas=AREAS if tiers else (), methods=METHODS)
    works = dict(PROJECT.works)
    if stored is not None:
        works[BETA] = works[BETA].model_copy(update={"classification": schema.Classification.model_validate(stored)})
    return dataclasses.replace(PROJECT, settings=settings, taxonomy=taxonomy, works=works)


def _candidate(bundle: Mapping[str, Any], **fields: object) -> model.Candidate:
    value = {name: entry for name, entry in bundle.items() if entry is not _DROP}
    return model.Candidate.model_validate({"item": ITEM, "action": "correct", "value": value, "quotes": [CONTACT]} | fields)


def _gate(
    project: store.Project,
    candidate: model.Candidate,
    models: Mapping[str, model.ModelConfig] | None = MODELS,
    pages: tuple[str, ...] = PAGES[BETA],
) -> model.Gated | model.Refused:
    given = text.PageTexts(sha256=SHA[BETA], pages=pages, extractor=BINDING.extractor, pages_sha256="f" * 64)
    found = manifest.build_manifest(project, BETA, given, reclassify=True)
    configs = None if models is None else model.Models.model_validate(dict(models))
    return review_gate.gate(project, found, candidate, {BETA: given}, layouts={}, run="run-1", group="g1", models=configs)


def _checked(work: schema.Work, binding: schema.EvidenceBinding) -> schema.Work:
    """Return the work with a current classification check against the binding."""
    data = {"field": ITEM, "outcome": "confirmed", "digest": checks.item_digest(work, ITEM, binding), "evidence": binding}
    return work.model_copy(update={"checks": [schema.Check.model_validate(data | {"worker": "w", "checker": "c", "run": "r"})]})


# ---------------------------------------------------------------- manifest
def test_the_item_is_offered_while_unchecked_or_stale_and_on_reclassify() -> None:
    binding = checks.binding(texts(BETA))
    current = _checked(PROJECT.works[BETA], binding)
    stale = current.model_copy(update={"classification": schema.Classification(core=True)})
    offered = {}
    for name, work, reclassify in (("unchecked", PROJECT.works[BETA], False), ("current", current, False), ("stale", stale, False)):
        project = dataclasses.replace(PROJECT, works=dict(PROJECT.works) | {BETA: work})
        offered[name] = ITEM in [item.id for item in manifest.build_manifest(project, BETA, texts(BETA), reclassify=reclassify).items]
    project = dataclasses.replace(PROJECT, works=dict(PROJECT.works) | {BETA: current})
    offered["reclassify"] = ITEM in [item.id for item in manifest.build_manifest(project, BETA, texts(BETA), reclassify=True).items]
    assert offered == {"unchecked": True, "current": False, "stale": True, "reclassify": True}
    (item,) = [item for item in manifest.build_manifest(PROJECT, BETA, texts(BETA)).items if item.id == ITEM]
    assert (item.kind, item.quote_required, item.value) == ("classification", False, schema.Classification(core=False).model_dump(mode="json"))
    assert ITEM not in [item.id for item in manifest.build_manifest(PROJECT, BETA, texts(BETA), "metadata", reclassify=True).items]
    out = manifest.build_manifest(PROJECT, GAMMA, None, reclassify=True)
    assert (out.in_scope, out.reason, out.items) == (False, "no PDF", [])


# ---------------------------------------------------------------- gate
REFUSALS = [
    pytest.param({"tier": None}, True, "tier is required", id="tier-missing"),
    pytest.param({"tier": "X"}, True, "tier 'X' is no tier", id="tier-unknown"),
    pytest.param({"tier": "K1"}, False, "tier must be null", id="tier-without-tiers"),
    pytest.param({"cluster": None, "also_clusters": []}, True, "cluster is required", id="cluster-missing"),
    pytest.param({"cluster": "air"}, True, "cluster 'air' is no cluster", id="cluster-unknown"),
    pytest.param({"also_clusters": ["air"]}, True, "also_clusters ['air'] are no entries", id="also-unknown"),
    pytest.param({"also_clusters": ["fluid", "fluid"]}, True, "also_clusters repeat", id="also-repeated"),
    pytest.param({"also_clusters": ["grain"]}, True, "neither the primary", id="also-primary"),
    pytest.param({"method_tags": ["XYZ"]}, True, "method_tags ['XYZ'] are no entries", id="tag-unknown"),
    pytest.param({"method_tags": ["GNN", "GNN"]}, True, "method_tags repeat", id="tag-repeated"),
    pytest.param({"area": None}, True, "area is required", id="area-missing"),
    pytest.param({"area": "Fluids"}, True, "area 'Fluids' is no current entry", id="area-unknown"),
    pytest.param({"area": "Old area"}, True, "area 'Old area' is no current entry", id="area-retired"),
    pytest.param({"area": "Granular mechanics"}, False, "area must be null", id="area-without-areas"),
    pytest.param({"contribution": "survey"}, True, "contribution", id="contribution-unknown"),
    pytest.param({"method": "Magic"}, True, "method 'Magic' is no current entry", id="method-unknown"),
    pytest.param({"new": {"area": "grains"}}, True, "marked new but stands", id="new-listed"),
    pytest.param({"method": None, "new": {"method": "m"}}, True, "marked new without a value", id="new-empty"),
    pytest.param({"area": " ", "new": {"area": "blank"}}, True, "is no vocabulary entry", id="new-blank"),
    pytest.param({"core": False}, True, "core must be True", id="core-off-tier"),
    pytest.param({"method_short": "graph network"}, True, "does not stand in its quote", id="short-not-quoted"),
    pytest.param({"method_short": "\N{SOFT HYPHEN}"}, True, "does not stand in its quote", id="short-normalised-away"),
    pytest.param({"method_short": "ontact"}, True, "does not stand in its quote", id="short-inside-a-word"),
    pytest.param({"extra": 1}, True, "extra", id="unknown-key"),
    pytest.param({"core": _DROP}, True, "core", id="missing-key"),
]


@pytest.mark.parametrize(("change", "tiers", "reason"), REFUSALS)
def test_the_gate_refuses_a_bundle_outside_the_admitted_domain(change: dict[str, Any], tiers: bool, reason: str) -> None:  # noqa: FBT001 - a case
    result = _gate(_classified(tiers=tiers), _candidate((BUNDLE if tiers else TIERLESS) | change))
    assert isinstance(result, model.Refused)
    assert any(reason in found for found in result.reasons), result.reasons


@pytest.mark.parametrize(
    ("candidate", "models", "reason"),
    [
        pytest.param(_candidate(BUNDLE, quotes=[]), MODELS, "exactly one quote", id="short-without-quote"),
        pytest.param(_candidate(BUNDLE | {"method_short": None}), MODELS, "surplus quotes", id="quote-without-short"),
        pytest.param(_candidate(BUNDLE, search="searched"), MODELS, "surplus search", id="surplus-search"),
        pytest.param(_candidate(BUNDLE), SAME, "same model", id="same-model"),
        pytest.param(_candidate(BUNDLE), None, "same model", id="no-models"),
        pytest.param(model.Candidate(item=ITEM, action="reject", reason="pages undecided"), MODELS, "rejected: pages undecided", id="reject"),
    ],
)
def test_the_gate_refuses_other_evidence_models_and_a_reject(
    candidate: model.Candidate, models: Mapping[str, model.ModelConfig] | None, reason: str
) -> None:
    result = _gate(_classified(), candidate, models)
    assert isinstance(result, model.Refused)
    assert any(reason in found for found in result.reasons), result.reasons


@pytest.mark.parametrize(
    ("bundle", "project"),
    [
        pytest.param(BUNDLE, _classified(), id="with-tiers"),
        pytest.param(TIERLESS | {"core": True}, _classified(tiers=False), id="without-tiers-core-judged"),
        pytest.param(BUNDLE | {"method": "Old method"}, _classified(stored=LEGACY | {"method": "Old method"}), id="retired-kept"),
        pytest.param(BUNDLE | {"area": "Lattice flows", "new": {"area": "lattices"}}, _classified(), id="new-marked"),
    ],
)
def test_the_gate_admits_a_whole_bundle(bundle: dict[str, Any], project: store.Project) -> None:
    result = _gate(project, _candidate(bundle))
    assert isinstance(result, model.Gated), result
    stored = {key: entry for key, entry in bundle.items() if key != "new"} | {"method_short_locator": LOCATOR}
    assert result.value == schema.Classification.model_validate(stored).model_dump(mode="json")


def test_a_method_short_in_parentheses_stands_in_its_quote() -> None:
    page = "Learned contact models. Bea Beta. The Fourier neural operator (FNO) learns every collision of two particles."
    quote = {"page": 1, "place": "Abstract", "quote": "The Fourier neural operator (FNO) learns every collision of two particles."}
    result = _gate(_classified(), _candidate(BUNDLE | {"method_short": "FNO"}, quotes=[quote]), pages=(page, "Second page."))
    assert isinstance(result, model.Gated), result
    assert isinstance(result.value, dict)
    assert result.value["method_short_locator"]["quote"] == quote["quote"]


@pytest.mark.parametrize(
    ("stored", "change", "admitted"),
    [
        pytest.param(None, {"area": None}, True, id="null"),
        pytest.param(LEGACY | {"area": "Old area"}, {"area": "Old area"}, True, id="retired-kept"),
        pytest.param(None, {"area": "Old area"}, False, id="retired-not-kept"),
        pytest.param(None, {"area": "Lattice flows", "new": {"area": "lattices"}}, False, id="new"),
    ],
)
def test_a_list_of_retired_entries_alone_takes_null_or_the_value_the_work_keeps(
    stored: Mapping[str, Any] | None, change: dict[str, Any], *, admitted: bool
) -> None:
    """An empty list installed over an older one: its active entries decide whether a value is required or must be null."""
    project = _classified(stored=stored)
    project = dataclasses.replace(project, taxonomy=dataclasses.replace(project.taxonomy, areas=AREAS[1:]))  # the retired entry alone
    result = _gate(project, _candidate(BUNDLE | change))
    if admitted:
        assert isinstance(result, model.Gated), result
    else:
        assert isinstance(result, model.Refused)
        assert any("area must be null" in reason for reason in result.reasons), result.reasons


# ---------------------------------------------------------------- chain and apply
@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Write the demo project once with tiers, clusters and both vocabularies, no classification checked."""
    root = tmp_path_factory.mktemp("classified")
    (root / "cache").mkdir()
    project = _write_project(root, root / "cache", classified=False)
    store.write_record(project / "project.yaml", _classified().settings)
    for name, entries in (("topic_clusters", CLUSTERS), ("areas", AREAS), ("methods", METHODS)):
        store.write_record(project / "taxonomy" / f"{name}.yaml", list(entries))
    store.load_project(project)
    return root


@pytest.fixture
def root(base: Path, tmp_path: Path) -> Path:
    return shutil.copytree(base, tmp_path / "root")


def _store(root: Path, classification: Mapping[str, Any]) -> None:
    path = root / "demo" / "works" / f"{BETA}.yaml"
    work = schema.Work.model_validate(store.read_yaml(path))
    store.write_record(path, work.model_copy(update={"classification": schema.Classification.model_validate(classification)}))


def _check_classification(root: Path) -> Path:
    """Give BETA a current classification check against its page texts; return its record's path."""
    path = root / "demo" / "works" / f"{BETA}.yaml"
    store.write_record(path, _checked(schema.Work.model_validate(store.read_yaml(path)), checks.binding(_texts(root))))
    return path


def _twin(root: Path) -> None:
    """Add TWIN: BETA's record and page texts under its own key, legacy id and PDF, without implementations."""
    data = schema.Work.model_validate(store.read_yaml(root / "demo" / "works" / f"{BETA}.yaml")).model_dump(mode="json")
    pdf = b"%PDF fake twin"
    data |= {"key": TWIN, "legacy_id": TWIN, "implementations": []}
    data["metadata"]["pdf"] = {"name": f"{TWIN}.pdf", "sha256": hashlib.sha256(pdf).hexdigest()}
    (root / "demo" / "pdfs" / f"{TWIN}.pdf").write_bytes(pdf)
    _cache(root / "cache", data["metadata"]["pdf"]["sha256"], PAGES[BETA])
    store.write_record(root / "demo" / "works" / f"{TWIN}.yaml", schema.Work.model_validate(data))


def _answer(folder: Path, stage: str, data: object) -> None:
    (folder / f"{stage}.answer.yaml").write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _chain(  # noqa: PLR0913 - the case's answers and the group's place
    root: Path,
    worker: Mapping[str, Any] | None,
    *,
    others: Sequence[Mapping[str, Any]] = WORKER[BETA],
    work: str = BETA,
    group: str = "g1",
    verdict: Mapping[str, Any] | None = None,
    reply: Mapping[str, Any] | None = None,
    choice: str | None = None,
    models: Mapping[str, model.ModelConfig] = MODELS,
    reclassify: bool = False,
) -> model.GroupOutcome:
    """Drive a group of one work through its stages: its other items answered by `others`, the classification by the case.

    The checker confirms the other positions; a `worker` of None answers no classification item (one a current check
    leaves out).
    """
    project, cache, runs = root / "demo", root / "cache", root / "runs" / "run-1"
    stages.prepare_worker(project, [work], runs, group, cache, models, reclassify=reclassify)
    _answer(runs / group, "worker", {"candidates": {work: [*map(dict, others), *([] if worker is None else [dict(worker)])]}})
    stages.ingest_worker(project, runs, group, cache, models)
    task = stages.prepare_checker(project, runs, group, cache)
    assert task is not None
    positions = model.CheckerTask.model_validate(store.read_yaml(task)).model_dump(mode="json")["positions"]
    ok = {"verdict": "ok", "reason": "holds"}
    verdicts = [
        {"work": work, "item": entry["item"], "ref": entry["ref"]} | (dict(verdict or ok) if entry["item"] == ITEM else ok) for entry in positions
    ]
    slots = [{"work": work, "slot": slot, "proposals": []} for slot in manifest.SLOTS]
    _answer(runs / group, "checker", {"verdicts": verdicts, "completeness": slots})
    stages.ingest_checker(project, runs, group, cache)
    if (found := stages.prepare_correction(project, runs, group, cache)) is not None:
        (dispute,) = model.CorrectionTask.model_validate(store.read_yaml(found)).disputes
        given = dict(reply or {"reply": "keep", "reason": "mine holds"})
        _answer(runs / group, "correction", {"replies": [{"work": work, "item": ITEM, "ref": dispute.replies[given["reply"]]} | given]})
        stages.ingest_correction(project, runs, group, cache)
    if (found := stages.prepare_arbiter(project, runs, group, cache)) is not None:
        (case,) = model.ArbiterTask.model_validate(store.read_yaml(found)).cases
        chosen = next((option.ref for option in case.options if option.role == choice), "decline")
        _answer(runs / group, "arbiter", {"decisions": [{"work": work, "item": ITEM, "choice": chosen, "reason": "decided"}]})
        stages.ingest_arbiter(project, runs, group, cache)
    return stages.finish(project, runs, group, cache)


def _unit(outcome: model.GroupOutcome) -> model.ItemOutcome:
    return next(entry for entry in outcome.items if entry.item == ITEM)


def _apply(root: Path, *, reclassify: bool = False) -> review_apply.ApplyReport:
    """Apply the run, after writing the runner's plan of its groups in the classification mode given where it holds none."""
    if not (root / "runs" / "run-1" / model.PLAN).exists():
        planned(root / "runs" / "run-1", "demo", reclassify=reclassify)
    return review_apply.apply(root / "demo", root / "runs" / "run-1", root / "cache")


CORRECT = {"item": ITEM, "action": "correct", "value": BUNDLE, "quotes": [CONTACT]}
OTHER = CORRECT | {"value": BUNDLE | {"contribution": "procedure"}}  # another gated bundle
OBJECTION = {"verdict": "objection", "reason": "it is a component", "proposal": CORRECT}
CHECKER, ARBITER = "checker:checker-model", "arbiter:arbiter-model"
# BETA's other items, each refused by the gate: an action its kind does not take, a completeness slot kept with a quote
REFUSING = [
    entry | {"quotes": [CONTACT]} if entry["item"] in manifest.SLOTS else {"item": entry["item"], "action": "reject", "reason": "no"}
    for entry in WORKER[BETA]
]


@pytest.mark.parametrize(
    ("stored", "worker", "verdict", "reply", "choice", "expected"),
    [
        pytest.param(None, CORRECT, None, None, None, ("added", []), id="added"),
        pytest.param(STORED, CORRECT, None, None, None, ("confirmed", []), id="confirmed"),
        pytest.param(BUNDLE, CORRECT, None, None, None, ("confirmed", [(CHECKER, "evidence replaced", "holds")]), id="relocated"),
        pytest.param(LEGACY, CORRECT, None, None, None, ("corrected", [(CHECKER, "corrected", "holds")]), id="corrected"),
        pytest.param(LEGACY, OTHER, OBJECTION, {"reply": "adopt"}, None, ("corrected", [(CHECKER, "corrected", "it is a component")]), id="adopted"),
        pytest.param(LEGACY, OTHER, OBJECTION, None, "checker", ("corrected", [(ARBITER, "corrected", "decided")]), id="arbiter"),
    ],
)
def test_an_accepted_bundle_is_written_with_its_check_and_audit(  # noqa: PLR0913 - the fixtures and one case
    root: Path,
    stored: Mapping[str, Any] | None,
    worker: Mapping[str, Any],
    verdict: Mapping[str, Any] | None,
    reply: Mapping[str, Any] | None,
    choice: str | None,
    expected: tuple[str, list[tuple[str, str, str]]],
) -> None:
    if stored is not None:
        _store(root, stored)
    before = store.load_project(root / "demo").works[BETA].classification.model_dump(mode="json")
    assert _unit(_chain(root, worker, verdict=verdict, reply=reply, choice=choice)).state == "accepted"
    _apply(root)
    project = store.load_project(root / "demo")
    work, (outcome, audited) = project.works[BETA], expected
    (check,) = [check for check in work.checks if check.field == ITEM]
    audit = [(entry.previous, entry.decided_by, entry.reason) for entry in work.audit if entry.field == ITEM and entry.action == "corrected"]
    assert (check.outcome, work.classification.model_dump(mode="json")) == (
        outcome,
        schema.Classification.model_validate(STORED).model_dump(mode="json"),
    )
    assert audit == [(before, decider, f"{kind} by the review of {ITEM}: {reason}") for decider, kind, reason in audited]
    assert checks.is_checked(work, ITEM, checks.binding(_texts(root)))
    assert ITEM not in [item.id for item in manifest.build_manifest(project, BETA, _texts(root)).items]  # a current check omits it


def _texts(root: Path) -> text.PageTexts:
    """Return BETA's page texts as the stages read them from the demo PDF and the cache."""
    return inputs.pdf_pages(root / "demo", store.load_project(root / "demo").works[BETA], root / "cache")[1]


@pytest.mark.parametrize(
    ("worker", "verdict", "choice", "models", "state", "reason"),
    [
        pytest.param(OTHER, OBJECTION, None, MODELS, "declined", "decided", id="declined"),
        pytest.param(
            CORRECT | {"value": BUNDLE | {"area": "Fluids"}}, {"verdict": "objection", "reason": "no"}, None, MODELS, "refused", "area", id="refused"
        ),
        pytest.param(CORRECT, {"verdict": "objection", "reason": "one model"}, None, SAME, "refused", "same model", id="same-model"),
        pytest.param(
            CORRECT | {"value": BUNDLE | {"area": "Lattice flows", "new": {"area": "lattices"}}},
            OBJECTION,
            "worker",
            MODELS,
            "refused",
            "agreement of worker and checker",
            id="new-by-arbiter",
        ),
    ],
)
def test_a_declined_or_refused_bundle_writes_nothing_and_is_offered_again(  # noqa: PLR0913 - the fixtures and one case
    root: Path,
    worker: Mapping[str, Any],
    verdict: Mapping[str, Any],
    choice: str | None,
    models: Mapping[str, model.ModelConfig],
    state: str,
    reason: str,
) -> None:
    _store(root, LEGACY)
    unit = _unit(_chain(root, worker, verdict=verdict, choice=choice, models=models))
    assert unit.state == state
    assert any(reason in found for found in unit.reasons), unit.reasons
    _apply(root)
    project = store.load_project(root / "demo")
    work = project.works[BETA]
    assert work.classification == schema.Classification.model_validate(LEGACY)
    assert [entry.field for entry in [*work.checks, *work.audit] if entry.field == ITEM] == []  # no check, no audit of it
    assert project.taxonomy.areas == AREAS
    assert ITEM in [item.id for item in manifest.build_manifest(project, BETA, _texts(root)).items]  # the next run retries


@pytest.mark.parametrize(
    ("state", "reclassify", "withdrawn"),
    [
        pytest.param("current", True, False, id="current-check-kept"),
        pytest.param("stale", False, True, id="stale-check-withdrawn"),
        pytest.param("before-contribution", False, False, id="old-record-untouched"),
    ],
)
def test_a_refused_classification_keeps_a_current_check_withdraws_a_stale_one_and_rewrites_no_unchanged_record(
    root: Path, state: str, *, reclassify: bool, withdrawn: bool
) -> None:
    """Every unit of BETA is refused; only a stale classification check is withdrawn, and an unchanged record keeps its bytes."""
    path = root / "demo" / "works" / f"{BETA}.yaml"
    if state == "before-contribution":  # a record the store wrote before the contribution type and the locator existed
        written = path.read_text(encoding="utf-8")
        path.write_text(written.replace("  contribution: null\n", "").replace("  method_short_locator: null\n", ""), encoding="utf-8")
    else:
        _check_classification(root)
    if state == "stale":
        _store(root, {"core": True})
    before = path.read_bytes()
    reject = {"item": ITEM, "action": "reject", "reason": "the pages leave it open"}
    unit = _unit(_chain(root, reject, others=REFUSING, verdict={"verdict": "objection", "reason": "no"}, reclassify=reclassify))
    assert unit.state == "refused"
    _apply(root, reclassify=reclassify)
    work = store.load_project(root / "demo").works[BETA]
    assert [entry.action for entry in work.audit if entry.field == ITEM] == (["check_withdrawn"] if withdrawn else [])
    assert [check.field for check in work.checks] == ([] if withdrawn or state != "current" else [ITEM])
    assert (path.read_bytes() == before) is not withdrawn


NEW_AREA = CORRECT | {"value": BUNDLE | {"area": "Lattice flows", "new": {"area": "Lattice models of grain flow"}}}  # a new value both agree on
LATTICE = schema.VocabularyEntry(name="Lattice flows", description="Lattice models of grain flow")


def test_a_new_value_both_agree_on_is_added_to_the_vocabulary_and_reported(root: Path) -> None:
    assert _unit(_chain(root, NEW_AREA)).state == "accepted"
    report = _apply(root)
    project = store.load_project(root / "demo")
    assert project.taxonomy.areas == (*AREAS, LATTICE)
    assert (project.works[BETA].classification.area, report.vocabulary) == ("Lattice flows", ["taxonomy/areas.yaml: Lattice flows"])
    assert "taxonomy/areas.yaml" in report.replaced


def test_an_apply_cut_after_the_vocabulary_is_published_is_completed_once_by_recover(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _unit(_chain(root, NEW_AREA)).state == "accepted"
    applied, record, areas = ApplyRoot(root), root / "demo" / "works" / f"{BETA}.yaml", root / "demo" / "taxonomy" / "areas.yaml"
    _crash(applied, monkeypatch, 1)  # the vocabulary, the journal's first target, replaced; BETA's record not
    published = (areas.read_bytes(), areas.stat().st_ino)
    interrupted = schema.Work.model_validate(store.read_yaml(record))
    assert (LATTICE.name in areas.read_text(encoding="utf-8"), [check.field for check in interrupted.checks if check.field == ITEM]) == (True, [])
    applied.recover()
    project = store.load_project(root / "demo")
    work = project.works[BETA]
    assert (areas.read_bytes(), areas.stat().st_ino) == published  # left as published, not replaced again
    assert (project.taxonomy.areas, work.classification.area) == ((*AREAS, LATTICE), LATTICE.name)
    assert [check.field for check in work.checks if check.field == ITEM] == [ITEM]  # one bundle with one check
    assert record.read_bytes() == (root / "runs" / "run-1" / "apply" / "works" / f"{BETA}.yaml.new").read_bytes()


def test_two_groups_defining_one_new_value_otherwise_refuse_the_apply_before_it_writes(root: Path) -> None:
    _twin(root)
    lattice = BUNDLE | {"area": "Lattice flows"}
    _chain(root, CORRECT | {"value": lattice | {"new": {"area": "lattice models"}}})
    others = [entry for entry in WORKER[BETA] if not entry["item"].startswith("implementations[")]
    _chain(root, CORRECT | {"value": lattice | {"new": {"area": "grain lattices"}}}, others=others, work=TWIN, group="g2")
    files = {path: path.read_bytes() for path in (root / "demo").rglob("*.yaml")}
    with pytest.raises(ValueError, match="'Lattice flows' is defined otherwise"):
        _apply(root)
    assert {path: path.read_bytes() for path in (root / "demo").rglob("*.yaml")} == files


def test_a_checker_ok_for_a_refused_classification_refuses_the_answer(root: Path) -> None:
    with pytest.raises(stages.AnswerRefusedError, match="ok needs a gated position"):
        _chain(root, CORRECT | {"value": BUNDLE | {"area": "Fluids"}})


def test_a_vocabulary_changed_after_the_stages_refuses_the_replay_and_the_apply(root: Path) -> None:
    _chain(root, CORRECT)
    path = root / "demo" / "taxonomy" / "methods.yaml"
    store.write_record(path, [*METHODS, schema.VocabularyEntry(name="Another", description="d")])
    work = (root / "demo" / "works" / f"{BETA}.yaml").read_bytes()
    with pytest.raises(ValueError, match="taxonomy differ"):
        stages.verify_chain(root / "demo", root / "runs" / "run-1", "g1", root / "cache")
    with pytest.raises(ValueError, match="taxonomy differ"):
        _apply(root)
    assert (root / "demo" / "works" / f"{BETA}.yaml").read_bytes() == work


def test_a_group_built_in_another_classification_mode_than_its_plan_refuses_the_replay_and_the_apply(root: Path) -> None:
    path = _check_classification(root)
    _chain(root, None)  # prepared without reclassify: the current check leaves the item out
    plan = {"project": "demo", "group_size": 1, "groups": [{"name": "g1", "works": [BETA]}], "models": MODELS, "reclassify": True}
    (root / "runs" / "run-1" / model.PLAN).write_text(store.dump_record(model.RunPlan.model_validate(plan)), encoding="utf-8")
    work = path.read_bytes()
    with pytest.raises(ValueError, match="differs from the manifests"):
        stages.verify_chain(root / "demo", root / "runs" / "run-1", "g1", root / "cache")
    with pytest.raises(ValueError, match="differs from the manifests"):
        _apply(root)
    assert path.read_bytes() == work


def test_every_task_of_a_group_with_a_classification_item_ends_with_the_inclusion_criteria(root: Path) -> None:
    path = root / "demo" / "project.yaml"
    settings = schema.ProjectSettings.model_validate(store.read_yaml(path))
    store.write_record(path, settings.model_copy(update={"inclusion_criteria": ["Grains", "Learned"]}))
    _chain(root, OTHER, verdict=OBJECTION, choice="checker")  # through the worker, checker, correction and arbiter
    criteria = ["Inclusion criterion 0: Grains", "Inclusion criterion 1: Learned"]
    tasks = [store.read_yaml(root / "runs" / "run-1" / "g1" / f"{stage}.task.yaml") for stage in ("worker", "checker", "correction", "arbiter")]
    assert [task["instructions"][-2:] for task in tasks] == [criteria] * 4
    _check_classification(root)
    folder = stages.prepare_worker(root / "demo", [BETA], root / "runs" / "run-1", "g2", root / "cache", MODELS)  # no classification item
    task = store.read_yaml(folder / "worker.task.yaml")
    assert [line for line in task["instructions"] if line.startswith("Inclusion criterion")] == []


# ---------------------------------------------------------------- outputs
def test_the_xlsx_status_cell_and_summary_name_an_unchecked_or_stale_classification(tmp_path: Path) -> None:
    folder, label = _xlsx_project(tmp_path / "project"), output_checks.CLASSIFICATION_LABELS["en"]
    states = []
    for change in ("unchecked", "checked", "stale"):
        if change == "checked":
            _check(folder, ITEM)
        elif change == "stale":
            _edit_work(folder, XLSX_ALPHA, lambda work: work["classification"].update(method="Changed"))
        summary, sheet = _overview(folder, f"{change}.xlsx")
        states.append((sheet["N3"].value, _marked(sheet, "N3"), dict(summary.unchecked_classifications)))
    missing = {XLSX_ALPHA: "missing or stale check of classification", XLSX_BETA: "no PDF declared"}
    assert states == [(label, True, missing), ("checked", False, {XLSX_BETA: "no PDF declared"}), (label, True, missing)]


def test_the_legacy_title_carries_the_label_until_the_classification_is_checked() -> None:
    binding = checks.binding(texts(BETA))
    work = PROJECT.works[BETA]
    label = f" [{output_checks.CLASSIFICATION_LABELS['de']}]"
    assert legacy_dataset.title_marker({BETA: binding}, work, "de") == legacy_dataset.MARKERS["de"] + label
    assert legacy_dataset.title_marker({BETA: binding}, _checked(work, binding), "de") == legacy_dataset.MARKERS["de"]


# ---------------------------------------------------------------- installer
def test_the_installer_makes_the_approved_entries_current_and_retires_the_dropped_ones(root: Path, tmp_path: Path) -> None:
    approved = tmp_path / "vocabulary.yaml"
    entries = {"areas": [{"name": "Heat transfer", "description": "heat"}], "methods": [{"name": "Old method", "description": "back"}]}
    approved.write_text(yaml.safe_dump(entries), encoding="utf-8")
    installed = vocabulary.install(root / "demo", approved)
    assert (installed.current, installed.retired) == (
        {"areas": ["Heat transfer"], "methods": ["Old method"]},
        {"areas": ["Granular mechanics", "Old area"], "methods": ["Learned contacts"]},
    )
    approved.write_text(yaml.safe_dump(entries | {"methods": entries["methods"] * 2}), encoding="utf-8")
    taxonomy = (root / "demo" / "taxonomy" / "methods.yaml").read_bytes()
    with pytest.raises(ValueError, match="duplicate method 'Old method'"):
        vocabulary.install(root / "demo", approved)
    assert (root / "demo" / "taxonomy" / "methods.yaml").read_bytes() == taxonomy


def test_the_installer_removes_the_temporary_file_a_killed_installation_left_and_installs(root: Path, tmp_path: Path) -> None:
    approved = tmp_path / "vocabulary.yaml"
    approved.write_text(yaml.safe_dump({"areas": [{"name": "Heat transfer", "description": "heat"}], "methods": []}), encoding="utf-8")
    left = root / "demo" / locks.SLOT
    left.write_text("- name: Heat", encoding="utf-8")  # cut off by a kill before its rename
    vocabulary.install(root / "demo", approved)
    assert not left.exists()
    assert [entry.name for entry in store.load_project(root / "demo").taxonomy.areas if not entry.retired] == ["Heat transfer"]


def test_the_installer_refuses_a_taxonomy_folder_that_is_a_symbolic_link_and_touches_nothing_behind_it(root: Path, tmp_path: Path) -> None:
    approved = tmp_path / "vocabulary.yaml"
    approved.write_text(yaml.safe_dump({"areas": [{"name": "Heat transfer", "description": "heat"}], "methods": []}), encoding="utf-8")
    shared = (root / "demo" / "taxonomy").rename(tmp_path / "shared")  # another project's folder, outside the locked project
    (root / "demo" / "taxonomy").symlink_to(shared, target_is_directory=True)
    files = {path.name: path.read_bytes() for path in shared.iterdir()}
    with pytest.raises(ValueError, match="symbolic link"):
        vocabulary.install(root / "demo", approved)
    assert {path.name: path.read_bytes() for path in shared.iterdir()} == files
