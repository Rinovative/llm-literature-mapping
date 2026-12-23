"""Tests of the release contracts: the installed version, the plugin that delivers the skill, and `install-vocabulary`.

Responsibilities:
  - Check that `--version` prints the installed distribution's version
  - Check that `pyproject.toml`, the plugin manifest, the skill's version statement and the installed metadata agree
  - Check that the marketplace's plugin source holds the manifest and the skill files the plugin ships
  - Check that `install-vocabulary` installs an approved list through the command line and refuses a bad one with status 1

Design principles:
  - The repository files are read where they stand; the project of the command tests is written by `write_record` from
    the settings of test_sources_identify, so no fixture file is versioned
  - The mount table is a file of the test naming the root as local, so the project lock is taken on any machine

This module does NOT:
  - Test the vocabulary merge itself (test_project_vocabulary) or the other commands (their source tests)
"""

import json
import re
import tomllib
from importlib import metadata
from pathlib import Path

import pytest
import yaml
from test_project_vocabulary import AREAS, EDITING, METHODS
from test_sources_identify import SETTINGS, TAXONOMY

from literature_evidence_map import common
from literature_evidence_map.cli import cli_main
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

CHECKOUT = Path(__file__).resolve().parents[1]
PLUGIN = CHECKOUT / "plugins" / "literature-evidence-map"
SKILL = PLUGIN / "skills" / "literature-evidence-map"


@pytest.fixture
def demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a project without works whose areas and methods hold one current and one retired entry, on a local lock."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)
    folder = tmp_path / "demo"
    for name in ("taxonomy", "works", "resources"):
        (folder / "records" / name).mkdir(parents=True)
    store.write_record(folder / "records" / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    store.write_record(folder / "records" / "exclusions.yaml", [])
    for name in TAXONOMY:
        (folder / "records" / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    (folder / "records" / "taxonomy" / "areas.yaml").write_text(yaml.safe_dump(AREAS), encoding="utf-8")
    (folder / "records" / "taxonomy" / "methods.yaml").write_text(yaml.safe_dump(METHODS), encoding="utf-8")
    return folder


def test_version_prints_the_installed_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli_main.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"literature-evidence-map {metadata.version('literature-evidence-map')}"


def test_the_versions_of_the_project_the_plugin_and_the_skill_agree() -> None:
    project_version = tomllib.loads((CHECKOUT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    plugin_version = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
    stated = re.search(r"belongs to version (\d+\.\d+\.\d+) of the tool", (SKILL / "SKILL.md").read_text(encoding="utf-8"))
    assert stated is not None
    assert project_version == plugin_version == stated.group(1) == metadata.version("literature-evidence-map")
    for name in ("SKILL.md", "sites/ice.md"):
        tags = re.findall(r"github\.com/\S+/literature-evidence-map@([^\s`'\")]+)", (SKILL / name).read_text(encoding="utf-8"))
        assert tags
        assert set(tags) == {f"v{project_version}"}


def test_the_marketplace_source_holds_the_plugin_manifest_and_the_skill_files() -> None:
    marketplace = json.loads((CHECKOUT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    (entry,) = marketplace["plugins"]
    source = CHECKOUT / entry["source"]
    assert (source / ".claude-plugin" / "plugin.json").is_file()
    for name in ("SKILL.md", "REFERENCE.md", "SETUP.md", "START.md", "sites/ice.md"):
        assert (source / "skills" / "literature-evidence-map" / name).is_file()


def test_install_vocabulary_installs_an_approved_list_and_refuses_a_repeated_name(
    demo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    approved = tmp_path / "vocabulary.yaml"
    approved.write_text(yaml.safe_dump({"areas": [EDITING], "methods": []}), encoding="utf-8")
    assert cli_main.main(["install-vocabulary", "--project", str(demo), "--vocabulary", str(approved)]) == 0
    assert "areas: 1 current, retired ['Image synthesis', 'Old area']" in capsys.readouterr().out
    approved.write_text(yaml.safe_dump({"areas": [EDITING, EDITING], "methods": []}), encoding="utf-8")
    with pytest.raises(SystemExit) as exit_info:
        cli_main.main(["install-vocabulary", "--project", str(demo), "--vocabulary", str(approved)])
    assert exit_info.value.code == 1
    assert "installation failed" in capsys.readouterr().err
