"""Tests of the vocabulary installer on a tiny synthetic project.

Responsibilities:
  - Check that an approved vocabulary makes its entries current, a method with its family, and retires the dropped ones,
    and that a repeated name, an unknown family and a family of an area are refused without a write
  - Check that a taxonomy folder that is a symbolic link is refused and nothing behind it changes

Design principles:
  - The project is written by `write_record` from the settings of test_sources_identify and two small vocabulary files,
    so no fixture file is versioned
  - The mount table is a file of the test naming the root as local, so the project lock is taken on any machine

This module does NOT:
  - Test the classification of works or how the outputs show it (test_outputs_xlsx)
"""

from pathlib import Path

import pytest
import yaml
from test_sources_identify import SETTINGS, TAXONOMY

from literature_evidence_map import common
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.project import project_vocabulary as vocabulary

AREAS = [{"name": "Image synthesis", "description": "images"}, {"name": "Old area", "description": "d", "retired": True}]
METHODS = [{"name": "Learned samplers", "description": "d"}, {"name": "Old method", "description": "d", "retired": True}]
EDITING = {"name": "Image editing", "description": "editing"}


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Return a project without works whose areas and methods each hold one current and one retired entry."""
    folder = tmp_path / "demo"
    for name in ("taxonomy", "works", "resources"):
        (folder / "records" / name).mkdir(parents=True)
    store.write_record(folder / "records" / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    store.write_record(folder / "records" / "exclusions.yaml", [])
    for name in TAXONOMY:
        (folder / "records" / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    store.write_record(folder / "records" / "taxonomy" / "method_families.yaml", [schema.CodeLabel(code="GEN", label="Generative")])
    (folder / "records" / "taxonomy" / "areas.yaml").write_text(yaml.safe_dump(AREAS), encoding="utf-8")
    (folder / "records" / "taxonomy" / "methods.yaml").write_text(yaml.safe_dump(METHODS), encoding="utf-8")
    return folder


def _approved(tmp_path: Path, entries: dict[str, object]) -> Path:
    path = tmp_path / "vocabulary.yaml"
    path.write_text(yaml.safe_dump(entries), encoding="utf-8")
    return path


def test_the_installer_makes_the_approved_entries_current_and_retires_the_dropped_ones(project: Path, tmp_path: Path) -> None:
    method = {"name": "Old method", "description": "back", "family": "GEN"}
    entries: dict[str, object] = {"areas": [EDITING], "methods": [method]}
    installed = vocabulary.install(project, _approved(tmp_path, entries))
    assert (installed.current, installed.retired) == (
        {"areas": ["Image editing"], "methods": ["Old method"]},
        {"areas": ["Image synthesis", "Old area"], "methods": ["Learned samplers"]},
    )
    assert [entry.family for entry in store.load_project(project).taxonomy.methods] == ["GEN", None]
    methods = (project / "records" / "taxonomy" / "methods.yaml").read_bytes()
    for refused, reason in (
        ({"methods": [method] * 2}, "duplicate method 'Old method'"),
        ({"methods": [method | {"family": "NONE"}]}, r"Old method\.family: 'NONE' is not a method family code"),
        ({"areas": [EDITING | {"family": "GEN"}]}, r"areas\.0\.family"),  # only a method has one
    ):
        with pytest.raises(ValueError, match=reason):
            vocabulary.install(project, _approved(tmp_path, entries | refused))
    assert (project / "records" / "taxonomy" / "methods.yaml").read_bytes() == methods


def test_the_installer_refuses_a_taxonomy_folder_that_is_a_symbolic_link_and_touches_nothing_behind_it(project: Path, tmp_path: Path) -> None:
    shared = (project / "records" / "taxonomy").rename(tmp_path / "shared")  # another project's folder, outside the locked project
    (project / "records" / "taxonomy").symlink_to(shared, target_is_directory=True)
    files = {path.name: path.read_bytes() for path in shared.iterdir()}
    with pytest.raises(ValueError, match="symbolic link"):
        vocabulary.install(project, _approved(tmp_path, {"areas": [EDITING], "methods": []}))
    assert {path.name: path.read_bytes() for path in shared.iterdir()} == files
