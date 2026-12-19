"""Tests of the build script of the revised legacy graph page, run as `__main__` on a tiny project written to disk.

Responsibilities:
  - Check a migration snapshot whose round trip passes: the page is written, the count of the explaining rule and
    `unexplained 0` are printed, the script exits 0 and `--report` writes the report
  - Check a snapshot whose template titles lack the marker of the unchecked bibliographies: the rule `d2_marker`
    explains it, and each work without checked bibliography, and without checked classification, is printed with its
    concrete reason (a declared PDF without sha256, no PDF declared) and counted
  - Check a snapshot with an unexplained difference: the page is written and the script exits 1
  - Check a project that carries a check: the page is written, one line says that the round trip does not apply, the
    bibliography diagnostics are still printed, the script exits 0 and `--report` writes no file
  - Check that a legacy sidecar that is no JSON object ends the script with a message naming it, and that a page or
    report path inside the project folder ends it before anything is written (the legacy tools write outside projects)
  - Report the exit status as the process would have it: 0 for a normal return or `SystemExit(0)`, the code otherwise

Design principles:
  - The project folder is written by the migration's writer (`migration_run.write_project`); the config and the template
    are built from the helpers of test_outputs_legacy_dataset, where the template is the page of the projection itself
    (the snapshot), of one with an old PDF URL (explained by a rule) or of one with a changed title (unexplained)
  - No PDF is filed, so the page-text cache is an empty folder and no binding is computed

This module does NOT:
  - Test the projection, the page writer or the round-trip rules (test_outputs_legacy_dataset, test_outputs_legacy_roundtrip)
"""

import copy
import json
import re
import runpy
import sys
from collections.abc import Callable
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
from test_outputs_legacy_dataset import _COLUMNS, _KEYS, _SIDECAR, _project, _project_payloads, _template, _with_checks

from llm_literature_mapping.migration import migration_records as records
from llm_literature_mapping.migration import migration_run as run
from llm_literature_mapping.outputs import outputs_legacy_dataset as dataset
from llm_literature_mapping.outputs import outputs_legacy_page as page
from llm_literature_mapping.project import project_store as store

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migration" / "build_legacy_graph.py"
_OLD_PDF = "PDFs/old/first.pdf"  # the template's PDF URL before the migration; the rule `pdf_target` explains the new one


def _write_project(folder: Path, project: store.Project) -> None:
    """Write the project and its legacy sidecar with the migration's writer."""
    migrated = records.MigratedProject(
        project.settings, project.taxonomy, project.works, project.resources, MappingProxyType({}), (), MappingProxyType(_SIDECAR)
    )
    run.write_project(migrated, folder, pdf_root=folder.parent / "pdfs")


def _old_pdf(paper: dict[str, Any]) -> None:
    paper["pdf"] = _OLD_PDF  # explained by the rule `pdf_target`


def _changed_title(paper: dict[str, Any]) -> None:
    paper["title"] = "Another title"  # no rule explains it


def _legacy_title(paper: dict[str, Any]) -> None:
    paper["title"] = paper["title"].split(dataset.MARKERS["de"])[0]  # the legacy page has no marker nor label; `d2_marker` explains both


def _arguments(
    tmp_path: Path, project: store.Project, *, edit: Callable[[dict[str, Any]], None] | None = None, sidecar: object = None, report: bool = False
) -> list[str]:
    """Write project, config and template into the folder and return the script's arguments (`--out` and `--report` are new files).

    `edit` changes the first paper of the template, so that it differs from the projection; a given `sidecar` replaces
    the written one, so that it may be malformed.
    """
    _write_project(tmp_path / "project", project)
    if sidecar is not None:
        (tmp_path / "project" / "reports" / "legacy_unmapped.json").write_text(json.dumps(sidecar), encoding="utf-8")
    (tmp_path / "cache").mkdir()
    (tmp_path / "pdfs").mkdir()
    payloads = copy.deepcopy(_project_payloads(project))
    if edit is not None:
        edit(payloads.dataset["papers"][0])
    skeleton, template = _template(tmp_path), tmp_path / "snapshot.html"
    page.write_page(skeleton, payloads, template)
    config = {"settings": project.settings.model_dump(mode="json"), "page": skeleton.name, "pdf_root": "pdfs", "graph_columns": _COLUMNS}
    (tmp_path / "config.yaml").write_text(json.dumps(config), encoding="utf-8")  # JSON is YAML
    given = {
        "template": template,
        "project": tmp_path / "project",
        "config": tmp_path / "config.yaml",
        "cache": tmp_path / "cache",
        "out": tmp_path / "out.html",
    }
    arguments = [f"--{name}={path}" for name, path in given.items()]
    return [*arguments, f"--report={tmp_path / 'report.md'}"] if report else arguments


def _run(arguments: list[str], monkeypatch: pytest.MonkeyPatch) -> object:
    """Run the script as `__main__` and return the exit status the process would have (0 for a return or `SystemExit(0)`)."""
    monkeypatch.setattr(sys, "argv", ["build_legacy_graph.py", *arguments])
    try:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    except SystemExit as stop:
        return 0 if stop.code is None else stop.code
    return 0


def test_a_round_trip_that_passes_writes_the_page_and_the_report_and_exits_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    status = _run(_arguments(tmp_path, _project(), edit=_old_pdf, report=True), monkeypatch)
    printed = capsys.readouterr().out
    assert status == 0
    assert (tmp_path / "out.html").is_file()
    assert (tmp_path / "report.md").is_file()
    assert f"page written to {tmp_path / 'out.html'}" in printed
    assert "pdf_target\tpapers\t1\n" in printed
    assert "unexplained\t0" in printed


def test_the_marker_of_an_unchecked_bibliography_is_explained_and_its_work_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    status = _run(_arguments(tmp_path, _project(), edit=_legacy_title), monkeypatch)
    printed = capsys.readouterr().out
    assert status == 0
    assert "d2_marker\tpapers\t1\n" in printed
    assert f"bibliography unchecked\t{_KEYS[0]}\tthe record of PDF {_KEYS[0]}.pdf has no sha256\n" in printed  # declared, not filed
    assert f"bibliography unchecked\t{_KEYS[1]}\tno PDF declared\n" in printed
    assert "unchecked bibliographies\t2\n" in printed
    assert f"classification unchecked\t{_KEYS[0]}\tthe record of PDF {_KEYS[0]}.pdf has no sha256\n" in printed  # the same reasons
    assert f"classification unchecked\t{_KEYS[1]}\tno PDF declared\n" in printed
    assert "unchecked classifications\t2\n" in printed


def test_an_unexplained_difference_writes_the_page_and_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    status = _run(_arguments(tmp_path, _project(), edit=_changed_title), monkeypatch)
    assert status == 1
    assert (tmp_path / "out.html").is_file()
    assert re.search(r"unexplained\t[1-9]", capsys.readouterr().out)


def test_a_project_with_checks_skips_the_round_trip_and_writes_no_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    status = _run(_arguments(tmp_path, _with_checks(_project()), report=True), monkeypatch)
    printed = capsys.readouterr().out
    assert status == 0
    assert (tmp_path / "out.html").is_file()
    assert not (tmp_path / "report.md").exists()
    assert "the round trip (the migration's acceptance) does not apply" in printed
    assert "unexplained" not in printed
    assert "unchecked bibliographies\t2\n" in printed  # the diagnostics stay without the round trip


def test_a_legacy_sidecar_that_is_no_json_object_ends_the_script_with_a_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    status = _run(_arguments(tmp_path, _project(), sidecar=[1]), monkeypatch)
    assert isinstance(status, str)
    assert status.endswith("legacy_unmapped.json: the legacy sidecar is not a JSON object")
    assert not (tmp_path / "out.html").exists()


@pytest.mark.parametrize("name", ["out", "report"])
def test_a_page_or_report_inside_a_project_folder_ends_the_script_before_anything_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    arguments = _arguments(tmp_path, _project(), report=True)
    inside = tmp_path / "project" / "reports" / f"{name}.new"
    status = _run([f"--{name}={inside}" if argument.startswith(f"--{name}=") else argument for argument in arguments], monkeypatch)
    assert isinstance(status, str)
    assert "lies in the project folder" in status
    assert not inside.exists()
    assert not (tmp_path / "out.html").exists()
