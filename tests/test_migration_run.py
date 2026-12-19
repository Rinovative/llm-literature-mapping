"""Tests of the migration run: config validation, migration from a page, the validated folder publication and the CLI.

Responsibilities:
  - Check on a tiny synthetic page (two works, one resource) that `migrate` and `write_project` publish a folder that
    `load_project` accepts, with the report, the PDF source list and the audit entry of a reading the rules resolved;
    and that every file and folder of it, the PDF copies included, is fsynced before its rename and its parent and each
    new folder above it after the rename (a spy on `os.fsync`)
  - Check the publication refusals: an existing output (a dangling symlink included) and an output inside the PDF root
    (also through a symlinked parent) before anything is written, a destination that appears during the run and a
    folder `load_project` refuses (output absent or untouched, partial folder kept)
  - Check that each listed legacy PDF is filed into `pdfs/` under its work's PDF name (a shared one once per work, a
    missing one not at all), that a legacy PDF that changed since the migration refuses the write with its full path
    and both digests and one removed since then fails it (output absent, partial folder kept), and that a listed work
    without a PDF record with a sha256 is refused before anything is written
  - Check the config refusals (unknown key, a graph column outside the matrix, a missing source, blank or shared deck
    labels, blank or repeated header names, a missing tier mapping, a wrong role set, a role outside the header, a
    repeated YAML key) and that relative config paths resolve against its folder
  - Check that the CLI turns a workbook or deck that cannot be opened into exit status 1 with a message naming the file

Design principles:
  - Page, PDFs, empty stand-in documents and config are written to `tmp_path`; no real content

This module does NOT:
  - Read a valid workbook, deck or catalogue (the merge tests and the real run own those readings)
"""

import hashlib
import json
import os
import re
import runpy
import sys
from dataclasses import fields, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
import yaml

from llm_literature_mapping.migration import migration_merge as merge
from llm_literature_mapping.migration import migration_run as run
from llm_literature_mapping.project import project_store as store

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migration" / "migrate_legacy_project.py"
_SETTINGS = {
    "schema_version": 2,
    "name": "synthetic",
    "title": "Synthetic",
    "language": "en",
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
    "matrix": {
        "key": "m",
        "label": "M",
        "columns": [{"key": "mass", "label": "Mass"}, {"key": "water", "label": "Water"}],
        "codes": [{"code": "V", "meaning": "checked"}],
    },
}
_COLUMNS = {item.name: item.name.capitalize() for item in fields(merge.WorkbookColumns)}  # each role to its header name
_HEADER = list(_COLUMNS.values())


def _paper(legacy: str, cite: str, year: int, pdf: str, cell: str) -> dict[str, Any]:
    return {"id": legacy, "cite": cite, "title": f"Work {legacy}", "year": year, "core": True, "pdf": pdf, "conservation": {"M": cell}}


def _workbook(**changes: object) -> dict[str, object]:
    return {"path": "../legacy/book.xlsx", "sheet": "S", "header": _HEADER, "columns": _COLUMNS, "tiers": {}} | changes


def _write(tmp_path: Path, *, cell: str = "V", second_pdf: str = "", **changes: Any) -> Path:  # noqa: ANN401 - config entries of any shape
    """Write the legacy sources and the config; P1 names `sub/p1.pdf`, P2 names `second_pdf` (none when empty)."""
    legacy = tmp_path / "legacy"
    (legacy / "pdfs" / "sub").mkdir(parents=True)
    (legacy / "pdfs" / "sub" / "p1.pdf").write_bytes(b"%PDF one")
    for name in ("book.xlsx", "book.csv", "deck.pptx"):  # empty: existing files for the config, no documents for the readers
        (legacy / name).touch()
    dataset = {
        "papers": [_paper("P1", "Alpha (2020)", 2020, "sub/p1.pdf", cell), _paper("P2", "Beta (2021)", 2021, second_pdf, "V")],
        "paperLabels": {"P1": {"title": "One", "slides": [3, 4]}, "P2": {"title": "Two"}},  # P1's slide list: a reading a rule resolves
        "ideas": [],
        "resources": [{"id": "R1", "resource": "Data Set", "kind": "dataset", "description": "D", "work": "P1", "workReason": "r"}],
    }
    page = f'<script id="dataset" type="application/json">{json.dumps(dataset)}</script><script>const clusterAtlas = {{"groups": {{}}}};</script>'
    (legacy / "page.html").write_text(page, encoding="utf-8")
    config = {"settings": _SETTINGS, "page": "../legacy/page.html", "pdf_root": "../legacy/pdfs", "graph_columns": {"M": "mass"}} | changes
    path = tmp_path / "config" / "migration.yaml"
    path.parent.mkdir()
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def _occupy(path: Path, kind: str) -> None:
    """Create an empty folder or a dangling symlink at the path."""
    if kind == "folder":
        path.mkdir()
    else:
        path.symlink_to(path.parent / "missing")


def _partials(tmp_path: Path) -> list[Path]:
    return [path for path in tmp_path.iterdir() if path.name.startswith("out.partial-")]


def test_migration_writes_a_folder_that_loads(tmp_path: Path) -> None:
    config = run.load_config(_write(tmp_path))
    assert config.page == (tmp_path / "legacy" / "page.html").resolve()
    project = run.migrate(config)
    unmapped = {"papers[P1].dateKey": 20200300, "methodPaths": {"T1": ["M1"]}, "label": "Größe"}
    project = replace(project, unmapped=MappingProxyType(unmapped))
    out = tmp_path / "out" / "project"
    run.write_project(project, out, pdf_root=config.pdf_root)
    kept = (out / "reports" / "legacy_unmapped.json").read_text(encoding="utf-8")
    assert (json.loads(kept), list(json.loads(kept)), "Größe" in kept) == (unmapped, list(unmapped), True)
    loaded = store.load_project(out)
    assert set(loaded.works) == set(project.works)
    assert len(loaded.works) == 2
    first = loaded.works[next(iter(project.works))]  # the migration resolved the slide list last, into its audit entry
    assert first.alternatives == []
    assert [(entry.field, entry.decided_by, entry.readings[0].value) for entry in first.audit] == [
        ("display.deck_slide", "migration rule deck_slide", [3, 4])
    ]
    assert list(loaded.resources) == ["data-set"]
    assert (out / "reports" / "migration.md").read_text(encoding="utf-8").startswith("# Migration report: synthetic")
    rows = [line.split("\t") for line in (out / "reports" / "pdf_sources.tsv").read_text(encoding="utf-8").splitlines()]
    work = next(iter(project.works.values()))
    assert rows[1:] == [[work.key, work.metadata.pdf.name, "sub/p1.pdf", work.metadata.pdf.sha256]]  # type: ignore[union-attr]
    assert sorted(path.name for path in out.parent.iterdir()) == ["project"]
    legacy = tmp_path / "legacy" / "pdfs" / "sub" / "p1.pdf"
    assert [(path.name, path.read_bytes()) for path in (out / "pdfs").iterdir()] == [(work.metadata.pdf.name, b"%PDF one")]  # type: ignore[union-attr]
    assert legacy.read_bytes() == b"%PDF one"


def test_the_published_folder_is_durable_with_every_file_and_folder_and_each_new_folder_above_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = run.load_config(_write(tmp_path))
    project, out = run.migrate(config), tmp_path / "new" / "project"  # `new` is created too
    synced, fsync = [], os.fsync

    def noted(descriptor: int) -> None:
        found = os.fstat(descriptor)
        synced.append(((found.st_dev, found.st_ino), out.is_dir() and any(out.iterdir())))
        fsync(descriptor)

    monkeypatch.setattr(os, "fsync", noted)
    run.write_project(project, out, pdf_root=config.pdf_root)
    before, after = ({inode for inode, published in synced if published is state} for state in (False, True))
    tree = [out, *out.rglob("*")]  # the PDF copies included; a rename keeps every inode
    assert all((path.stat().st_dev, path.stat().st_ino) in before for path in tree)
    assert all((path.stat().st_dev, path.stat().st_ino) in after for path in (out.parent, tmp_path))  # the new entries `project` and `new`


@pytest.mark.parametrize(
    ("second_pdf", "issue", "filed"),
    [("sub/p1.pdf", "pdf-shared", ["P1", "P2"]), ("sub/none.pdf", "pdf-missing", ["P1"])],
    ids=["shared", "missing"],
)
def test_each_work_whose_legacy_pdf_exists_gets_its_own_copy(tmp_path: Path, second_pdf: str, issue: str, filed: list[str]) -> None:
    config = run.load_config(_write(tmp_path, second_pdf=second_pdf))
    project = run.migrate(config)
    assert issue in {item.kind for item in project.issues}
    names = {work.legacy_id: work.metadata.pdf.name for work in project.works.values() if work.metadata.pdf is not None}
    assert len(set(names.values())) == 2  # P2 declares a PDF name of its own, whether its legacy PDF is shared or missing
    run.write_project(project, tmp_path / "out", pdf_root=config.pdf_root)
    assert {path.name: path.read_bytes() for path in (tmp_path / "out" / "pdfs").iterdir()} == {names[legacy]: b"%PDF one" for legacy in filed}


def test_a_legacy_pdf_that_changed_since_the_migration_is_refused(tmp_path: Path) -> None:
    config = run.load_config(_write(tmp_path))
    project = run.migrate(config)
    legacy = config.pdf_root / "sub" / "p1.pdf"
    legacy.write_bytes(b"%PDF changed")
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="differs from the record's") as caught:
        run.write_project(project, out, pdf_root=config.pdf_root)
    path, _, digests = str(caught.value).partition(": sha256 ")
    found, _, recorded = digests.partition(" differs from the record's ")
    assert (path, found, recorded) == (str(legacy), hashlib.sha256(b"%PDF changed").hexdigest(), hashlib.sha256(b"%PDF one").hexdigest())
    assert not out.exists()
    assert len(_partials(tmp_path)) == 1


def test_a_listed_legacy_pdf_removed_since_the_migration_fails_the_write(tmp_path: Path) -> None:
    config = run.load_config(_write(tmp_path))
    project = run.migrate(config)
    legacy = config.pdf_root / "sub" / "p1.pdf"
    legacy.unlink()
    out = tmp_path / "out"
    with pytest.raises(FileNotFoundError, match=re.escape(str(legacy))):
        run.write_project(project, out, pdf_root=config.pdf_root)
    assert not out.exists()
    assert len(_partials(tmp_path)) == 1


@pytest.mark.parametrize("record", ["without sha256", "absent"])
def test_a_listed_pdf_without_a_digest_is_refused_before_anything_is_written(tmp_path: Path, record: str) -> None:
    config = run.load_config(_write(tmp_path))
    project = run.migrate(config)
    (key,) = project.pdf_sources  # P1, the only work whose legacy PDF exists
    work = project.works[key]
    pdf = work.metadata.pdf.model_copy(update={"sha256": None}) if record == "without sha256" else None  # type: ignore[union-attr]
    works = dict(project.works) | {key: work.model_copy(update={"metadata": work.metadata.model_copy(update={"pdf": pdf})})}
    out = tmp_path / "out"
    with pytest.raises(ValueError, match=re.escape(key)):
        run.write_project(replace(project, works=works), out, pdf_root=config.pdf_root)
    assert not out.exists()
    assert _partials(tmp_path) == []


@pytest.mark.parametrize("via", ["path", "symlinked parent"])
def test_an_output_inside_the_pdf_root_is_refused_before_anything_is_written(tmp_path: Path, via: str) -> None:
    config = run.load_config(_write(tmp_path))
    root, before = config.pdf_root, sorted(config.pdf_root.rglob("*"))
    parent = root / "sub"
    if via == "symlinked parent":
        parent = tmp_path / "link"
        parent.symlink_to(root / "sub", target_is_directory=True)
    inside = f"{root / 'sub' / 'project'} lies inside the legacy PDF root {root},"  # the resolved output and the resolved root
    with pytest.raises(ValueError, match=re.escape(inside)):
        run.write_project(run.migrate(config), parent / "project", pdf_root=root)
    assert sorted(root.rglob("*")) == before


@pytest.mark.parametrize("kind", ["folder", "dangling symlink"])
def test_existing_output_is_refused_before_anything_is_written(tmp_path: Path, kind: str) -> None:
    config = run.load_config(_write(tmp_path))
    out = tmp_path / "out"
    _occupy(out, kind)
    with pytest.raises(FileExistsError):
        run.write_project(run.migrate(config), out, pdf_root=config.pdf_root)
    assert _partials(tmp_path) == []


@pytest.mark.parametrize("kind", ["folder", "dangling symlink"])
def test_a_destination_that_appears_during_the_run_stays_untouched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    config = run.load_config(_write(tmp_path))
    out = tmp_path / "out"
    load_project = store.load_project

    def occupy_then_load(folder: Path) -> store.Project:
        _occupy(out, kind)
        return load_project(folder)

    monkeypatch.setattr(store, "load_project", occupy_then_load)
    with pytest.raises(FileExistsError, match="appeared during the migration"):
        run.write_project(run.migrate(config), out, pdf_root=config.pdf_root)
    assert out.is_symlink() if kind == "dangling symlink" else not any(out.iterdir())
    (partial,) = _partials(tmp_path)
    assert (partial / "project.yaml").is_file()


def test_refused_folder_is_not_published(tmp_path: Path) -> None:
    config = run.load_config(_write(tmp_path, cell="X"))
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="not a code of the project matrix"):
        run.write_project(run.migrate(config), out, pdf_root=config.pdf_root)
    assert not out.exists()
    assert len(_partials(tmp_path)) == 1


_DECK = "../legacy/deck.pptx"
_WITHOUT_TIER = {role: name for role, name in _COLUMNS.items() if role != "tier"}


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"extra": 1}, "Extra inputs are not permitted"),
        ({"graph_columns": {"M": "volume"}}, "settings.matrix does not have"),
        ({"graph_columns": {"M": "mass", "N": "mass"}}, "several conservation keys to one matrix column"),
        ({"pdf_root": "../legacy/none"}, "none is not an existing folder"),
        ({"page": "../legacy/none.html"}, r"none\.html is not an existing file"),
        ({"deck": {"path": _DECK, "columns": {"mass": []}}}, "at least 1 item"),
        ({"deck": {"path": _DECK, "columns": {"mass": [" "]}}}, "must not be blank"),
        ({"deck": {"path": _DECK, "columns": {"mass": ["Mass"], "water": ["Water", "Mass"]}}}, r"a label under several columns: \['Mass'\]"),
        ({"workbook": _workbook(header=[*_HEADER, "Block"])}, r"header repeats names: \['Block'\]"),
        ({"workbook": _workbook(header=[*_HEADER, " "])}, "must not be blank"),
        ({"workbook": {name: value for name, value in _workbook().items() if name != "tiers"}}, r"workbook\.tiers\s+Field required"),
        ({"workbook": _workbook(columns=_WITHOUT_TIER | {"grade": "Tier"})}, r"missing \['tier'\], unknown \['grade'\]"),
        ({"workbook": _workbook(columns=_COLUMNS | {"tier": "Grade"})}, r"not in header: \['Grade'\]"),
    ],
)
def test_config_refusals(tmp_path: Path, changes: dict[str, Any], reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        run.load_config(_write(tmp_path, **changes))


def test_a_repeated_yaml_key_is_refused_with_its_line(tmp_path: Path) -> None:
    path = _write(tmp_path)
    lines = [*path.read_text(encoding="utf-8").splitlines(), "page: ../legacy/page.html"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=f"duplicate key 'page' at line {len(lines)}"):
        run.load_config(path)


@pytest.mark.parametrize("name", ["book.xlsx", "book.csv", "deck.pptx"])
def test_the_cli_reports_a_document_it_cannot_open_without_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    path = f"../legacy/{name}"
    section = {"deck": {"path": path, "columns": {"mass": ["Mass"]}}} if name.endswith(".pptx") else {"workbook": _workbook(path=path)}
    monkeypatch.setattr(sys, "argv", ["migrate_legacy_project.py", "--config", str(_write(tmp_path, **section)), "--out", str(tmp_path / "out")])
    with pytest.raises(SystemExit) as caught:  # any other exception would reach the interpreter as a traceback
        runpy.run_path(str(_SCRIPT), run_name="__main__")
    assert caught.value.code == 1
    error = capsys.readouterr().err
    assert error.startswith("migration failed: ")
    assert name in error
    assert not (tmp_path / "out").exists()
