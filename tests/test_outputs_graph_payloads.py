"""Tests of the payload adapter of the literature-network page and the rules of its module notes.

Responsibilities:
  - One test per rule of the adapter's module notes: node ids, bare texts and the evidence item of every row (with its
    text), the relation tables by role and id without diagnosed self-references, blocks joined by id, the derived date
    keys, author keys and method paths, PDF links through their folder below `pdfs/` (none for a record without its file), matrix keys
    with the words of the language, the codes, legends and labels of each of two matrices,
    the geometry atlas with the sub-theme of a node and its region (both sub-themes of
    a shared node); an item's further
    passages (`supporting`) and a place that is only the page sent empty; words copied per build; the start colouring
    the project chose (`ui.paperColors`); the keyword groups with a menu of their own as an ordered list

Design principles:
  - The fixture is the shared synthetic project (`graph_project`)
  - Small synthetic projects; the geometry is computed for real on them

This module does NOT:
  - Render or open the page (test_outputs_graph_page) or read a real project
"""

import copy
import dataclasses
from collections.abc import Mapping
from typing import Any

import graph_project as shared

from literature_evidence_map.evidence import evidence_quotes as quotes
from literature_evidence_map.outputs import outputs_graph_data as graph_data
from literature_evidence_map.outputs import outputs_graph_layout as graph_layout
from literature_evidence_map.outputs import outputs_graph_payloads as graph_payloads
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store


def _payloads(project: store.Project, pdf_base: str | None = "../pdfs/", pdf_paths: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Return the payloads of the project; without `pdf_paths` every PDF record has its file directly in `pdfs/`."""
    graph = graph_data.project_graph(project)
    if pdf_paths is None:
        pdf_paths = {work.metadata.pdf.name: work.metadata.pdf.name for work in project.works.values() if work.metadata.pdf}
    return graph_payloads.page_payloads(graph, graph_layout.compute_overview(graph), pdf_base=pdf_base, pdf_paths=pdf_paths)


def _work(project: store.Project, key: str, **changes: Any) -> store.Project:  # noqa: ANN401 - record fields
    work = project.works[key].model_copy(update=changes)
    return store.Project(project.settings, project.taxonomy, {**project.works, key: work}, project.resources)


def _items(data: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Return every evidence item of a dataset by its id, `<owner>/<path>`."""
    return {f"{owner}/{item['path']}": item for owner, items in data["evidence"].items() for item in items}


def test_texts_are_bare_and_every_row_names_its_evidence_item_with_its_text() -> None:
    first = shared.KEYS[0]
    note = schema.ApplicationEvidence(id="e1", role="Sampler", description="Reverse diffusion test", locators=[shared.locator("verified")])
    data = _payloads(_work(shared.project(), first, application_evidence=[note]))["dataset"]
    items = _items(data)
    paper = next(row for row in data["papers"] if row["id"] == first)
    assert (paper["title"], paper["bibliographyFound"]) == ("First", False)
    assert [(row["d"], items[row["item"]]["status"]) for row in data["edges"]] == [("cites it", "missing")]  # no quote
    assert {row["t"]: items[row["item"]]["status"] for row in data["additionalPaperRoles"]} == {"compares": "verified", "extends": "verified"}
    rows = [*data["ideas"], *data["inheritance"], *data["componentUses"], *(link for row in data["resources"] for link in row["connections"])]
    assert all(row["item"] in items for row in rows)
    assert all(row["workItem"] in items for row in data["resources"])
    assert items[f"{first}/relations[r2]"]["locators"] == [{"page": 2, "place": "Sec. 1", "quote": "a quote"}]
    assert {key: items[f"{first}/application_evidence[e1]"][key] for key in ("label", "text", "status")} == {
        "label": "Sampler",
        "text": "Reverse diffusion test",
        "status": "verified",
    }


def test_an_item_carries_its_further_passages_and_a_place_that_is_only_the_page_is_sent_empty() -> None:
    first, source = shared.KEYS[0], schema.SourceRef(artifact="pdf", ref="a.pdf")

    def located(page: int, place: str, status: quotes.QuoteStatus = "verified") -> schema.Locator:
        return schema.Locator(page=page, place=place, quote=f"quote on page {page}", status=status, source=source)

    item = shared.project().works[first].implementations[0]
    how = item.how.model_copy(update={"locator": located(2, "page 2"), "supporting": [located(3, "page 3")]})
    assert item.transfer is not None
    transfer = item.transfer.model_copy(update={"supporting": [located(4, "Fig. 2", "needs_review")]})
    project = _work(shared.project(), first, implementations=[item.model_copy(update={"how": how, "transfer": transfer})])
    dataset = _payloads(project)["dataset"]
    entry = _items(dataset)[f"{first}/implementations[B1]"]
    assert [locator["place"] for locator in entry["locators"]] == ["", "Sec. 1"]  # the fallback dropped, an own place kept
    page_word = graph_payloads._WORDS[project.settings.language]["check"]["page"]
    idea = next(idea for idea in dataset["ideas"] if idea["item"] == f"{first}/implementations[B1]")
    assert idea["paperSpot"] == ""  # shown beside a PDF link to its page, so the fallback is not repeated
    builder = graph_payloads._Adapter(graph_data.project_graph(project), "../pdfs/", {})  # beside a link with a fixed empty text
    views = [graph_data.LocatorView(2, place, "q", "verified") for place in ("page 2", "Fig. 2", "")]
    assert [builder.spot(view) for view in views] == [f"{page_word} 2", "Fig. 2", ""]
    assert entry["supporting"] == [  # the passages of how, then of transfer, each with its stored status
        {"page": 3, "place": "", "quote": "quote on page 3", "status": "verified"},
        {"page": 4, "place": "Fig. 2", "quote": "quote on page 4", "status": "needs_review"},
    ]
    assert entry["status"] == "verified"  # a further passage never changes the item's status


def test_the_status_filter_offers_all_and_the_three_statuses_in_the_project_language() -> None:
    check = _payloads(shared.project())["ui"]["check"]
    assert [check[key] for key in ("all", "verified", "unverified", "missing")] == ["alle", "geprüft", "ungeprüft", "fehlt"]
    assert set(check["status"]) == set(check["hint"]) == {"verified", "unverified", "missing"}


def test_the_words_of_a_build_are_its_own() -> None:
    project = shared.project()
    first = _payloads(project)["ui"]["check"]
    expected = copy.deepcopy(first)
    first["status"]["missing"] = first["hint"]["missing"] = "changed"
    assert _payloads(project)["ui"]["check"] == expected


def test_relation_tables_follow_role_and_id() -> None:
    project = shared.project()
    adopted = schema.Relation(id="r5", role="adopts", target=shared.KEYS[1], detail="adopts it", citing=shared.locator())
    project = _work(project, shared.KEYS[0], relations=[*project.works[shared.KEYS[0]].relations, adopted])
    data = _payloads(project)["dataset"]
    assert [row["t"] for row in data["edges"]] == ["cites"]  # r1, the smallest id of the pair
    assert [row["t"] for row in data["additionalPaperRoles"]] == ["compares", "extends"]  # the later relations of the pair, r2 and r3
    assert [row["detail"] for row in data["inheritance"]] == ["adopts it"]
    assert [row["group"] for row in data["componentUses"]] == ["Block"]


def test_a_diagnosed_self_reference_stays_out_of_the_relation_tables() -> None:
    first = shared.KEYS[0]
    project = shared.project()
    loop = schema.Relation(id="r6", role="cites", target=first, detail="cites itself", citing=shared.locator("verified"))
    data = _payloads(_work(project, first, relations=[*project.works[first].relations, loop]))["dataset"]
    assert [row["d"] for row in data["edges"] + data["additionalPaperRoles"] if row["f"] == row["to"]] == []


def test_blocks_of_the_same_name_keep_their_ids() -> None:
    project = shared.project()
    twin = schema.BuildingBlock(id="A999", name="Block", description="Twin")
    taxonomy = dataclasses.replace(project.taxonomy, building_blocks=(*project.taxonomy.building_blocks, twin))
    data = _payloads(store.Project(project.settings, taxonomy, project.works, project.resources))["dataset"]
    assert [(row["block"], row["approach"]) for row in data["comparisons"]["B1"]] == [("block:A001", "Block")]
    assert [(row["block"], row["group"]) for row in data["componentUses"]] == [("block:A001", "Block")]
    assert data["blocks"] == [{"id": "block:A001", "name": "Block"}, {"id": "block:A999", "name": "Block"}]  # also the one no work uses


def test_date_keys_ranks_and_method_paths_are_derived_from_the_projection() -> None:
    project = shared.project()
    project = _work(project, shared.KEYS[0], metadata=project.works[shared.KEYS[0]].metadata.model_copy(update={"publication_date": "2020-03-05"}))
    group = schema.MethodGroup(id="M1", name="Group", description="", guides=["T1"], members=["A001"], children=["M2"])
    child = schema.MethodGroup(id="M2", name="Child", description="", guides=["T1"], members=["A001"])  # reached through M1 only
    project = store.Project(project.settings, dataclasses.replace(project.taxonomy, method_groups=(group, child)), project.works, project.resources)
    data = _payloads(project)["dataset"]
    assert {row["id"]: (row["dateKey"], row["dateRank"]) for row in data["papers"]} == {
        shared.KEYS[0]: (20200305, 1),
        shared.KEYS[1]: (20210000, 0),
    }
    assert data["methodPaths"] == {"question:T1": [["group:M1", "block:A001"], ["group:M1", "group:M2", "block:A001"]]}


def test_pdf_links_are_encoded_below_the_base_with_their_folder_or_absent() -> None:
    project = shared.project()
    metadata = project.works[shared.KEYS[0]].metadata
    project = _work(project, shared.KEYS[0], metadata=metadata.model_copy(update={"pdf": schema.PdfFile(name="a b.pdf"), "doi": "10.1/x"}))
    assert _payloads(project, pdf_paths={"a b.pdf": "01_C/a b.pdf"})["dataset"]["papers"][0]["pdf"] == "../pdfs/01_C/a%20b.pdf"
    assert _payloads(project, pdf_paths={})["dataset"]["papers"][0]["pdf"] == ""  # a record without its file
    data = _payloads(project, pdf_base=None)["dataset"]
    assert data["papers"][0]["pdf"] == ""
    assert data["ideas"][0]["target"] == {"url": "https://doi.org/10.1/x", "kind": "web", "label": "Publikationsseite"}


def test_matrix_keys_contribution_and_words_follow_the_project() -> None:
    project = shared.project("en")
    classification = project.works[shared.KEYS[0]].classification.model_copy(update={"contribution": "procedure"})
    payloads = _payloads(_work(project, shared.KEYS[0], classification=classification))
    paper = payloads["dataset"]["papers"][0]
    assert (paper["matrix"], paper["contribution"]) == ({"count": "B+V", "mass": graph_payloads.EMPTY_CELL}, "Procedure")
    assert payloads["dataset"]["ideas"][0]["target"]["label"] == "PDF"
    ui = payloads["ui"]
    assert (ui["check"]["title"], ui["check"]["notFound"]) == ("Check status", "not found in OpenAlex or Crossref")
    legend = [["B", "Balance"], ["V", "Checked"], ["B+V", "Balance + Checked"], [graph_payloads.EMPTY_CELL, "Not rated"]]
    assert ui["matrices"] == [{"label": "Matrix", "columns": [["count", "Count"], ["mass", "Mass"]], "legend": legend, "codeColours": {}}]


def test_every_matrix_keeps_its_own_codes_and_the_evidence_labels_name_the_matrix_of_the_column() -> None:
    first, project = shared.KEYS[0], shared.project("en")
    tint = schema.Colour(light="#0b5d8c", dark="#8fd3ff")
    codes = [schema.MatrixCode(code="B", meaning="Built", colour=tint), schema.MatrixCode(code="T", meaning="Trained")]
    tasks = schema.MatrixSpec(key="t", label="Tasks", columns=[schema.MatrixColumn(key="track", label="Track")], codes=codes)
    scope = schema.Statement(text="At night", locator=shared.locator())
    project = _work(project, first, matrix=schema.WorkMatrix(scope=scope, cells={"count": "B+V", "track": "B"}))

    def shown(value: store.Project) -> tuple[list[dict[str, Any]], dict[str, str]]:
        payloads = _payloads(value)
        items = payloads["dataset"]["evidence"][first]
        return payloads["ui"]["matrices"], {item["path"]: item["label"] for item in items if item["path"].startswith("matrix.")}

    both = project.settings.model_copy(update={"matrices": [*project.settings.matrices, tasks]})
    (one, other), labels = shown(dataclasses.replace(project, settings=both))
    assert ([code for code, _ in one["legend"]], one["codeColours"]) == (["B", "V", "B+V", graph_payloads.EMPTY_CELL], {})
    assert (other["legend"][0], [code for code, _ in other["legend"]]) == (["B", "Built"], ["B", "T", graph_payloads.EMPTY_CELL])
    assert other["codeColours"] == {"B": tint.model_dump()}
    assert labels == {"matrix.scope": "Scope", "matrix.cells.count": "Matrix · Count", "matrix.cells.track": "Tasks · Track"}
    alone = _work(project, first, matrix=schema.WorkMatrix(scope=scope))
    assert shown(alone)[1] == {"matrix.scope": "Matrix · Scope"}  # the only matrix is named


def test_the_page_starts_in_the_colouring_the_project_chose() -> None:
    project = shared.project()
    assert _payloads(project)["ui"]["paperColors"] == "year"
    tiers = [schema.Tier(key="K1", label="Core", description="d", core=True)]
    settings = project.settings.model_copy(update={"tiers": tiers, "presentation": schema.Presentation(graph_colours="tier")})
    tiered = store.Project(settings, project.taxonomy, project.works, project.resources)
    assert _payloads(tiered)["ui"]["paperColors"] == "tier"


def test_the_menus_of_keyword_groups_are_listed_in_authored_order_beside_the_other_groups() -> None:
    project = shared.project()
    menus = [schema.KeywordGroup(group=name, terms=[term], menu=True) for name, term in (("Region", "north"), ("2020", "radar"))]
    keywords = (menus[0], schema.KeywordGroup(group="Topics", terms=["cloud"]), menus[1])
    taxonomy = dataclasses.replace(project.taxonomy, keywords=keywords)
    data = _payloads(store.Project(project.settings, taxonomy, project.works, project.resources))["dataset"]
    assert (data["keywordGroups"], data["keywordMenus"]) == ({"Topics": ["cloud"]}, [["Region", ["north"]], ["2020", ["radar"]]])


def test_the_atlas_and_paths_are_the_geometry() -> None:
    graph = graph_data.project_graph(shared.project())
    geometry = graph_layout.compute_overview(graph)
    payloads = graph_payloads.page_payloads(graph, geometry, pdf_base=None, pdf_paths={})
    atlas = payloads["atlas"]
    assert atlas["positions"] == {key: [node.x, node.y] for key, node in geometry.nodes.items()}
    assert atlas["labels"] == {
        key: {"lines": list(node.lines), "roles": list(node.roles), "box": list(node.box)}
        for key, node in geometry.nodes.items()
        if node.box is not None
    }
    assert set(payloads["paths"]) == set(geometry.paths)
    assert set(atlas["of"]) == {node.id for node in graph.nodes}
    for region in geometry.regions:
        key = graph_layout.unassigned_key(graph) if region.cluster is None else region.cluster
        group = atlas["groups"][key]
        assert (group["x"], group["y"], group["caption"]["box"]) == (region.x, region.y, list(region.box or ()) or None)
        assert group["outline"] == [list(point) for point in region.outline]


def test_the_atlas_names_the_sub_theme_of_a_node_that_has_one_and_carries_its_region() -> None:
    project = shared.project()
    sub = schema.TopicCluster(key="c1a", label="Guided sampling", short="Guided", parent="c1")
    project = store.Project(
        project.settings,
        dataclasses.replace(project.taxonomy, topic_clusters=(*project.taxonomy.topic_clusters, sub)),
        project.works,
        project.resources,
    )
    classification = project.works[shared.KEYS[0]].classification.model_copy(update={"cluster": "c1a"})
    graph = graph_data.project_graph(_work(project, shared.KEYS[0], classification=classification))
    geometry = graph_layout.compute_overview(graph)
    atlas = graph_payloads.page_payloads(graph, geometry, pdf_base=None, pdf_paths={})["atlas"]
    sub = "Guided sampling"  # the work, and the block and the resource that follow it (the second work has none)
    assert (atlas["sub"], atlas["of"][shared.KEYS[0]]) == ({shared.KEYS[0]: sub, "block:A001": sub, "resource:r1": sub}, "c1")
    (region,) = geometry.subregions
    entry = {"key": "c1a", "label": "Guided sampling", "cluster": "c1", "color": atlas["groups"]["c1"]["color"], "caption": ["Guided sampling"]}
    assert atlas["subregions"] == {"c1a": entry | {"outline": [list(point) for point in region.outline], "anchor": list(region.anchor)}}


def test_the_atlas_names_both_sub_themes_of_a_shared_node() -> None:
    project = shared.project()
    subs = (
        schema.TopicCluster(key="c1a", label="Guided sampling", short="Guided", parent="c1"),
        schema.TopicCluster(key="c1b", label="Surrogates", short="Surr", parent="c1"),
    )
    taxonomy = dataclasses.replace(project.taxonomy, topic_clusters=(*project.taxonomy.topic_clusters, *subs))
    project = store.Project(project.settings, taxonomy, project.works, project.resources)
    classification = project.works[shared.KEYS[0]].classification.model_copy(update={"cluster": "c1a", "also_clusters": ["c1b"]})
    graph = graph_data.project_graph(_work(project, shared.KEYS[0], classification=classification))
    geometry = graph_layout.compute_overview(graph)
    atlas = graph_payloads.page_payloads(graph, geometry, pdf_base=None, pdf_paths={})["atlas"]
    assert atlas["sub"][shared.KEYS[0]] == "Guided sampling · Surrogates"
    assert atlas["sub"]["block:A001"] == "Guided sampling"  # it follows the work's own sub-theme only
    assert sorted(atlas["subregions"]) == ["c1a", "c1b"]  # the sub-theme named only second has its region too
