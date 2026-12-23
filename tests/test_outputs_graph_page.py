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
    (core and other works without tiers); every filter, question, view and search result working on a growing project
    with unused terms, blocks, questions, groups, clusters and tiers, on one without works and on one whose blocks have
    no assignments; a project that chose the tier colouring starting in it as after a click on
    the tier switch; the legend and its help naming the project's own tiers; the entry of the works without a tier; the pale
    disc, legend entry and filter of a work without a PDF; filter menus offering only what the works have; a keyword
    group with a menu of its own (any ticked term, every menu, counts, reset, chip, a term of two groups, a name with
    markup as text); the switch «any / all» of every filter menu with its start, numbers, result, reset, keyboard and
    empty-result note, and none in a menu with one entry; the question picker and the search hint only for the kinds the project has; «Gesamtnetz»
    putting dragged nodes back in both maps; «Nur Nachbarn» opening the compact view, also of an unused block, which
    «Kompakt» leaves; the matrix filter offering single codes only and finding a combined cell by each of them; a matrix code with a colour
    drawn in it on a work's matrix card in each theme and one without a colour not; one menu and one card block per matrix with a cell,
    a code of two matrices with the meaning, colour and legend of its own; a tier key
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
    system setting and a stored choice winning over it; an English project without German interface words
  - The search ranking a title before every other hit and an implementation without an assignment opening its work; the
    question menu with descriptions; a card naming its links by kind and showing an address once, a refused link
    counting nowhere; the table of the most used works (counts by strongest role, shared authors, sorting, selection,
    cluster and filter); discs growing with incoming relations and the second tier's ring in whole dashes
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
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import graph_project as shared
import pytest
import test_project_architecture as architecture

from literature_evidence_map.outputs import outputs_graph_data as graph_data
from literature_evidence_map.outputs import outputs_graph_layout as graph_layout
from literature_evidence_map.outputs import outputs_graph_page as graph_page
from literature_evidence_map.project import project_architecture
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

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
  const input = document.querySelector(`.matrixChoices input[data-matrix-column="${column}"][value="${code}"]`);
  input.checked = true;
  input.dispatchEvent(new Event('change', {bubbles: true}));
  const codes = [...new Set([...document.querySelectorAll('.matrixChoices input')].map(i => i.value))];
  const others = D.papers.filter(p => !p.matrix[column].split('+').includes(code)).map(p => scene.idSet.has(p.id));
  return {codes, cell: paper.matrix[column], shown: scene.idSet.has(paper.id), others}; }"""
_REGIONS = ("Diffusion image generators", "Guided sampling and evaluation", "Latent diffusion", "Inpainting models", "Validation data")
_GERMAN = (  # interface words of the German page that an English page must not show
    *("Arbeit", "Leitfrage", "Baustein", "Methodengruppe", "Ressource", "Verbindung", "Knoten", "Themencluster", "Wissensgraph"),
    *("Ohne PDF", "Füllung", "Jahresrand", "Verfügbarkeit", "Stufe", "Rand", "Kreis", "Thema", "Gezählt", "bauen", "eigene", "gemeinsam"),
    *("Prüfstand", "geprüft", "fehlt", "Zitat", "Ohne Zuordnung", "einblenden", "Schlagw", "Einpassen", "Gesamtnetz", "Zuordnung"),
    *("genügt", "nötig", "Häkchen"),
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


def _write_page(graph: graph_data.GraphData, path: Path, *, dark: bool = True, unfiled: tuple[str, ...] = ()) -> Path:
    """Write the page of a projection with its computed geometry to `path` and return the path; an `unfiled` PDF has no file."""
    paths = {name: file for name, file in _pdf_paths(graph).items() if name not in unfiled}
    page = graph_page.render_page(graph, graph_layout.compute_overview(graph), pdf_base="pdfs/", pdf_paths=paths, dark=dark)
    path.write_text(page.html, encoding="utf-8")
    return path


_TOPICS = schema.KeywordGroup(group="Topics", terms=["cloud"])


def _network(
    works: dict[str, dict[str, Any]], resources: tuple[schema.Resource, ...] = (), keywords: tuple[schema.KeywordGroup, ...] = (_TOPICS,)
) -> graph_data.GraphData:
    """Return a project of invented works by title: `year`, `authors`, `cluster`, `keywords`, matrix `cells`, `relations` as (role, title) pairs."""
    project, records = shared.project(), {}
    model = project.works[shared.KEYS[1]]
    for i, (title, facts) in enumerate(works.items()):
        year = facts.get("year", 2020)
        metadata = {"title": title, "citation_label": f"Cite{i} ({year})", "year": year, "authors": facts.get("authors", [])}
        relations = [
            schema.Relation(id=f"r{n}", role=role, target=target, detail="d", citing=shared.locator("verified"))
            for n, (role, target) in enumerate(facts.get("relations", []), 1)
        ]
        changes = {
            "metadata": model.metadata.model_copy(update=metadata),
            "classification": model.classification.model_copy(update={"cluster": facts.get("cluster", "c1")}),
            "display": schema.Display(title=title, keywords=facts.get("keywords", [])),
            "relations": relations,
            "matrix": schema.WorkMatrix(cells=facts["cells"]) if "cells" in facts else model.matrix,
        }
        records[title] = model.model_copy(update={"key": title, "legacy_id": f"P{i}"} | changes)
    clusters = (*project.taxonomy.topic_clusters, schema.TopicCluster(key="c2", label="Other cluster", short="O"))
    taxonomy = dataclasses.replace(project.taxonomy, topic_clusters=clusters, keywords=keywords)
    return graph_data.project_graph(store.Project(project.settings, taxonomy, records, {item.key: item for item in resources}))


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


def _tiered(tiers: tuple[str, ...], language: schema.Language = "de") -> graph_data.GraphData:
    """Return the shared fixture whose project defines `tiers`; its two works take the first two of them, the first is core."""
    graph = graph_data.project_graph(shared.project(language))
    works: dict[str, str] = dict(zip(shared.KEYS, tiers, strict=False))
    nodes = tuple(
        dataclasses.replace(node, work=dataclasses.replace(node.work, tier=works.get(node.id), core=node.id == shared.KEYS[0]))
        if node.work is not None
        else node
        for node in graph.nodes
    )
    vocabulary = dataclasses.replace(graph.vocabulary, tiers=tuple((tier, f"Tier {tier}", i == 0) for i, tier in enumerate(tiers)))
    return dataclasses.replace(graph, nodes=nodes, vocabulary=vocabulary)


_GAPS = ("unused parts", "no works", "no assignments")


def _incomplete(gap: str) -> graph_data.GraphData:
    """Return the shared fixture as a growing project: a used and an unused term, block, question, method group, cluster and tier.

    «no works» leaves the taxonomy alone, «no assignments» the works with one block that a `uses_block` relation reaches.
    """
    project = shared.project()
    blocks = [("A002", "Unused member"), ("A003", "Loose block")]
    taxonomy = dataclasses.replace(
        project.taxonomy,
        guiding_questions=(*project.taxonomy.guiding_questions, schema.GuidingQuestion(id="T2", name="Open", task="Other", description="Open text")),
        topic_clusters=(*project.taxonomy.topic_clusters, schema.TopicCluster(key="c2", label="Empty cluster", short="E")),
        method_groups=(
            schema.MethodGroup(id="M1", name="Group", description="Group text", guides=["T1"], members=["A001", "A002"]),
            schema.MethodGroup(id="M2", name="Empty group", description="No work yet", guides=["T2"]),
        ),
        building_blocks=(*project.taxonomy.building_blocks, *(schema.BuildingBlock(id=key, name=name, description=name) for key, name in blocks)),
        method_families=(schema.CodeLabel(code="DM", label="Diffusion"),),
        keywords=(schema.KeywordGroup(group="Topics", terms=["sampling", "unused"]), schema.KeywordGroup(group="Later", terms=["nothing"])),
    )
    tiers = [schema.Tier(key=key, label=f"Tier {key}", description="d", core=key == "K1") for key in ("K1", "K2")]
    hub, second = project.works.values()
    classification = hub.classification.model_copy(update={"tier": "K1", "method_tags": ["DM"]})
    hub = hub.model_copy(update={"classification": classification})
    if gap == "no assignments":
        hub = hub.model_copy(update={"implementations": [hub.implementations[0].model_copy(update={"assignments": []})]})
    else:  # only here does a work carry a term
        hub = hub.model_copy(update={"display": hub.display.model_copy(update={"keywords": ["sampling"]})})
    settings = project.settings.model_copy(update={"tiers": tiers})
    works, resources = ({}, {}) if gap == "no works" else ({work.key: work for work in (hub, second)}, project.resources)
    return graph_data.project_graph(store.Project(settings, taxonomy, works, resources))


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
def test_every_cluster_name_lies_inside_the_fitted_map_and_clear_of_its_buttons(tab: _Tab) -> None:
    names = tab.page.evaluate(_SETTLED_NAMES)["names"]
    buttons = tab.page.evaluate("(b => [b.left, b.top, b.right, b.bottom])(document.querySelector('.mapCorner').getBoundingClientRect())")
    assert (len(names) > 0, [name for name in names if not name["inside"] or _overlap(name["box"], buttons)]) == (True, [])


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
    for key, sub, also in zip(shared.KEYS, ("c1a", "c1b"), (["c1b"], []), strict=True):  # the first work names c1a and second c1b
        classification = works[key].classification.model_copy(update={"cluster": sub, "also_clusters": also})
        works[key] = works[key].model_copy(update={"classification": classification})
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


@pytest.mark.parametrize("gap", _GAPS)
def test_a_growing_project_with_gaps_keeps_every_control_working(browser: "Browser", tmp_path: Path, gap: str) -> None:
    graph = _incomplete(gap)
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html"))
    page = opened.page
    kinds = page.evaluate(  # the page kinds of every placed node
        """Object.keys(clusterAtlas.positions).map(id => [originalWorks[id], resourceById[id], topics.has(id), methodGroups.has(id),
          groups.has(id)].filter(Boolean).length)"""
    )
    terms = page.evaluate("[...document.querySelectorAll('#keywordChoices input')].map(i => i.dataset.kw)")
    filters = page.evaluate("[...document.querySelectorAll('.toolbar details.drop')].filter(d => d.checkVisibility()).map(d => d.id)")
    for name in filters:
        page.click(f"#{name} > summary")
        assert page.locator(f"#{name} .popover").is_visible()
        page.click(f"#{name} > summary")
    if "tagDrop" in filters:
        assert page.locator("#tags .ruleSwitch").count() == 0  # one method only: nothing to combine
        page.click("#tagTitle")
        page.click('#tags input[value="DM"]')  # a method filter repaints the counts of every filter menu
        assert page.locator("#tags [data-facet-result]").inner_text() == "1 passende Arbeit"
        page.click("#clearMethods")
        page.click("#tagTitle")
    chosen = []
    for option in range(1, 3):  # after the reset entry
        page.click("#guideTrigger")
        page.locator("#guideChoices [role=option]").nth(option).click()
        chosen.append(page.evaluate("[S.sel, document.querySelector('#info .infobox h2').textContent]"))
    page.click("#home")
    page.click('[data-map-layout="radial"]')
    radial = page.locator("#nodes .node").count()
    page.click('[data-map-layout="clusters"]')
    page.fill("#search", "unused member")
    captions = page.locator("#matches button small").all_inner_texts()
    page.press("#search", "Enter")
    details = page.locator("#info .infobox").inner_text()
    found = page.evaluate("[S.sel, document.querySelector('#nodeLegend [data-legend-node=\"approach\"]').getAttribute('aria-label')]")
    page.click('#nodeLegend [data-legend-group="literatureTier"]')  # the second work has no tier yet
    page.fill("#search", "second label")
    page.press("#search", "Enter")
    drawn = page.locator(f'#nodes .node.active[data-id="{shared.KEYS[1]}"]').count()
    ring_line = page.locator("#nodeLegend .yearTierNote").count()
    opened.close()
    assert ring_line == (0 if gap == "no works" else 1)  # tiers alone draw no ring
    assert drawn == (0 if gap == "no works" else 1)
    assert (len(kinds), set(kinds)) == (len(graph.nodes), {1})
    assert (terms, "keywordDrop" in filters) == ((["sampling"], True) if gap == "unused parts" else ([], False))
    assert len(filters) == {"unused parts": 4, "no assignments": 3, "no works": 0}[gap]  # only menus with something to choose
    assert chosen == [["question:T1", "Guide"], ["question:T2", "Open"]]
    assert (radial > 0) == (gap != "no works")  # without works nothing links the taxonomy into the map yet
    assert (captions, found) == (["0 Arbeiten"], ["block:A002", "Bausteine (3)"])
    assert ("Unused member" in details, "Methodische Einordnung" in details) == (True, False)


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


def _changed(graph: graph_data.GraphData, change: Callable[[graph_data.WorkFacts], graph_data.WorkFacts]) -> graph_data.GraphData:
    """Return the projection with the facts of every work changed."""
    nodes = (node if node.work is None else dataclasses.replace(node, work=change(node.work)) for node in graph.nodes)
    return dataclasses.replace(graph, nodes=tuple(nodes))


@pytest.mark.parametrize("tiers", [(), ("A",), ("A", "B2", "Long")])
def test_the_legend_and_its_help_name_the_tiers_of_the_project(browser: "Browser", tmp_path: Path, tiers: tuple[str, ...]) -> None:
    opened = _Tab(browser, _write_page(_tiered(tiers), tmp_path / "graph.html"))
    opened.page.click("#nodeLegendHelp")
    text = opened.page.locator("#nodeLegendGuide").inner_text()
    entries = opened.page.evaluate(
        """[...document.querySelectorAll('[data-legend-family=literatureTier] .legendToggle')].map(
          b => ['svg', 'span'].map(part => b.querySelector(part).textContent))"""
    )
    opened.close()
    first, both = "A · Tier A hat einen durchgezogenen violetten Rand", ", B2 · Tier B2 einen gestrichelten korallfarbenen Rand"
    assert [part in text for part in (f"{first}.", f"{first}{both}.")] == [len(tiers) == 1, len(tiers) > 1]
    assert (f"steht das Kürzel im Kreis: {', '.join(tiers)}." in text, "Rand" in text, "«Literaturstufe»" in text) == (bool(tiers),) * 3
    assert entries == [[tier, f"Tier {tier}"] for tier in tiers] + ([["", "Ohne Stufe"]] if len(tiers) == 1 else [])


def test_works_without_a_tier_have_an_entry_of_their_own_in_the_tier_colouring(browser: "Browser", tmp_path: Path) -> None:
    opened = _Tab(browser, _write_page(_tiered(("A",)), tmp_path / "graph.html"))  # the second work has no tier
    page, entry, shown = opened.page, '#nodeLegend [data-legend-node="tier"]', []
    page.click('#nodeLegend [data-legend-group="literatureTier"]')
    for control in (None, entry, entry, '[data-legend-none="node"]', '[data-legend-all="node"]'):
        if control:
            page.click(control)
        shown.append(page.evaluate("[...document.querySelectorAll('#nodes .node[data-kind=paper]')].map(n => n.dataset.id).sort()"))
    label = page.locator(entry).get_attribute("aria-label")
    page.mouse.move(0, 0)  # end the legend preview
    drawn = page.evaluate("id => document.querySelector(`#nodes .node[data-id='${id}'] .nshape`).getAttribute('fill')", shared.KEYS[1])
    opened.close()
    everything = list(shared.KEYS)
    assert (label, shown) == ("Ohne Stufe (1)", [everything, [HUB], everything, [], everything])
    assert drawn == "var(--graph-tier-none-fill)"  # as its entry


# Per work: whether its disc is nearly the map background (largest channel difference), whether its ring stands out from
# it, and the ring's dashes.
_DISCS = """() => {
  const probe = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const rgb = c => { probe.fillStyle = c; probe.fillRect(0, 0, 1, 1); return [...probe.getImageData(0, 0, 1, 1).data].slice(0, 3); };
  const back = rgb(getComputedStyle(document.querySelector('#visual')).backgroundColor);
  const apart = c => Math.max(...rgb(c).map((v, i) => Math.abs(v - back[i])));
  return Object.fromEntries([...document.querySelectorAll('#nodes .node[data-kind=paper]')].map(n => {
    const style = getComputedStyle(n.querySelector('.nshape'));
    return [n.dataset.id, [apart(style.fill) < 30, apart(style.stroke) > 60, style.strokeDasharray]]; })); }"""


@pytest.mark.parametrize("named", [None, "missing.pdf"])  # the second work names no PDF, or one without a file and so without a link
def test_a_work_without_a_pdf_has_an_almost_unfilled_disc_a_legend_entry_and_a_filter(browser: "Browser", tmp_path: Path, named: str | None) -> None:
    second = shared.KEYS[1]  # the fixture files a PDF for the first work only
    graph = _changed(_tiered(("A", "B")), lambda work: dataclasses.replace(work, pdf=work.pdf or named))
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html", unfiled=("missing.pdf",)))
    page, discs = opened.page, []
    for control in ("#themeToggle", "#themeToggle", '[data-legend-group="literatureTier"]', "#themeToggle", '[data-map-layout="radial"]'):
        page.click(control)
        discs.append(page.evaluate(_DISCS))
    note = page.locator("#nodeLegend .noPdfNote").inner_text().split()
    page.click("#availabilityTitle")
    page.click('#availabilityChoices input[value="noPdf"]')
    kept = page.evaluate("[...document.querySelectorAll('#nodes .node[data-kind=paper]')].map(n => n.dataset.id)")
    result = page.locator("#availabilityDrop [data-facet-result]").inner_text()
    opened.close()
    assert discs == [{HUB: [False, True, "none"], second: [True, True, "none"]}] * 5  # both colourings and themes, then the radial view
    assert (note, kept, result) == (["Ohne", "PDF", "blasse", "Füllung"], [second], "1 passende Arbeit")


def _menus(browser: "Browser", graph: graph_data.GraphData, path: Path) -> tuple[list[str], list[str], int]:
    """Return the visible filter menus, the availability choices and the number of legend entries for works without a PDF."""
    opened = _Tab(browser, _write_page(graph, path))
    menus = opened.page.evaluate("[...document.querySelectorAll('.toolbar details.drop')].filter(d => d.checkVisibility()).map(d => d.id)")
    choices = opened.page.evaluate("[...document.querySelectorAll('#availabilityChoices input')].map(i => i.value)")
    notes = opened.page.locator("#nodeLegend .noPdfNote").count()
    opened.close()
    return menus, choices, notes


def test_the_filter_menus_offer_only_what_the_works_of_the_project_have(browser: "Browser", tmp_path: Path) -> None:
    full = _incomplete("unused parts")
    link = (graph_data.LinkView("Link", "https://example.org/x", None),)
    families = dataclasses.replace(full.vocabulary, method_families=(*full.vocabulary.method_families, ("XX", "Unused")))
    full = dataclasses.replace(_changed(full, lambda work: dataclasses.replace(work, code=link, weights=link)), vocabulary=families)
    menus, choices, notes = _menus(browser, full, tmp_path / "full.html")
    assert (menus, choices, notes) == (["tagDrop", "availabilityDrop", "matrixDrop0", "keywordDrop"], ["code", "weights", "noPdf"], 1)
    page = _Tab(browser, tmp_path / "full.html")
    offered = page.page.evaluate("[...document.querySelectorAll('#tags input')].map(i => i.value)")
    page.close()
    assert offered == ["DM"]  # not the family without a work
    project = shared.project()
    works = {key: work.model_copy(update={"matrix": schema.WorkMatrix(cells={"count": None, "mass": None})}) for key, work in project.works.items()}
    bare = graph_data.project_graph(store.Project(project.settings, project.taxonomy, works, project.resources))
    bare = _changed(bare, lambda work: dataclasses.replace(work, pdf="a.pdf"))
    bare = dataclasses.replace(bare, vocabulary=dataclasses.replace(bare.vocabulary, method_families=(("XX", "Unused"),)))
    assert _menus(browser, bare, tmp_path / "bare.html") == ([], [], 0)


# The visible filter menus' titles, the terms of the open one with their counts, and the drawn works.
_TERM_MENUS = """() => ({
  titles: [...document.querySelectorAll('.toolbar details.drop')].filter(d => d.checkVisibility()).map(d => d.querySelector('summary').textContent),
  terms: Object.fromEntries([...document.querySelectorAll('.toolbar details[open] .termChoices label')].map(
    l => [l.querySelector('span').textContent, Number(l.querySelector('small').textContent)])),
  works: [...document.querySelectorAll('#nodes .node[data-kind=paper]')].map(n => n.dataset.id).sort()})"""


def test_a_keyword_group_with_its_own_menu_filters_by_any_of_its_terms_and_every_menu_must_fit(browser: "Browser", tmp_path: Path) -> None:
    region = schema.KeywordGroup(group="<b>Region</b>", terms=["north", "south", "unused"], menu=True)
    sensor = schema.KeywordGroup(group="Sensor", terms=["radar", "lidar"], menu=True)
    empty = schema.KeywordGroup(group="Empty", terms=["nothing"], menu=True)
    topics = schema.KeywordGroup(group="Topics", terms=["cloud", "lidar"])  # lidar stands in two groups, its place is its own menu
    works: dict[str, dict[str, Any]] = {
        "One": {"keywords": ["north", "radar", "cloud"]},
        "Two": {"keywords": ["south", "lidar"]},
        "Three": {"keywords": ["south", "radar"]},
        "Four": {"keywords": ["cloud"]},
    }
    opened = _Tab(browser, _write_page(_network(works, keywords=(topics, region, empty, sensor)), tmp_path / "graph.html"))
    page = opened.page

    def pick(*steps: str) -> dict[str, Any]:
        for step in steps:
            page.click(step)
        state: dict[str, Any] = page.evaluate(_TERM_MENUS)
        return state

    names = ["Verfügbarkeit", "<b>Region</b>", "Sensor", "Schlagwörter"]
    region_menu, sensor_menu = "#termDrop0", "#termDrop1"
    assert pick(f"{region_menu} > summary") == {"titles": names, "terms": {"north": 1, "south": 2}, "works": sorted(works)}
    both = pick(f"{region_menu} label:has-text('north')", f"{region_menu} label:has-text('south')")
    assert (both["titles"][1], both["terms"], both["works"]) == ("<b>Region</b> (2)", {"north": 1, "south": 2}, ["One", "Three", "Two"])
    crossed = pick(f"{sensor_menu} > summary", f"{sensor_menu} label:has-text('radar')")  # opening it closes the first menu
    assert (crossed["terms"], crossed["works"]) == ({"radar": 2, "lidar": 1}, ["One", "Three"])
    assert page.locator(f"{sensor_menu} [data-facet-result]").inner_text() == "2 passende Arbeiten"
    reset = pick(f"{sensor_menu} button", f"{region_menu} > summary", f"{region_menu} label:has-text('north')")
    assert (reset["titles"][1:3], reset["works"], page.locator(f"{sensor_menu} button").is_disabled()) == (
        ["<b>Region</b> (1)", "Sensor"],
        ["Three", "Two"],
        True,
    )
    page.fill("#search", "Two")
    page.press("#search", "Enter")
    chip = pick('#info [data-paper-keyword="lidar"]')  # outside the open menu: it closes
    assert (chip["titles"][1:], chip["terms"], chip["works"]) == (["<b>Region</b> (1)", "Sensor (1)", "Schlagwörter"], {}, ["Two"])
    page.click("#keywordTitle")
    assert page.locator("#keywordChoices label").all_inner_texts() == ["cloud\n0"]
    page.click("#keywordChoices label:has-text('cloud')")  # no work carries both keywords
    cleared = pick("#clearEmptyFacets")
    assert (cleared["titles"], cleared["works"]) == (names, sorted(works))
    assert page.locator(".termDrop b").count() == 0  # a group's name is text
    page.set_viewport_size({"width": 1000, "height": 900})
    page.click("#keywordTitle")  # own menus push it to the right, where its menu would leave the panel
    page.wait_for_function("document.querySelector('#keywordDrop .facetMenu').style.marginLeft !== ''")
    sides = "['#keywordDrop .facetMenu', '#panel'].map(s => document.querySelector(s).getBoundingClientRect().right)"
    menu_side, panel_side = page.evaluate(sides)
    assert menu_side <= panel_side
    page.set_viewport_size({"width": 390, "height": 700})
    page.evaluate("window.scrollTo(0, 100)")
    page.click(f"{sensor_menu} > summary")
    gap = f"document.querySelector('{sensor_menu} .facetMenu').getBoundingClientRect().top"
    title = f"document.querySelector('{sensor_menu} > summary').getBoundingClientRect().bottom"
    assert abs(page.evaluate(f"{gap} - {title}")) < 8  # right below its title on a scrolled phone page too
    opened.close()
    assert "keywordDrop" not in _menus(browser, _network(works, keywords=(region, sensor)), tmp_path / "own.html")[0]


def _paired(resources: tuple[schema.Resource, ...] = ()) -> graph_data.GraphData:
    """Return works that carry the first, the second, both or neither of two entries of every filter menu; the last has a method of its own."""
    sensor = schema.KeywordGroup(group="Sensor", terms=["radar", "lidar"], menu=True)
    keywords = (schema.KeywordGroup(group="Topics", terms=["cloud", "rain"]), sensor)
    held = {"Both": (True, True), "First": (True, False), "Second": (False, True), "Neither": (False, False)}

    def of(title: str, *entries: str) -> tuple[str, ...]:
        return tuple(entry for entry, has in zip(entries, held[title], strict=True) if has)

    works: dict[str, dict[str, Any]] = {}
    for title in held:
        cells = {"count": None, "mass": None} | dict.fromkeys(of(title, "count", "mass"), "B")
        works[title] = {"keywords": [*of(title, "cloud", "rain"), *of(title, "radar", "lidar")], "cells": cells}
    link = (graph_data.LinkView("Link", "https://example.org/x", None),)

    def fill(work: graph_data.WorkFacts) -> graph_data.WorkFacts:
        links = dict.fromkeys(of(work.title, "code", "weights"), link)
        tags = of(work.title, "DM", "GP") or ("ZZ",)
        return dataclasses.replace(work, pdf="a.pdf", method_tags=tags, code=links.get("code", ()), weights=links.get("weights", ()))

    graph = _changed(_network(works, resources, keywords), fill)
    families = (("DM", "Diffusion"), ("GP", "Gaussian process"), ("ZZ", "Other"))
    return dataclasses.replace(graph, vocabulary=dataclasses.replace(graph.vocabulary, method_families=families))


# Of one filter menu: the position of its switch, whether its title counts, the numbers at the given entries, its live result
# without its unit, and the drawn works.
_RULE = """([menu, entries]) => { const drop = document.querySelector(menu), inputs = entries.map(e => drop.querySelector(e)); return {
  rule: drop.querySelector('.ruleSwitch :checked').closest('label').textContent,
  chosen: Number((drop.querySelector('summary').textContent.match(/\\((\\d+)\\)$/) || [0, 0])[1]),
  numbers: inputs.map(i => i.closest('label')).map(l => Number((l.title.match(/· (\\d+) Arbeit/) || l.textContent.match(/(\\d+)\\)?$/))[1])),
  result: parseInt(drop.querySelector('[data-facet-result]').textContent),
  works: [...document.querySelectorAll('#nodes .node[data-kind=paper]')].map(n => n.dataset.id).sort()}; }"""


def test_every_filter_menu_has_one_switch_between_any_and_all_of_its_entries(browser: "Browser", tmp_path: Path) -> None:
    opened = _Tab(browser, _write_page(_paired(), tmp_path / "graph.html"))
    page = opened.page
    menus = {
        "#tagDrop": ('[value="DM"]', '[value="GP"]'),
        "#availabilityDrop": ('[value="code"]', '[value="weights"]'),
        "#matrixDrop0": ('[data-matrix-column="count"][value="B"]', '[data-matrix-column="mass"][value="B"]'),
        "#termDrop0": ('[data-kw="radar"]', '[data-kw="lidar"]'),
        "#keywordDrop": ('[data-kw="cloud"]', '[data-kw="rain"]'),
    }
    everything, either = ["Both", "First", "Neither", "Second"], ["Both", "First", "Second"]
    for menu, entries in menus.items():
        words = ("eine Zeile genügt", "alle Zeilen nötig") if menu == "#matrixDrop0" else ("eine genügt", "alle nötig")
        any_two = {"rule": words[0], "chosen": 2, "numbers": [2, 2], "result": 3, "works": either}
        all_two = {"rule": words[1], "chosen": 2, "numbers": [1, 1], "result": 1, "works": ["Both"]}
        start, other = (all_two, any_two) if menu == "#matrixDrop0" else (any_two, all_two)
        states = []
        for step in ("> summary", entries[0], entries[1], f".ruleSwitch label:has-text('{other['rule']}')", ".facetFoot button"):
            page.click(f"{menu} {step}")
            states.append(page.evaluate(_RULE, [menu, entries]))
        one = {"chosen": 1, "numbers": [2, 1] if start is all_two else [2, 2], "result": 2, "works": ["Both", "First"]}
        nothing = {"chosen": 0, "numbers": [2, 2], "result": 4, "works": everything}
        assert (menu, states) == (menu, [start | nothing, start | one, start, other, other | nothing])  # the reset keeps the switch
    page.click("#tagDrop > summary")  # its switch stands on «alle nötig»
    page.click('#tags [value="DM"]')
    page.click('#tags [value="ZZ"]')
    none = page.evaluate(_RULE, ["#tagDrop", ['[value="GP"]']])
    page.click("#clearEmptyFacets")  # the note stands for the methods alone too
    cleared = page.evaluate(_RULE, ["#tagDrop", ['[value="GP"]']])
    page.click("#tagDrop > summary")
    page.click('#tags [value="GP"]')
    page.focus("#tags .ruleSwitch :checked")
    page.keyboard.press("ArrowLeft")
    keyed = page.evaluate(_RULE, ["#tagDrop", ['[value="DM"]']])
    focused = page.evaluate("document.activeElement.closest('label').textContent")
    page.click("#keywordDrop > summary")
    page.click('#keywordDrop [data-kw="cloud"]')
    crossed = page.evaluate(_RULE, ["#keywordDrop", ['[data-kw="rain"]']])
    opened.close()
    assert (none["works"], none["numbers"], none["chosen"]) == ([], [0], 2)
    assert (cleared["works"], cleared["rule"], cleared["chosen"]) == (everything, "alle nötig", 0)
    assert (keyed["rule"], keyed["numbers"], keyed["works"], focused) == ("eine genügt", [2], ["Both", "Second"], "eine genügt")
    assert (crossed["works"], crossed["numbers"]) == (["Both"], [1])  # between menus every choice must fit


def test_a_resource_stays_with_a_work_that_has_every_required_method(browser: "Browser", tmp_path: Path) -> None:
    data = shared.project().resources["r1"]
    assert data.described_by is not None
    described = data.described_by.model_copy(update={"work": "First"})  # which has the first method alone
    link = schema.ResourceWorkLink(id="l1", work="Both", role="uses", reason="r", locator=shared.locator("verified"))
    shown = data.model_copy(update={"described_by": described, "work_links": [link]})
    opened = _Tab(browser, _write_page(_paired((shown,)), tmp_path / "graph.html"))
    drawn = "[...document.querySelectorAll('#nodes .node')].map(n => n.dataset.id).sort()"
    for step in ("> summary", '[value="DM"]', '[value="GP"]', ".ruleSwitch label:has-text('alle nötig')"):
        opened.page.click(f"#tagDrop {step}")
    nodes = opened.page.evaluate(drawn)
    opened.close()
    assert [node for node in nodes if node in {"Both", "First", "Second", "r1", "resource:r1"}] == [
        "Both",
        next(n for n in nodes if n.endswith("r1")),
    ]


@pytest.mark.parametrize(
    ("missing", "hint"),
    [((), "Suche: Leitfrage, Methode, Arbeit …"), (("question",), "Suche: Methode, Arbeit …"), (("question", "block"), "Suche: Arbeit …")],
)
def test_the_toolbar_names_only_the_kinds_the_project_has(browser: "Browser", tmp_path: Path, missing: tuple[str, ...], hint: str) -> None:
    graph = _network({"One": {}, "Two": {}})
    graph = dataclasses.replace(graph, nodes=tuple(node for node in graph.nodes if node.kind not in missing))
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html"))
    shown = (opened.page.locator("#search").get_attribute("placeholder"), opened.page.locator("#guidePicker").is_visible())
    opened.close()
    assert shown == (hint, "question" not in missing)


@pytest.mark.parametrize("held", [True, False])
def test_the_count_line_and_the_legend_name_resources_only_for_a_project_that_holds_some(browser: "Browser", tmp_path: Path, *, held: bool) -> None:
    project = shared.project()
    graph = graph_data.project_graph(dataclasses.replace(project, resources=project.resources if held else {}))
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html"))
    named = opened.page.evaluate("['#count', '#lineLegend', '#nodeLegend'].map(id => document.querySelector(id).textContent.includes('Ressource'))")
    opened.close()
    assert named == [held] * 3


def test_a_link_the_page_refuses_counts_neither_as_a_choice_nor_in_the_filter(browser: "Browser", tmp_path: Path) -> None:
    urls, second = {HUB: "/etc/weights", shared.KEYS[1]: "https://example.org/w"}, shared.KEYS[1]
    graph = graph_data.project_graph(shared.project())

    def weighted(shown: tuple[str, ...]) -> graph_data.GraphData:
        links = {key: (graph_data.LinkView("W", urls[key], "weights"),) for key in shown}
        nodes = (
            node if node.work is None else dataclasses.replace(node, work=dataclasses.replace(node.work, weights=links.get(node.id, ())))
            for node in graph.nodes
        )
        return dataclasses.replace(graph, nodes=tuple(nodes))

    assert "weights" not in _menus(browser, weighted((HUB,)), tmp_path / "refused.html")[1]
    opened = _Tab(browser, _write_page(weighted((HUB, second)), tmp_path / "graph.html"))
    opened.page.click("#availabilityTitle")
    count = opened.page.locator('#availabilityChoices label:has([value="weights"]) small').inner_text()
    opened.page.click('#availabilityChoices input[value="weights"]')
    kept = opened.page.evaluate("[...document.querySelectorAll('#nodes .node[data-kind=paper]')].map(n => n.dataset.id)")
    opened.close()
    assert (count, kept) == ("1", [second])


def test_search_ranks_a_title_before_every_other_hit_and_enter_opens_it(browser: "Browser", tmp_path: Path) -> None:
    title = "Cloud coverage from radar signals"
    works = {
        title: {"year": 2015},
        "Radar echoes": {"year": 2024, "authors": ["Ann Cloud"]},
        "Signals": {"year": 2025, "keywords": ["cloud", "radar"]},
    }
    changes = {"description": "Recordings: cloud coverage from radar signals", "described_by": None, "work_links": []}
    data = shared.project().resources["r1"].model_copy(update=changes)
    opened = _Tab(browser, _write_page(_network(works, (data,)), tmp_path / "graph.html"))
    page = opened.page
    page.fill("#search", "radar cloud")
    order = page.evaluate("[...document.querySelectorAll('#matches button')].map(b => [b.dataset.find, b.querySelector('small').textContent])")
    page.fill("#search", "Cloud coverage fr")
    page.press("#search", "Enter")
    selected = page.evaluate("S.sel")
    page.fill("#search", "ann 2024")  # a given name and the year
    given = page.evaluate("[...document.querySelectorAll('#matches button')].map(b => b.dataset.find)")
    opened.close()
    assert given == ["Radar echoes"]
    expected = [title, "Radar echoes", "resource:r1", "Signals"]  # the title, then an author, then a description and keywords in the present order
    assert ([find for find, _ in order], selected) == (expected, title)
    assert [caption for find, caption in order if find in works] == ["Cite0 (2015)", "Cite1 (2024)", "Cite2 (2025) · cloud · radar"]


def test_an_implementation_without_an_assignment_opens_its_work(browser: "Browser", tmp_path: Path) -> None:
    opened = _Tab(browser, _write_page(_incomplete("no assignments"), tmp_path / "graph.html"))
    opened.page.fill("#search", "idea")
    kind = opened.page.locator("#matches button").first.get_attribute("data-kind")
    opened.page.press("#search", "Enter")
    selected = opened.page.evaluate("[S.sel, document.querySelectorAll('#nodes .node.active').length]")
    opened.close()
    assert (kind, selected) == ("idea", [HUB, 1])


def test_the_question_menu_shows_each_description_that_differs_from_the_name(browser: "Browser", tmp_path: Path) -> None:
    project = shared.project()
    same = schema.GuidingQuestion(id="T2", name="Open", task="Other", description="Open")
    taxonomy = dataclasses.replace(project.taxonomy, guiding_questions=(*project.taxonomy.guiding_questions, same))
    graph = graph_data.project_graph(store.Project(project.settings, taxonomy, project.works, project.resources))
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html"))
    page = opened.page
    page.click("#guideTrigger")
    entries = page.evaluate(
        "[...document.querySelectorAll('#guideChoices [role=option]')].slice(1).map(o => [...o.children].map(c => c.textContent))"
    )
    page.locator("#guideChoices [role=option]").nth(1).click()
    closed = page.locator("#guideTrigger").inner_text()
    hover = page.evaluate("document.querySelector('#nodes .node[data-id=\"question:T1\"] title').textContent")
    opened.close()
    assert (entries, closed) == ([["Guide", "Guide text"], ["Open"]], "Guide")
    assert "Guide · Guide text" in hover


# The visible rows of the table of the most used works: title, then what the three counts show.
_USED = """() => [...document.querySelectorAll('.usedWorks tbody tr')].map(
  r => [r.querySelector('b').textContent, ...[...r.querySelectorAll('td')].slice(0, 3).map(c => c.textContent)])"""


def test_the_table_of_the_most_used_works_ranks_by_others_and_follows_the_filters(browser: "Browser", tmp_path: Path) -> None:
    works = {
        "Base": {"year": 2010, "authors": ["Bo Lind", "Ada Müller"], "keywords": ["cloud"]},
        "Other": {"year": 2015, "authors": ["Cy Roe"]},
        "Third": {"cluster": "c2", "authors": ["Bea Müller"]},
        "One": {"authors": ["A.-B. Muller"], "keywords": ["cloud"], "relations": [("cites", "Base"), ("uses", "Base"), ("compares", "Other")]},
        "Two": {"authors": ["Di Poe", "Al Müller"], "relations": [("adopts", "Base")]},
        "Three": {"relations": [("cites", "Base"), ("compares", "Base"), ("cites", "Other")]},
        "Four": {"cluster": "c2", "authors": ["", "ADA MULLER"], "relations": [("cites", "Base"), ("extends", "Third")]},
    }
    # Built on, compared, cited; a user with a common author stands apart and does not rank. «A.-B.» may be Ada, Al is not.
    base, other, third = ["Base", "1 + 1 eigene", "1", "0 + 1 eigene"], ["Other", "0", "1", "1"], ["Third", "1", "0", "0"]
    opened = _Tab(browser, _write_page(_network(works), tmp_path / "graph.html"))
    page = opened.page
    assert page.locator(".usedWorks").get_attribute("open") is None
    page.click(".usedWorks > summary")
    sorted_by = "[...document.querySelectorAll('.usedWorks th[aria-sort]')].map(c => [c.textContent, c.getAttribute('aria-sort')])"
    shown, direction = [page.evaluate(_USED)], [page.evaluate(sorted_by)]
    for column in ("cites", "cites", "title", "title", "year"):
        page.click(f'[data-used-sort="{column}"]')
        shown.append(page.evaluate(_USED))
    direction.append(page.evaluate(sorted_by))
    themes = page.evaluate("[...document.querySelectorAll('.usedWorks tbody tr')].map(r => r.lastElementChild.textContent)")
    page.click('.usedWorks [data-val="Other"]')
    selected = page.evaluate("S.sel")
    page.click("#home")
    page.click('.clusterJump:has-text("Other cluster")')
    isolated = page.evaluate(_USED)
    page.click("#home")
    page.click("#keywordTitle")
    page.click('#keywordChoices input[data-kw="cloud"]')
    filtered = page.evaluate(_USED)
    opened.close()
    assert shown == [
        [base, third, other],
        [other, base, third],
        [base, third, other],
        [base, other, third],
        [third, other, base],
        [third, other, base],
    ]
    assert direction == [[["bauen darauf auf", "descending"]], [["Jahr", "descending"]]]
    assert themes == ["Other cluster", "Cluster", "Cluster"]
    assert (selected, isolated, filtered) == ("Other", [third], [["Base", "0 + 1 eigene", "0", "0"]])


def _star() -> graph_data.GraphData:
    """Return a method that 25 works cite and a survey that cites these 25, every work in the second of two tiers."""
    names = [f"W{i}" for i in range(25)]
    works = {"Method": {}, "Survey": {"relations": [("cites", name) for name in names]}}
    works |= {name: {"relations": [("cites", "Method")]} for name in names}
    graph = _changed(_network(works), lambda work: dataclasses.replace(work, tier="B"))
    return dataclasses.replace(graph, vocabulary=dataclasses.replace(graph.vocabulary, tiers=(("A", "First", True), ("B", "Second", False))))


def test_a_long_table_of_the_most_used_works_shows_its_first_rows_until_all_are_asked_for(browser: "Browser", tmp_path: Path) -> None:
    opened = _Tab(browser, _write_page(_star(), tmp_path / "graph.html"))
    page = opened.page
    page.click(".usedWorks > summary")
    rows, more = page.locator(".usedWorks tbody tr"), page.locator(".usedWorks [data-used-all]")
    seen = [(rows.count(), more.text_content(), more.get_attribute("aria-expanded"))]
    first = page.evaluate(_USED)[0]
    for _ in range(2):
        more.click()
        seen.append((rows.count(), more.text_content(), more.get_attribute("aria-expanded")))
    focused = page.evaluate("document.activeElement.hasAttribute('data-used-all')")
    opened.close()
    assert (first, focused) == (["Method", "0", "0", "25"], True)
    assert seen == [(20, "Alle zeigen 26", "false"), (26, "Weniger zeigen 20", "true"), (20, "Alle zeigen 26", "false")]


def test_a_disc_grows_with_the_works_that_use_it_and_the_second_tier_ring_has_whole_dashes_at_every_size(browser: "Browser", tmp_path: Path) -> None:
    opened = _Tab(browser, _write_page(_star(), tmp_path / "graph.html"), width=390)
    radius = "id => Number(document.querySelector(`#nodes .node[data-id='${id}'] .nshape`).getAttribute('r'))"
    radii = [opened.page.evaluate(radius, name) for name in ("Method", "Survey")]
    dashes = """zoom => { cameraTo(zoom, S.cam.x, S.cam.y); paintNetwork(); const scale = svg.getScreenCTM().a;
      return [...document.querySelectorAll('.yearTierRing')].map(c => 2 * Math.PI * c.getAttribute('r') * scale
        / c.getAttribute('stroke-dasharray').split(' ').reduce((sum, part) => sum + Number(part), 0)); }"""
    counts = [{round(count, 3) for count in opened.page.evaluate(dashes, zoom)} for zoom in (0.45, 1, 6)]
    opened.close()
    assert radii == [14, 10]  # the largest disc from 20 incoming relations on, the smallest without one
    assert [min(found) >= 6 and all(n == int(n) for n in found) for found in counts] == [True] * 3
    assert (min(counts[0]), min(counts[2]) > 6) == (6, True)  # the smallest ring needs the minimum


def test_the_whole_network_button_puts_dragged_nodes_back_in_both_maps(browser: "Browser", tmp_path: Path) -> None:
    opened = _Tab(browser, _write_page(graph_data.project_graph(shared.project()), tmp_path / "graph.html"))
    page = opened.page
    disc = f"#nodes .node[data-id='{HUB}'] .nshape"
    place = f"""async () => {{ for (let i = 0; i < 3; i++) await new Promise(done => requestAnimationFrame(done));
      const c = document.querySelector("{disc}"); return ['cx', 'cy'].map(a => Number(c.getAttribute(a))); }}"""
    computed, dragged = {}, {}
    for layout in ("clusters", "radial"):
        page.click(f'[data-map-layout="{layout}"]')
        computed[layout] = page.evaluate(place)
        box = page.locator(disc).bounding_box()
        assert box is not None
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 60, y + 40, steps=3)
        page.mouse.up()
        dragged[layout] = page.evaluate(place)
    page.click("#home")  # in the radial view, for both maps
    back = {"radial": page.evaluate(place)}
    page.click('[data-map-layout="clusters"]')
    back["clusters"] = page.evaluate(place)
    baked = page.evaluate("bakedWires() !== null")
    opened.close()
    assert all(dragged[layout] != computed[layout] for layout in computed)
    assert (back, baked) == (computed, True)  # the build-time routes fit again


def test_an_unused_block_found_by_search_opens_its_neighbourhood(browser: "Browser", tmp_path: Path) -> None:
    opened = _Tab(browser, _write_page(_incomplete("unused parts"), tmp_path / "graph.html"))
    page = opened.page
    page.fill("#search", "unused member")
    page.press("#search", "Enter")
    page.click("#localMode")
    drawn = "[...document.querySelectorAll('#nodes .node')].map(n => n.dataset.id)"
    local = page.evaluate(f"[S.localMode, S.localCompact, {drawn}]")
    page.click("#home")
    after = page.evaluate(drawn)
    opened.close()
    assert local == [True, True, ["block:A002"]]  # nothing links it: the view holds the block alone
    assert "block:A002" not in after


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
    (matrix,) = project.settings.matrices
    settings = project.settings.model_copy(update={"matrices": [matrix.model_copy(update={"codes": codes})]})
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


def _two_matrices() -> graph_data.GraphData:
    """Return four works under two matrices that both know the code T, with another meaning and colour, and a third matrix no work has a cell in."""

    def matrix(label: str, columns: tuple[str, str], codes: dict[str, str], tint: str) -> schema.MatrixSpec:
        coded = [
            schema.MatrixCode(code=code, meaning=text, colour=schema.Colour(light=tint, dark=tint) if code == "T" else None)
            for code, text in codes.items()
        ]
        return schema.MatrixSpec(key=label, label=label, columns=[schema.MatrixColumn(key=key, label=key.title()) for key in columns], codes=coded)

    matrices = [
        matrix("<b>Inputs</b>", ("camera", "radar"), {"T": "Taken in: as input", "R": "Reference"}, "#0b5d8c"),
        matrix("Unused", ("lidar", "sonar"), {"T": "Tuned"}, "#444444"),
        matrix("Tasks", ("detect", "track"), {"T": "Trained", "E": "Tested"}, "#8c3b0b"),
    ]
    project = shared.project()
    first, second = project.works.values()
    scope = schema.Statement(text="Holds at night only", locator=shared.locator())
    works = {
        HUB: first.model_copy(update={"matrix": schema.WorkMatrix(scope=scope, cells={"camera": "T", "detect": "T+E"})}),
        second.key: second.model_copy(update={"matrix": schema.WorkMatrix(cells={"camera": "R", "radar": "T"})}),
        "Third": second.model_copy(update={"key": "Third", "legacy_id": "P3", "matrix": schema.WorkMatrix(cells={"camera": "T", "track": "T"})}),
        "Fourth": second.model_copy(update={"key": "Fourth", "legacy_id": "P4"}),
    }
    settings = project.settings.model_copy(update={"matrices": matrices})
    return graph_data.project_graph(store.Project(settings, project.taxonomy, works, project.resources))


# The visible matrix menus' titles, the open one's code titles, legend and ticked cells, and the drawn works.
_MATRIX_MENUS = """() => ({
  titles: [...document.querySelectorAll('.matrixDrop')].filter(d => d.checkVisibility()).map(d => d.querySelector('summary').textContent),
  codes: [...document.querySelectorAll('.matrixDrop[open] thead th[title]')].map(h => [h.textContent, h.title]),
  legend: document.querySelector('.matrixDrop[open] .evidenceKey')?.textContent,
  ticked: [...document.querySelectorAll('.matrixChoices input:checked')].map(i => i.dataset.matrixColumn + ' ' + i.value),
  works: [...document.querySelectorAll('#nodes .node[data-kind=paper]')].map(n => n.dataset.id).sort()})"""


def test_every_matrix_has_its_own_menu_and_a_code_of_two_matrices_means_in_each_what_it_says(browser: "Browser", tmp_path: Path) -> None:
    graph = _two_matrices()
    opened = _Tab(browser, _write_page(graph, tmp_path / "graph.html"))
    page, second = opened.page, shared.KEYS[1]

    def pick(*steps: str) -> dict[str, Any]:
        for step in steps:
            page.click(step)
        state: dict[str, Any] = page.evaluate(_MATRIX_MENUS)
        return state

    inputs, tasks = "#matrixDrop0", "#matrixDrop2"
    taken = pick(f"{inputs} > summary", f'{inputs} [data-matrix-column="camera"][value="T"]')
    assert taken["titles"] == ["<b>Inputs</b> (1)", "Tasks"]  # a name is text, a matrix without a cell has no menu
    assert taken["codes"] == [["T", "Taken in"], ["R", "Reference"], ["o. B.", "Ohne Bewertung"]]
    assert "Taken in" in taken["legend"]
    assert not any(word in taken["legend"] for word in ("Trained", "T+E"))  # neither code nor combined cell of the other matrix
    assert (taken["ticked"], taken["works"]) == (["camera T"], sorted([HUB, "Third"]))  # not the work whose radar cell is T
    trained = pick(f"{tasks} > summary", f'{tasks} [data-matrix-column="detect"][value="T"]')  # opening it closes the first menu
    assert (trained["titles"], trained["codes"][0], trained["works"]) == (["<b>Inputs</b> (1)", "Tasks (1)"], ["T", "Trained"], [HUB])
    assert "Trained + Tested" in trained["legend"]
    assert page.locator(f"{tasks} [data-facet-result]").inner_text() == "1 passende Arbeit"
    reset = pick(f"{tasks} button")
    assert (reset["titles"], reset["ticked"], reset["works"]) == (["<b>Inputs</b> (1)", "Tasks"], ["camera T"], sorted([HUB, "Third"]))
    nothing = pick(f'{tasks} [data-matrix-column="detect"][value="E"]', f'{tasks} [data-matrix-column="track"][value="T"]')
    assert nothing["works"] == []  # every chosen row must fit
    cleared = pick(f"{tasks} > summary", "#clearEmptyFacets")  # the closed menu uncovers the note
    assert (cleared["titles"], cleared["ticked"], cleared["works"]) == (["<b>Inputs</b>", "Tasks"], [], sorted([HUB, second, "Third", "Fourth"]))
    opened.close()


def test_a_card_shows_one_block_per_matrix_with_a_cell_and_the_scope_once_below_the_last(browser: "Browser", tmp_path: Path) -> None:
    path = _write_page(_two_matrices(), tmp_path / "graph.html", dark=False)
    read = """() => ({
      blocks: [...document.querySelectorAll('#info .matrixCard')].map(
        c => [c.querySelector('.matrixCaption').textContent, !!c.querySelector('.scopeNote')]),
      cells: [...document.querySelectorAll('#info .compactMatrix abbr')].map(a => [a.textContent, a.title, getComputedStyle(a).color]),
      line: document.querySelector('#info .noEvidence')?.textContent})"""
    cards = {}
    for key in (HUB, shared.KEYS[1], "Fourth"):
        opened = _Tab(browser, path, fragment="#paper=" + key)
        cards[key] = opened.page.evaluate(read)
        opened.close()
    hub, second, bare = cards.values()
    assert hub["blocks"] == [["<b>Inputs</b>", False], ["Tasks", True]]
    empty = ["o. B.", "Ohne Bewertung"]
    assert [cell[:2] for cell in hub["cells"]] == [["T", "Taken in"], empty, ["T+E", "Trained + Tested"], empty]
    assert (second["blocks"], second["cells"][1]) == ([["<b>Inputs</b>", False]], ["T", "Taken in", "rgb(11, 93, 140)"])  # its own matrix's colour
    assert (bare["blocks"], bare["line"]) == ([], "<b>Inputs</b> · Ohne Bewertung")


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
    assert panel.locator("[data-check-meaning]").inner_text().startswith("«Geprüft» heisst: Das Zitat steht wörtlich im PDF-Text.")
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
    assert page.title().startswith("</script>")
    assert page.title().endswith(" · Wissensgraph")
    assert (page.locator("h1").inner_text(), page.locator("header > span").inner_text()) == (
        page.title().removesuffix(" · Wissensgraph"),
        "Wissensgraph",
    )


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
  const menu = document.querySelector('#matrixDrop0 .facetMenu').getBoundingClientRect();
  const bar = document.querySelector('#archStageControls').getBoundingClientRect();
  const top = Math.max(menu.top, bar.top), bottom = Math.min(menu.bottom, bar.bottom);
  return bottom > top && !!document.elementFromPoint((menu.left + menu.right) / 2, (top + bottom) / 2).closest('#matrixDrop0'); }"""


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
    tab.click("#matrixDrop0 > summary")
    menu_over_stages = tab.evaluate(_MENU_OVER_STAGES)
    ruled = []
    for step in ('[data-matrix-column="count"][value="B"]', '[data-matrix-column="mass"][value="B"]', '.ruleSwitch [value="any"]'):
        tab.locator("#matrixDrop0").locator(step).click()
        ruled.append(tab.evaluate(_ARCHITECTURE)["works"])
    opened.close()
    assert ruled == [1, 0, 1]  # the selected module's work has a cell in the first row only; the switch rules here too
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
    graph = _changed(_tiered(("A",), "en"), lambda work: dataclasses.replace(work, keywords=("fog",)))  # one work has neither a tier nor a PDF
    graph = dataclasses.replace(graph, vocabulary=dataclasses.replace(graph.vocabulary, keyword_menus=(("Weather", ("fog",)),)))
    path = _write_page(graph, tmp_path / "graph.html")
    opened = _Tab(browser, path, fragment="#paper=" + HUB)
    text = opened.page.evaluate(
        """() => { const body = document.body.cloneNode(true); body.querySelectorAll('script,style').forEach(e => e.remove());
        const attributes = [...document.querySelectorAll('*')].flatMap(e => ['title', 'aria-label', 'placeholder'].map(a => e.getAttribute(a) || ''));
        return [document.title, body.textContent, usedTable(usedWorks()), ...attributes].join('\\n'); }"""
    )
    opened.close()
    assert [word for word in _GERMAN if word in text] == []


def _links(*links: tuple[str, str, str | None]) -> tuple[graph_data.LinkView, ...]:
    return tuple(graph_data.LinkView(label, f"https://example.org/{path}", kind) for label, path, kind in links)


def _linked_page(language: schema.Language, folder: Path) -> Path:
    """Write the fixture page in `language` with links of every kind on the hub's card; its code address stands there three times."""
    graph, nodes = graph_data.project_graph(shared.project(language)), []
    access = _links(("Zenodo", "code", "data"), ("Record", "data", "data"), ("Guide", "guide", "docs"), ("Reading", "list", "list"))
    access += _links(("Slides", "slides", "slides"), ("Blog", "blog", None))
    for node in graph.nodes:
        if node.work is not None and node.id == HUB:
            facts = dataclasses.replace(node.work, code=_links(("GitHub", "code", "code")), weights=_links(("Hub", "w", "weights")), access=access)
            node = dataclasses.replace(node, work=facts)  # noqa: PLW2901 - the hub
        elif node.resource is not None:
            links = _links(("Repository", "code", "code"), ("Manual", "manual", "docs"))
            node = dataclasses.replace(node, resource=dataclasses.replace(node.resource, links=links))  # noqa: PLW2901 - its links
        nodes.append(node)
    return _write_page(dataclasses.replace(graph, nodes=tuple(nodes)), folder / f"{language}.html")


@pytest.mark.parametrize(
    ("language", "words"),
    [("de", ("Gewichte", "Datensatz", "Dokumentation", "Literaturliste")), ("en", ("Weights", "Dataset", "Documentation", "Paper list"))],
)
def test_a_card_names_its_links_by_kind_and_shows_an_address_once(
    browser: "Browser", tmp_path: Path, language: schema.Language, words: tuple[str, ...]
) -> None:
    opened = _Tab(browser, _linked_page(language, tmp_path), fragment="#paper=" + HUB)
    groups = [".primaryAccess", ".associatedResources .accessLinks", ".links:not(.primaryAccess)"]
    read = "groups => groups.map(g => [...document.querySelectorAll('#info .infobox ' + g + ' a')].map(a => [a.textContent, a.title]))"
    primary, resource, further = opened.page.evaluate(read, groups)
    opened.close()
    weights, dataset, docs, papers = words
    assert primary == [["PDF ↗", "PDF"], ["Code ↗", "GitHub"], [f"{weights} ↗", "Hub"]]
    assert resource == [[f"{docs} · Manual ↗", "Manual"]]  # the code's address stands above; two links of this kind take their labels
    named = [[f"{dataset} ↗", "Record"], [f"{docs} · Guide ↗", "Guide"], [f"{papers} ↗", "Reading"]]
    assert further == [*named, ["Slides ↗", "Slides"], ["Blog ↗", "Blog"]]  # another kind and none show the label


def test_links_with_one_name_and_label_are_told_apart_by_their_address(browser: "Browser", tmp_path: Path) -> None:
    graph = graph_data.project_graph(shared.project())
    code = (*_links(("GitHub", "solver", "code"), ("GitHub", "tools", "code")), graph_data.LinkView("Data", "../a/x.csv", "code"))
    code += (graph_data.LinkView("Data", "../../a/x.csv", "code"),)  # another folder than the one before
    graph = _changed(graph, lambda work: dataclasses.replace(work, code=code, weights=(), access=()))
    folder = tmp_path / "project" / "outputs"
    folder.mkdir(parents=True)
    opened = _Tab(browser, _write_page(graph, folder / "graph.html"), fragment="#paper=" + HUB)
    names = opened.page.evaluate("[...document.querySelectorAll('#info .primaryAccess a')].map(a => a.textContent)")
    opened.close()
    assert [name for name in names if name.startswith("Code")] == [
        "Code · GitHub · solver ↗",
        "Code · GitHub · tools ↗",
        "Code · Data · x.csv ↗",
        "Code · Data · x.csv ↗",
    ]
