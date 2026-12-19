"""Tests of `init`: the empty template of a new project folder and its all-or-nothing creation.

Responsibilities:
  - Check that `init` (through the command line) writes a project that loads with the given title and language, the
    reference edge weights, empty taxonomy files, the working folders and an empty candidate ledger, and leaves no
    staging folder
  - Check that an existing path, an empty folder included, refuses and stays as it was

Design principles:
  - The project is read back through `load_project` and the ledger's `load`, the readers the other commands use

This module does NOT:
  - Test the store's validation or the other commands on the new project
"""

import dataclasses
from pathlib import Path

import pytest

from llm_literature_mapping import cli
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_init as init
from llm_literature_mapping.project import project_store as store


def test_init_writes_a_project_that_loads(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "demo"
    assert cli.main(["init", "--project", str(folder), "--title", "Demo literature", "--language", "de"]) == 0
    project = store.load_project(folder)
    settings = project.settings
    assert (settings.schema_version, settings.name, settings.title, settings.language) == (2, "demo", "Demo literature", "de")
    assert (settings.outputs, settings.search_allowed, settings.tiers, settings.matrix) == (["html", "xlsx", "pptx"], True, [], None)
    assert settings.edge_type_weights.model_dump() == dict(init.EDGE_TYPE_WEIGHTS)
    assert all(getattr(project.taxonomy, field.name) == () for field in dataclasses.fields(project.taxonomy))
    taxonomy = ("building_blocks", "guiding_questions", "keywords", "method_families", "method_groups", "physics", "topic_clusters")
    assert sorted(path.name for path in (folder / "taxonomy").iterdir()) == [f"{name}.yaml" for name in taxonomy]
    assert {path.name for path in folder.iterdir() if path.is_dir()} == {*store.WRITE_FOLDERS, "inbox", "outputs"}
    assert candidates.load(folder) == candidates.Ledger({}, ())
    assert [path.name for path in tmp_path.iterdir()] == ["demo"]  # no staging folder left
    assert "next:" in capsys.readouterr().out


def test_init_refuses_an_existing_path(tmp_path: Path) -> None:
    folder = tmp_path / "demo"
    folder.mkdir()
    with pytest.raises(FileExistsError, match="exists"):
        init.init_project(folder, "Demo", "en")
    assert (list(folder.iterdir()), [path.name for path in tmp_path.iterdir()]) == ([], ["demo"])
