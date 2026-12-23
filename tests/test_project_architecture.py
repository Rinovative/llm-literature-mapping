"""Tests of a project's optional architecture extension (`project_architecture.load`) and the test-owned architecture.

Responsibilities:
  - Provide the small test-owned architecture (`write`): two stages, three modules in two sections with one module's
    two variants, one route, a lane diagram with two parts and one figure that both stages name
  - Check that `load` reads the document, the figure of each stage and the lane diagram, and that a shape violation, a
    missing figure file, a signal colour that lacks a value, a signal key off its pattern and a signal reference to an
    undefined family are each reported with their field and yield no extension, and that a figure path naming an
    existing file outside `records/architecture/` (absolute or through `..`) is refused with its field

Design principles:
  - The document is built as data and written as JSON, so a test changes one field of it without a fixture file

This module does NOT:
  - Test the store's diagnostic, the payload or the page (test_outputs_build, test_outputs_graph_page)
"""

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from literature_evidence_map.project import project_architecture as architecture

FIGURE = '<svg viewBox="0 0 120 30"><g class="node"><path d="M1 1H60V29H1Z"/><text x="8" y="19">Stufe</text></g></svg>'
LANES = (
    '<svg class="builtGrouped" viewBox="0 0 220 40">'
    '<g class="node" data-parts="M1" data-signal-family="data"><rect x="1" y="1" width="69" height="30"/>'
    '<text x="6" y="20"><tspan>Kern</tspan><tspan></tspan></text></g>'
    '<g class="edge" data-parts="M1 M3"><path d="M70 16H140"/></g>'
    '<g class="node" data-parts="M3"><path d="M140 1H210V31H140Z"/><text x="146" y="20"><tspan>Zusatz</tspan></text></g></svg>'
)


def document(works: Sequence[str]) -> dict[str, Any]:
    """Return the test-owned architecture linking the first work to every module and the second to the second variant."""
    first, second = works[0], works[-1]

    def master(width: float) -> dict[str, Any]:
        return {
            "frame": [0, 0, width, 300],
            "sections": [
                {
                    "i": 0,
                    "x": 10,
                    "y": 10,
                    "w": 300,
                    "h": 120,
                    "items": [["M1", 20, 40, 120], ["M2", 160, 40, 130]],
                    "variants": [["M2-0", 160, 80, 60], ["M2-1", 230, 80, 60]],
                },
                {"i": 1, "x": 360, "y": 10, "w": 200, "h": 120, "items": [["M3", 370, 40, 150]], "variants": []},
            ],
            "paths": {"0-1": [[310, 54], [360, 54]]},
            "underpass": [0, 0],
        }

    stage = {
        "description": "Erste Stufe.",
        "question": "Was trägt?",
        "important_when": "Wichtig, wenn es trägt.",
        "figure": "architecture/figures/S.svg",
    }
    return {
        "modules": {
            "M1": {"name": "Kern", "label": "Kern", "purpose": "Trägt alles.", "works": [first]},
            "M2": {"name": "Wahl", "label": "Wahl", "purpose": "Wählt.", "works": [first, second]},
            "M3": {"name": "Zusatz", "label": "Zusatz", "purpose": "Ergänzt.", "works": [first]},
        },
        "core": ["M1"],
        "requires": {"M3": ["M2"]},
        "variants": {"M2": [["A", "Variante A", [first]], ["B", "Variante B", [second]]]},
        "sections": [
            {
                "title": "Grundgerüst",
                "optional": False,
                "modules": ["M1", "M2"],
                "signal": "data",
                "arrows": [{"from": "M1", "to": "M2", "title": "Kern zu Wahl", "signal": "data"}],
            },
            {"title": "Ergänzung", "optional": True, "modules": ["M3"]},
        ],
        "stages": [
            {
                **stage,
                "id": "S1",
                "label": "Start",
                "ids": ["M1", "M2"],
                "added": ["M1", "M2"],
                "added_choices": ["M2-0"],
                "visible_choices": ["M2-0"],
                "copy": "Der Kern wählt A.",
            },
            {
                **stage,
                "id": "S2",
                "label": "Ausbau",
                "ids": ["M1", "M2", "M3"],
                "added": ["M3"],
                "added_choices": ["M2-1"],
                "visible_choices": ["M2-0", "M2-1"],
                "copy": "Der Zusatz ergänzt.",
            },
        ],
        "all_description": "Alles.",
        "base": {"copy": "Grundpfad.", "scopes": ["M1"]},
        "basis": {"M1": {first: "Vorlage des Kerns."}},
        "project": {"M3": "Im Projekt später."},
        "routes": [{"from": 0, "to": 1, "source": "M2", "target": "M3", "title": "Wahl zu Zusatz", "main": True, "signal": "clock"}],
        "masters": {"desktop": master(600), "portrait": master(580)},
        "signals": {  # test-owned keys and colours, none of them the first project's
            "data": {"name": "Daten", "colour": {"light": "#0b5d8c", "dark": "#8fd3ff"}},
            "clock": {"name": "Takt", "colour": {"light": "#7a3e9d", "dark": "#e0b8ff"}},
        },
    }


def write(folder: Path, works: Sequence[str], change: Callable[[dict[str, Any]], None] = lambda _: None) -> None:
    """Write the test-owned architecture into a project folder after `change` edited its document."""
    data = document(works)
    change(data)
    (folder / "records" / "architecture" / "figures").mkdir(parents=True)
    (folder / "records" / "architecture" / "figures" / "S.svg").write_text(FIGURE, encoding="utf-8")
    (folder / "records" / "architecture" / "lanes.svg").write_text(LANES, encoding="utf-8")
    (folder / architecture.FILE).write_text(json.dumps(data), encoding="utf-8")


def test_load_reads_the_document_each_stage_figure_and_the_lanes(tmp_path: Path) -> None:
    write(tmp_path, ["w1", "w2"])
    errors: list[str] = []
    extension = architecture.load(tmp_path, {"w1", "w2"}, errors)
    assert errors == []
    assert extension is not None
    assert [stage.id for stage in extension.document.stages] == ["S1", "S2"]
    assert extension.figures == {"S1": FIGURE, "S2": FIGURE}
    assert extension.lanes == LANES


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda data: data["modules"]["M1"].update(colour="red"), "records/architecture.json: modules.M1.colour: Extra inputs are not permitted"),
        (
            lambda data: data["stages"][1].update(figure="architecture/figures/gone.svg"),
            "records/architecture.json: stages[1].figure: 'architecture/figures/gone.svg' is no file inside the project",
        ),
        (
            lambda data: data["signals"]["clock"].update(colour={"light": "#7a3e9d"}),
            "records/architecture.json: signals.clock.colour.dark: Field required",
        ),
        (
            lambda data: data["signals"].update({"Audio": data["signals"]["clock"]}),
            "records/architecture.json: signals.Audio.[key]: String should match pattern '^[a-z][a-z0-9_-]{0,31}$'",
        ),
        (
            lambda data: data["sections"][0].update(signal="audio"),
            "records/architecture.json: sections[0].signal: 'audio' is not a signal family",
        ),
        (
            lambda data: data["sections"][0]["arrows"][0].update(signal="audio"),
            "records/architecture.json: sections[0].arrows[0].signal: 'audio' is not a signal family",
        ),
        (
            lambda data: data["routes"][0].update(signal="audio"),
            "records/architecture.json: routes[0].signal: 'audio' is not a signal family",
        ),
    ],
    ids=["shape", "figure", "colour", "key", "section-signal", "arrow-signal", "route-signal"],
)
def test_a_violation_is_reported_with_its_field_and_yields_no_extension(
    tmp_path: Path, change: Callable[[dict[str, Any]], None], message: str
) -> None:
    write(tmp_path / "project", ["w1", "w2"], change)
    errors: list[str] = []
    assert architecture.load(tmp_path / "project", {"w1", "w2"}, errors) is None
    assert errors == [message]


@pytest.mark.parametrize("where", ["stages[1].figure", "manual_figures.M1"])
@pytest.mark.parametrize("kind", ["absolute", "parent"])
def test_a_figure_outside_the_architecture_folder_is_reported_like_a_missing_one(tmp_path: Path, where: str, kind: str) -> None:
    folder = tmp_path / "project"
    outside = folder / "records" / "secret.svg"  # an existing file, so only its place refuses it
    named = str(outside) if kind == "absolute" else "architecture/../secret.svg"  # a figure path is relative to records/

    def change(data: dict[str, Any]) -> None:
        if where.startswith("stages"):
            data["stages"][1]["figure"] = named
        else:
            data["manual_figures"] = {"M1": named}

    write(folder, ["w1", "w2"], change)
    outside.write_text(FIGURE, encoding="utf-8")
    assert (folder / "records" / named).resolve() == outside.resolve()  # either kind names that file
    errors: list[str] = []
    assert architecture.load(folder, {"w1", "w2"}, errors) is None
    assert errors == [f"records/architecture.json: {where}: {named!r} lies outside records/architecture/"]
