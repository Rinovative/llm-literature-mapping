"""Tests of the offline literature-network page fed by the projection and the geometry.

Responsibilities:
  - Render: byte-identical builds, diagnostics, the hostile title kept inside its JSON string, a relative PDF folder
    with a space encoded, and the refusals of a foreign geometry and of a PDF base that is no relative folder path
  - In Chromium on a file URL: the overview drawn from the build-time routes without a diagnosed self-citation, one
    node per block id, cluster names at 11.7 px below a map scale of 0.78 (overview and radial view) and inside the
    fitted map once the start-up has settled; on five regions, names placed in the browser clear of each other below a
    map width of 740 px and at their geometry caption boxes above; one outline path per region inside the fitted view,
    sub-theme outlines hidden there and drawn after zooming in, the last caption line of one whose shared node moves its
    outline's top and middle away from its anchor centred just above that anchor; one radial work ring per tier
    group with works
    (core and other works without tiers); a project that chose the tier colouring starting in it as after a click on
    the tier switch; «Nur Nachbarn» opening the compact view, which «Kompakt» leaves; the
    matrix filter offering single codes only and finding a combined cell by each of them; a matrix code with a colour
    drawn in it on a work's matrix card in each theme and one without a colour not; a tier key
    kept inside its attribute; links only to http(s) or relative targets; a selected work's sub-theme in the cluster
    context box and its PDF link through its folder below `pdfs/`; the status, locators and text of every
    evidence item with exact counts; an item's further passage collapsed below its primary rows; the four «Prüfstand»
    choices, also under a legend preview; a hostile title shown as text; no Architektur tab without an extension; with
    one (the test-owned architecture on an English project at 1440 px) the tab drawing every module, a stage fading in
    the lane diagram what it lacks and marking what it adds, a selected module showing its work, the dark theme
    repainting the diagram and its key ribbon, a project-defined signal family drawn in its light and its dark colour (an
    arrow and a lane element marked with it),
    English control labels and badges, and a toolbar menu opening over the stage controls; a route label in the family
    of its own route beside an unlabelled route of another family between the same sections; the dark start
    of a dark build under a light system setting and the toggle to light, the light start of a light build under a dark
    system setting and a stored choice winning over it; an English project without German interface words and with the German page's «Datensatz» link
  - Every browser test asserts on close that the page raised no error and requested nothing but itself

Design principles:
  - The projection is the shared fixture project (`graph_project`) with a self-citation, an
    application evidence, a further passage, a second block of the same name, a quoted tier key, hostile links and statuses set directly,
    so every branch is present on one page; its geometry is computed once
  - Expectations are derived from the fixture's evidence, so the counts and dimmed sets are exact
  - One Chromium per module and a fresh context per test; skipped with the launch error when Chromium cannot start

This module does NOT:
  - Test the adapter's shapes (test_outputs_graph_payloads) or read a real project
"""

import dataclasses
import os
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import graph_project as shared
import pytest
import test_project_architecture as architecture

from llm_literature_mapping.outputs import outputs_graph_data as graph_data
from llm_literature_mapping.outputs import outputs_graph_layout as graph_layout
from llm_literature_mapping.outputs import outputs_graph_page as graph_page
from llm_literature_mapping.project import project_architecture
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page

_PLAYWRIGHT_BROWSERS = Path(__file__).resolve().parents[2] / "runtime" / "playwright"
HOSTILE = '</script><!-- <img src=x onerror="window.__xss=1"> & <b>bold</b>\u2028end'
HUB = shared.KEYS[0]
TIER = 'Lead "review"'
FOLDER = "01_Topic"  # the folder below `pdfs/` of every PDF on the shared page
SUBTHEME = "Guided sampling"  # the hub's sub-theme on the shared page
_STATUSES: dict[str, graph_data.Status] = {  # the hub's items: one per status
    "implementations[B1]": "verified",
    "relations[r2]": "unverified",
    "relations[r1]": "missing",
}
_CHOICES = ("all", "verified", "unverified", "missing")
_THEME_KEY = "literature-network.color-theme"  # where the page stores the viewer's theme choice (outputs_graph_page.html)
_SETTLED_NAMES = """async () => {
  for (let i = 0; i < 10; i++) await new Promise(done => requestAnimationFrame(done));  // the start-up resizes take frames
  const frame = document.querySelector('#network').getBoundingClientRect();
  return {scale: physicalScale(), names: [...document.querySelectorAll('#clusterBands text')].map(t => { const b = t.getBoundingClientRect();
    return {name: t.textContent, px: Math.round(Number(t.getAttribute('font-size')) * t.getScreenCTM().a * 100) / 100,
            inside: b.left >= frame.left - .5 && b.right <= frame.right + .5 && b.top >= frame.top - .5 && b.bottom <= frame.bottom + .5,
    box: [b.left, b.top, b.right, b.bottom], geometry: t.classList.contains('geometryCaption'),
    bbox: (({x, y, width, height}) => [x, y, x + width, y + height])(t.getBBox())}; })}; }"""
# Clicks «Nur Nachbarn», then waits until the compact view stands and its viewBox has not changed for five frames. The
# compact view's wedges join their strokes round, the overview's outlines do not.
_WEDGE = "#clusterBands [data-region] > path[stroke-linejoin]"
_COMPACT = """async () => {
  const on = () => S.localMode && S.localCompact && document.querySelector('#clusterBands [data-region] > path[stroke-linejoin]') !== null
    && document.querySelector('#clusterBands [data-region] > path:not([stroke-linejoin])') === null;
  const start = performance.now();
  document.querySelector('#localMode').click();
  let state = '', still = 0, last = start;
  for (let frame = 0; frame < 600 && still < 5; frame++) {  // the frame budget bounds a hang, not the settle time
    await new Promise(done => requestAnimationFrame(done));
    const now = on() + svg.getAttribute('viewBox');
    if (now !== state) { state = now; still = 0; last = performance.now(); } else if (on()) still++;
  }
  return {on: on(), stable: still >= 5, settled: Math.round(last - start)}; }"""
# Ticks the second code of the first combined matrix cell in the matrix filter; returns the filter's
# codes, that cell, whether its work stays in the scene and whether each work without that code does.
_PICK_PART_OF_COMBINED = """() => {
  const [paper, column] = D.papers.flatMap(p => Object.entries(p.matrix).filter(([, c]) => c.includes('+')).map(([k]) => [p, k]))[0];
  const code = paper.matrix[column].split('+')[1];
  const input = document.querySelector(`#matrixChoices input[data-matrix-column="${column}"][value="${code}"]`);
  input.checked = true;
  input.dispatchEvent(new Event('change', {bubbles: true}));
  const codes = [...new Set([...document.querySelectorAll('#matrixChoices input')].map(i => i.value))];
  const others = D.papers.filter(p => !p.matrix[column].split('+').includes(code)).map(p => scene.idSet.has(p.id));
  return {codes, cell: paper.matrix[column], shown: scene.idSet.has(paper.id), others}; }"""
_REGIONS = ("Diffusion image generators", "Guided sampling and evaluation", "Latent diffusion", "Inpainting models", "Validation data")
_GERMAN = (  # interface words of the German page that an English page must not show
    *("Arbeit", "Leitfrage", "Baustein", "Methodengruppe", "Ressource", "Verbindung", "Knoten", "Themencluster", "Literaturnetz"),
    *("Prüfstand", "geprüft", "fehlt", "Zitat", "Ohne Zuordnung", "einblenden", "Schlagw", "Einpassen", "Gesamtnetz", "Zuordnung"),
)


def _project() -> store.Project:
    """Return the shared fixture with a self-citation, an application evidence and a further passage of the hub, and a twin of A001."""
    project = shared.project()
    hub = project.works[HUB]
    loop = schema.Relation(id="r6", role="cites", target=HUB, detail="cites itself", citing=shared.locator("verified"))
    note = schema.ApplicationEvidence(id="e1", role="Sampler", description="Reverse diffusion test", locators=[shared.locator("verified")])
    further = schema.Locator(page=4, place="Fig. 3", quote="a further quote", status="needs_review", source=shared.locator().source)
    idea = hub.implementations[0]
    idea = idea.model_copy(update={"how": idea.how.model_copy(update={"supporting": [further]})})
    hub = hub.model_copy(update={"relations": [*hub.relations, loop], "application_evidence": [note], "implementations": [idea]})
    twin = schema.BuildingBlock(id="A999", name="Block", description="Twin")
    taxonomy = dataclasses.replace(project.taxonomy, building_blocks=(*project.taxonomy.building_blocks, twin))
    return store.Project(project.settings, taxonomy, {**project.works, HUB: hub}, project.resources)


def _graph() -> graph_data.GraphData:
    graph = graph_data.project_graph(_project())
    code = (graph_data.LinkView("Code", "https://example.org/code", None), graph_data.LinkView("Mirror", "//example.org/code", None))
    links = (graph_data.LinkView("Manual", "//example.org/manual", None), graph_data.LinkView("File", "data/file%20a.csv", None))
    nodes = []
    for node in graph.nodes:
        if node.work is not None and node.id == HUB:
            weights = (graph_data.LinkView("Weights", "/etc/weights", None),)
            facts = dataclasses.replace(node.work, title=HOSTILE, tier=TIER, code=code, weights=weights)
            node = dataclasses.replace(node, label=HOSTILE, work=facts, subtheme=SUBTHEME)  # noqa: PLW2901 - the replaced hub
        elif node.resource is not None:
            node = dataclasses.replace(node, resource=dataclasses.replace(node.resource, links=links))  # noqa: PLW2901 - its links
        nodes.append(node)
    evidence = tuple(
        dataclasses.replace(item, status=_STATUSES.get(item.path, item.status)) if item.owner == HUB else item for item in graph.evidence
    )
    vocabulary = dataclasses.replace(graph.vocabulary, tiers=((TIER, "Lead", True),))
    return dataclasses.replace(graph, title=HOSTILE, nodes=tuple(nodes), evidence=evidence, vocabulary=vocabulary)


def _pdf_paths(graph: graph_data.GraphData, folder: str = "") -> dict[str, str]:
    """Return each work's PDF path below `pdfs/` in `folder` (directly in `pdfs/` without one)."""
    return {node.work.pdf: f"{folder}/{node.work.pdf}".lstrip("/") for node in graph.nodes if node.work is not None and node.work.pdf}


def _fits(choice: str, statuses: set[str]) -> bool:
    """Whether a node with these item statuses matches a «Prüfstand» choice (none matches any status but «alle»)."""
    if choice == "all":
        return True
    if choice == "verified":
        return bool(statuses) and statuses <= {"verified"}
    return choice in statuses


def _write_page(graph: graph_data.GraphData, path: Path, *, dark: bool = True) -> Path:
    """Write the page of a projection with its computed geometry to `path` and return the path."""
    path.write_text(
        graph_page.render_page(graph, graph_layout.compute_overview(graph), pdf_base="pdfs/", pdf_paths=_pdf_paths(graph), dark=dark).html,
        encoding="utf-8",
    )
    return path


def _five_regions() -> graph_data.GraphData:
    """Return the shared fixture spread over five named clusters: its two works in the first, two copies of the second in each other."""
    project = shared.project()
    clusters = tuple(schema.TopicCluster(key=f"c{i}", label=label, short=f"C{i}") for i, label in enumerate(_REGIONS, 1))
    second, works = project.works[shared.KEYS[1]], dict(project.works)
    for i, name in enumerate(("Gamma", "Delta", "Epsilon", "Zeta", "Eta", "Theta", "Iota", "Kappa")):
        classification = second.classification.model_copy(update={"cluster": f"c{i // 2 + 2}"})
        key = f"20{22 + i}_{name}_Copy"
        works[key] = second.model_copy(update={"key": key, "legacy_id": f"P{i + 3}", "classification": classification})
    taxonomy = dataclasses.replace(project.taxonomy, topic_clusters=clusters)
    return graph_data.project_graph(store.Project(project.settings, taxonomy, works, project.resources))


def _tiered(tiers: tuple[str, ...]) -> graph_data.GraphData:
    """Return the shared fixture whose project defines `tiers`; its two works take the first two of them, the first is core."""
    graph = graph_data.project_graph(shared.project())
    works = dict(zip(shared.KEYS, tiers, strict=False))
    nodes = tuple(
        dataclasses.replace(node, work=dataclasses.replace(node.work, tier=works.get(node.id), core=node.id == shared.KEYS[0]))
        if node.work is not None
        else node
        for node in graph.nodes
    )
    vocabulary = dataclasses.replace(graph.vocabulary, tiers=tuple((tier, f"Tier {tier}", i == 0) for i, tier in enumerate(tiers)))
    return dataclasses.replace(graph, nodes=nodes, vocabulary=vocabulary)


@pytest.fixture(scope="module")
def built() -> tuple[graph_data.GraphData, graph_layout.OverviewGeometry, graph_page.Page]:
    graph = _graph()
    geometry = graph_layout.compute_overview(graph)
    return graph, geometry, graph_page.render_page(graph, geometry, pdf_base="pdfs/", pdf_paths=_pdf_paths(graph, FOLDER), dark=True)


@pytest.fixture(scope="module")
def page_file(built: tuple[Any, Any, graph_page.Page], tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("page") / "graph.html"
    path.write_text(built[2].html, encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def browser() -> Iterator["Browser"]:
    """One Chromium for the module from the project's browser folder; skip when it cannot be launched."""
    with pytest.MonkeyPatch.context() as patch:
        if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ and _PLAYWRIGHT_BROWSERS.is_dir():
            patch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(_PLAYWRIGHT_BROWSERS))
        sync_api = pytest.importorskip("playwright.sync_api")
        with sync_api.sync_playwright() as playwright:
            try:
                chromium = playwright.chromium.launch()
            except sync_api.Error as error:
                pytest.skip(f"Chromium cannot be launched: {error}")
            yield chromium
            chromium.close()


class _Tab:
    """A loaded page in a fresh context with the page errors and every requested URL."""

    def __init__(
        self, browser: "Browser", page_file: Path, *, scheme: Literal["light", "dark"] = "light", fragment: str = "", width: int = 1440
    ) -> None:
        self.context = browser.new_context(viewport={"width": width, "height": 900 if width > 600 else 844}, color_scheme=scheme)
        self.page: Page = self.context.new_page()
        self.errors: list[str] = []
        self.requests: list[str] = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("request", lambda request: self.requests.append(request.url))
        self.uri = page_file.as_uri()
        self.page.goto(self.uri + fragment)
        self.page.wait_for_load_state()
        assert self.errors == []
        self.page.wait_for_selector("html[data-ready]", state="attached")

    def close(self) -> None:
        assert self.errors == []
        assert [url.split("#")[0] for url in self.requests] == [self.uri]  # the page itself and nothing else
        self.context.close()


@pytest.fixture
def tab(browser: "Browser", page_file: Path, request: pytest.FixtureRequest) -> Iterator[_Tab]:
    opened = _Tab(browser, page_file, **getattr(request, "param", {}))
    yield opened
    opened.close()


def test_renders_byte_identically_with_its_diagnostics(built: tuple[graph_data.GraphData, graph_layout.OverviewGeometry, graph_page.Page]) -> None:
    graph, geometry, page = built
    assert graph_page.render_page(graph, geometry, pdf_base="pdfs/", pdf_paths=_pdf_paths(graph, FOLDER), dark=True).html == page.html
    assert page.html.count("</script>") == 3  # theme, data and renderer: the hostile title stays inside its JSON string
    assert "<!-- <img" not in page.html
    assert page.diagnostics.geometry_sha256 == geometry.sha256
    assert page.diagnostics.not_found == 2  # neither fixture work is identified
    assert page.diagnostics.data_bytes + page.diagnostics.asset_bytes == len(page.html.encode())


@pytest.mark.parametrize("pdf_base", ["/abs/pdfs/", "https://host/pdfs/", "../pdfs", "a?b/", "c:/pdfs/", "a//b/"])
def test_a_pdf_base_that_is_no_relative_folder_path_is_refused(built: tuple[Any, Any, Any], pdf_base: str) -> None:
    graph, geometry, _ = built
    with pytest.raises(ValueError, match="pdf_base"):
        graph_page.render_page(graph, geometry, pdf_base=pdf_base, pdf_paths={}, dark=True)


def test_a_relative_pdf_folder_with_a_space_is_encoded(built: tuple[Any, Any, Any]) -> None:
    graph, geometry, _ = built
    assert (
        f'"Paper%20copies/{HUB}.pdf"'
        in graph_page.render_page(graph, geometry, pdf_base="Paper copies/", pdf_paths=_pdf_paths(graph), dark=True).html
    )


def test_a_geometry_of_another_projection_is_refused(built: tuple[Any, Any, Any]) -> None:
    graph, geometry, _ = built
    other = graph_layout.OverviewGeometry(geometry.label_metrics, geometry.caption_metrics, None, {}, (), {}, ())
    with pytest.raises(ValueError, match="does not belong"):
        graph_page.render_page(graph, other, pdf_paths={}, dark=True)


def test_the_overview_draws_the_build_time_routes_and_captions(tab: _Tab, built: tuple[Any, graph_layout.OverviewGeometry, Any]) -> None:
    page, geometry = tab.page, built[1]
    assert page.evaluate("bakedWires() !== null")  # every drawn edge takes its geometry route; the browser routes nothing
    assert page.evaluate("[...document.querySelectorAll('#paths .netedge')].every(e => e.dataset.from !== e.dataset.to)")  # no self-citation
    resting = page.evaluate("[...new Set([...document.querySelectorAll('#paths .netedge')].map(e => Number(e.style.opacity)))]")
    assert resting
    assert all(any(value == pytest.approx(0.8 * strength) for strength in (0.6, 0.3, 0.09)) for value in resting)  # a fifth quieter
    regions = "[...document.querySelectorAll('#clusterBands [data-region]')]"
    shown = page.evaluate(f"Object.fromEntries({regions}.map(g => [g.dataset.region, g.querySelector('text').textContent]))")
    captions = {region.cluster or graph_layout.unassigned_key(built[0]): "".join(region.lines) for region in geometry.regions}
    assert shown
    assert shown == {key: captions[key] for key in shown}  # every shown region carries its geometry caption


@pytest.mark.parametrize(("width", "layout"), [(390, "clusters"), (1440, "radial")])
def test_cluster_names_measure_11_7_px_below_a_map_scale_of_0_78(browser: "Browser", tmp_path: Path, width: int, layout: str) -> None:
    opened = _Tab(browser, _write_page(graph_data.project_graph(shared.project()), tmp_path / "graph.html"), width=width)
    opened.page.click(f'[data-map-layout="{layout}"]')
    opened.page.evaluate("cameraTo(.45, S.cam.x, S.cam.y)")  # the farthest zoom-out of the page
    measured = opened.page.evaluate(_SETTLED_NAMES)
    opened.close()
    assert (measured["scale"] < 0.78, {name["px"] for name in measured["names"]}) == (True, {11.7})


@pytest.mark.parametrize("tab", [{"width": 1440}, {"width": 390}], indirect=True)
def test_every_cluster_name_lies_inside_the_fitted_map(tab: _Tab) -> None:
    names = tab.page.evaluate(_SETTLED_NAMES)["names"]
    assert (len(names) > 0, [name for name in names if not name["inside"]]) == (True, [])


def _overlap(a: list[float], b: list[float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


@pytest.mark.parametrize("width", [390, 1440])
def test_cluster_names_are_placed_in_the_browser_only_on_a_narrow_map(browser: "Browser", tmp_path: Path, width: int) -> None:
    graph = _five_regions()
    geometry = graph_layout.compute_overview(graph)
    boxes = {"".join(region.lines): region.box for region in geometry.regions if region.box is not None}
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html"), width=width)
    names = opened.page.evaluate(_SETTLED_NAMES)["names"]
    opened.close()
    assert len(names) >= 5
    if width < 740:  # placed around their regions: inside the map and clear of each other
        clashes = [(a["name"], b["name"]) for i, a in enumerate(names) for b in names[i + 1 :] if _overlap(a["box"], b["box"])]
        assert ([name["name"] for name in names if name["geometry"] or not name["inside"]], clashes) == ([], [])
    else:  # at the centre of the geometry caption box
        centres = {name["name"]: ((name["bbox"][0] + name["bbox"][2]) / 2, (name["bbox"][1] + name["bbox"][3]) / 2) for name in names}
        assert all(name["geometry"] for name in names)
        assert [key for key, (x, y) in centres.items() if not (boxes[key][0] <= x <= boxes[key][2] and boxes[key][1] <= y <= boxes[key][3])] == []


def test_sub_theme_regions_are_hidden_at_the_fitted_view_and_their_captions_stand_at_their_anchors_after_zooming_in(
    browser: "Browser", tmp_path: Path
) -> None:
    project, theory = shared.project(), "Sampling theory"
    subs = (
        schema.TopicCluster(key="c1a", label=SUBTHEME, short="Guided", parent="c1"),
        schema.TopicCluster(key="c1b", label=theory, short="Theory", parent="c1"),
    )
    works = dict(project.works)
    for key, sub in zip(shared.KEYS, ("c1a", "c1b"), strict=True):  # the resource, linked to both works, names c1a and second c1b
        works[key] = works[key].model_copy(update={"classification": works[key].classification.model_copy(update={"cluster": sub})})
    taxonomy = dataclasses.replace(project.taxonomy, topic_clusters=(*project.taxonomy.topic_clusters, *subs))
    graph = graph_data.project_graph(store.Project(project.settings, taxonomy, works, project.resources))
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html"))
    outlines = "[...document.querySelectorAll('#clusterBands [data-subregion] > path')].map(p => p.parentElement.dataset.subregion)"
    captions = "[...document.querySelectorAll('#subregionCaptions text')].map(t => [t.dataset.subregionCaption, t.textContent])"
    # the overview draws one path per shown region
    paths = """(() => { const regions = document.querySelectorAll('#clusterBands [data-region]');
      return regions.length > 0 && [...regions].every(g => g.querySelectorAll(':scope > path').length === 1); })()"""
    # the fit of an isolated cluster, which frames its region, holds the region's outline
    fit = """(() => { isolateCluster('c1'); fitBounds(); const f = S.fit;
      return clusterAtlas.groups.c1.outline.every(([x, y]) => Math.abs(x - f.x) <= f.w / 2 && Math.abs(y - f.y) <= f.h / 2); })()"""
    # c1b's caption group follows the nodes in the document; its last line's offsets from the published anchor (x right,
    # y up) and the anchor's offsets below the top and beside the middle of c1b's outline, which the shared node moves
    placed = """(() => { const s = clusterAtlas.subregions.c1b, [ax, ay] = s.anchor, xs = s.outline.map(p => p[0]);
      const t = document.querySelector('#subregionCaptions text[data-subregion-caption="c1b"]');
      const last = [...t.querySelectorAll('tspan')].at(-1);
      return {follows: !!(document.querySelector('#nodes').compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING),
              x: Number(last.getAttribute('x')) - ax, y: ay - Number(last.getAttribute('y')), size: Number(t.getAttribute('font-size')),
              top: ay - Math.min(...s.outline.map(p => p[1])), middle: Math.abs(ax - (Math.min(...xs) + Math.max(...xs)) / 2)}; })()"""
    fitted = opened.page.evaluate(f"[Math.abs(S.zoom - 1) < .01, {outlines}, {captions}, {paths}]")  # the fitted overview has zoom 1
    opened.page.evaluate("cameraTo(2, S.cam.x, S.cam.y)")  # zoomed in beyond the fitted overview
    zoomed = opened.page.evaluate(f"[{outlines}, {captions}]")
    caption = opened.page.evaluate(placed)
    opened.page.evaluate("cameraTo(1, S.cam.x, S.cam.y)")  # back to the fitted view
    back = opened.page.evaluate(captions)
    framed = opened.page.evaluate(fit)
    opened.page.evaluate("cameraTo(2, S.cam.x, S.cam.y)")
    opened.page.click('[data-map-layout="radial"]')  # leaving the cluster map
    radial = opened.page.evaluate(captions)
    opened.close()
    assert (fitted, zoomed, back, framed, radial) == ([True, [], [], True], [["c1a", "c1b"], [["c1a", SUBTHEME], ["c1b", theory]]], [], True, [])
    assert caption["follows"]
    assert min(caption["top"], caption["middle"]) > caption["size"]  # a painter at the outline's top centre would miss the anchor
    assert abs(caption["x"]) < 1e-9, caption  # centred on the anchor ...
    assert 0 < caption["y"] < caption["size"], caption  # ... just above it


@pytest.mark.parametrize("tiers", [(), ("K1", "K2", "G")])
def test_the_radial_view_draws_one_work_ring_per_tier_group_with_works(browser: "Browser", tmp_path: Path, tiers: tuple[str, ...]) -> None:
    graph = _tiered(tiers)
    groups = {(node.work.tier or "") if tiers else node.work.core for node in graph.nodes if node.work is not None}  # core flag without tiers
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html"))
    opened.page.click('[data-map-layout="radial"]')
    rings = opened.page.evaluate("document.querySelectorAll('#clusterBands ellipse[data-radial-ring=\"work\"]').length")
    opened.close()
    assert (len(groups), rings) == (2, 2)


def test_a_project_that_chose_the_tier_colouring_starts_in_it(browser: "Browser", tmp_path: Path) -> None:
    graph = _tiered(("K1", "K2"))
    graph = dataclasses.replace(graph, vocabulary=dataclasses.replace(graph.vocabulary, graph_colours="tier"))
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html"))
    state = opened.page.evaluate(
        "[S.paperColorMode, document.querySelector('#nodeLegend [data-legend-group=\"literatureTier\"]').getAttribute('aria-current'),"
        f" [...S.nodeKinds].filter(k => paperModeOf(k)).sort(), document.querySelector('#nodes .node[data-id=\"{HUB}\"]').dataset.status]"
    )
    opened.close()
    assert state == ["tier", "true", ["tierK1", "tierK2"], "tierK1"]  # as after a click on the tier switch: every tier shown, works by tier


@pytest.mark.parametrize("tab", [{"fragment": "#paper=" + HUB}], indirect=True)
def test_neighbours_only_opens_the_compact_view_which_compact_leaves(tab: _Tab) -> None:
    compact = tab.page.evaluate(_COMPACT)
    tab.page.click("#localCompact")  # the second control switches to the main view's arrangement
    left = tab.page.evaluate(f"[S.localMode, S.localCompact, document.querySelectorAll('{_WEDGE}').length]")
    assert (compact["on"], compact["stable"], left) == (True, True, [True, False, 0])


def test_a_combined_matrix_cell_is_found_by_each_of_its_codes(tab: _Tab) -> None:
    picked = tab.page.evaluate(_PICK_PART_OF_COMBINED)
    assert picked["codes"] == ["B", "V", "keine Angabe"]  # single codes only, no «B+V» column
    assert (picked["cell"], picked["shown"]) == ("B+V", True)
    assert picked["others"]  # the fixture holds works without the code
    assert not any(picked["others"])  # the filter applies: every work without the code leaves the scene


def test_a_matrix_code_with_a_colour_is_drawn_in_it_by_theme_and_a_code_without_one_is_not(browser: "Browser", tmp_path: Path) -> None:
    project = shared.project()
    colour = schema.Colour(light="#0b5d8c", dark="#8fd3ff")
    codes = [schema.MatrixCode(code="B", meaning="Balance: closed", colour=colour), schema.MatrixCode(code="V", meaning="Checked")]
    matrix = project.settings.matrix
    assert matrix is not None
    settings = project.settings.model_copy(update={"matrix": matrix.model_copy(update={"codes": codes})})
    hub = project.works[HUB].model_copy(update={"matrix": schema.WorkMatrix(cells={"count": "B", "mass": "V"})})
    graph = graph_data.project_graph(store.Project(settings, project.taxonomy, {**project.works, HUB: hub}, project.resources))
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html", dark=False), fragment="#paper=" + HUB)
    read = """() => Object.fromEntries([...document.querySelectorAll('.compactMatrix abbr')].map(
      a => [a.textContent, [a.hasAttribute('data-coloured'), getComputedStyle(a).color]]))"""
    light = opened.page.evaluate(read)
    opened.page.click("#themeToggle")
    dark = opened.page.evaluate(read)
    opened.close()
    assert (light["B"], dark["B"]) == ([True, "rgb(11, 93, 140)"], [True, "rgb(143, 211, 255)"])
    assert (light["V"], dark["V"]) == ([False, "rgb(83, 100, 90)"], [False, "rgb(180, 198, 191)"])  # a code without a colour keeps the card's own


def test_blocks_of_the_same_name_are_one_node_per_id(tab: _Tab) -> None:
    assert tab.page.evaluate("[...document.querySelectorAll('#nodes .node[data-kind=\"approach\"]')].map(n => n.dataset.id)") == ["block:A001"]


def test_a_tier_key_with_quotes_stays_inside_its_attribute(tab: _Tab) -> None:
    page = tab.page
    page.click('#nodeLegend [data-legend-group="literatureTier"]')
    assert page.evaluate(f"document.querySelector('#nodes .node[data-id=\"{HUB}\"]').dataset.status") == "tier" + TIER


@pytest.mark.parametrize("tab", [{"fragment": "#paper=" + HUB}], indirect=True)
def test_links_lead_only_to_web_or_relative_targets(tab: _Tab) -> None:
    hrefs = tab.page.evaluate("[...document.querySelectorAll('#info a[href]')].map(a => a.getAttribute('href'))")
    assert {"https://example.org/code", "data/file%20a.csv"} <= set(hrefs)
    assert [href for href in hrefs if not href or href.startswith(("/", "\\"))] == []  # no //host, /path or empty anchor


@pytest.mark.parametrize("tab", [{"fragment": "#paper=" + HUB}], indirect=True)
def test_a_selected_work_shows_its_sub_theme_and_links_its_pdf_in_its_folder(tab: _Tab) -> None:
    context = tab.page.locator("#clusterContext").inner_text()
    assert f" \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} {SUBTHEME} · " in context
    hrefs = tab.page.evaluate("[...document.querySelectorAll('#info a[href]')].map(a => a.getAttribute('href'))")
    assert f"pdfs/{FOLDER}/{HUB}.pdf" in hrefs


@pytest.mark.parametrize("tab", [{"fragment": "#paper=" + HUB}], indirect=True)
def test_every_evidence_item_shows_its_status_locators_and_text(tab: _Tab) -> None:
    info = tab.page.locator("#info")
    proof = info.locator(f'.focusedEvidence [data-check-item="{HUB}/relations[r1]"]').first
    assert proof.get_attribute("data-status") == "missing"
    assert all(part in (proof.text_content() or "") for part in ("fehlt", "Seite 3 · Sec. 2", "Zitat fehlt"))
    assert info.locator('.focusedEvidence [data-check-item="resource:r1/work_links[l1]"]').count() == 1  # a resource connection
    row = info.locator(f'[data-check-panel] [data-check-item="{HUB}/application_evidence[e1]"]')
    assert all(part in (row.text_content() or "") for part in ("Sampler", "Reverse diffusion test", "Seite 2 · Sec. 1", "a quote"))


@pytest.mark.parametrize("tab", [{"fragment": "#paper=" + HUB}], indirect=True)
def test_the_status_panel_counts_and_locates_every_item(tab: _Tab, built: tuple[graph_data.GraphData, Any, Any]) -> None:
    expected = Counter(item.status for item in built[0].evidence if item.owner == HUB)
    panel = tab.page.locator("#info [data-check-panel]")
    panel.locator("summary").first.click()  # the panel's own; its items' further passages have theirs
    words = {"verified": "geprüft", "unverified": "ungeprüft", "missing": "fehlt"}
    shown = {key: panel.locator(f'[data-check-count="{key}"]').inner_text() for key in _CHOICES[1:]}
    assert shown == {key: f"{words[key]} {expected[key]}" for key in _CHOICES[1:]}
    rows = {key: panel.locator(f'li[data-check-item][data-status="{key}"]').count() for key in _CHOICES[1:]}
    assert rows == {key: expected[key] for key in _CHOICES[1:]}
    assert min(rows.values()) >= 1  # every status is present on the page
    assert "nicht in OpenAlex oder Crossref gefunden" in panel.locator('[data-check-bibliography="not-found"]').inner_text()
    missing = panel.locator(f'[data-check-item="{HUB}/relations[r1]"]').inner_text()
    assert ("Seite 3 · Sec. 2" in missing, "Zitat fehlt" in missing) == (True, True)
    assert "Seite 2 · Sec. 1 a quote" in " ".join(panel.locator(f'[data-check-item="{HUB}/implementations[B1]"]').inner_text().split())


@pytest.mark.parametrize("tab", [{"fragment": "#paper=" + HUB}], indirect=True)
def test_further_passages_follow_the_primary_rows_collapsed(tab: _Tab) -> None:
    panel = tab.page.locator("#info [data-check-panel]")
    panel.locator("summary").first.click()
    more = panel.locator(f'li[data-check-item="{HUB}/implementations[B1]"] details.moreLocators')
    assert (more.count(), more.get_attribute("open"), more.locator("summary").inner_text()) == (1, None, "+1 weitere Stelle")
    more.locator("summary").click()
    row = " ".join(more.locator(".checkLocator").inner_text().split())
    assert row == "Seite 4 · Fig. 3 a further quote ungeprüft"  # a passage the code did not confirm carries the `unverified` chip


def test_the_four_check_choices_dim_exactly_what_does_not_match(tab: _Tab, built: tuple[graph_data.GraphData, Any, Any]) -> None:
    page, evidence = tab.page, built[0].evidence
    statuses: defaultdict[str, set[str]] = defaultdict(set)
    for item in evidence:
        statuses[item.owner].add(item.status)
    nodes = page.evaluate("[...document.querySelectorAll('#nodes .node')].map(n => n.dataset.id)")
    assert page.locator("#nodeLegend [data-check] span").all_text_contents() == ["alle", "geprüft", "ungeprüft", "fehlt"]
    totals = Counter(item.status for item in evidence)
    assert {key: page.locator(f'#nodeLegend [data-check="{key}"] small').inner_text() for key in _CHOICES[1:]} == {
        key: str(totals[key]) for key in _CHOICES[1:]
    }
    for choice in _CHOICES:
        page.click(f'#nodeLegend [data-check="{choice}"]')
        dimmed = page.evaluate("[...document.querySelectorAll('#nodes .node.checkDim')].map(n => n.dataset.id)")
        assert (choice, sorted(dimmed)) == (choice, sorted(node for node in nodes if not _fits(choice, statuses[node])))
        assert page.locator(f'#nodeLegend [data-check="{choice}"]').get_attribute("aria-pressed") == "true"


def test_a_legend_preview_keeps_the_status_dimming(tab: _Tab) -> None:
    page = tab.page
    page.click('#nodeLegend [data-check="missing"]')
    page.hover('#nodeLegend [data-legend-node="approach"]')
    page.wait_for_selector("#network[data-legend-preview]", state="attached")
    opacity = 'id => Number(getComputedStyle(document.querySelector(`#nodes .node[data-id="${id}"]`)).opacity)'
    assert (page.evaluate(opacity, "block:A001") < 0.5, page.evaluate(opacity, HUB)) == (True, 0.15)  # dimmed by both


@pytest.mark.parametrize("tab", [{"fragment": "#paper=" + HUB}], indirect=True)
def test_a_hostile_title_is_shown_as_text(tab: _Tab) -> None:
    page = tab.page
    assert page.evaluate("window.__xss") is None
    assert page.evaluate("document.querySelectorAll('img').length") == 0
    assert page.evaluate("[...document.querySelectorAll('b')].every(b => b.textContent !== 'bold')")
    assert HOSTILE.split("\u2028", maxsplit=1)[0] in page.locator("#info .infobox h2").first.inner_text()
    assert page.title().startswith("Literaturnetz · </script>")


def test_no_architecture_tab_without_an_extension(tab: _Tab) -> None:
    assert tab.page.locator('[data-map-layout="architecture"]').count() == 0
    assert "Architektur" not in tab.page.locator("body").inner_text()


@pytest.mark.parametrize("tab", [{"scheme": "light"}], indirect=True)
def test_the_page_starts_dark_under_a_light_system_setting_and_toggles_to_light(tab: _Tab) -> None:
    page = tab.page
    colour = page.evaluate("getComputedStyle(document.body).backgroundColor")
    channels = [int(part) for part in colour[colour.index("(") + 1 : colour.index(")")].split(",")[:3]]
    assert (page.evaluate("document.documentElement.dataset.theme"), max(channels) < 80) == ("dark", True)
    page.click("#themeToggle")
    assert page.evaluate("document.documentElement.dataset.theme") == "light"


def test_a_light_build_starts_light_under_a_dark_system_setting_and_a_stored_choice_wins(browser: "Browser", tmp_path: Path) -> None:
    opened = _Tab(browser, _write_page(_graph(), tmp_path / "light.html", dark=False), scheme="dark")
    page = opened.page
    assert page.evaluate("document.documentElement.dataset.theme") == "light"
    page.click("#themeToggle")  # the viewer chooses dark, which the page stores
    assert page.evaluate(f"localStorage.getItem({_THEME_KEY!r})") == "dark"
    # Chromium persists that write asynchronously, so a reload may still read the old value under load: the next visit
    # gets the stored choice from an init script, which runs before the page's own scripts
    opened.context.add_init_script(f"localStorage.setItem({_THEME_KEY!r}, 'dark')")
    opened.requests.clear()  # the reload requests the page once more
    page.reload()
    page.wait_for_selector("html[data-ready]", state="attached")
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    opened.close()


_ARCHITECTURE = """() => ({
  components: [...document.querySelectorAll('#archPhases .component')].map(c => c.dataset.block),
  added: [...document.querySelectorAll('#archPhases [data-stage-added]')].map(c => c.dataset.block || c.dataset.choice),
  ghosts: [...document.querySelectorAll('#builtDiagram .ghost')].map(g => g.dataset.parts),
  canvas: getComputedStyle(document.querySelector('#archPhases .archCanvas')).backgroundColor,
  ribbon: Math.max(...getComputedStyle(document.querySelector('#archRibbon')).backgroundColor.match(/\\d+/g).slice(0, 3).map(Number)),
  signal: getComputedStyle(document.querySelector('#archPhases path.innerArrow[data-signal-family="data"]')).stroke,
  lane: getComputedStyle(document.querySelector('#builtDiagram [data-signal-family="data"] rect')).stroke,
  badges: [...document.querySelectorAll('#archPhases .stageNewBadge text')].map(t => t.textContent),
  works: document.querySelectorAll('#archBoard .archPublication').length,
  controls: document.querySelector('#archStageControls').innerText})"""
# Whether the open matrix filter menu covers the stage controls where both lie (the toolbar stacks above them).
_MENU_OVER_STAGES = """() => {
  const menu = document.querySelector('#matrixDrop .facetMenu').getBoundingClientRect();
  const bar = document.querySelector('#archStageControls').getBoundingClientRect();
  const top = Math.max(menu.top, bar.top), bottom = Math.min(menu.bottom, bar.bottom);
  return bottom > top && !!document.elementFromPoint((menu.left + menu.right) / 2, (top + bottom) / 2).closest('#matrixDrop'); }"""


def test_the_architecture_tab_draws_switches_stages_and_themes_with_english_controls(browser: "Browser", tmp_path: Path) -> None:
    project = shared.project("en")
    architecture.write(tmp_path / "project", shared.KEYS)
    errors: list[str] = []
    extension = project_architecture.load(tmp_path / "project", set(project.works), errors)
    graph = graph_data.project_graph(project)
    page = graph_page.render_page(graph, graph_layout.compute_overview(graph), pdf_base="pdfs/", pdf_paths={}, dark=False, architecture=extension)
    (tmp_path / "graph.html").write_text(page.html, encoding="utf-8")
    opened = _Tab(browser, tmp_path / "graph.html")
    tab = opened.page
    tab.click('[data-map-layout="architecture"]')  # the first visit opens the first stage
    first = tab.evaluate(_ARCHITECTURE)
    tab.click("#archStageNext")
    tab.click('#archPhases [data-block="M1"]')
    second = tab.evaluate(_ARCHITECTURE)
    tab.click("#themeToggle")
    dark = tab.evaluate(_ARCHITECTURE)
    tab.click("#matrixTitle")
    menu_over_stages = tab.evaluate(_MENU_OVER_STAGES)
    opened.close()
    assert errors == []
    assert (first["components"], second["components"]) == (["M1", "M2"], ["M1", "M2", "M3"])
    assert (first["added"], second["added"]) == (["section0"], ["M2-1", "section1"])  # a wholly new section carries one mark
    assert first["badges"] == ["NEW"]
    assert (first["ghosts"], second["ghosts"]) == (["M1 M3", "M3"], [])  # the lane diagram fades what the stage lacks
    assert (first["works"], second["works"]) == (0, 1)  # the selected module shows its work
    assert second["canvas"] != dark["canvas"]
    assert (second["signal"], dark["signal"]) == ("rgb(11, 93, 140)", "rgb(143, 211, 255)")  # the family `data` in its light and dark colour
    assert (second["lane"], dark["lane"]) == ("rgb(11, 93, 140)", "rgb(143, 211, 255)")  # a lane element marked with the family takes it
    assert (second["ribbon"] > 200, dark["ribbon"] < 80) == (True, True)  # the key ribbon follows the theme
    assert menu_over_stages
    assert "Adjust blocks" in dark["controls"]
    assert "3 of 3 blocks shown" in dark["controls"]
    assert [word for word in _GERMAN if word in dark["controls"]] == []


def _labelled_route_beside_another(data: dict[str, Any]) -> None:
    """Label the route between the two sections and add an unlabelled route of another family after it."""
    for master in data["masters"].values():
        master["labels"] = {"0-1": [335, 50]}
    data["routes"][0]["label"] = "Flow"
    data["routes"].append({"from": 0, "to": 1, "source": "M1", "target": "M3", "title": "Kern zu Zusatz", "signal": "data"})


def test_a_route_label_takes_its_own_routes_family_beside_another_route_between_the_same_sections(browser: "Browser", tmp_path: Path) -> None:
    project = shared.project("en")
    architecture.write(tmp_path / "project", shared.KEYS, _labelled_route_beside_another)
    errors: list[str] = []
    extension = project_architecture.load(tmp_path / "project", set(project.works), errors)
    graph = graph_data.project_graph(project)
    page = graph_page.render_page(graph, graph_layout.compute_overview(graph), pdf_base="pdfs/", pdf_paths={}, dark=False, architecture=extension)
    (tmp_path / "graph.html").write_text(page.html, encoding="utf-8")
    opened = _Tab(browser, tmp_path / "graph.html")
    opened.page.click('[data-map-layout="architecture"]')
    opened.page.click("#archStageNext")  # the second stage shows both routes
    families = opened.page.evaluate("[...document.querySelectorAll('#archPhases .flowLabel')].map(l => l.dataset.signalFamily)")
    opened.close()
    assert errors == []
    assert families == ["clock"]  # the labelled route's family, not the later route's `data`


def test_an_english_project_shows_no_german_interface_word(browser: "Browser", tmp_path: Path) -> None:
    path = _write_page(graph_data.project_graph(shared.project("en")), tmp_path / "graph.html")
    opened = _Tab(browser, path, fragment="#paper=" + HUB)
    text = opened.page.evaluate(
        """() => { const body = document.body.cloneNode(true); body.querySelectorAll('script,style').forEach(e => e.remove());
        const attributes = [...document.querySelectorAll('*')].flatMap(e => ['title', 'aria-label', 'placeholder'].map(a => e.getAttribute(a) || ''));
        return [document.title, body.textContent, ...attributes].join('\\n'); }"""
    )
    opened.close()
    assert [word for word in _GERMAN if word in text] == []


def _dataset_link_page(language: schema.Language, folder: Path) -> Path:
    """Write the fixture page in `language` whose hub has an access link «Datensatz» without kind at the URL of its code."""
    graph, url, nodes = graph_data.project_graph(shared.project(language)), "https://example.org/data", []
    for node in graph.nodes:
        if node.work is not None and node.id == HUB:
            code, access = graph_data.LinkView("Code", url, None), graph_data.LinkView("Datensatz", url, None)
            node = dataclasses.replace(node, work=dataclasses.replace(node.work, code=(code,), access=(access,)))  # noqa: PLW2901 - the hub
        nodes.append(node)
    return _write_page(dataclasses.replace(graph, nodes=tuple(nodes)), folder / f"{language}.html")


def test_a_dataset_link_shows_alike_in_both_languages(browser: "Browser", tmp_path: Path) -> None:
    shown = {}
    for language in ("de", "en"):
        opened = _Tab(browser, _dataset_link_page(language, tmp_path), fragment="#paper=" + HUB)
        shown[language] = opened.page.evaluate("[...document.querySelectorAll('#info .links:not(.primaryAccess) a')].map(a => a.textContent)")
        opened.close()
    assert shown == {"de": ["Datensatz ↗"], "en": ["Datensatz ↗"]}  # the authored link shows although its URL is the code's
