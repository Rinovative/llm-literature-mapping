"""Tests of the reading folder that `texts` writes for reading agents, on a small invented project with built PDFs.

Responsibilities:
  - Check which works a call writes (with a PDF and without a claim, or the named ones), the page file, the work list,
    and that a work without usable text or PDF file is named instead
  - Check that a second call replaces the folder and shows the project's lists as they are then, and that an update file of a
    work without a claim refuses the replacement, one of a work with a claim does not
  - Check that the lists hold no retired entry and no cluster that has sub-themes, and columns and codes per matrix
  - Check that a page file names the values filed so far, no line without one, that the reading order protects them, and that
    the page file names the addresses of code in the text, one broken at a line end included
  - Check that the page file of a work read again names its claims, matrix cells, implementations and relations, and no file
    of the folder an excluded work
  - Check that the example of the reading order is accepted by `store` in the sections whose format is unchanged, and the
    shape of the sections of the data format version 3 (`add_implementations`, `add_relations`), which leave stored items
  - Check that the plugin's agent `reader` has only the tools Read and Write

Design principles:
  - The projects are written by `write_record`, the PDFs built by the helper of test_project_update; all content is invented
  - The mount table is a file of the test naming the root as local, so the project lock is taken on any machine

This module does NOT:
  - Test the page file's characters (test_extraction_inputs) or the quote check
"""

import hashlib
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_project_update import SETTINGS, FakeApi, _pdf

from literature_evidence_map import cli, common
from literature_evidence_map.extraction import extraction_reading as reading
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.project import project_update as update

ALPHA, BETA, SCAN, BARE = "2020_Kim_Alpha", "2021_Kim_Beta", "2019_Kim_Scan", "2018_Kim_Bare"
TIERS = [{"key": "T1", "label": "Core", "description": "the base", "core": True}]
MATRICES = [
    {"key": "m", "label": "Quantities", "columns": [{"key": "mass", "label": "Mass"}], "codes": [{"code": "E", "meaning": "estimated"}]},
    {"key": "t", "label": "Tasks", "columns": [{"key": "track", "label": "Track"}], "codes": [{"code": "E", "meaning": "evaluated"}]},
]
TAXONOMY: dict[str, list[dict[str, Any]]] = {
    "guiding_questions": [{"id": "Q1", "name": "Speed", "task": "How fast is it?", "description": "d"}],
    "topic_clusters": [
        {"key": "c1", "label": "Flows", "short": "Flows"},
        {"key": "s1", "label": "Slow flows", "short": "Slow", "parent": "c1"},
    ],
    "method_groups": [{"id": "G1", "name": "Solvers", "description": "d", "guides": ["Q1"], "members": ["B1"]}],
    "building_blocks": [{"id": "B1", "name": "Step", "description": "d"}],
    "method_families": [{"code": "F1", "label": "Learned"}],
    "aspects": [],
    "keywords": [{"group": "Topic", "terms": ["flow", "speed"]}],
    "areas": [{"name": "Old area", "description": "d", "retired": True}, {"name": "Fluids", "description": "d"}],
    "methods": [{"name": "Stepping", "description": "d", "family": "F1"}],
}


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the project lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


def _taxonomy(folder: Path, name: str, entries: list[dict[str, Any]]) -> None:
    (folder / f"records/taxonomy/{name}.yaml").write_text(yaml.safe_dump(entries), encoding="utf-8")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Return a project with two readable works, one without a text layer and one without PDF, and a cache folder beside it."""
    folder = tmp_path / "project"
    for name in ("records/taxonomy", "records/works", "records/resources", "pdfs"):
        (folder / name).mkdir(parents=True)
    (tmp_path / "cache/pages").mkdir(parents=True)
    store.write_record(folder / "records/project.yaml", schema.ProjectSettings.model_validate(SETTINGS | {"tiers": TIERS, "matrices": MATRICES}))
    store.write_record(folder / "records/exclusions.yaml", [])
    for name, entries in TAXONOMY.items():
        _taxonomy(folder, name, entries)
    for key, pages in ((ALPHA, ["Alpha title page", "Alpha second page"]), (BETA, ["Beta title page"]), (SCAN, [" "]), (BARE, [])):
        metadata: dict[str, Any] = {"title": key.split("_")[2], "citation_label": f"Kim ({key[:4]})"}
        if pages:
            data = _pdf(pages)
            (folder / f"pdfs/{key}.pdf").write_bytes(data)
            metadata["pdf"] = {"name": f"{key}.pdf", "sha256": hashlib.sha256(data).hexdigest()}
        record = {"key": key, "legacy_id": key, "metadata": metadata, "classification": {"core": True}, "display": {"title": metadata["title"]}}
        store.write_record(folder / f"records/works/{key}.yaml", schema.Work.model_validate(record))
    return folder


def _store(project: Path, data: dict[str, Any]) -> update.Stored:
    path = project.parent / "update.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return update.store_files(project, project.parent / "cache", [path], env={}, transport=FakeApi({}))


def _brief(project: Path) -> str:
    return (project / "records/reading/brief.md").read_text(encoding="utf-8")


def test_the_command_writes_the_readable_works_without_a_claim_and_names_the_others(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["texts", "--project", str(project), "--cache", str(project.parent / "cache")]) == 0
    folder = project / "records/reading"
    assert {path.name for path in folder.iterdir()} == {f"{ALPHA}.txt", f"{BETA}.txt", "works.md", "brief.md", "targets.md"}
    text = (folder / f"{ALPHA}.txt").read_text(encoding="utf-8")
    assert text.startswith("Alpha\nKim (2020)\n\n=== page 1 ===\nAlpha title page")
    assert "\n=== page 2 ===\nAlpha second page" in text
    assert f"| {ALPHA} | Alpha | 2 |" in (folder / "works.md").read_text(encoding="utf-8")
    printed = capsys.readouterr().out
    assert "texts: 2 works, 3 pages" in printed
    assert f"not written: {SCAN}: its PDF has no usable text" in printed


def test_a_later_call_replaces_the_folder_with_the_lists_as_they_are_then(project: Path) -> None:
    cache = project.parent / "cache"
    reading.write_texts(project, cache)
    first = _brief(project)
    assert "`s1`: Flows › Slow flows" in first  # noqa: RUF001 - the separator of the project's sorting
    assert "- `c1`" not in first  # a cluster with sub-themes is no choice
    assert "`Stepping` (family F1): d" in first
    assert "Old area" not in first
    tables = "\n\n## Matrix {0} ({1})\n- {2}".format
    codes = [tables("codes", "Quantities", "`E`: estimated"), tables("codes", "Tasks", "`E`: evaluated")]
    columns = [tables("columns", "Quantities", "`mass`: Mass"), tables("columns", "Tasks", "`track`: Track")]
    assert columns[0] + codes[0] + columns[1] + codes[1] in first  # each matrix with its own codes
    targets = (project / "records/reading/targets.md").read_text(encoding="utf-8")
    assert f"- `{BARE}`: Bare" in targets  # a relation may lead to a work without PDF
    assert BARE not in first.replace(f"target: {BARE}", "")  # the list stands apart, only the example names a work
    _store(project, {"works": [{"key": ALPHA, "claims": {"result": {"text": "t"}}}]})
    (project / f"records/reading/{ALPHA}.yaml").write_text("works: []\n", encoding="utf-8")  # filed, so it may go
    _taxonomy(project, "methods", [{"name": "Leaping", "description": "d"}])
    result = reading.write_texts(project, cache)
    assert dict(result.works) == {BETA: 1}
    assert not list(result.path.glob(f"{ALPHA}.*"))
    assert "`Leaping`" in _brief(project)
    assert "Stepping" not in _brief(project)
    assert dict(reading.write_texts(project, cache, [ALPHA]).works) == {ALPHA: 2}  # a named work, claims or not


def test_an_update_file_not_filed_yet_an_unknown_key_and_a_linked_folder_refuse_the_call(project: Path, tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    target = reading.write_texts(project, cache).path
    (target / f"{BETA}.yaml").write_text("works: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match=f"without a claim: {BETA}.yaml"):
        reading.write_texts(project, cache)
    assert (target / f"{BETA}.yaml").exists()
    with pytest.raises(ValueError, match="no shown work of the project: 1999_None"):
        reading.write_texts(project, cache, ["1999_None"])
    target.rename(tmp_path / "elsewhere")
    target.symlink_to(tmp_path / "elsewhere")
    with pytest.raises(ValueError, match="symbolic link"):
        reading.write_texts(project, cache)


def test_the_missing_pdf_of_a_named_work_is_its_reason(project: Path) -> None:
    (project / f"pdfs/{ALPHA}.pdf").unlink()
    result = reading.write_texts(project, project.parent / "cache", [ALPHA, BARE])
    assert (dict(result.works), set(result.skipped)) == ({}, {ALPHA, BARE})
    assert "is missing" in result.skipped[ALPHA]


def test_a_filed_classification_stands_in_the_page_file_and_stays(project: Path) -> None:
    filed = {"tier": "T1", "cluster": "s1", "area": "Fluids", "contribution": "theory"}
    _store(project, {"works": [{"key": ALPHA, "classification": filed}]})
    folder = reading.write_texts(project, project.parent / "cache").path
    text = (folder / f"{ALPHA}.txt").read_text(encoding="utf-8")
    assert text.startswith("Alpha\nKim (2020)\nFiled: tier T1, cluster s1, area Fluids, contribution theory, core true\n\n=== page 1 ===\n")
    assert "Filed:" not in (folder / f"{BETA}.txt").read_text(encoding="utf-8")
    assert "`Filed:`" in _brief(project)
    assert reading._filed(store.load_project(project).works[BETA], tiers=False) == "Filed: core true\n"  # nothing decides it later


def test_the_page_file_of_a_work_read_again_names_its_claims_cells_implementations_and_relations(project: Path) -> None:
    approach = {"question": "Speed", "task": "t", "how": {"text": "h"}}
    entry = {
        "key": ALPHA,
        "display": {"description": "d"},
        "claims": {"result": {"text": "t"}},
        "matrix": {"cells": {"mass": "E"}},
        "implementations": [
            approach | {"name": "Fast step", "assignments": [{"block": "B1", "question": "Q1"}]},
            approach | {"name": "Slow step"},
        ],
        "relations": [{"role": role, "target": target, "detail": "d"} for role, target in (("cites", BARE), ("uses", SCAN), ("cites", BETA))],
    }
    _store(project, {"works": [entry], "exclude": [BETA]})
    folder = reading.write_texts(project, project.parent / "cache", [ALPHA]).path
    head = (folder / f"{ALPHA}.txt").read_text(encoding="utf-8").partition("\n\n=== page 1 ===\n")[0]
    assert head.splitlines()[2:] == [
        "Filed: display.description, claims.result, matrix.mass",
        "Filed: implementation Fast step (blocks B1)",
        "Filed: implementation Slow step (no block)",
        f"Filed: relations cites {BARE}, uses {SCAN}",
    ]
    assert not [path for path in folder.iterdir() if BETA in path.read_text(encoding="utf-8")]  # an excluded work is named nowhere


def test_the_page_file_names_the_code_addresses_of_the_text_joined_over_a_line_end_and_the_filed_links(project: Path) -> None:
    pages = ("Code: https://github.com/kim/\r\nalpha_net.\r\nIt uses github.com/lee/tool (MIT).", "See github.com/kim/alpha_net and example.org/x.")
    assert reading._links(pages) == "Links: https://github.com/kim/alpha_net, https://github.com/lee/tool\n"
    assert not reading._links(["No address."])
    code = {"label": "Code", "url": "https://github.com/kim/alpha_net", "kind": "code"}
    _store(project, {"works": [{"key": ALPHA, "links": {"code": [code]}}]})
    folder = reading.write_texts(project, project.parent / "cache").path
    assert "Filed: links.code\n" in (folder / f"{ALPHA}.txt").read_text(encoding="utf-8")


def test_the_example_of_the_reading_order_has_the_shape_store_takes(project: Path) -> None:
    earlier = {"name": "Filed before", "question": "Speed", "task": "t", "how": {"text": "h"}}
    _store(project, {"works": [{"key": ALPHA, "implementations": [earlier]}]})
    reading.write_texts(project, project.parent / "cache")
    block = re.search(r"```yaml\n(.*?)```", _brief(project), re.DOTALL)
    assert block is not None
    (entry,) = yaml.safe_load(block[1])["works"]
    entry["key"] = ALPHA  # the example names no real key
    _store(project, {"works": [entry]})
    work = store.load_project(project).works[ALPHA]
    chosen = work.classification
    assert (chosen.tier, chosen.cluster, chosen.area, chosen.method, chosen.core) == ("T1", "s1", "Fluids", "Stepping", True)
    assert (work.display.keywords, work.matrix.cells) == (["flow", "speed"], {"mass": "E"})
    assert work.claims.result is not None
    assert len(work.claims.result.supporting) == 1
    assert [(item.name, len(item.assignments)) for item in work.implementations] == [("Filed before", 0), ("Short name of the approach", 1)]
    assert [(item.block, item.question) for item in work.implementations[-1].assignments] == [("B1", "Q1")]
    assert [(relation.role, relation.target) for relation in work.relations] == [("extends", BARE)]


def test_a_project_without_lists_gets_an_example_without_their_sections(project: Path) -> None:
    store.write_record(project / "records/project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name in TAXONOMY:
        _taxonomy(project, name, [])
    (entry,) = reading.example(store.load_project(project))["works"]
    assert set(entry) == {"key", "classification", "display", "claims", "links", "add_relations"}
    assert entry["classification"] == {"contribution": "procedure", "core": False}


def test_the_reader_agent_of_the_plugin_only_reads_and_writes() -> None:
    agent = Path(__file__).resolve().parents[1] / "plugins/literature-evidence-map/agents/reader.md"
    _, front, body = agent.read_text(encoding="utf-8").split("---\n", 2)
    matter = yaml.safe_load(front)
    assert (matter["name"], matter["tools"]) == ("reader", "Read, Write")
    assert matter["description"]
    assert "brief.md" in body
