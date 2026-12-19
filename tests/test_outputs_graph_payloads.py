"""Tests of the payload adapter of the literature-network page against the bridge's payloads and its listed differences.

Responsibilities:
  - Parity: on the bridge's fixture project the adapter equals `outputs_legacy_dataset.project_payloads` up to the closed
    list of differences in the adapter's module notes (`bridge_differences`, also used by the A/B scratch check); the
    comparison normalises only those differences at their field paths and compares complete rows and tables in both
    directions, so a removed or changed value is reported
  - One test per listed difference: node ids, bare texts and the evidence item of every row (with its text), the
    relation tables by role and id without diagnosed self-references, blocks joined by id, the derived date keys and
    method paths, PDF links, matrix keys with the words of the language, the geometry atlas; words copied per build;
    the start colouring the project chose (`ui.paperColors`)

Design principles:
  - The fixture is the bridge's own (`test_outputs_legacy_dataset`), so both sides read the same project
  - Small synthetic projects; the geometry is computed for real on them

This module does NOT:
  - Render or open the page (test_outputs_graph_page) or read the real projects (the A/B scratch check)
"""

import copy
import dataclasses
import itertools
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote

import pytest
import test_outputs_legacy_dataset as legacy

from llm_literature_mapping.outputs import outputs_graph_data as graph_data
from llm_literature_mapping.outputs import outputs_graph_layout as graph_layout
from llm_literature_mapping.outputs import outputs_graph_payloads as graph_payloads
from llm_literature_mapping.outputs import outputs_legacy_dataset as dataset
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

_MARKERS = re.compile(r" \[(?:ungeprüft|unverified|nicht in OpenAlex oder Crossref gefunden|not found in OpenAlex or Crossref)\]")
_ABSENT = "<absent>"
_RELATION_TABLES = ("edges", "additionalPaperRoles", "inheritance", "componentUses")
_BY_ID = ("papers", "ideas", "guides", "methodGroups", "resources")
# Per table, the fields of the listed differences (module notes of the adapter, by number), compared on neither side.
_LISTED: Mapping[str, frozenset[str]] = {
    "papers": frozenset({"bibliographyFound", "contribution", "dateKey", "dateRank", "tableSlide", "code", "weights"}),  # 2, 4, 8
    "ideas": frozenset(
        {"item", "kind", "family", "subfamily", "modelFamily", "variant", "additionalFamilies", "specificQuestion", "transfer", "task", "physics"}
        | {"transferPhysics"}
    ),  # 2, 8
    "guides": frozenset({"groups"}),  # 4
    "methodGroups": frozenset({"guides", "members", "children"}),  # 8
    "resources": frozenset({"workItem", "connections"}),  # 2; the connections are compared by relation id (5)
    "paperLabels": frozenset({"use", "setup", "hardware", "release", "role", "takeaway", "deckUse", "detailSlide"}),  # 8
    "comparisons": frozenset({"block"}),  # 1
}
_UNCOMPARED = frozenset(  # tables one side does not write (2, 4, 8); `methodPaths` has its own test
    {"physics", "methodBranches", "drumEvidence", "appendedApproaches", "publicationAccess", "methodPaths", "evidence"}
)
# Per relation table, the fields both sides write, and the fields one side adds (differences 1, 2 and 5).
_ROW_FIELDS: Mapping[str, frozenset[str]] = {
    "edges": frozenset({"f", "to", "t", "pg", "d", "citingAnchor", "sourceAnchor"}),
    "additionalPaperRoles": frozenset({"f", "to", "t", "pg", "d", "citingAnchor", "sourceAnchor"}),
    "inheritance": frozenset({"citing", "cited", "toIdea", "fromIdea", "page", "detail", "citingLabel", "sourcePage", "sourceLabel"}),
    "componentUses": frozenset({"paper", "group", "pg", "label", "how"}),
}
_ROW_EXTRA: Mapping[str, frozenset[str]] = {
    "edges": frozenset({"item", "idx"}),
    "additionalPaperRoles": frozenset({"item"}),
    "inheritance": frozenset({"item", "fromLabel", "toLabel"}),
    "componentUses": frozenset({"item", "block"}),
}


def legacy_ids(project: store.Project) -> dict[str, str]:
    """Return the node id of every legacy id of the project (difference 1)."""
    ids = {work.legacy_id: key for key, work in project.works.items() if work.legacy_id}
    ids |= {(item.legacy_id or key): graph_data.node_id("resource", key) for key, item in project.resources.items()}
    taxonomy = project.taxonomy
    for kind, items in (("question", taxonomy.guiding_questions), ("group", taxonomy.method_groups), ("block", taxonomy.building_blocks)):
        ids |= {item.id: graph_data.node_id(kind, item.id) for item in items}  # type: ignore[arg-type]
    return ids


def _translate(value: Any, ids: Mapping[str, str]) -> Any:  # noqa: ANN401 - any JSON value
    """Return the bridge value with node ids and without D2 markers (differences 1 and 2)."""
    if isinstance(value, dict):
        return {ids.get(key, key): _translate(item, ids) for key, item in value.items()}
    if isinstance(value, list):
        return [_translate(item, ids) for item in value]
    if isinstance(value, str):
        return ids.get(value, _MARKERS.sub("", value))
    return value


def _adapter_side(project: store.Project, data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy of the adapter's dataset with the PDF names decoded where it encodes them (difference 7)."""
    data = copy.deepcopy(dict(data))
    own = {item.legacy_id for work in project.works.values() for item in work.implementations if item.target is not None}
    for row in data.get("papers", []):
        if "pdf" in row:
            row["pdf"] = unquote(row["pdf"])
    for row in data.get("ideas", []):
        target = row.get("target") or {}
        if row.get("id") not in own and target.get("kind") == "pdf" and "url" in target:
            target["url"] = unquote(target["url"])
    return data


def _bridge_side(project: store.Project, old: dataset.PagePayloads, columns: Mapping[str, str]) -> dict[str, Any]:
    """Return the bridge's dataset normalised at the field paths of the listed differences.

    Ids and bare texts (1, 2), the words of a derived target in the project language (2), the matrix keys (3), the
    relation id of a resource connection (2, 5), the sources of the record (6) and its resource kind (9).
    """
    was = _translate(dict(old.dataset), legacy_ids(project))
    words = graph_payloads._WORDS[project.settings.language]["target"]
    labels = {dataset.PDF_LABEL: words["pdf"], dataset.WEB_LABEL: words["web"]}
    own = {item.legacy_id for work in project.works.values() for item in work.implementations if item.target is not None}
    for row in was["papers"]:
        row["conservation"] = {columns[key]: code for key, code in row["conservation"].items()}
    for row in was["ideas"]:
        if row["id"] not in own:
            row["target"]["label"] = labels.get(row["target"]["label"], row["target"]["label"])
    for row, resource in zip(was["resources"], project.resources.values(), strict=True):
        row["kind"] = "industrial" if row["kind"] == "industry" else row["kind"]
        row.pop("source", None)
        row.update({"source": resource.origin_url} if resource.origin_url else {})
        for item, link in zip(row["connections"], resource.work_links, strict=True):
            item.pop("source", None)
            item.update({"source": link.origin_url} if link.origin_url else {})
            item["item"] = f"{graph_data.node_id('resource', resource.key)}/work_links[{link.id}]"
    return was


def _compare(problems: list[str], name: str, mine: Any, theirs: Any, listed: frozenset[str] = frozenset()) -> None:  # noqa: ANN401 - JSON values
    """Report every field of two rows that differs, in both directions, except the listed ones; other values must be equal."""
    if isinstance(mine, dict) and isinstance(theirs, dict):
        pairs = {key: (mine.get(key, _ABSENT), theirs.get(key, _ABSENT)) for key in sorted((set(mine) | set(theirs)) - listed)}
        problems.extend(f"{name}.{key}: {a!r} != {b!r}" for key, (a, b) in pairs.items() if a != b)
    elif mine != theirs:
        problems.append(f"{name}: {mine!r} != {theirs!r}")


def _keyed(problems: list[str], name: str, mine: Mapping[str, Any], theirs: Mapping[str, Any], listed: frozenset[str] = frozenset()) -> None:
    """Compare two tables by key in both directions, each row with `_compare`."""
    for key in sorted(set(mine) | set(theirs), key=str):
        if key not in mine or key not in theirs:
            problems.append(f"{name}[{key}]: only in the {'bridge' if key in theirs else 'adapter'}")
        else:
            _compare(problems, f"{name}[{key}]", mine[key], theirs[key], listed)


def _common(table: str, row: Mapping[str, Any]) -> dict[str, Any]:
    """Return a relation row in the one form of the four tables (difference 5): its ends, role, text and both anchors."""
    if table in ("edges", "additionalPaperRoles"):
        source = row.get("sourceAnchor") or {"pg": None, "label": ""}
        common = {"citing": row.get("to"), "cited": row.get("f"), "role": row.get("t"), "detail": row.get("d"), "page": row.get("pg")}
        return common | {"anchor": row.get("citingAnchor"), "source": source}
    if table == "inheritance":
        return {
            "citing": row.get("citing"),
            "cited": row.get("cited"),
            "detail": row.get("detail"),
            "page": row.get("page"),
            "anchor": {"pg": row.get("page"), "label": row.get("citingLabel")},
            "source": {"pg": row.get("sourcePage"), "label": row.get("sourceLabel")},
        }
    anchor = {"pg": row.get("pg"), "label": row.get("label")}
    return {"citing": row.get("paper"), "name": row.get("group"), "detail": row.get("how"), "page": row.get("pg"), "anchor": anchor}


def _relations(project: store.Project, mine: Mapping[str, Any], was: Mapping[str, Any], problems: list[str]) -> None:
    """Compare the relation tables per relation (difference 5): a row's table may differ, its content may not."""
    adapter: dict[str, Any] = {}
    for table in _RELATION_TABLES:
        for row in mine.get(table, []):
            role = {"inheritance": {"role": "adopts"}, "componentUses": {"role": "uses_block", "cited": row.get("block")}}.get(table, {})
            adapter[str(row.get("item"))] = _common(table, row) | role
            if extra := sorted(set(row) - _ROW_FIELDS[table] - _ROW_EXTRA[table]):
                problems.append(f"{table}: adapter fields {extra}")
    bridge: dict[str, Any] = {}
    ideas = {row["id"]: row["paperId"] for row in was["ideas"]}
    for kind, pairs in dataset.legacy_relations(project).items():
        table = dataset.RELATION_TABLES[kind]
        for (work, relation), row in zip(pairs, was[table], strict=True):
            if relation.role != "uses_block" and relation.target == work.key:
                continue  # a self-reference the projection diagnoses has no row (difference 5)
            common = _common(table, row) | ({"role": relation.role} if table in ("inheritance", "componentUses") else {})
            if table == "inheritance":
                common |= {"citing": row.get("citing") or ideas[row["toIdea"]], "cited": row.get("cited") or ideas[row["fromIdea"]]}
            if table == "componentUses":
                common["cited"] = graph_data.node_id("block", relation.target)
            bridge[f"{work.key}/relations[{relation.id}]"] = common
            if extra := sorted(set(row) - _ROW_FIELDS[table] - _ROW_EXTRA[table]):
                problems.append(f"{table}: bridge fields {extra}")
    _keyed(problems, "relation", adapter, bridge)


def bridge_differences(project: store.Project, new: Mapping[str, Any], old: dataset.PagePayloads, columns: Mapping[str, str]) -> list[str]:
    """Return every difference of the adapter's payloads from the bridge's that the module notes do not list.

    Both sides are normalised at the field paths of the listed differences only, then every table is compared row by row
    and field by field in both directions, the relation tables per relation. `columns` is the migration's map of page
    conservation key to matrix column (difference 3).
    """
    problems: list[str] = []
    mine, was = _adapter_side(project, new["dataset"]), _bridge_side(project, old, columns)
    for table in sorted((set(mine) | set(was)) - _UNCOMPARED - set(_RELATION_TABLES)):
        listed = _LISTED.get(table, frozenset())
        if table not in mine or table not in was:
            problems.append(f"{table}: only in the {'bridge' if table in was else 'adapter'}")
        elif table in _BY_ID:
            _keyed(problems, table, {row.get("id"): row for row in mine[table]}, {row["id"]: row for row in was[table]}, listed)
        elif table == "comparisons":
            for key in sorted(set(mine[table]) | set(was[table])):
                rows = [sorted(side.get(key, []), key=lambda row: (row.get("task"), row.get("approach"))) for side in (mine[table], was[table])]
                for index, (a, b) in enumerate(itertools.zip_longest(*rows, fillvalue={})):
                    _compare(problems, f"comparisons[{key}][{index}]", a, b, listed)
        elif table == "componentHierarchy":
            _compare(problems, table, sorted(map(repr, mine[table])), sorted(map(repr, was[table])))
        else:
            _keyed(problems, table, mine[table], was[table], listed)
    for row in mine.get("resources", []):
        before = next((item for item in was["resources"] if item["id"] == row.get("id")), {})
        mine_links, was_links = ({link.get("item"): link for link in side.get("connections", [])} for side in (row, before))
        _keyed(problems, f"resources[{row.get('id')}].connections", mine_links, was_links)
    _relations(project, mine, was, problems)
    ids = legacy_ids(project)
    _compare(problems, "webAccess", new["webAccess"], _translate(dict(old.web_access), ids))
    _compare(problems, "legend", new["ui"]["legend"], [*map(list, old.legend.items()), [graph_payloads.EMPTY_CELL, new["ui"]["legend"][-1][1]]])
    atlas = _translate(dict(old.cluster_atlas), ids)
    for name in ("of", "also"):
        works = {key: value for key, value in new["atlas"][name].items() if key in project.works}
        _compare(problems, f"atlas.{name}", works, {key: value for key, value in atlas[name].items() if key in project.works})
    fields = ("key", "label", "short")
    for key, group in new["atlas"]["groups"].items():  # one entry per region; sizes follow the projection's placement (4)
        if (before := atlas["groups"].get(key)) is not None:
            _compare(problems, f"atlas.groups[{key}]", {name: group.get(name) for name in fields}, {name: before[name] for name in fields})
    return problems


def _payloads(project: store.Project, pdf_base: str | None = "../pdfs/") -> dict[str, Any]:
    graph = graph_data.project_graph(project)
    return graph_payloads.page_payloads(graph, graph_layout.compute_overview(graph), pdf_base=pdf_base)


def _work(project: store.Project, key: str, **changes: Any) -> store.Project:  # noqa: ANN401 - record fields
    work = project.works[key].model_copy(update=changes)
    return store.Project(project.settings, project.taxonomy, {**project.works, key: work}, project.resources)


def _items(data: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Return every evidence item of a dataset by its id, `<owner>/<path>`."""
    return {f"{owner}/{item['path']}": item for owner, items in data["evidence"].items() for item in items}


def test_payloads_equal_the_bridge_up_to_the_listed_differences() -> None:
    project = legacy._project()
    assert bridge_differences(project, _payloads(project), legacy._project_payloads(project), legacy._COLUMNS) == []


@pytest.mark.parametrize("change", ["title", "resources", "role", "anchor"])
def test_the_comparison_reports_every_unlisted_change(change: str) -> None:
    project = legacy._project()
    new = _payloads(project)
    data = new["dataset"]
    if change == "title":
        del data["papers"][0]["title"]
    elif change == "resources":
        data["resources"] = []
    elif change == "role":
        data["edges"][0]["t"] = "extends"
    else:
        del data["edges"][0]["citingAnchor"]
    assert bridge_differences(project, new, legacy._project_payloads(project), legacy._COLUMNS) != []


def test_texts_are_bare_and_every_row_names_its_evidence_item_with_its_text() -> None:
    first = legacy._KEYS[0]
    note = schema.ApplicationEvidence(id="e1", role="Drum", description="Rotating drum test", locators=[legacy._locator("verified")])
    data = _payloads(_work(legacy._project(), first, application_evidence=[note]))["dataset"]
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
        "label": "Drum",
        "text": "Rotating drum test",
        "status": "verified",
    }


def test_the_status_filter_offers_all_and_the_three_statuses_in_the_project_language() -> None:
    check = _payloads(legacy._project())["ui"]["check"]
    assert [check[key] for key in ("all", "verified", "unverified", "missing")] == ["alle", "geprüft", "ungeprüft", "fehlt"]
    assert set(check["status"]) == set(check["hint"]) == {"verified", "unverified", "missing"}


def test_the_words_of_a_build_are_its_own() -> None:
    project = legacy._project()
    first = _payloads(project)["ui"]["check"]
    expected = copy.deepcopy(first)
    first["status"]["missing"] = first["hint"]["missing"] = "changed"
    assert _payloads(project)["ui"]["check"] == expected


def test_relation_tables_follow_role_and_id_not_the_legacy_position() -> None:
    project = legacy._project()
    adopted = schema.Relation(id="r5", role="adopts", target=legacy._KEYS[1], detail="adopts it", citing=legacy._locator())
    project = _work(project, legacy._KEYS[0], relations=[*project.works[legacy._KEYS[0]].relations, adopted])
    data = _payloads(project)["dataset"]
    assert [row["t"] for row in data["edges"]] == ["cites"]  # r1, the smallest id of the pair
    assert [row["t"] for row in data["additionalPaperRoles"]] == ["compares", "extends"]  # r3's legacy kind is not read
    assert [row["detail"] for row in data["inheritance"]] == ["adopts it"]
    assert [row["group"] for row in data["componentUses"]] == ["Block"]


def test_a_diagnosed_self_reference_stays_out_of_the_relation_tables() -> None:
    first = legacy._KEYS[0]
    project = legacy._project()
    loop = schema.Relation(id="r6", role="cites", target=first, detail="cites itself", citing=legacy._locator("verified"))
    data = _payloads(_work(project, first, relations=[*project.works[first].relations, loop]))["dataset"]
    assert [row["d"] for row in data["edges"] + data["additionalPaperRoles"] if row["f"] == row["to"]] == []


def test_blocks_of_the_same_name_keep_their_ids() -> None:
    project = legacy._project()
    twin = schema.BuildingBlock(id="A999", name="Block", description="Twin", appended=False)
    taxonomy = dataclasses.replace(project.taxonomy, building_blocks=(*project.taxonomy.building_blocks, twin))
    data = _payloads(store.Project(project.settings, taxonomy, project.works, project.resources))["dataset"]
    assert [(row["block"], row["approach"]) for row in data["comparisons"]["B1"]] == [("block:A001", "Block")]
    assert [(row["block"], row["group"]) for row in data["componentUses"]] == [("block:A001", "Block")]


def test_sidecar_values_are_derived_from_the_projection() -> None:
    project = legacy._project()
    project = _work(project, legacy._KEYS[0], metadata=project.works[legacy._KEYS[0]].metadata.model_copy(update={"publication_date": "2020-03-05"}))
    group = schema.MethodGroup(id="M1", name="Group", description="", guides=["T1"], members=["A001"], children=["M2"])
    child = schema.MethodGroup(id="M2", name="Child", description="", guides=["T1"], members=["A001"])  # reached through M1 only
    project = store.Project(project.settings, dataclasses.replace(project.taxonomy, method_groups=(group, child)), project.works, project.resources)
    data = _payloads(project)["dataset"]
    assert {row["id"]: (row["dateKey"], row["dateRank"]) for row in data["papers"]} == {
        legacy._KEYS[0]: (20200305, 1),
        legacy._KEYS[1]: (20210000, 0),
    }
    assert data["methodPaths"] == {"question:T1": [["group:M1", "block:A001"], ["group:M1", "group:M2", "block:A001"]]}


def test_pdf_links_are_encoded_below_the_base_or_absent() -> None:
    project = legacy._project()
    metadata = project.works[legacy._KEYS[0]].metadata
    project = _work(project, legacy._KEYS[0], metadata=metadata.model_copy(update={"pdf": schema.PdfFile(name="a b.pdf"), "doi": "10.1/x"}))
    assert _payloads(project)["dataset"]["papers"][0]["pdf"] == "../pdfs/a%20b.pdf"
    data = _payloads(project, pdf_base=None)["dataset"]
    assert data["papers"][0]["pdf"] == ""
    assert data["ideas"][0]["target"] == {"url": "https://doi.org/10.1/x", "kind": "web", "label": "Publikationsseite"}


def test_matrix_keys_contribution_and_words_follow_the_project() -> None:
    project = legacy._project("en")
    classification = project.works[legacy._KEYS[0]].classification.model_copy(update={"contribution": "procedure"})
    payloads = _payloads(_work(project, legacy._KEYS[0], classification=classification))
    paper = payloads["dataset"]["papers"][0]
    assert (paper["conservation"], paper["contribution"]) == ({"count": "B+V", "mass": graph_payloads.EMPTY_CELL}, "Procedure")
    assert payloads["dataset"]["ideas"][0]["target"]["label"] == "Original PDF"
    ui = payloads["ui"]
    assert ui["legend"][-1] == [graph_payloads.EMPTY_CELL, "Not rated"]
    assert (ui["check"]["title"], ui["check"]["notFound"], ui["matrixColumns"]) == (
        "Check status",
        "not found in OpenAlex or Crossref",
        [["count", "Count"], ["mass", "Mass"]],
    )


def test_the_page_starts_in_the_colouring_the_project_chose() -> None:
    project = legacy._project()
    assert _payloads(project)["ui"]["paperColors"] == "year"
    tiers = [schema.Tier(key="K1", label="Core", description="d", core=True)]
    settings = project.settings.model_copy(update={"tiers": tiers, "presentation": schema.Presentation(graph_colours="tier")})
    tiered = store.Project(settings, project.taxonomy, project.works, project.resources)
    assert _payloads(tiered)["ui"]["paperColors"] == "tier"


def test_the_atlas_and_paths_are_the_geometry() -> None:
    graph = graph_data.project_graph(legacy._project())
    geometry = graph_layout.compute_overview(graph)
    payloads = graph_payloads.page_payloads(graph, geometry, pdf_base=None)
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
        assert (atlas["groups"][key]["x"], atlas["groups"][key]["caption"]["box"]) == (region.x, list(region.box or ()) or None)
