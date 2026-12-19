"""Tests of the projection of a project onto the graph and details model of the literature-network page.

Responsibilities:
  - Check the statuses on one fixture project: a current, a stale and an absent classification check, an item without
    PDF binding despite a verified locator and a check, a product setup checked against the PDF it cites, the four
    bibliography items of a current bibliography verified by agent (with its byline) and of a missing one, a missing quote
  - Check the structure on the same project: a new isolated work without cluster or relations, parallel and reversed
    relations kept apart, identical memberships sharing one edge, repeated hierarchy rows and assignments with their own
    ids on that edge, a self-reference and an invalid target in the diagnostics, the placement of taxonomy and resource
    nodes, empty clusters, an authored cluster key beside the Unassigned region and the chronology
  - Check that a tie of summed incidences falls to the taxonomy order whatever the rounding of partial sums
  - Check that shuffled unordered inputs give byte-identical JSON and that node ids round-trip

Design principles:
  - Records are built in memory as a `project_store.Project`, so an invalid target the loader refuses can be projected;
    the bindings are given directly

This module does NOT:
  - Read PDFs or the page-text cache (test_outputs_checks owns the bindings) or test layout and rendering
"""

import dataclasses
from typing import Any

import pytest

from llm_literature_mapping.outputs import outputs_graph_data as graph_data
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_keys as keys
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

ALPHA, BETA, GAMMA, DELTA = "2020_Alpha_Net", "2021_Beta_Model", "2022_Gamma_Case", "nd_Delta_Isolated"
GHOST = "2099_Ghost_Work"
BINDINGS = {
    ALPHA: schema.EvidenceBinding(pdf_sha256="a" * 64, pages_sha256="b" * 64, extractor="x"),
    BETA: schema.EvidenceBinding(pdf_sha256="c" * 64, pages_sha256="d" * 64, extractor="x"),
}  # Gamma declares a PDF without binding
_GAMMA_BINDING = schema.EvidenceBinding(pdf_sha256="e" * 64, pages_sha256="f" * 64, extractor="x")


def _locator(pdf: str, *, quote: bool = True) -> dict[str, Any]:
    if not quote:
        return {"status": "unverified", "source": {"artifact": "openalex", "ref": "W1"}}
    return {"page": 1, "place": "Sec. 1", "quote": "a quote", "status": "verified", "source": {"artifact": "pdf", "ref": pdf}}


def _relation(number: int, role: str, target: str, *, quote: bool = True) -> dict[str, Any]:
    return {"id": f"r{number}", "role": role, "target": target, "detail": f"detail {number}", "citing": _locator("x.pdf", quote=quote)}


def _checked[R: (schema.Work, schema.Resource)](record: R, binding: schema.EvidenceBinding | schema.ImageBinding, *paths: str) -> R:
    found = [
        schema.Check(
            field=path, outcome="confirmed", digest=checks.item_digest(record, path, binding), evidence=binding, worker="w", checker="c", run="r"
        )
        for path in paths
    ]
    return record.model_copy(update={"checks": [*record.checks, *found]})


def _work(key: str, year: int | None, cluster: str | None, **fields: object) -> schema.Work:
    metadata = {"title": key, "citation_label": key, "year": year, "pdf": {"name": f"{key}.pdf", "sha256": "0" * 64}}
    data = {
        "key": key,
        "legacy_id": f"P-{key}",
        "metadata": metadata,
        "classification": {"core": False, "cluster": cluster},
        "display": {"title": key},
    }
    return schema.Work.model_validate(data | fields)


def _alpha() -> schema.Work:
    pdf = f"{ALPHA}.pdf"
    byline = {"page": 1, "place": "Byline", "quote": "A. Alpha", "status": "unverified", "source": {"artifact": "pdf", "ref": pdf}}
    bibliography = {"version": "other", "names": [{"family": "Alpha", "given": "Ann"}], "byline": byline}
    metadata = {"title": "Alpha", "citation_label": keys.citation_label(["Alpha"], 2020), "authors": ["Ann Alpha"], "year": 2020}
    metadata |= {"publication_date": "2020-05-01", "pdf": {"name": pdf, "sha256": "a" * 64}, "bibliography": bibliography}
    implementation = {
        "name": "n",
        "question": "q",
        "task": "t",
        "how": {"text": "how", "locator": _locator(pdf)},
        "assignments": [{"block": "K1", "task": "t"}],
    }
    relations = [_relation(1, "cites", BETA), _relation(2, "cites", BETA), _relation(3, "extends", ALPHA), _relation(4, "cites", GHOST)]
    work = _work(ALPHA, 2020, "c1", metadata=metadata, relations=relations)
    work = work.model_copy(
        update={"implementations": [schema.Implementation.model_validate(implementation | {"legacy_id": name}) for name in ("B1", "B2")]}
    )
    image = schema.ImageBinding(pdf_sha256="a" * 64, pages=[1], images_sha256="9" * 64, render="r")
    work = _checked(work, image, *sorted(schema.BIBLIOGRAPHIC_PATHS))
    return _checked(work, BINDINGS[ALPHA], "classification", "relations[r1]")


def _project(*, shuffled: bool = False) -> store.Project:
    beta = _checked(_work(BETA, 2021, "c2", relations=[_relation(1, "uses", ALPHA, quote=False)]), BINDINGS[BETA], "classification")
    beta = beta.model_copy(update={"classification": schema.Classification(core=True, cluster="c2")})  # its check goes stale
    claims = {"result": {"text": "result", "locator": _locator(f"{GAMMA}.pdf")}}
    gamma = _checked(_work(GAMMA, 2022, "c2", claims=claims), _GAMMA_BINDING, "classification", "claims.result")
    delta = schema.Work.model_validate(
        {
            "key": DELTA,
            "legacy_id": "new",
            "metadata": {"title": "D", "citation_label": "D"},
            "classification": {"core": False},
            "display": {"title": "D"},
        }
    )
    link = {"id": "l1", "work": ALPHA, "role": "uses", "reason": "uses", "locator": _locator(f"{ALPHA}.pdf")}
    setup = {"text": "rig", "locator": _locator(f"{ALPHA}.pdf")}
    product = {"category": "c", "configuration": "c", "model": "m", "price": {"text": "1"}, "setup": setup}
    data = {"key": "demo-set", "kind": "dataset", "name": "Demo", "description": "d", "work_links": [link], "product": product}
    resource = _checked(schema.Resource.model_validate(data), BINDINGS[ALPHA], "product.setup")  # the setup cites Alpha's PDF
    weights = schema.EdgeTypeWeights(cites=1, compares=2, uses=2, extends=3, hierarchy=3, block=2, describes=2, refers=1)
    settings = schema.ProjectSettings(schema_version=2, name="t", title="T", language="de", search_allowed=False, edge_type_weights=weights)
    clusters = tuple(schema.TopicCluster(key=key, label=key.upper(), short=key) for key in ("c1", "c2", "c3"))
    questions = (schema.GuidingQuestion(id="Q1", name="Q", task="t", description="d"),)
    groups = (schema.MethodGroup(id="G1", name="G", description="d", guides=["Q1"], members=["K1"]),)
    blocks = (
        schema.BuildingBlock(
            id="K1", name="K1", description="d", appended=False, hierarchy=[schema.HierarchyChild(child="K2", detail="d", evidence=["B1"])]
        ),
        schema.BuildingBlock(id="K2", name="K2", description="d", appended=False),
    )
    works = [_alpha(), beta, gamma, delta]
    if shuffled:  # a fixed permutation of the works and their relations, records unchanged
        works = [work.model_copy(update={"relations": work.relations[::-1]}) for work in (works[2], works[0], works[3], works[1])]
    taxonomy = store.Taxonomy(questions, clusters, groups, blocks, (), (), ())
    return store.Project(settings, taxonomy, {work.key: work for work in works}, {resource.key: resource})


@pytest.fixture(scope="module")
def graph() -> graph_data.GraphData:
    return graph_data.project_graph(_project(), BINDINGS)


def _status(graph: graph_data.GraphData, kind: str, ident: str) -> str:
    if kind == "evidence":
        return next(item.status for item in graph.evidence if item.id == ident)
    work = next(node.work for node in graph.nodes if node.id == ident)
    assert work is not None
    return work.classification if kind == "classification" else work.bibliography


@pytest.mark.parametrize(
    ("kind", "ident", "expected"),
    [
        ("classification", ALPHA, "current"),
        ("classification", BETA, "stale"),  # a check whose digest no longer recomputes
        ("classification", DELTA, "unchecked"),  # no check at all
        ("classification", GAMMA, "unchecked"),  # a check, but no binding of the PDF
        ("evidence", f"{GAMMA}/claims.result", "unchecked"),  # verified locator and a check, but no binding
        ("evidence", f"{ALPHA}/relations[r1]", "current"),
        ("evidence", f"{ALPHA}/relations[r2]", "unchecked"),
        ("evidence", f"{BETA}/relations[r1]", "missing"),  # no quote
        ("evidence", "resource:demo-set/work_links[l1]", "unchecked"),
        ("evidence", "resource:demo-set/product.setup", "current"),  # checked against Alpha's PDF, which it cites
        ("evidence", f"{ALPHA}/metadata.authors", "current"),  # the whole bibliography, verified by agent
        ("evidence", f"{BETA}/metadata.title", "missing"),  # no bibliography
        ("bibliography", ALPHA, "current"),
        ("bibliography", BETA, "missing"),
    ],
)
def test_every_status_follows_the_check_and_the_binding(graph: graph_data.GraphData, kind: str, ident: str, expected: str) -> None:
    assert _status(graph, kind, ident) == expected


def test_a_bibliography_verified_by_agent_keeps_its_verifier_and_shows_its_four_items_with_the_byline(graph: graph_data.GraphData) -> None:
    alpha = next(node.work for node in graph.nodes if node.id == ALPHA)
    assert alpha is not None
    assert (alpha.bibliography, alpha.verified_by) == ("current", "agent")
    assert graph.labels.classification_unchecked == "Einordnung ungeprüft"
    items = {item.path: item for item in graph.evidence if item.owner == ALPHA and item.path in schema.BIBLIOGRAPHIC_PATHS}
    assert sorted(items) == sorted(schema.BIBLIOGRAPHIC_PATHS)
    assert {item.status for item in items.values()} == {"current"}  # the whole bibliography's status, whatever the locator says
    byline = graph_data.LocatorView(page=1, place="Byline", quote="A. Alpha", status="unverified")
    assert (items["metadata.authors"].text, items["metadata.authors"].locators) == ("Ann Alpha", (byline,))


def test_relations_keep_direction_and_identity_and_memberships_share_an_edge(graph: graph_data.GraphData) -> None:
    edges = {(edge.source, edge.target, edge.type): edge for edge in graph.edges if edge.source in (ALPHA, BETA)}
    parallel = [edge.relations for edge in graph.edges if (edge.source, edge.target) == (ALPHA, BETA)]
    assert parallel == [(f"{ALPHA}/relations[r1]",), (f"{ALPHA}/relations[r2]",)]  # two records, two edges
    assert edges[BETA, ALPHA, "uses"].relations == (f"{BETA}/relations[r1]",)  # the reversed pair keeps its direction
    membership = edges[ALPHA, "block:K1", "block"]
    assert membership.relations == (f"{ALPHA}/implementations[B1].assignments[K1]", f"{ALPHA}/implementations[B2].assignments[K1]")
    assert membership.weight == 2  # the block weight of the fixture
    assert graph.diagnostics.self_references == (f"{ALPHA}/relations[r3]",)
    assert graph.diagnostics.invalid_references == (f"{ALPHA}/relations[r4]: target {GHOST!r} is no node",)
    assert {f"{ALPHA}/relations[r3]", f"{ALPHA}/relations[r4]"} <= {relation.id for relation in graph.relations}
    assert not any(edge.source == edge.target for edge in graph.edges)


def _repeated(rows: list[schema.HierarchyChild], steps: list[schema.Assignment]) -> store.Project:
    """Return the fixture project with the hierarchy rows of K1 and the assignments of Alpha's implementation B1 replaced."""
    project = _project()
    blocks = tuple(block.model_copy(update={"hierarchy": rows}) if block.id == "K1" else block for block in project.taxonomy.building_blocks)
    alpha = project.works[ALPHA]
    implementations = [item.model_copy(update={"assignments": steps}) if item.legacy_id == "B1" else item for item in alpha.implementations]
    works = dict(project.works) | {ALPHA: alpha.model_copy(update={"implementations": implementations})}
    return dataclasses.replace(project, taxonomy=dataclasses.replace(project.taxonomy, building_blocks=blocks), works=works)


def test_repeated_rows_keep_their_own_ids_on_the_shared_edge_in_any_order() -> None:
    rows = [schema.HierarchyChild(child="K2", detail=f"via {name}", evidence=[name]) for name in ("B1", "B2")]
    steps = [schema.Assignment(block="K1", task=task) for task in ("t", "u")]
    graph = graph_data.project_graph(_repeated(rows, steps), BINDINGS)
    assert graph_data.to_json(graph_data.project_graph(_repeated(rows[::-1], steps[::-1]), BINDINGS)) == graph_data.to_json(graph)
    edges = {(edge.source, edge.target): edge.relations for edge in graph.edges}
    assert edges["block:K1", "block:K2"] == ("block:K1/hierarchy[K2]#1", "block:K1/hierarchy[K2]#2")
    assigned = f"{ALPHA}/implementations[B1].assignments[K1]"
    assert edges[ALPHA, "block:K1"] == (f"{assigned}#1", f"{assigned}#2", f"{ALPHA}/implementations[B2].assignments[K1]")
    details = {relation.id: (relation.text, relation.evidence) for relation in graph.relations}
    assert details["block:K1/hierarchy[K2]#2"] == ("via B2", (f"{ALPHA}/implementations[B2]",))
    assert details[f"{assigned}#2"] == ("u", (f"{ALPHA}/implementations[B1]",))


def test_nodes_are_placed_by_their_cluster_or_their_support(graph: graph_data.GraphData) -> None:
    clusters = {node.id: node.cluster for node in graph.nodes}
    assert clusters[DELTA] is None  # a new work without cluster, relations or PDF still appears, in the Unassigned region
    assert (clusters["block:K1"], clusters["group:G1"], clusters["question:Q1"], clusters["resource:demo-set"]) == ("c1",) * 4
    assert clusters["block:K2"] is None  # reached only from K1 downwards: no support
    sizes = {cluster.key: cluster.size for cluster in graph.clusters}
    assert list(sizes) == ["c1", "c2", "c3", None]
    assert (sizes["c3"], sizes[None]) == (0, 2)  # an empty cluster stays in the catalogue
    assert graph.chronology == (ALPHA, BETA, GAMMA, DELTA)
    hierarchy = next(relation for relation in graph.relations if relation.id == "block:K1/hierarchy[K2]")
    assert hierarchy.evidence == (f"{ALPHA}/implementations[B1]",)


def test_an_authored_cluster_key_stays_apart_from_the_unassigned_region() -> None:
    project = _project()
    clusters = (*project.taxonomy.topic_clusters, schema.TopicCluster(key="_unassigned", label="U", short="u"))
    gamma = project.works[GAMMA]
    gamma = gamma.model_copy(update={"classification": gamma.classification.model_copy(update={"cluster": "_unassigned"})})
    taxonomy = dataclasses.replace(project.taxonomy, topic_clusters=clusters)
    graph = graph_data.project_graph(dataclasses.replace(project, taxonomy=taxonomy, works=dict(project.works) | {GAMMA: gamma}), BINDINGS)
    placed = {node.id: node.cluster for node in graph.nodes}
    assert (placed[GAMMA], placed[DELTA]) == ("_unassigned", None)
    assert [(cluster.key, cluster.size) for cluster in graph.clusters][-2:] == [("_unassigned", 1), (None, 2)]


def test_a_tie_of_summed_incidences_falls_to_the_taxonomy_order() -> None:
    """Six incidences of weight 0.1 through one block tie with six through two blocks, whatever partial sums round to."""
    one = _work("2020_One_Work", 2020, "c1", relations=[_relation(number, "uses_block", "Ka") for number in range(1, 7)])
    two = _work("2021_Two_Work", 2021, "c2", relations=[_relation(number, "uses_block", "Kb" if number <= 3 else "Kc") for number in range(1, 7)])
    weights = schema.EdgeTypeWeights(cites=1, compares=1, uses=1, extends=1, hierarchy=1, block=0.1, describes=1, refers=1)
    settings = schema.ProjectSettings(schema_version=2, name="t", title="T", language="en", search_allowed=False, edge_type_weights=weights)
    blocks = tuple(schema.BuildingBlock(id=key, name=key, description="d", appended=False) for key in ("Ka", "Kb", "Kc"))
    groups = (schema.MethodGroup(id="G1", name="G", description="d", members=["Ka", "Kb", "Kc"]),)
    clusters = tuple(schema.TopicCluster(key=key, label=key, short=key) for key in ("c1", "c2"))
    taxonomy = store.Taxonomy((), clusters, groups, blocks, (), (), ())
    graph = graph_data.project_graph(store.Project(settings, taxonomy, {work.key: work for work in (one, two)}, {}), {})
    placed = {node.id: node.cluster for node in graph.nodes}
    assert (placed["block:Ka"], placed["block:Kb"], placed["group:G1"]) == ("c1", "c2", "c1")


def test_shuffled_inputs_give_byte_identical_json_and_node_ids_round_trip(graph: graph_data.GraphData) -> None:
    shuffled = graph_data.project_graph(_project(shuffled=True), dict(reversed(BINDINGS.items())))
    assert graph_data.to_json(shuffled) == graph_data.to_json(graph)
    for node in graph.nodes:
        assert graph_data.split_node_id(node.id) == (node.kind, node.key)
    assert graph_data.split_node_id(graph_data.node_id("block", "a:b|c")) == ("block", "a:b|c")
    assert "|" not in graph_data.node_id("resource", "x|y")
    with pytest.raises(ValueError, match="no known kind"):
        graph_data.split_node_id("tier:K1")
