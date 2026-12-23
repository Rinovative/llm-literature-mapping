"""Tests of the project store: loading, refusals, cross-file references, dump and atomic writing.

Responsibilities:
  - Build one small valid project folder once per session (two works with an implementation, a relation each way, a resource,
    a matrix with cells and a column label, and all taxonomy files) and copy it for every test that changes files
  - Check the load, the exact round trip of dump and load (strings YAML styles could alter included), the refusal of stray
    files, of a write folder that holds `records/project.yaml` (another project), repeated YAML keys (also
    beside a constructor error, and in a YAML text as in its file), constructor errors (a merge key included), a key that
    differs from its file name, two files with one key and a record that claims the key of a failed file, one violation
    per reference kind (a cell locator's column and the codes of a cell's own matrix
    included; a display keyword outside the terms of `keywords.yaml` too; a
    sub-theme accepted with a work in it, a work left in a cluster with sub-themes
    named by the classification check, and a parent that is unknown or itself a sub-theme refused), reference checks
    that still run
    beside file errors, deep method-group cycles and the atomic replacement of a file
  - Check that the load and the project lock refuse, before anything is created, a folder in the layout of version
    0.1.0, a folder without `records/project.yaml` (an empty `records/` or none: no project folder) and a `records/`
    that is a symbolic link (no lock created and no slot cleared in its target)
  - Check a writer under the project lock that a SIGKILL ends right before or right after its publication through the
    slot (a rename of a record, a link of a new file): the target holds its old or its new complete bytes, a load leaves
    the slot alone, the next holder of the lock removes the slot by name only and the project loads; and that a stray
    temporary file in `records/works/` still refuses the load after that holder
  - Check that `validate_records` passes the loaded records and refuses a broken reference without reading a file
  - Check that a dump leaves out the fields at their default and no other, that a project of an older format is refused
    with one message, that a reworded guiding question keeps its assignments, the exclusion list (works and resources,
    each once, never missing) and the family of a method

Design principles:
  - The folder is written by `write_record` from validated dictionaries, so the load of that folder is itself a round trip
  - Violations are made by editing the YAML of a copy, and the expected error lines are compared exactly

This module does NOT:
  - Validate single records (test_project_schema owns that), assign keys or test the text publication (test_common_files)
"""

import copy
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel

from literature_evidence_map.common import common_locks as locks
from literature_evidence_map.common import common_paths as paths
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

ALPHA, BETA = "2020_Alpha_Network", "2021_Beta_Method"
UNVERIFIED = {"status": "unverified", "source": {"artifact": "graph", "ref": "ideas/B023"}}
VERIFIED = {"page": 4, "place": "Section 3", "quote": "The model conserves mass.", "status": "verified", "source": {"artifact": "pdf", "ref": "p4"}}
LONG_TEXT = " ".join(["word"] * 100)
TRICKY_TITLE = 'Yes: "Müller" \N{EN DASH} 1e3, null\nsecond line'
SKIPPED = "Skipped because their data did not load: references to "
# Texts that a plain or single-quoted YAML scalar could alter, and texts that look like other YAML types.
TRICKY_TEXTS = [
    "next\x85line",
    "line\N{LINE SEPARATOR}separator",
    "paragraph\N{PARAGRAPH SEPARATOR}separator",
    "tab\there",
    "  padded  ",
    "line one\nline two\n",
    "trailing space \nnext",
    "\nleading break",
    "non\xa0breaking",
    "1e3",
    "0x1F",
    "3.50",
    "yes",
    "No",
    "true",
    "2020-05-01",
    "2020-02-30",
    "null",
    "~",
    "",
    "- item",
    "key: value",
]

SETTINGS = {
    "schema_version": 3,
    "name": "demo",
    "title": "Demo project",
    "language": "en",
    "outputs": ["html", "xlsx"],
    "search_allowed": False,
    "inclusion_criteria": ["Diffusion models"],
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
    "tiers": [
        {"key": "core", "label": "Core", "description": "Core works", "core": True},
        {"key": "other", "label": "Other", "description": "Other works", "core": False},
    ],
    "matrices": [
        {
            "key": "criteria",
            "label": "Criteria",
            "columns": [{"key": "mass", "label": "Mass"}, {"key": "energy", "label": "Energy"}],
            "codes": [{"code": "R", "meaning": "fixed"}, {"code": "B", "meaning": "balance"}, {"code": "?", "meaning": "unknown"}],
        }
    ],
}
TASKS = {  # a second matrix that shares the code R
    "key": "tasks",
    "label": "Tasks",
    "columns": [{"key": "track", "label": "Track"}],
    "codes": [{"code": "R", "meaning": "refined"}, {"code": "T", "meaning": "trained"}],
}
TAXONOMY: dict[str, tuple[type[BaseModel], list[dict[str, Any]]]] = {
    "guiding_questions": (schema.GuidingQuestion, [{"id": "T1", "name": "Question", "task": "t", "description": "d"}]),
    "topic_clusters": (schema.TopicCluster, [{"key": "c1", "label": "Cluster 1", "short": "C1"}, {"key": "c2", "label": "Cluster 2", "short": "C2"}]),
    "method_groups": (
        schema.MethodGroup,
        [
            {"id": "M1", "name": "G1", "description": "d", "guides": ["T1"], "members": ["A1"], "children": ["M2"]},
            {"id": "M2", "name": "G2", "description": "d", "guides": ["T1"], "members": ["A2"], "children": []},
        ],
    ),
    "building_blocks": (
        schema.BuildingBlock,
        [
            {"id": "A1", "name": "B1", "description": "d", "hierarchy": [{"child": "A2", "detail": "d", "evidence": ["I1"]}]},
            {"id": "A2", "name": "B2", "description": "d", "hierarchy": []},
        ],
    ),
    "method_families": (schema.CodeLabel, [{"code": "F1", "label": "Family"}]),
    "aspects": (schema.CodeLabel, [{"code": "P1", "label": "Mass"}]),
    "keywords": (schema.KeywordGroup, [{"group": "Data", "terms": ["grid", "mesh"]}]),
}


def _implementation(legacy_id: str, block: str) -> dict[str, Any]:
    return {
        "legacy_id": legacy_id,
        "name": "Implementation",
        "question": "Which grid?",
        "task": "Discretise",
        "how": {"text": "Uses a grid.", "locator": VERIFIED},
        "aspects": ["P1"],
        "transfer_aspects": ["P1"],
        "assignments": [{"block": block, "question": "T1"}],
    }


def _work(key: str, legacy_id: str, title: str, relations: list[dict[str, Any]], matrix: dict[str, Any]) -> dict[str, Any]:
    implementation_id = "I1" if key == ALPHA else "I2"
    return {
        "key": key,
        "legacy_id": legacy_id,
        "metadata": {"title": title, "citation_label": "Label (2020)", "year": 2020, "publication_date": "2020-05-01", "doi": "10.1000/x"},
        "classification": {"tier": "core", "core": True, "cluster": "c1", "also_clusters": ["c2"], "method_tags": ["grid"]},
        "display": {"title": title, "description": LONG_TEXT, "keywords": ["grid"]},
        "claims": {"result": {"text": "It works.", "locator": UNVERIFIED}},
        "matrix": matrix,
        "implementations": [_implementation(implementation_id, "A1")],
        "relations": relations,
        "alternatives": [
            {"field": f"implementations[{implementation_id}].how", "value": ["a", None, 2.5], "source": {"artifact": "workbook", "ref": "row 17"}}
        ],
    }


WORKS = {
    ALPHA: _work(
        ALPHA,
        "W1",
        "Alpha network",
        [
            {"id": "r1", "role": "extends", "target": BETA, "detail": "d", "citing": VERIFIED, "cited": UNVERIFIED},
            {"id": "r2", "role": "uses_block", "target": "A2", "detail": "d", "citing": UNVERIFIED},
        ],
        {"cells": {"mass": "R+B", "energy": "?"}, "labels": {"energy": "Innere Energie"}},
    ),
    BETA: _work(
        BETA, "W2", TRICKY_TITLE, [{"id": "r1", "role": "cites", "target": ALPHA, "detail": "d", "citing": UNVERIFIED}], {"cells": {"mass": None}}
    ),
}
RESOURCES = {
    "demo-dataset": {
        "key": "demo-dataset",
        "legacy_id": "R1",
        "kind": "dataset",
        "name": "Demo dataset",
        "description": "A small demo dataset",
        "year": 2019,
        "links": [{"label": "Data", "url": "https://example.org/data"}],
        "described_by": {"work": BETA, "reason": "Introduces it", "locator": UNVERIFIED},
        "work_links": [{"id": "l1", "work": ALPHA, "role": "uses", "reason": "", "locator": UNVERIFIED}],
        "product": {"category": "camera", "configuration": "c", "model": "m", "price": {"text": "about 100", "amount": 100, "currency": "EUR"}},
    },
}


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return a valid project folder that tests only read."""
    folder = tmp_path_factory.mktemp("template")
    for name in ("taxonomy", "works", "resources"):
        (folder / "records" / name).mkdir(parents=True, exist_ok=True)
    store.write_record(folder / "records" / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    store.write_record(folder / "records" / "exclusions.yaml", [])
    for name, (model, entries) in TAXONOMY.items():
        store.write_record(folder / "records" / "taxonomy" / f"{name}.yaml", [model.model_validate(entry) for entry in entries])
    for key, data in WORKS.items():
        store.write_record(folder / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(data))
    for key, data in RESOURCES.items():
        store.write_record(folder / "records" / "resources" / f"{key}.yaml", schema.Resource.model_validate(data))
    return folder


@pytest.fixture
def project_dir(template: Path, tmp_path: Path) -> Path:
    """Return a writable copy of the valid project folder."""
    target = tmp_path / "project"
    shutil.copytree(template, target)
    return target


def mutate(folder: Path, relative: str, change: Callable[[Any], None]) -> None:
    path = folder / relative
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def edit_text(folder: Path, relative: str, old: str, new: str) -> str:
    path = folder / relative
    text = path.read_text(encoding="utf-8")
    assert old in text
    text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    return text


def violations(folder: Path) -> list[str]:
    with pytest.raises(ValueError, match="Invalid project folder") as caught:
        store.load_project(folder)
    return sorted(line.removeprefix("- ") for line in str(caught.value).splitlines()[1:])


def test_loads_a_valid_project(template: Path) -> None:
    project = store.load_project(template)
    assert (project.settings.name, list(project.works), list(project.resources)) == ("demo", [ALPHA, BETA], ["demo-dataset"])
    assert [group.id for group in project.taxonomy.method_groups] == ["M1", "M2"]
    assert project.works[ALPHA].implementations[0].how.locator.status == "verified"
    assert project.works[BETA].metadata.title == TRICKY_TITLE
    with pytest.raises(TypeError):
        project.works["other"] = project.works[ALPHA]  # type: ignore[index]


def _hold(folder: Path) -> None:
    with locks.hold_project(folder, "a test"):
        pytest.fail("the layout check must refuse before the block")


@pytest.mark.parametrize("entry", [store.load_project, _hold], ids=["load", "lock"])
def test_a_folder_in_the_layout_of_version_0_1_0_is_refused_by_the_load_and_the_lock_with_one_message(
    tmp_path: Path, entry: Callable[[Path], object]
) -> None:
    (tmp_path / "project.yaml").write_text("name: old\n", encoding="utf-8")
    (tmp_path / "works").mkdir()
    with pytest.raises(
        ValueError, match=r"layout of version 0\.1\.0.*needs records/.*move every entry except outputs/, pdfs/ and inbox/ into records/"
    ) as caught:
        entry(tmp_path)
    assert len(str(caught.value).splitlines()) == 1
    assert sorted(path.name for path in tmp_path.iterdir()) == ["project.yaml", "works"]  # nothing created: no records/, no lock


@pytest.mark.parametrize("entry", [store.load_project, _hold], ids=["load", "lock"])
@pytest.mark.parametrize("layout", ["empty-records", "no-records"])
def test_a_folder_without_records_project_yaml_is_no_project_folder_for_the_load_and_the_lock(
    tmp_path: Path, entry: Callable[[Path], object], layout: str
) -> None:
    if layout == "empty-records":
        (tmp_path / paths.RECORDS).mkdir()
    with pytest.raises(FileNotFoundError, match=r"is not a project folder: records/project\.yaml is missing"):
        entry(tmp_path)
    created = sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*"))
    assert created == (["records"] if layout == "empty-records" else [])  # nothing created: no records/.lock


@pytest.mark.parametrize("entry", [store.load_project, _hold], ids=["load", "lock"])
def test_a_records_folder_that_is_a_symbolic_link_is_refused_before_a_lock_is_created_or_a_slot_cleared_in_its_target(
    tmp_path: Path, entry: Callable[[Path], object]
) -> None:
    project, shared = tmp_path / "project", tmp_path / "shared"  # shared: say, the records/ of another project
    shared.mkdir()
    (shared / paths.PROJECT_FILE.name).write_text("name: other\n", encoding="utf-8")  # the marker passes through the link: only the link refuses
    (shared / paths.SLOT.name).write_text("a live write of the other project", encoding="utf-8")
    project.mkdir()
    (project / paths.RECORDS).symlink_to(shared, target_is_directory=True)
    with pytest.raises(ValueError, match=r"records/ is a symbolic link; a writer writes only into real folders") as caught:
        entry(project)
    assert len(str(caught.value).splitlines()) == 1
    assert sorted(path.name for path in shared.iterdir()) == [paths.SLOT.name, paths.PROJECT_FILE.name]  # no lock created there
    assert (shared / paths.SLOT.name).read_text(encoding="utf-8") == "a live write of the other project"  # the slot kept


def test_validate_records_checks_records_in_memory_and_raises_on_a_broken_reference(template: Path) -> None:
    project = store.load_project(template)
    store.validate_records(project.settings, project.taxonomy, project.works, project.resources)
    relation = project.works[ALPHA].relations[0]
    broken = project.works[ALPHA].model_copy(update={"relations": [relation.model_copy(update={"role": "uses", "target": "2000_None_Work"})]})
    with pytest.raises(ValueError, match=rf"records/works/{ALPHA}\.yaml: relations\[0\]\.target: '2000_None_Work' is not a work key"):
        store.validate_records(project.settings, project.taxonomy, {**project.works, ALPHA: broken}, project.resources)


def test_load_of_a_dump_equals_the_record(template: Path) -> None:
    project = store.load_project(template)
    assert project.settings == schema.ProjectSettings.model_validate(SETTINGS)
    assert all(project.works[key] == schema.Work.model_validate(data) for key, data in WORKS.items())
    assert project.resources["demo-dataset"] == schema.Resource.model_validate(RESOURCES["demo-dataset"])
    assert project.taxonomy.method_groups == tuple(schema.MethodGroup.model_validate(entry) for entry in TAXONOMY["method_groups"][1])
    assert project.taxonomy.keywords[0].terms == ["grid", "mesh"]


def test_dump_and_load_keep_every_string_exactly(project_dir: Path) -> None:
    data = copy.deepcopy(WORKS[ALPHA])
    data["metadata"]["title"] = " \x85padded title\N{PARAGRAPH SEPARATOR} "
    data["display"].update(display_keywords=TRICKY_TEXTS, description="\N{LINE SEPARATOR}".join(TRICKY_TEXTS))
    data["alternatives"][0]["value"] = TRICKY_TEXTS
    work = schema.Work.model_validate(data)
    store.write_record(project_dir / "records" / "works" / f"{ALPHA}.yaml", work)
    assert store.load_project(project_dir).works[ALPHA] == work


def test_dump_is_deterministic_and_leaves_out_only_the_fields_at_their_default(template: Path) -> None:
    work = store.load_project(template).works[ALPHA]
    text = store.dump_record(work)
    assert text == store.dump_record(work)
    assert text.startswith(f"key: {ALPHA}\nlegacy_id: W1\nmetadata:\n  title: Alpha network\n")
    assert "  keywords:\n    - grid\n" in text
    assert "implementations:\n  - legacy_id: I1\n" in text
    assert "links:" not in text  # a section with nothing but defaults
    assert "application_evidence" not in text
    assert "  pdf:" not in text
    assert f"  description: {LONG_TEXT}\n" in text  # one line, not folded
    assert "&id" not in text


def test_a_dump_writes_every_value_whose_absence_would_not_restore_it() -> None:
    candidate = schema.SourceCandidate(source="openalex", doi_refused=None)  # a required null
    assert yaml.safe_load(store.dump_record(candidate)) == {"source": "openalex", "doi_refused": None}
    empty = schema.ProjectSettings.model_validate(SETTINGS | {"claims": [], "presentation": {"slide_columns": ["method"], "xlsx_columns": []}})
    data = yaml.safe_load(store.dump_record(empty))
    assert (data["claims"], data["presentation"]) == ([], {"slide_columns": ["method"], "xlsx_columns": []})  # empty is no default here
    assert schema.ProjectSettings.model_validate(data) == empty
    cells = schema.WorkMatrix(cells={"mass": None})  # a held cell without a code
    assert yaml.safe_load(store.dump_record(cells)) == {"cells": {"mass": None}}
    assert (store.dump_record([]), store.dump_record([schema.MethodGroup(id="M", name="G", description="")])) == (
        "[]\n",
        "- id: M\n  name: G\n  description: ''\n",
    )


@pytest.mark.parametrize("version", [1, 2])
def test_a_project_of_an_older_format_is_refused_with_one_message(project_dir: Path, version: int) -> None:
    mutate(project_dir, "records/project.yaml", lambda data: data.update(schema_version=version, exclusions=[ALPHA]))
    mutate(project_dir, f"records/works/{ALPHA}.yaml", lambda data: data["implementations"][0].update(assignments=[{"block": "A1", "task": "t"}]))
    with pytest.raises(ValueError, match=f"schema_version {version} is an older project format, no longer read") as caught:
        store.load_project(project_dir)
    assert len(str(caught.value).splitlines()) == 1


def test_a_reworded_guiding_question_keeps_its_assignments(project_dir: Path) -> None:
    second = {"id": "T2", "name": "Another", "task": "reworded", "description": "d"}
    mutate(project_dir, "records/taxonomy/guiding_questions.yaml", lambda data: data[0].update(task="reworded", name="New name"))
    mutate(project_dir, "records/taxonomy/guiding_questions.yaml", lambda data: data.append(second))  # two questions may share a task
    project = store.load_project(project_dir)
    assert [step.question for work in project.works.values() for item in work.implementations for step in item.assignments] == ["T1", "T1"]


def test_exclusions_name_works_and_resources_each_once_and_a_missing_list_refuses(project_dir: Path) -> None:
    path = project_dir / "records" / "exclusions.yaml"
    excluded = [schema.Exclusion(id=name, reason=f"why {name}") for name in (ALPHA, "demo-dataset", "W77")]
    store.write_record(path, excluded)
    assert store.load_project(project_dir).exclusions == tuple(excluded)  # W77 is the ledger's to check
    store.write_record(path, [*excluded, excluded[0], schema.Exclusion(id="2099_Excluded_Missing", reason="r")])
    assert violations(project_dir) == [
        "records/exclusions.yaml: [3].id: duplicate excluded id '2020_Alpha_Network' (first at records/exclusions.yaml: [0].id)",
        "records/exclusions.yaml: [4].id: '2099_Excluded_Missing' is not a work key, resource key or candidate id",
    ]
    path.write_text(f"- id: {ALPHA}\n", encoding="utf-8")
    assert violations(project_dir) == ["records/exclusions.yaml: [0].reason: Field required"]
    path.unlink()
    assert violations(project_dir) == ["records/exclusions.yaml: file is missing"]  # never read as empty


def test_the_family_of_a_method_is_a_code_of_the_method_families(project_dir: Path) -> None:
    methods = [schema.MethodEntry(name=name, description="d", family=family) for name, family in (("A", "F1"), ("B", None), ("C", "F9"))]
    store.write_record(project_dir / "records" / "taxonomy" / "methods.yaml", methods)
    assert violations(project_dir) == ["records/taxonomy/methods.yaml: C.family: 'F9' is not a method family code"]


def test_write_record_replaces_the_file_atomically(project_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = project_dir / "records" / "works" / f"{ALPHA}.yaml"
    before = path.read_text(encoding="utf-8")
    changed = store.load_project(project_dir).works[ALPHA].model_copy(update={"legacy_id": "W9"})
    store.write_record(path, changed)
    assert store.load_project(project_dir).works[ALPHA].legacy_id == "W9"
    assert sorted(entry.name for entry in path.parent.iterdir()) == [f"{ALPHA}.yaml", f"{BETA}.yaml"]

    path.write_text(before, encoding="utf-8")

    def refuse(_source: str, _target: Path) -> None:
        msg = "injected failure"
        raise OSError(msg)

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError, match="injected failure"):
        store.write_record(path, changed)
    assert path.read_text(encoding="utf-8") == before
    assert sorted(entry.name for entry in path.parent.iterdir()) == [f"{ALPHA}.yaml", f"{BETA}.yaml"]


_KILLED_WRITER = """
import os, signal, sys
from pathlib import Path
from literature_evidence_map import common
from literature_evidence_map.project import project_store as store

project, step, when, key = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
publish = getattr(os, step)

def killing(*args):
    if when == "after":
        publish(*args)
    os.kill(os.getpid(), signal.SIGKILL)

setattr(os, step, killing)
with common.locks.hold_project(project, "a writer killed around its publication"):
    slot = project / common.paths.SLOT
    if step == "replace":
        work = store.load_project(project).works[key]
        store.write_record(project / "records" / "works" / f"{key}.yaml", work.model_copy(update={"legacy_id": "W9"}), temporary=slot)
    else:
        common.files.write_new_text(project / "records" / "reports" / "new.md", "complete report\\n", temporary=slot)
"""


@pytest.mark.parametrize(("step", "when"), [("replace", "before"), ("replace", "after"), ("link", "before"), ("link", "after")])
def test_a_writer_killed_around_its_publication_leaves_old_or_new_bytes_and_the_next_holder_clears_its_slot(
    project_dir: Path, step: str, when: str
) -> None:
    (project_dir / "records" / "reports").mkdir()
    record, report, slot = (
        project_dir / "records" / "works" / f"{ALPHA}.yaml",
        project_dir / "records" / "reports" / "new.md",
        project_dir / paths.SLOT,
    )
    done = subprocess.run(  # noqa: S603 - the test's own interpreter and code
        [sys.executable, "-c", _KILLED_WRITER, str(project_dir), step, when, ALPHA],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == -signal.SIGKILL, done.stderr
    published = when == "after"
    if step == "replace":
        assert store.load_project(project_dir).works[ALPHA].legacy_id == ("W9" if published else "W1")  # a load leaves the slot alone
        assert slot.exists() is not published  # a rename moves the slot away
        if not published:
            assert store.parse_yaml(slot.read_text(encoding="utf-8"))["legacy_id"] == "W9"  # the whole payload, written before the rename
    else:
        assert (report.exists(), slot.read_text(encoding="utf-8")) == (published, "complete report\n")
        if published:
            assert os.path.samestat(slot.stat(), report.stat())  # the link's two names of one inode
    with locks.hold_project(project_dir, "the next writer"):
        assert not slot.exists()
    assert store.load_project(project_dir).works[ALPHA].legacy_id == ("W9" if step == "replace" and published else "W1")
    if step == "link" and published:
        assert report.read_text(encoding="utf-8") == "complete report\n"  # the published name kept its inode
    assert record.exists()


def test_the_next_holder_clears_only_the_slot_and_a_stray_temporary_file_in_works_still_refuses(project_dir: Path) -> None:
    (project_dir / "records" / "works" / "tmpab12cd.tmp").write_text("half", encoding="utf-8")  # what a random temporary name of old left
    (project_dir / paths.SLOT).write_text("half", encoding="utf-8")
    with locks.hold_project(project_dir, "the next writer"):
        pass
    assert not (project_dir / paths.SLOT).exists()
    assert violations(project_dir) == ["records/works/tmpab12cd.tmp: not a record file; only <key>.yaml files belong here"]


def test_every_repeated_yaml_key_is_refused_with_its_line(project_dir: Path) -> None:
    edit_text(project_dir, "records/resources/demo-dataset.yaml", "name: Demo dataset\n", "name: Demo dataset\nname: Again\n")
    rows = edit_text(project_dir, "records/resources/demo-dataset.yaml", "    currency: EUR\n", "    currency: EUR\n    currency: USD\n").splitlines()
    assert violations(project_dir) == [
        f"records/resources/demo-dataset.yaml: duplicate key 'currency' at line {rows.index('    currency: USD') + 1}",
        f"records/resources/demo-dataset.yaml: duplicate key 'name' at line {rows.index('name: Again') + 1}",
    ]


def test_repeated_keys_are_listed_beside_a_constructor_error_of_their_file(project_dir: Path) -> None:
    path = "records/resources/demo-dataset.yaml"
    edit_text(project_dir, path, "name: Demo dataset\n", "name: Demo dataset\nname: Again\n")
    edit_text(project_dir, path, "year: 2019\n", "year: 2019-02-30\n")
    rows = edit_text(project_dir, path, "    currency: EUR\n", "    currency: EUR\n    currency: USD\n").splitlines()
    found = violations(project_dir)
    assert [line for line in found if "duplicate key" in line] == [
        f"{path}: duplicate key 'currency' at line {rows.index('    currency: USD') + 1}",  # constructed after the invalid date
        f"{path}: duplicate key 'name' at line {rows.index('name: Again') + 1}",
    ]
    (constructor_error,) = (line for line in found if "duplicate key" not in line)
    assert constructor_error.startswith(f"{path}: ")
    assert f"line {rows.index('year: 2019-02-30') + 1}," in constructor_error


def test_a_yaml_text_is_refused_as_its_file_is(tmp_path: Path) -> None:
    text = "name: first\nyear: 2019\nname: again\n"
    (tmp_path / "record.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate key 'name' at line 3") as from_text:
        store.parse_yaml(text)
    with pytest.raises(ValueError, match="duplicate key") as from_file:
        store.read_yaml(tmp_path / "record.yaml")
    assert str(from_text.value) == str(from_file.value)


def test_a_yaml_constructor_error_is_listed_with_its_file(project_dir: Path) -> None:
    rows = edit_text(project_dir, f"records/works/{ALPHA}.yaml", "publication_date: '2020-05-01'", "publication_date: 2020-02-30").splitlines()
    edit_text(project_dir, "records/resources/demo-dataset.yaml", "name: Demo dataset\n", "<<: {name: Merged}\nname: Demo dataset\n")
    mutate(project_dir, "records/taxonomy/keywords.yaml", lambda data: data[0].update(terms="grid"))
    found = violations(project_dir)
    assert len(found) == 4
    assert found[0] == SKIPPED + "work display keywords, implementation legacy ids"
    assert found[1].startswith("records/resources/demo-dataset.yaml: ")
    assert "tag:yaml.org,2002:merge" in found[1]  # a merge key is refused: a later key would replace a merged value silently
    assert found[2].startswith("records/taxonomy/keywords.yaml: [0].terms: ")
    assert found[3].startswith(f"records/works/{ALPHA}.yaml: ")
    assert f"line {rows.index('  publication_date: 2020-02-30') + 1}," in found[3]


def test_stray_entries_in_record_and_taxonomy_folders_are_refused(project_dir: Path) -> None:
    (project_dir / "records" / "works" / "notes.txt").write_text("x", encoding="utf-8")
    (project_dir / "records" / "resources" / "sub").mkdir()
    (project_dir / "records" / "taxonomy" / "typo.yaml").write_text("[]\n", encoding="utf-8")
    (project_dir / "records" / "taxonomy" / "drafts").mkdir()
    assert violations(project_dir) == [
        "records/resources/sub: not a record file; only <key>.yaml files belong here",
        "records/taxonomy/drafts: not a taxonomy file; only the seven taxonomy files and the vocabularies belong here",
        "records/taxonomy/typo.yaml: not a taxonomy file; only the seven taxonomy files and the vocabularies belong here",
        "records/works/notes.txt: not a record file; only <key>.yaml files belong here",
    ]


def test_a_write_folder_that_holds_a_project_file_is_refused(project_dir: Path) -> None:
    for folder in (paths.REPORTS, paths.CANDIDATES):  # another project there, whose lock no writer of this one holds
        (project_dir / folder / paths.RECORDS).mkdir(parents=True)
        (project_dir / folder / paths.PROJECT_FILE).write_text("name: other\n", encoding="utf-8")
    nested = "holds records/project.yaml, so it is another project's folder; a writer writes only into its own project"
    assert violations(project_dir) == [f"records/candidates/: {nested}", f"records/reports/: {nested}"]


def test_a_key_that_differs_from_the_file_name_is_refused(project_dir: Path) -> None:
    (project_dir / "records" / "works" / f"{BETA}.yaml").rename(project_dir / "records" / "works" / "2021_Beta_Renamed.yaml")
    assert violations(project_dir) == [f"records/works/2021_Beta_Renamed.yaml: key '{BETA}' differs from the file name"]


@pytest.mark.parametrize("name", ["2019_Alpha_Early", "2099_Alpha_Late"])  # read before and after the file whose key it claims
def test_a_record_that_claims_the_key_of_a_failed_file_is_kept_beside_it(project_dir: Path, name: str) -> None:
    shutil.copy(project_dir / "records" / "works" / f"{ALPHA}.yaml", project_dir / "records" / "works" / f"{name}.yaml")
    mutate(project_dir, f"records/works/{name}.yaml", lambda data: data["classification"].update(cluster="c9"))
    rows = edit_text(project_dir, f"records/works/{ALPHA}.yaml", "legacy_id: W1\n", "legacy_id: W1\nlegacy_id: W1\n").splitlines()
    assert violations(project_dir) == sorted(
        [
            SKIPPED + "implementation legacy ids",
            f"records/works/{ALPHA}.yaml: duplicate key 'legacy_id' at line {rows.index('legacy_id: W1') + 2}",
            f"records/works/{name}.yaml: key '{ALPHA}' differs from the file name",
            f"records/works/{name}.yaml: classification.cluster: 'c9' is not a topic cluster key",
        ],
    )


def test_two_records_that_claim_one_key_are_both_kept_and_refused(project_dir: Path) -> None:
    shutil.copy(project_dir / "records" / "works" / f"{ALPHA}.yaml", project_dir / "records" / "works" / "2099_Alpha_Copy.yaml")
    shutil.copy(project_dir / "records" / "resources" / "demo-dataset.yaml", project_dir / "records" / "resources" / "other-dataset.yaml")
    alpha, work_copy = f"records/works/{ALPHA}.yaml", "records/works/2099_Alpha_Copy.yaml"
    resource, resource_copy = "records/resources/demo-dataset.yaml", "records/resources/other-dataset.yaml"
    assert violations(project_dir) == sorted(
        [
            f"{work_copy}: key '{ALPHA}' differs from the file name",
            f"{work_copy}: key: duplicate work key '{ALPHA}' (first at {alpha}: key)",
            f"{work_copy}: legacy_id: duplicate work legacy id 'W1' (first at {alpha}: legacy_id)",
            f"{work_copy}: implementations[0].legacy_id: duplicate implementation legacy id 'I1' (first at {alpha}: implementations[0].legacy_id)",
            f"{resource_copy}: key 'demo-dataset' differs from the file name",
            f"{resource_copy}: key: duplicate resource key 'demo-dataset' (first at {resource}: key)",
            f"{resource_copy}: legacy_id: duplicate resource legacy id 'R1' (first at {resource}: legacy_id)",
        ],
    )


def test_every_file_violation_is_listed_with_file_and_field(project_dir: Path) -> None:
    (project_dir / "records" / "taxonomy" / "aspects.yaml").unlink()
    mutate(project_dir, f"records/works/{ALPHA}.yaml", lambda data: data["metadata"].update(year="2020"))
    mutate(project_dir, "records/taxonomy/keywords.yaml", lambda data: data[0].update(terms="grid"))
    found = violations(project_dir)
    assert len(found) == 4
    assert found[0] == SKIPPED + "aspect codes, work display keywords, implementation legacy ids"
    assert found[1] == "records/taxonomy/aspects.yaml: file is missing"
    assert found[2].startswith("records/taxonomy/keywords.yaml: [0].terms: ")
    assert found[3].startswith(f"records/works/{ALPHA}.yaml: metadata.year: ")


def test_reference_checks_run_beside_file_errors_and_skip_only_unloaded_targets(project_dir: Path) -> None:
    mutate(project_dir, "records/taxonomy/keywords.yaml", lambda data: data[0].update(terms="grid"))
    mutate(project_dir, "records/taxonomy/building_blocks.yaml", lambda data: data[1].update(description=5))
    mutate(project_dir, "records/resources/demo-dataset.yaml", lambda data: data["work_links"][0].update(work="2099_Linked_Missing"))
    mutate(project_dir, f"records/works/{ALPHA}.yaml", lambda data: data["implementations"][0]["assignments"][0].update(block="A98"))
    found = violations(project_dir)
    assert len(found) == 4
    assert found[0] == SKIPPED + "building block ids, work display keywords"
    assert found[1] == "records/resources/demo-dataset.yaml: work_links[0].work: '2099_Linked_Missing' is not a work key"
    assert found[2].startswith("records/taxonomy/building_blocks.yaml: [1].description: ")
    assert found[3].startswith("records/taxonomy/keywords.yaml: [0].terms: ")


def test_an_alternative_path_must_resolve_on_its_own_record(project_dir: Path) -> None:
    mutate(project_dir, f"records/works/{BETA}.yaml", lambda data: data["alternatives"][0].update(field="implementations[I1].how"))
    assert violations(project_dir) == [
        SKIPPED + "implementation legacy ids",
        f"records/works/{BETA}.yaml: alternatives[0].field: 'implementations[I1].how' does not resolve: "
        "'implementations' holds no item with legacy_id or id 'I1'",
    ]


def test_every_reference_kind_is_checked(project_dir: Path) -> None:
    shutil.copy(project_dir / "records" / "resources" / "demo-dataset.yaml", project_dir / "records" / "resources" / "second-dataset.yaml")
    mutate(project_dir, "records/resources/second-dataset.yaml", lambda data: data.update(key="second-dataset"))

    def break_settings(data: dict[str, Any]) -> None:
        data["matrices"][0]["codes"].append({"code": "R", "meaning": "again"})
        columns = [*TASKS["columns"], {"key": "mass", "label": "Mass again"}]
        data["matrices"].append(TASKS | {"key": "criteria", "columns": columns, "codes": data["matrices"][0]["codes"][:3]})

    mutate(project_dir, "records/project.yaml", break_settings)
    mutate(project_dir, "records/taxonomy/guiding_questions.yaml", lambda data: data.append(dict(data[0])))
    mutate(project_dir, "records/taxonomy/method_groups.yaml", lambda data: data[0].update(guides=["T9"], members=["A97"], children=["M9", "M2"]))
    mutate(project_dir, "records/taxonomy/method_groups.yaml", lambda data: data[1].update(children=["M1"]))
    mutate(project_dir, "records/taxonomy/building_blocks.yaml", lambda data: data[0]["hierarchy"][0].update(child="A96", evidence=["I9"]))

    def break_alpha(data: dict[str, Any]) -> None:
        data["relations"][0]["target"] = "2099_Nobody_Known"
        data["relations"][1]["target"] = "A99"
        implementation = data["implementations"][0]
        implementation["assignments"][0].update(block="A98", question="T8")
        implementation.update(aspects=["P1", "P9"], transfer_aspects=["P8"])
        data["classification"].update(cluster="c9", also_clusters=["c8"], tier="t9")
        data["matrix"]["cells"].update(mass="R+Q", volume="R")
        data["matrix"]["labels"].update(contrast="Kontrast")

    def break_beta(data: dict[str, Any]) -> None:
        data["legacy_id"] = "W1"
        data["implementations"][0]["legacy_id"] = "I1"
        data["alternatives"][0]["field"] = "implementations[I1].how"

    mutate(project_dir, f"records/works/{ALPHA}.yaml", break_alpha)
    mutate(project_dir, f"records/works/{BETA}.yaml", break_beta)
    mutate(project_dir, "records/resources/demo-dataset.yaml", lambda data: data["work_links"][0].update(work="2099_Linked_Missing"))
    mutate(project_dir, "records/resources/demo-dataset.yaml", lambda data: data["described_by"].update(work="2099_Describer_Missing"))

    alpha, beta, groups = f"records/works/{ALPHA}.yaml", f"records/works/{BETA}.yaml", "records/taxonomy/method_groups.yaml"
    demo, second = "records/resources/demo-dataset.yaml", "records/resources/second-dataset.yaml"
    assert violations(project_dir) == sorted(
        [
            "records/project.yaml: matrices[1].key: duplicate matrix key 'criteria' (first at records/project.yaml: matrices[0].key)",
            "records/project.yaml: matrices[1].columns[1].key: duplicate matrix column key 'mass'"
            " (first at records/project.yaml: matrices[0].columns[0].key)",
            "records/project.yaml: matrices[0].codes[3].code: duplicate matrix code 'R' (first at records/project.yaml: matrices[0].codes[0].code)",
            "records/taxonomy/guiding_questions.yaml: duplicate guiding question id 'T1' (first at records/taxonomy/guiding_questions.yaml)",
            f"{groups}: M1.guides[0]: 'T9' is not a guiding question id",
            f"{groups}: M1.members[0]: 'A97' is not a building block id",
            f"{groups}: M1.children[0]: 'M9' is not a method group id",
            f"{groups}: children form a cycle: M1 -> M2 -> M1",
            "records/taxonomy/building_blocks.yaml: A1.hierarchy[0].child: 'A96' is not a building block id",
            "records/taxonomy/building_blocks.yaml: A1.hierarchy[0].evidence[0]: 'I9' is not an implementation legacy id",
            f"{alpha}: relations[0].target: '2099_Nobody_Known' is not a work key",
            f"{alpha}: relations[1].target: 'A99' is not a building block id",
            f"{alpha}: implementations[0].assignments[0].block: 'A98' is not a building block id",
            f"{alpha}: implementations[0].assignments[0].question: 'T8' is not a guiding question id",
            f"{alpha}: implementations[0].aspects[1]: 'P9' is not an aspect code",
            f"{alpha}: implementations[0].transfer_aspects[0]: 'P8' is not an aspect code",
            f"{alpha}: classification.cluster: 'c9' is not a topic cluster key",
            f"{alpha}: classification.also_clusters[0]: 'c8' is not a topic cluster key",
            f"{alpha}: classification.tier: 't9' is not a tier key",
            f"{alpha}: matrix.cells: 'volume' is not a column of a project matrix",
            f"{alpha}: matrix.cells.mass: 'Q' is not a code of the column's matrix",
            f"{alpha}: matrix.labels: 'contrast' is not a column of a project matrix",
            f"{beta}: legacy_id: duplicate work legacy id 'W1' (first at {alpha}: legacy_id)",
            f"{beta}: implementations[0].legacy_id: duplicate implementation legacy id 'I1' (first at {alpha}: implementations[0].legacy_id)",
            "records/resources/demo-dataset.yaml: work_links[0].work: '2099_Linked_Missing' is not a work key",
            "records/resources/demo-dataset.yaml: described_by.work: '2099_Describer_Missing' is not a work key",
            f"{second}: legacy_id: duplicate resource legacy id 'R1' (first at {demo}: legacy_id)",
        ],
    )


def test_a_sub_theme_names_a_cluster_without_parent_and_a_work_may_be_classified_in_it(project_dir: Path) -> None:
    clusters = "records/taxonomy/topic_clusters.yaml"
    siblings = [{"key": key, "label": "Sub", "short": f"S{key}", "parent": "c1"} for key in ("c1z", "c1a")]  # not alphabetical
    mutate(project_dir, clusters, lambda data: data.extend(siblings))
    mutate(project_dir, f"records/works/{ALPHA}.yaml", lambda data: data["classification"].update(cluster="c1a", also_clusters=["c1", "c2"]))
    loaded = store.load_project(project_dir)
    placed = loaded.works[ALPHA].classification
    assert placed.cluster == "c1a"
    root = placed.model_copy(update={"cluster": "c1", "also_clusters": ["c2"]})  # loads, but the review and `status` name it

    def problems(value: schema.Classification) -> set[str]:
        return set(store.classification_problems(value, loaded.settings, loaded.taxonomy, stored=value))

    assert problems(root) - problems(placed) == {"cluster 'c1' has sub-themes: name one of ['c1z', 'c1a']"}  # taxonomy order
    third = {"key": "c1b", "label": "Deeper", "short": "D", "parent": "c1a"}  # a sub-theme as parent: a third level
    mutate(project_dir, clusters, lambda data: data.extend([third, {"key": "c3", "label": "Lost", "short": "L", "parent": "c9"}]))
    assert violations(project_dir) == [
        f"{clusters}: c1b.parent: 'c1a' is not the key of a topic cluster without parent",
        f"{clusters}: c3.parent: 'c9' is not the key of a topic cluster without parent",
    ]


def test_a_display_keyword_outside_the_keyword_groups_is_refused(project_dir: Path) -> None:
    mutate(project_dir, f"records/works/{ALPHA}.yaml", lambda data: data["display"].update(keywords=["grid", "outlier"]))
    assert violations(project_dir) == [
        f"records/works/{ALPHA}.yaml: display.keywords[1]: 'outlier' is not a term of a group in records/taxonomy/keywords.yaml"
    ]


def test_a_term_of_two_groups_with_a_menu_of_their_own_is_refused(project_dir: Path) -> None:
    groups = [{"group": name, "terms": ["grid", name.lower()], "menu": menu} for name, menu in (("Task", True), ("Model", True), ("Rest", False))]
    mutate(project_dir, "records/taxonomy/keywords.yaml", lambda data: data.__setitem__(slice(None), groups))
    assert violations(project_dir) == ["records/taxonomy/keywords.yaml: 'grid' stands in the menus [0] and [1]: give it one name per menu"]


def test_a_deep_cycle_of_method_groups_is_reported(project_dir: Path) -> None:
    count = 1101  # deeper than the default recursion limit
    rows = (f"- {{id: M{index}, name: G, description: d, children: [M{(index + 1) % count}]}}\n" for index in range(count))
    (project_dir / "records" / "taxonomy" / "method_groups.yaml").write_text("".join(rows), encoding="utf-8")
    cycle = " -> ".join(f"M{index}" for index in [*range(count), 0])
    assert violations(project_dir) == [f"records/taxonomy/method_groups.yaml: children form a cycle: {cycle}"]


def test_a_cell_locator_must_name_a_column_of_a_project_matrix(project_dir: Path) -> None:
    located = {"mass": VERIFIED, "contrast": VERIFIED}
    mutate(project_dir, f"records/works/{ALPHA}.yaml", lambda data: data["matrix"].update(locators=located))
    assert violations(project_dir) == [f"records/works/{ALPHA}.yaml: matrix.locators: 'contrast' is not a column of a project matrix"]


def test_a_project_without_matrix_allows_no_cells_or_labels(project_dir: Path) -> None:
    mutate(project_dir, "records/project.yaml", lambda data: data.pop("matrices"))
    found = violations(project_dir)
    assert f"records/works/{ALPHA}.yaml: matrix.cells: 'mass' is not a column of a project matrix" in found
    assert f"records/works/{ALPHA}.yaml: matrix.labels: 'energy' is not a column of a project matrix" in found
    assert f"records/works/{BETA}.yaml: matrix.cells: 'mass' is not a column of a project matrix" in found


def test_a_cell_takes_the_codes_of_its_columns_matrix_only(project_dir: Path) -> None:
    mutate(project_dir, "records/project.yaml", lambda data: data["matrices"].append(TASKS))
    mutate(project_dir, f"records/works/{ALPHA}.yaml", lambda data: data["matrix"]["cells"].update(track="R+T"))
    assert store.load_project(project_dir).works[ALPHA].matrix.cells == {"mass": "R+B", "energy": "?", "track": "R+T"}
    mutate(project_dir, f"records/works/{ALPHA}.yaml", lambda data: data["matrix"]["cells"].update(track="B", mass="T"))
    alpha = f"records/works/{ALPHA}.yaml: matrix.cells"
    assert violations(project_dir) == [
        f"{alpha}.mass: 'T' is not a code of the column's matrix",
        f"{alpha}.track: 'B' is not a code of the column's matrix",
    ]
