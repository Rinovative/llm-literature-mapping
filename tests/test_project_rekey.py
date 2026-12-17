"""Tests of the re-keying of a project folder: keys and PDF names derived again from the work data, references and PDFs.

Responsibilities:
  - Build one small project folder once per session that holds every reference kind once: an exclusion, a hierarchy
    evidence, an implementation id of the form `<key>-i<n>`, relation targets (a work and a building block) with legacy
    implementation ids on both ends, PDF source references, a resource's `described_by` and work link, and alternatives
    with selectors and values at every reference position beside values that merely equal an old name, an audit entry
    (readings with an old implementation id, an old work key of a gone item and an old PDF source) and a resource origin
    URL equal to an old PDF name
  - Check the renaming of a work whose year changed with its file, PDF and every reference, alternative values that change
    only at reference positions, an unchanged key, a key that fits its data kept against a changed work, deterministic
    collision suffixes, the copied PDF, the report and the load of the result
  - Check that an audit entry is copied as history, only the implementation selector of its path renamed, and that
    `origin_url` stays
  - Check the refusals (a project with checks, sha256 mismatch, undeclared PDF, a PDF two works declare, existing target, a target that resolves
    into the source, a target that appears during the build) and that a refusal or a failed publication leaves no target,
    no partial folder and an unchanged source, also for a target written with `..`

Design principles:
  - Folders are written by `write_record` from validated dictionaries; tests that need another source copy the template

This module does NOT:
  - Test the key rule itself (test_project_keys owns it) or the store's validation (test_project_store)
"""

import hashlib
import shutil
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from src.project import project_rekey as rekey
from src.project import project_schema as schema
from src.project import project_store as store

OLD, NEW = "2019_Smith_Alpha_network", "2020_Smith_Alpha_network"  # the data says 2020, the key 2019
OLD_PDF, NEW_PDF = f"{OLD}_for_flows.pdf", f"{NEW}_for_flows.pdf"
BETA = "2021_Jones_Beta_method"  # its key fits its data
PDF_BYTES = b"%PDF-1.4 alpha"
GRAPH = {"artifact": "graph", "ref": "x"}
UNVERIFIED = {"status": "unverified", "source": {"artifact": "graph", "ref": "ideas/B023"}}
FROM_PDF = {"status": "unverified", "source": {"artifact": "pdf", "ref": OLD_PDF}}
FROM_NEW_PDF = {"status": "unverified", "source": {"artifact": "pdf", "ref": NEW_PDF}}
# The alternatives of ALPHA as (field, value, value after the re-keying): a string changes only at a reference position.
ALPHA_ALTERNATIVES: list[tuple[str, object, object]] = [
    ("metadata.title", OLD_PDF, OLD_PDF),
    ("metadata.title", OLD, OLD),
    ("legacy_id", f"{OLD}-i1", f"{OLD}-i1"),  # the work's own legacy id is no implementation id
    ("metadata.pdf.name", OLD_PDF, NEW_PDF),
    ("metadata.pdf", {"name": OLD_PDF}, {"name": NEW_PDF}),
    ("metadata", {"pdf": {"name": OLD_PDF}, "pdf.name": OLD_PDF}, {"pdf": {"name": NEW_PDF}, "pdf.name": OLD_PDF}),  # a key is one step
    ("claims.result", {"text": "t", "locator": FROM_PDF}, {"text": "t", "locator": FROM_NEW_PDF}),
    ("claims.result.locator.source.ref", OLD_PDF, NEW_PDF),  # the record's source there is a PDF
    (f"implementations[{OLD}-i1].how.locator.source.ref", OLD_PDF, OLD_PDF),  # the record's source there is the graph
    (f"implementations[{OLD}-i1].how", [OLD, {"work": OLD}, "other"], [OLD, {"work": OLD}, "other"]),  # no schema field holds a key there
    (f"implementations[{OLD}-i1].target", OLD, OLD),  # an implementation's target is a link, not a work
    (f"implementations[{OLD}-i1].legacy_id", f"{OLD}-i1", f"{NEW}-i1"),
    (f"implementations[{OLD}-i1]", {"legacy_id": f"{OLD}-i1", "name": OLD_PDF}, {"legacy_id": f"{NEW}-i1", "name": OLD_PDF}),
    (
        "relations",
        [
            {"role": "extends", "target": OLD, "legacy": {"from_implementation": f"{OLD}-i1", "to_implementation": f"{OLD}-i1"}},
            {"role": "uses_block", "target": OLD},  # a building-block target that equals a work key
        ],
        [
            {"role": "extends", "target": NEW, "legacy": {"from_implementation": f"{NEW}-i1", "to_implementation": f"{NEW}-i1"}},
            {"role": "uses_block", "target": OLD},
        ],
    ),
]
SETTINGS = {
    "schema_version": 2,
    "name": "demo",
    "title": "Demo project",
    "language": "en",
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
BLOCKS = [
    {"id": "A1", "name": "B1", "description": "d", "appended": False, "hierarchy": [{"child": "A2", "detail": "d", "evidence": [f"{OLD}-i1", "I2"]}]},
    {"id": "A2", "name": "B2", "description": "d", "appended": False},
]
TAXONOMY: dict[str, tuple[type[BaseModel], list[dict[str, Any]]]] = {
    "guiding_questions": (schema.GuidingQuestion, []),
    "topic_clusters": (schema.TopicCluster, []),
    "method_groups": (schema.MethodGroup, []),
    "building_blocks": (schema.BuildingBlock, BLOCKS),
    "method_families": (schema.CodeLabel, []),
    "physics": (schema.CodeLabel, []),
    "keywords": (schema.KeywordGroup, []),
}


def _implementation(legacy_id: str) -> dict[str, Any]:
    return {"legacy_id": legacy_id, "name": "I", "question": "q", "task": "t", "how": {"text": "Uses a grid.", "locator": UNVERIFIED}}


def _work(key: str, label: str, year: int, title: str, metadata: dict[str, Any] | None = None, **fields: object) -> dict[str, Any]:
    data = {"title": title, "citation_label": label, "year": year} | (metadata or {})
    return {"key": key, "legacy_id": f"L-{key}", "metadata": data, "classification": {"core": False}, "display": {"title": title}} | fields


ALPHA = _work(
    OLD,
    "Smith (2019)",
    2020,
    "Alpha network for flows",
    metadata={"pdf": {"name": OLD_PDF, "sha256": hashlib.sha256(PDF_BYTES).hexdigest()}},
    claims={"result": {"text": "It works.", "locator": FROM_PDF}},
    implementations=[_implementation(f"{OLD}-i1")],
    relations=[
        {
            "id": "r1",
            "role": "extends",
            "target": BETA,
            "detail": "d",
            "citing": UNVERIFIED,
            "legacy": {"kind": "edge", "from_implementation": f"{OLD}-i1", "to_implementation": "I2"},
        },
        {"id": "r2", "role": "uses_block", "target": "A1", "detail": "d", "citing": UNVERIFIED},
    ],
    alternatives=[{"field": field, "value": value, "source": GRAPH} for field, value, _ in ALPHA_ALTERNATIVES],
    audit=[  # history: only the implementation selector of the entry's path follows the re-key
        {
            "run": "run1",
            "field": f"implementations[{OLD}-i1].how",
            "action": "corrected",
            "previous": {"text": OLD, "locator": FROM_PDF},
            "readings": [
                {"field": f"implementations[{OLD}-i1].legacy_id", "value": f"{OLD}-i1", "source": FROM_PDF["source"]},
                {"field": "relations[r9].target", "value": OLD, "source": FROM_PDF["source"]},  # r9 is gone, its role unknown
            ],
            "reason": "r",
            "decided_by": "arbiter",
        },
        *(  # historical selectors outside the leading implementations list that equal an old implementation id stay
            {"run": "run1", "field": field, "action": "removed", "reason": "r", "decided_by": "arbiter"}
            for field in (f"relations[{OLD}-i1].target", f"matrix.cells.implementations[{OLD}-i1]")
        ),
    ],
)
BETA_WORK = _work(
    BETA,
    "Jones (2021)",
    2021,
    "Beta method",
    implementations=[_implementation("I2")],
    relations=[
        {
            "id": "r1",
            "role": "cites",
            "target": OLD,
            "detail": "d",
            "citing": UNVERIFIED,
            "legacy": {"kind": "edge", "from_implementation": "I2", "to_implementation": f"{OLD}-i1"},
        }
    ],
)
RESOURCE = {
    "key": "demo-data",
    "kind": "dataset",
    "name": "Demo data",
    "description": "d",
    "origin_url": OLD_PDF,  # a URL field, no PDF reference
    "described_by": {"work": OLD, "reason": "r", "locator": FROM_PDF},
    "work_links": [{"id": "l1", "work": OLD, "role": "uses", "reason": "r", "locator": UNVERIFIED}],
    "alternatives": [
        {"field": "name", "value": OLD, "source": GRAPH},
        {"field": "described_by.work", "value": OLD, "source": GRAPH},
        {"field": "work_links", "value": {"work": OLD, "source": "https://example.org/data"}, "source": GRAPH},
        {"field": "description", "value": {"artifact": "pdf", "ref": [OLD_PDF]}, "source": FROM_PDF["source"]},  # JSON, not a SourceRef
        {"field": "description", "value": {"locator": {"source": {"artifact": "pdf", "ref": OLD_PDF}}}, "source": GRAPH},  # nested too
    ],
}


def _write_folder(
    folder: Path,
    works: list[dict[str, Any]],
    resources: list[dict[str, Any]],
    pdfs: dict[str, bytes],
    *,
    referencing: bool,
) -> Path:
    """Write the project folder; `referencing` adds the exclusion and the hierarchy evidence that name the work OLD."""
    for name in ("taxonomy", "works", "resources", "pdfs"):
        (folder / name).mkdir(parents=True)
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS | {"exclusions": [OLD] if referencing else []}))
    for name, (model, entries) in TAXONOMY.items():
        selected = entries if referencing or name != "building_blocks" else []
        store.write_record(folder / "taxonomy" / f"{name}.yaml", [model.model_validate(entry) for entry in selected])
    for data in works:
        store.write_record(folder / "works" / f"{data['key']}.yaml", schema.Work.model_validate(data))
    for data in resources:
        store.write_record(folder / "resources" / f"{data['key']}.yaml", schema.Resource.model_validate(data))
    for name, content in pdfs.items():
        (folder / "pdfs" / name).write_bytes(content)
    return folder


def _files(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return the project folder with every reference kind; tests only read it."""
    return _write_folder(tmp_path_factory.mktemp("rekey") / "project", [ALPHA, BETA_WORK], [RESOURCE], {OLD_PDF: PDF_BYTES}, referencing=True)


@pytest.fixture(scope="session")
def rekeyed(template: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[rekey.RekeyResult, Path]:
    """Return the result and the folder of the re-keyed template."""
    target = tmp_path_factory.mktemp("rekeyed") / "out"
    return rekey.rekey_project(template, target), target


def test_a_changed_year_renames_the_work_with_every_reference(rekeyed: tuple[rekey.RekeyResult, Path]) -> None:
    result, target = rekeyed
    project = store.load_project(target)
    assert (dict(result.keys), result.changed_keys, result.changed_pdf_names) == ({OLD: NEW, BETA: BETA}, 1, 1)
    assert sorted(path.name for path in (target / "works").iterdir()) == [f"{NEW}.yaml", f"{BETA}.yaml"]
    alpha, beta = project.works[NEW], project.works[BETA]
    assert (alpha.key, alpha.legacy_id) == (NEW, f"L-{OLD}")
    assert alpha.metadata.pdf is not None
    assert alpha.metadata.pdf.name == NEW_PDF
    assert alpha.claims.result is not None
    assert alpha.claims.result.locator.source.ref == NEW_PDF
    assert alpha.implementations[0].legacy_id == f"{NEW}-i1"
    assert [relation.target for relation in alpha.relations] == [BETA, "A1"]
    legacy = alpha.relations[0].legacy
    assert legacy is not None
    assert (legacy.from_implementation, legacy.to_implementation) == (f"{NEW}-i1", "I2")
    assert beta.relations[0].target == NEW
    assert beta.relations[0].legacy == schema.RelationLegacy(kind="edge", from_implementation="I2", to_implementation=f"{NEW}-i1")
    assert project.settings.exclusions == [NEW]
    assert project.taxonomy.building_blocks[0].hierarchy[0].evidence == [f"{NEW}-i1", "I2"]
    resource = project.resources["demo-data"]
    assert resource.described_by is not None
    assert (resource.described_by.work, resource.described_by.locator.source.ref) == (NEW, NEW_PDF)
    assert [link.work for link in resource.work_links] == [NEW]


def test_alternative_values_change_only_at_reference_positions(rekeyed: tuple[rekey.RekeyResult, Path]) -> None:
    _, target = rekeyed
    project = store.load_project(target)
    expected = [(field.replace(f"[{OLD}-i1]", f"[{NEW}-i1]"), value) for field, _, value in ALPHA_ALTERNATIVES]
    assert [(alternative.field, alternative.value) for alternative in project.works[NEW].alternatives] == expected
    assert [(alternative.value, alternative.source.ref) for alternative in project.resources["demo-data"].alternatives] == [
        (OLD, "x"),
        (NEW, "x"),
        ({"work": NEW, "source": "https://example.org/data"}, "x"),
        ({"artifact": "pdf", "ref": [OLD_PDF]}, NEW_PDF),  # SourceRef-shaped JSON in a text field is no reference
        ({"locator": {"source": {"artifact": "pdf", "ref": OLD_PDF}}}, "x"),  # nor is a nested one: the schema decides, not the names
    ]


def test_audit_entries_stay_history_but_for_the_implementation_selector_of_their_path(rekeyed: tuple[rekey.RekeyResult, Path]) -> None:
    _, target = rekeyed
    project = store.load_project(target)
    renamed = ALPHA["audit"][0] | {"field": f"implementations[{NEW}-i1].how"}  # readings (old key, old PDF name) and previous stay
    assert project.works[NEW].audit == [schema.AuditEntry.model_validate(entry) for entry in (renamed, *ALPHA["audit"][1:])]
    assert project.resources["demo-data"].origin_url == OLD_PDF


def test_a_project_with_checks_is_refused(tmp_path: Path) -> None:
    binding = {"pdf_sha256": "a" * 64, "pages_sha256": "b" * 64, "extractor": "e"}
    check = {"field": "metadata.title", "outcome": "confirmed", "digest": "c" * 64, "evidence": binding, "worker": "w", "checker": "c", "run": "r"}
    work = _work("2020_Lee_Gamma_model", "Lee (2020)", 2020, "Gamma model", checks=[check])
    source = _write_folder(tmp_path / "project", [work], [], {}, referencing=False)
    with pytest.raises(ValueError, match="work 2020_Lee_Gamma_model hold checks; a re-key runs before the review"):
        rekey.rekey_project(source, tmp_path / "out")
    assert [path.name for path in tmp_path.iterdir()] == ["project"]


def test_an_unchanged_key_keeps_its_record_but_for_the_renamed_references(rekeyed: tuple[rekey.RekeyResult, Path]) -> None:
    _, target = rekeyed
    relation = BETA_WORK["relations"][0]
    renamed = relation | {"target": NEW, "legacy": relation["legacy"] | {"to_implementation": f"{NEW}-i1"}}
    assert store.load_project(target).works[BETA] == schema.Work.model_validate(BETA_WORK | {"relations": [renamed]})


def test_the_pdf_is_copied_under_its_new_name_and_reported(rekeyed: tuple[rekey.RekeyResult, Path]) -> None:
    _, target = rekeyed
    assert _files(target / "pdfs") == {NEW_PDF: PDF_BYTES}
    assert (target / "reports" / "rekey.tsv").read_text(encoding="utf-8").splitlines() == [
        "old_key\tnew_key\told_pdf_name\tnew_pdf_name",
        f"{OLD}\t{NEW}\t{OLD_PDF}\t{NEW_PDF}",
        f"{BETA}\t{BETA}\t\t",
    ]
    assert sorted(path.name for path in target.iterdir()) == ["pdfs", "project.yaml", "reports", "resources", "taxonomy", "works"]


def test_a_key_that_fits_its_data_is_kept_and_collisions_get_suffixes_in_key_order(tmp_path: Path) -> None:
    old_keys = ["2018_Lee_Gamma_model", "2019_Lee_Gamma_model", "2020_Lee_Gamma_model"]  # the data of each says 2020
    source = _write_folder(tmp_path / "project", [_work(key, "Lee (2020)", 2020, "Gamma model") for key in old_keys], [], {}, referencing=False)
    expected = [(old_keys[0], "2020a_Lee_Gamma_model"), (old_keys[1], "2020b_Lee_Gamma_model"), (old_keys[2], old_keys[2])]
    assert list(rekey.rekey_project(source, tmp_path / "first").keys.items()) == expected
    assert list(rekey.rekey_project(source, tmp_path / "second").keys.items()) == expected
    assert sorted(store.load_project(tmp_path / "first").works) == sorted(new for _, new in expected)


def _refused_source(template: Path, folder: Path, pdf: str, content: bytes) -> Path:
    shutil.copytree(template, folder)
    (folder / "pdfs" / pdf).write_bytes(content)
    return folder


@pytest.mark.parametrize(
    ("pdf", "content", "message"),
    [(OLD_PDF, b"%PDF-1.4 changed", "differs from the record"), ("stray.pdf", b"%PDF", "no work declares")],
    ids=["sha256-mismatch", "undeclared-pdf"],
)
def test_a_refusal_leaves_no_target_and_an_unchanged_source(template: Path, tmp_path: Path, pdf: str, content: bytes, message: str) -> None:
    source = _refused_source(template, tmp_path / "project", pdf, content)
    before = _files(source)
    (tmp_path / "out").mkdir()
    with pytest.raises(ValueError, match=message):
        rekey.rekey_project(source, tmp_path / "out" / "project")
    assert _files(source) == before
    assert list((tmp_path / "out").iterdir()) == []  # no target and no partial folder


def test_a_pdf_that_two_works_declare_is_refused_before_anything_is_written(tmp_path: Path) -> None:
    pdf = {"pdf": {"name": "2020_Lee_Gamma_model.pdf"}}  # fits both keys, as the second key extends the first
    works = [_work("2020_Lee_Gamma", "Lee (2020)", 2020, "Gamma", pdf), _work("2020_Lee_Gamma_model", "Lee (2020)", 2020, "Gamma model", pdf)]
    source = _write_folder(tmp_path / "project", works, [], {}, referencing=False)
    with pytest.raises(ValueError, match="declared by more than one work"):
        rekey.rekey_project(source, tmp_path / "out")
    assert [path.name for path in tmp_path.iterdir()] == ["project"]


def test_an_existing_target_is_refused(template: Path, tmp_path: Path) -> None:
    target = tmp_path / "out"
    target.mkdir()
    with pytest.raises(FileExistsError, match="exists"):
        rekey.rekey_project(template, target)
    assert list(target.iterdir()) == []
    assert [path.name for path in tmp_path.iterdir()] == ["out"]


def test_a_target_is_resolved_before_anything_is_written(template: Path, tmp_path: Path) -> None:
    source = shutil.copytree(template, tmp_path / "project")
    before = sorted(source.rglob("*"))
    with pytest.raises(ValueError, match="inside the source"):
        rekey.rekey_project(source, source / "scratch" / ".." / "out")
    rekey.rekey_project(source, source / "scratch" / ".." / ".." / "out")  # resolves to a sibling of the source
    assert sorted(source.rglob("*")) == before
    assert sorted(path.name for path in tmp_path.iterdir()) == ["out", "project"]


def test_a_failed_publication_leaves_no_target(template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        msg = "rename failed"
        raise OSError(msg)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError, match="rename failed"):
        rekey.rekey_project(template, tmp_path / "out")
    assert list(tmp_path.iterdir()) == []


def test_a_target_that_appears_during_the_build_is_refused_and_kept(template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target, load = tmp_path / "out", store.load_project

    def load_and_claim(folder: Path) -> store.Project:
        if folder != template:  # the check of the built copy, the last step before the publication
            target.mkdir()
        return load(folder)

    monkeypatch.setattr(store, "load_project", load_and_claim)
    with pytest.raises(FileExistsError, match="appeared"):
        rekey.rekey_project(template, target)
    assert [path.name for path in tmp_path.iterdir()] == ["out"]
    assert list(target.iterdir()) == []
