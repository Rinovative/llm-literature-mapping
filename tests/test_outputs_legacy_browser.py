"""Tests of the browser export of the layout input and the browser check on small synthetic pages.

Responsibilities:
  - Check that the export of a fake page equals the expected layout input document and passes `parse_graph`
  - Check the export refusals: a page error (also one that breaks the export script), a literature pair without
    an edge record, an unknown or non-string edge type and an edge to a node outside the scene
  - Check that a clean fake page passes the page check with the expected PNG screenshots, that a selection that
    throws is listed and fails the check, and that a compact view that does not switch on or a stage picker that
    is missing, empty, repeated or unsafe fails the check without the screenshots of that state
  - Check that a scheme, width or selection count outside its domain, a repeated width or scheme and a non-empty
    screenshot folder are refused before any browser starts
  - Check that a screenshot file is created exclusively: one that already exists raises `FileExistsError` and
    keeps its content

Design principles:
  - The fake pages are test-owned HTML strings that define only the globals the module reads
  - Browser tests use one width and one scheme and skip with the launch error when Chromium cannot start
  - The exclusive screenshot write is tested on a stand-in page that returns fixed bytes, so it runs without Chromium

This module does NOT:
  - Test the real legacy pages or the scripts that call the module
"""

import os
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src import layout
from src.outputs import legacy_browser

_PLAYWRIGHT_BROWSERS = Path(__file__).resolve().parents[2] / "runtime" / "playwright"
_EXPORT_PAGE = """<!doctype html><html><body><script>
const resourceById = {r1: {}};
const papers = {p1: {}, p2: {}};
const topics = new Set(['t1']);
const methodGroups = new Set(['m1']);
const groups = new Set(['g1']);
const scene = {
  nodes: ['t1', 'm1', 'g1', 'p1', 'p2', 'r1'].map(id => ({id, r: 6})),
  edges: [{a: 't1', b: 'p1', t: 'belongs'}, {a: 'p1', b: 'r1', t: 'resourceDoc'}, {a: 'm1', b: 'g1', t: 'extends'}],
};
const labelMetrics = id => ({w: 40 + id.length, h: 12, lines: ['x']});
const nodeR = () => 10;
const clusterOf = id => (id === 'r1' ? 'c2' : 'c1');
const literaturePairs = new Map([['p1|r1', {base: null, transfers: [{a: 'p1', b: 'r1'}]}]]);
const clusterAtlas = {groups: {c1: {label: 'First'}}};
@@EXTRA@@
</script></body></html>"""
_CHECK_PAGE = """<!doctype html><html><body>
<button id="localMode">Local</button><button id="localCompact">Compact</button>
@@ARCHITECTURE@@
<script>
const originalWorks = {w1: 1, w2: 2, w3: 3, w4: 4, w5: 5};
const S = {localMode: false, localCompact: false};
document.getElementById('localMode').onclick = () => { S.localMode = true; };
document.getElementById('localCompact').onclick = () => { S.localCompact = true; };
function selectPaper(id) { if (id === '@@BAD@@') throw new Error('selection failed ' + id); }
function syncLocalControls() {}
const archStagePresets = [{id: 's1'}, {id: 's2'}];
const archStageCloseToPreset = () => true;
</script></body></html>"""
_ARCHITECTURE = """<button data-map-layout="architecture">Architecture</button>
<select id="archStageSelect"><option value="s1">One</option><option value="s2">Two</option><option value="own" disabled>-</option></select>
<div id="archStageDetailsBody"></div>"""


@pytest.fixture(scope="session")
def chromium() -> Iterator[None]:
    """Point Playwright at the project's browser folder (session only) and skip when Chromium cannot be launched."""
    with pytest.MonkeyPatch.context() as patch:
        if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ and _PLAYWRIGHT_BROWSERS.is_dir():
            patch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(_PLAYWRIGHT_BROWSERS))
        sync_api = pytest.importorskip("playwright.sync_api")
        try:
            with sync_api.sync_playwright() as playwright:
                playwright.chromium.launch().close()
        except sync_api.Error as error:
            pytest.skip(f"Chromium cannot be launched: {error}")
        yield


def _export(tmp_path: Path, extra: str = "", replace: tuple[str, str] = ("", "")) -> dict[str, Any]:
    page = tmp_path / "export.html"
    page.write_text(_EXPORT_PAGE.replace("@@EXTRA@@", extra).replace(*replace), encoding="utf-8")
    return legacy_browser.export_layout_input(page)


def _check(tmp_path: Path, bad: str = "", *, architecture: bool = True, replace: tuple[str, str] = ("", ""), selections: int = 3) -> dict[str, Any]:
    page = tmp_path / "check.html"
    html = _CHECK_PAGE.replace("@@ARCHITECTURE@@", _ARCHITECTURE if architecture else "").replace("@@BAD@@", bad).replace(*replace)
    page.write_text(html, encoding="utf-8")
    out_dir = tmp_path / "shots"
    out_dir.mkdir()
    return legacy_browser.check_page(page, out_dir, widths=(800,), schemes=("light",), selections=selections)


@pytest.mark.usefixtures("chromium")
def test_export_equals_the_expected_layout_input(tmp_path: Path) -> None:
    document = _export(tmp_path)
    node = {"cluster": "c1", "radius": 6, "hit_radius": 10, "label_height": 12}
    assert document == {
        "clusters": {"c1": {"label": "First"}, "c2": {"label": "c2"}},
        "edge_type_weights": {"belongs": 2, "extends": 3, "resourceDoc": 2},
        "label_offset": {"dx": 52, "dy": -14},
        "nodes": [
            {"id": "t1", "hierarchy": True, "label_width": 42, **node},
            {"id": "m1", "hierarchy": True, "label_width": 42, **node},
            {"id": "g1", "hierarchy": True, "label_width": 42, **node},
            {"id": "p1", "hierarchy": False, "label_width": 42, **node},
            {"id": "p2", "hierarchy": False, "label_width": 42, **node},
            {"id": "r1", "hierarchy": False, "label_width": 42, **node, "cluster": "c2"},
        ],
        "edges": [
            {"source": "t1", "target": "p1", "type": "belongs"},
            {"source": "p1", "target": "r1", "type": "resourceDoc"},
            {"source": "m1", "target": "g1", "type": "extends"},
        ],
    }
    assert len(layout.graph.parse_graph(document).nodes) == 6


@pytest.mark.usefixtures("chromium")
def test_page_error_during_export_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="boom"):
        _export(tmp_path, extra="throw new Error('boom');")


@pytest.mark.usefixtures("chromium")
def test_page_error_that_breaks_the_export_script_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="early") as refusal:
        _export(tmp_path, replace=("const resourceById", "throw new Error('early');\nconst resourceById"))
    assert refusal.value.__cause__ is not None


@pytest.mark.usefixtures("chromium")
def test_literature_pair_without_edge_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="without edge record"):
        _export(tmp_path, extra="literaturePairs.set('p2|t1', {base: {a: 'p2', b: 't1'}, transfers: []});")


@pytest.mark.usefixtures("chromium")
def test_unknown_edge_type_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="weird") as refusal:
        _export(tmp_path, extra="scene.edges.push({a: 'p1', b: 'p2', t: null});", replace=("resourceDoc", "weird"))
    assert "None" in str(refusal.value)


@pytest.mark.usefixtures("chromium")
def test_edge_to_a_node_outside_the_scene_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown node id 'x9'"):
        _export(tmp_path, extra="scene.edges.push({a: 'p2', b: 'x9', t: 'cites'});")


@pytest.mark.usefixtures("chromium")
def test_clean_page_passes_with_screenshots(tmp_path: Path) -> None:
    report = _check(tmp_path)
    assert report["ok"] is True
    assert report["page"] == "check.html"
    (run,) = report["runs"]
    assert (run["width"], run["scheme"], run["errors"], run["failed_selections"]) == (800, "light", [], [])
    assert [(s["stage"], s["preset_matches"], s["overflow_x"]) for s in run["stages"]] == [("s1", True, False), ("s2", True, False)]
    shots = {path.name: path.read_bytes()[:8] for path in (tmp_path / "shots").iterdir()}
    assert shots == {f"w800-light-{name}.png": b"\x89PNG\r\n\x1a\n" for name in ("start", "compact", "stage-s1", "stage-s2")}  # PNG signature


@pytest.mark.usefixtures("chromium")
def test_failing_selection_is_listed(tmp_path: Path) -> None:
    report = _check(tmp_path, bad="w2", architecture=False)
    (run,) = report["runs"]
    assert report["ok"] is False
    assert run["failed_selections"] == ["w2"]
    assert any("selection failed w2" in error for error in run["errors"])
    assert run["stages"] == []


@pytest.mark.usefixtures("chromium")
def test_compact_view_that_does_not_switch_on_fails_the_run(tmp_path: Path) -> None:
    report = _check(tmp_path, architecture=False, replace=("S.localCompact = true;", ""))
    (run,) = report["runs"]
    assert report["ok"] is False
    (error,) = run["errors"]
    assert "compact view" in error
    assert run["failed_selections"] == []
    assert [path.name for path in (tmp_path / "shots").iterdir()] == ["w800-light-start.png"]


@pytest.mark.usefixtures("chromium")
@pytest.mark.parametrize(
    ("replace", "problem"),
    [
        (('id="archStageSelect"', 'id="otherSelect"'), "stage picker"),
        (('<option value="s1">One</option><option value="s2">Two</option>', ""), "stage picker"),
        (('value="s2"', 'value="s1"'), "stage values"),
        (('value="s2"', 'value="/../../escape"'), "stage values"),
    ],
    ids=["missing-picker", "no-enabled-option", "repeated-value", "unsafe-value"],
)
def test_stage_picker_problem_fails_the_run_without_stage_screenshots(tmp_path: Path, replace: tuple[str, str], problem: str) -> None:
    report = _check(tmp_path, replace=replace, selections=0)
    (run,) = report["runs"]
    assert report["ok"] is False
    assert run["stages"] == []
    (error,) = run["errors"]
    assert problem in error
    assert sorted(path.name for path in tmp_path.rglob("*")) == ["check.html", "shots", "w800-light-start.png"]


@pytest.mark.parametrize(
    "option",
    [{"schemes": ("sepia",)}, {"schemes": ("light", "light")}, {"widths": (0,)}, {"widths": (10001,)}, {"widths": (800, 800)}, {"selections": -1}],
)
def test_values_outside_the_domain_are_refused(tmp_path: Path, option: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="must"):
        legacy_browser.check_page(tmp_path / "page.html", tmp_path, **option)


def test_non_empty_screenshot_folder_is_refused(tmp_path: Path) -> None:
    (tmp_path / "old.png").write_bytes(b"")
    with pytest.raises(FileExistsError, match="empty"):
        legacy_browser.check_page(tmp_path / "page.html", tmp_path)


def test_screenshot_is_created_exclusively(tmp_path: Path) -> None:
    tab = SimpleNamespace(screenshot=lambda: b"new")
    (tmp_path / "w800-light-start.png").write_bytes(b"old")  # for example written by a concurrent check after the empty-folder check
    with pytest.raises(FileExistsError, match="w800-light-start"):
        legacy_browser._save_screenshot(tab, tmp_path / "w800-light", "start")
    legacy_browser._save_screenshot(tab, tmp_path / "w800-light", "compact")
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == {"w800-light-start.png": b"old", "w800-light-compact.png": b"new"}
