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
  - Check on a stand-in map page with the embedded map script, by what the browser displays, that node labels and
    their hit rectangles follow every camera change (zoom, fit) and every highlight: hidden below 8 px on screen
    except the chosen node's and the ends of its or the focused edge, in the topic-cluster map and the compact view;
    that cluster captions stay, labels carry the wide halo in the map colour and there is no rectangle layer; and
    that a visible dimmed node keeps an opaque halo with its ink at .6, at full strength during a legend preview

Design principles:
  - The fake pages are test-owned HTML strings that define only the globals the module reads or wraps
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

from llm_literature_mapping import layout
from llm_literature_mapping.outputs import legacy_browser, legacy_map

_PLAYWRIGHT_BROWSERS = Path(__file__).resolve().parents[2] / "runtime" / "playwright"
_WEIGHTS = {"task": 3}
_MAP_LAYOUT = {"positions": {"a": [0, 0]}, "regions": {"g1": {"x": 0, "y": 0, "rx": 1, "ry": 1}}, "paths": {}}
# The engine globals that the map script wraps or reads, as small stand-ins: n1 and n2 share the edge e1, n3 stands
# alone, every label is 10 px at scale 1. The camera sets the scale, the fit view is at 50 %, and the style holds the
# page's legend-preview rules.
_MAP_PAGE = """<!doctype html><html><head><style>:root{--graph-bg:#123456}
#network[data-legend-preview] .node{opacity:.15!important}#network[data-legend-preview] .node.legendHit{opacity:1!important}
</style></head><body>
<button id="localMode"></button><button id="localCompact"></button>
<svg id="network" width="400" height="300"><g id="clusterBands"><text>Caption</text></g><g id="nodes">
@@NODES@@
</g></svg>
<script>
const clusterAtlas={"positions":{"a":[0,0]},"groups":{"g1":{"x":0,"y":0,"rx":1,"ry":1,"label":"G"}}};
const clusterCoordinates=new Map();
const $=s=>document.querySelector(s),svg=$('#network');
let mapLayoutMode='clusters';
const S={hover:null,sel:null,hoverEdge:null,edge:null,localMode:false,localCompact:false,cameraScale:1};
const scene={nodes:[],edges:[{id:'e1',a:'n1',b:'n2',t:'task'}],wires:[]},pathEls=new Map();
const nodeEls=new Map(Array.from($('#nodes').children).map(el=>[el.dataset.id,el]));
function physicalScale(){return S.cameraScale}
function applyCamera(){}
function cameraTo(z,x,y){S.cameraScale=z;S.cam={x,y};applyCamera()}
function highlight(){
 const chosen=S.hover||S.sel,edgeFocus=S.hoverEdge||S.edge,lit=new Set(chosen?[chosen]:[]);
 for(const e of scene.edges)if(e.id===edgeFocus||(!edgeFocus&&chosen&&(e.a===chosen||e.b===chosen))){lit.add(e.a);lit.add(e.b)}
 for(const [id,el] of nodeEls)el.style.opacity=(chosen||edgeFocus)&&!lit.has(id)&&(!S.localMode||edgeFocus)?.60:1;
}
function drawClusterRegions(){}
function fitBounds(){}
function fitAll(){fitBounds();cameraTo(.5,0,0)}
function frameLocalNodes(){}
function toggleLocalMode(){}
function toggleLocalCompact(){}
function initDepthInput(){}
function wireGeometry(signature){
if(signature===lastGeometry){scene.wires=scene.edges.map(e=>({e,route:wireCache.get(e.id)}));return false}
}
$('#localMode').onclick=toggleLocalMode;initDepthInput();$('#localCompact').onclick=toggleLocalCompact;
</script></body></html>""".replace(
    "@@NODES@@",
    "\n".join(
        f'<g class="node" data-id="{node}"><circle cx="{i * 30}" cy="20" r="5"/><rect class="labelhit" width="9" height="9"/>'
        f'<text class="nlabel" font-size="10">{node}</text></g>'
        for i, node in enumerate(("n1", "n2", "n3"), start=1)
    ),
)
# One step after another; only the steps that call highlight() repaint the focus, the others move the camera alone,
# as the zoom buttons, the minimap and the fit button do. Each step reads what the browser displays.
_MAP_PROBE = """() => {
  const ids = [...nodeEls.keys()], part = (id, selector) => nodeEls.get(id).querySelector(selector);
  const shown = selector => ids.filter(id => getComputedStyle(part(id, selector)).display !== 'none');
  const labels = () => ({labels: shown('.nlabel'), hits: shown('.labelhit')});
  const look = id => ({group: getComputedStyle(nodeEls.get(id)).opacity, shape: getComputedStyle(part(id, 'circle')).opacity,
                       ink: getComputedStyle(part(id, '.nlabel')).fillOpacity});
  const halo = id => {
    const s = getComputedStyle(part(id, '.nlabel'));
    return [s.strokeWidth, s.stroke, s.strokeOpacity, s.paintOrder.split(' ')[0]];
  };
  const preview = on => { svg.toggleAttribute('data-legend-preview', on); nodeEls.get('n3').classList.toggle('legendHit', on); };
  const out = {};
  S.cameraScale = 0.5; highlight(); out.start = labels();
  cameraTo(2, 0, 0); out.zoomed = labels();
  fitAll(); out.fit = labels();
  cameraTo(0.8, 0, 0); out.at8 = labels();
  cameraTo(0.79, 0, 0); out.below8 = labels();
  out.caption = getComputedStyle(document.querySelector('#clusterBands text')).display !== 'none';
  S.hover = 'n1'; highlight(); out.chosen = labels();
  cameraTo(2, 0, 0); out.dimmed = {...labels(), n3: look('n3')}; out.halo = halo('n3');
  preview(true); out.preview = look('n3');
  preview(false); out.after = look('n3');
  S.hover = null; S.edge = 'e1'; highlight(); cameraTo(0.5, 0, 0); out.edge = labels();
  S.edge = null; S.sel = 'n1'; S.localMode = S.localCompact = true; mapLayoutMode = 'radial';
  highlight(); out.compact = {...labels(), n3: look('n3')};
  S.sel = null; S.localMode = S.localCompact = false; S.hover = 'n1'; highlight(); out.other = {...labels(), n3: look('n3')};
  out.layer = document.getElementById('r2halos') !== null;
  document.documentElement.dataset.theme = 'dark'; mapLayoutMode = 'clusters'; highlight(); out.dark = halo('n1')[1];
  return out;
}"""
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
def test_map_labels_follow_the_zoom_and_dimmed_nodes_keep_an_opaque_halo(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright  # noqa: PLC0415 (importable only once the fixture has set the browser path)

    page = tmp_path / "map.html"
    page.write_text(legacy_map.embed_map_layout(_MAP_PAGE, _MAP_LAYOUT, _WEIGHTS), encoding="utf-8")
    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        tab = browser.new_page()
        tab.on("pageerror", lambda error: errors.append(str(error)))
        tab.goto(page.as_uri())
        state = tab.evaluate(_MAP_PROBE)
        browser.close()
    assert errors == []
    every, focus, full = ["n1", "n2", "n3"], ["n1", "n2"], {"group": "1", "shape": "1", "ink": "1"}
    dimmed = {"group": "1", "shape": "0.6", "ink": "0.6"}  # opaque group, so the halo stays opaque; shapes and ink at .6
    assert state == {
        "start": {"labels": [], "hits": []},  # 10 px at 50 % are 5 px on screen
        "zoomed": {"labels": every, "hits": every},  # a zoom of the camera alone shows them at 20 px
        "fit": {"labels": [], "hits": []},  # and the fit view hides them again
        "at8": {"labels": every, "hits": every},  # exactly 8 px on screen
        "below8": {"labels": [], "hits": []},
        "caption": True,  # a cluster caption is no node label
        "chosen": {"labels": focus, "hits": focus},  # the chosen node and the other end of its edge keep their labels
        "dimmed": {"labels": every, "hits": every, "n3": dimmed},  # a visible dimmed label
        "halo": ["9px", "rgb(247, 250, 245)", "1", "stroke"],  # paint-order: stroke first (the computed value omits the implied fill)
        "preview": full,  # a legend preview highlights the dimmed node at full strength
        "after": dimmed,
        "edge": {"labels": focus, "hits": focus},  # the ends of the focused edge keep their labels
        "compact": {"labels": focus, "hits": focus, "n3": full},  # labels by zoom in the compact view, which dims nothing
        "other": {"labels": every, "hits": every, "n3": {"group": "0.6", "shape": "1", "ink": "1"}},  # elsewhere the page's own
        "layer": False,  # no rectangle layer
        "dark": "rgb(18, 52, 86)",  # --graph-bg
    }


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
