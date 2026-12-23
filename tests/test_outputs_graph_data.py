"""Tests of the projection of a project onto the graph and details model of the literature-network page.

Responsibilities:
  - Check the statuses on one fixture project: verified, unverified and missing items of works and of a resource, with
    their locators, and a bibliography found and one not found
  - Check the structure on the same project: a new isolated work without cluster or relations, parallel and reversed
    relations kept apart, identical memberships sharing one edge, repeated hierarchy rows and assignments with their own
    ids on that edge, a self-reference and an invalid target in the diagnostics, the placement of taxonomy and resource
    nodes, empty clusters, an authored cluster key beside the Unassigned region and the chronology; a work of a
    sub-theme placed in its cluster with its further clusters mapped to their roots, the first sibling sub-theme among
    them as its second sub-theme and none from another cluster
  - Check that an excluded work leaves the projection: its node, items, implementations and chronology place, and every
    relation, resource link, edge and hierarchy evidence that names it, without a diagnostic; and an excluded resource
    with its links, while an excluded candidate changes nothing
  - Check that the family of a work's method joins its method tags once, that a matrix colour is written to the JSON and
    that a keyword group with a menu of its own stands apart from the other keyword groups
  - Check that a tie of summed incidences falls to the taxonomy order whatever the rounding of partial sums
  - Check that a node other than a work takes the sub-theme with the largest support among the works of its cluster,
    also through the members of a group, a tie going by the taxonomy order and none without a supporting sub-theme
  - Check that its runner-up becomes the second sub-theme from exactly two thirds of the first one's support on, also
    with decimal weights, while a work keeps its authored second sub-theme without any support
  - Check that shuffled unordered inputs give byte-identical JSON and that node ids round-trip

Design principles:
  - Records are built in memory as a `project_store.Project`, so an invalid target the loader refuses can be projected

This module does NOT:
  - Test the status rule per branch (test_outputs_checks owns it) or test layout and rendering
"""

import dataclasses
import json
from typing import Any

import pytest

from literature_evidence_map.outputs import outputs_graph_data as graph_data
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

ALPHA, BETA, GAMMA, DELTA = "2020_Alpha_Net", "2021_Beta_Model", "2022_Gamma_Case", "nd_Delta_Isolated"
GHOST = "2099_Ghost_Work"


def _locator(pdf: str, *, quote: bool = True, status: str = "verified") -> dict[str, Any]:
    if not quote:
        return {"status": "unverified", "source": {"artifact": "openalex", "ref": "W1"}}
    return {"page": 1, "place": "Sec. 1", "quote": "a quote", "status": status, "source": {"artifact": "pdf", "ref": pdf}}


def _relation(number: int, role: str, target: str, *, quote: bool = True) -> dict[str, Any]:
    return {"id": f"r{number}", "role": role, "target": target, "detail": f"detail {number}", "citing": _locator("x.pdf", quote=quote)}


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
    metadata = {"title": "Alpha", "citation_label": "Alpha (2020)", "year": 2020, "publication_date": "2020-05-01"}
    metadata |= {"pdf": {"name": pdf, "sha256": "a" * 64}, "identified_from": {"artifact": "openalex", "ref": "W1"}}
    implementation = {
        "name": "n",
        "question": "q",
        "task": "t",
        "how": {"text": "how", "locator": _locator(pdf)},
        "assignments": [{"block": "K1", "question": "Q1"}],
    }
    relations = [_relation(1, "cites", BETA), _relation(2, "cites", BETA), _relation(3, "extends", ALPHA), _relation(4, "cites", GHOST)]
    work = _work(ALPHA, 2020, "c1", metadata=metadata, relations=relations)
    return work.model_copy(
        update={"implementations": [schema.Implementation.model_validate(implementation | {"legacy_id": name}) for name in ("B1", "B2")]}
    )


def _project(*, shuffled: bool = False) -> store.Project:
    beta = _work(BETA, 2021, "c2", relations=[_relation(1, "uses", ALPHA, quote=False)])
    claims = {"result": {"text": "result", "locator": _locator(f"{GAMMA}.pdf")}}
    gamma = _work(GAMMA, 2022, "c2", claims=claims)
    delta = schema.Work.model_validate(
        {
            "key": DELTA,
            "legacy_id": "new",
            "metadata": {"title": "D", "citation_label": "D"},
            "classification": {"core": False},
            "display": {"title": "D"},
        }
    )
    link = {"id": "l1", "work": ALPHA, "role": "uses", "reason": "uses", "locator": _locator(f"{ALPHA}.pdf", status="needs_review")}
    setup = {"text": "rig", "locator": _locator(f"{ALPHA}.pdf")}
    product = {"category": "c", "configuration": "c", "model": "m", "price": {"text": "1"}, "setup": setup}
    data = {"key": "demo-set", "kind": "dataset", "name": "Demo", "description": "d", "work_links": [link], "product": product}
    resource = schema.Resource.model_validate(data)
    weights = schema.EdgeTypeWeights(cites=1, compares=2, uses=2, extends=3, hierarchy=3, block=2, describes=2, refers=1)
    settings = schema.ProjectSettings(schema_version=3, name="t", title="T", language="de", search_allowed=False, edge_type_weights=weights)
    clusters = tuple(schema.TopicCluster(key=key, label=key.upper(), short=key) for key in ("c1", "c2", "c3"))
    questions = (schema.GuidingQuestion(id="Q1", name="Q", task="t", description="d"),)
    groups = (schema.MethodGroup(id="G1", name="G", description="d", guides=["Q1"], members=["K1"]),)
    blocks = (
        schema.BuildingBlock(id="K1", name="K1", description="d", hierarchy=[schema.HierarchyChild(child="K2", detail="d", evidence=["B1"])]),
        schema.BuildingBlock(id="K2", name="K2", description="d"),
    )
    works = [_alpha(), beta, gamma, delta]
    if shuffled:  # a fixed permutation of the works and their relations, records unchanged
        works = [work.model_copy(update={"relations": work.relations[::-1]}) for work in (works[2], works[0], works[3], works[1])]
    taxonomy = store.Taxonomy(questions, clusters, groups, blocks, (), (), ())
    return store.Project(settings, taxonomy, {work.key: work for work in works}, {resource.key: resource})


@pytest.fixture(scope="module")
def graph() -> graph_data.GraphData:
    return graph_data.project_graph(_project())


def test_every_item_takes_the_status_of_its_primary_locators(graph: graph_data.GraphData) -> None:
    statuses = {item.id: item.status for item in graph.evidence}
    assert statuses[f"{GAMMA}/claims.result"] == statuses["resource:demo-set/product.setup"] == "verified"
    assert statuses["resource:demo-set/work_links[l1]"] == "unverified"  # a quote that needs review
    assert statuses[f"{BETA}/relations[r1]"] == "missing"  # no quote
    claim = next(item for item in graph.evidence if item.id == f"{GAMMA}/claims.result")
    assert claim.locators == (graph_data.LocatorView(page=1, place="Sec. 1", quote="a quote", status="verified"),)
    found = {node.id: node.work.bibliography_found for node in graph.nodes if node.work is not None}
    assert (found[ALPHA], found[BETA]) == (True, False)  # identified from OpenAlex, not identified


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
    """Return the fixture project with a second question, the hierarchy rows of K1 and the assignments of Alpha's implementation B1 replaced."""
    project = _project()
    questions = (*project.taxonomy.guiding_questions, schema.GuidingQuestion(id="A2", name="Second", task="u", description="d"))
    blocks = tuple(block.model_copy(update={"hierarchy": rows}) if block.id == "K1" else block for block in project.taxonomy.building_blocks)
    alpha = project.works[ALPHA]
    implementations = [item.model_copy(update={"assignments": steps}) if item.legacy_id == "B1" else item for item in alpha.implementations]
    works = dict(project.works) | {ALPHA: alpha.model_copy(update={"implementations": implementations})}
    taxonomy = dataclasses.replace(project.taxonomy, guiding_questions=questions, building_blocks=blocks)
    return dataclasses.replace(project, taxonomy=taxonomy, works=works)


def test_repeated_rows_keep_their_own_ids_on_the_shared_edge_in_any_order() -> None:
    rows = [schema.HierarchyChild(child="K2", detail=f"via {name}", evidence=[name]) for name in ("B1", "B2")]
    steps = [schema.Assignment(block="K1", question=question) for question in ("Q1", "A2")]  # numbered by task text, not by id
    graph = graph_data.project_graph(_repeated(rows, steps))
    assert graph_data.to_json(graph_data.project_graph(_repeated(rows[::-1], steps[::-1]))) == graph_data.to_json(graph)
    edges = {(edge.source, edge.target): edge.relations for edge in graph.edges}
    assert edges["block:K1", "block:K2"] == ("block:K1/hierarchy[K2]#1", "block:K1/hierarchy[K2]#2")
    assigned = f"{ALPHA}/implementations[B1].assignments[K1]"
    assert edges[ALPHA, "block:K1"] == (f"{assigned}#1", f"{assigned}#2", f"{ALPHA}/implementations[B2].assignments[K1]")
    details = {relation.id: (relation.text, relation.evidence) for relation in graph.relations}
    assert details["block:K1/hierarchy[K2]#2"] == ("via B2", (f"{ALPHA}/implementations[B2]",))
    assert details[f"{assigned}#2"] == ("u", (f"{ALPHA}/implementations[B1]",))  # the task text of the question it names


def test_the_family_of_a_works_method_joins_its_own_method_tags_once() -> None:
    project = _project()
    methods = (
        schema.MethodEntry(name="Sampler", description="d", family="GEN"),
        schema.MethodEntry(name="Plain", description="d"),
        schema.MethodEntry(name="Old", description="d", retired=True, family="OLD"),
    )
    chosen: dict[str, tuple[str | None, list[str]]] = {
        ALPHA: ("Sampler", ["X"]),
        BETA: ("Sampler", ["GEN", "X"]),
        GAMMA: ("Plain", ["X"]),
        DELTA: ("Old", []),
    }

    def classified(work: schema.Work) -> schema.Work:
        method, tags = chosen[work.key]
        return work.model_copy(update={"classification": work.classification.model_copy(update={"method": method, "method_tags": tags})})

    works = {key: classified(work) for key, work in project.works.items()}
    graph = graph_data.project_graph(dataclasses.replace(project, taxonomy=dataclasses.replace(project.taxonomy, methods=methods), works=works))
    tags = {node.id: node.work.method_tags for node in graph.nodes if node.work is not None}
    assert tags == {ALPHA: ("X", "GEN"), BETA: ("GEN", "X"), GAMMA: ("X",), DELTA: ("OLD",)}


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
    graph = graph_data.project_graph(dataclasses.replace(project, taxonomy=taxonomy, works=dict(project.works) | {GAMMA: gamma}))
    placed = {node.id: node.cluster for node in graph.nodes}
    assert (placed[GAMMA], placed[DELTA]) == ("_unassigned", None)
    assert [(cluster.key, cluster.size) for cluster in graph.clusters][-2:] == [("_unassigned", 1), (None, 2)]


def test_a_sub_theme_places_its_work_in_its_cluster_and_maps_further_clusters_to_their_roots() -> None:
    project = _project()
    subs = (
        schema.TopicCluster(key="c2a", label="Sub A", short="A", parent="c2"),
        schema.TopicCluster(key="c1a", label="Sub B", short="B", parent="c1"),
        schema.TopicCluster(key="c2b", label="Sub C", short="C", parent="c2"),
        schema.TopicCluster(key="c2c", label="Sub D", short="D", parent="c2"),
    )
    taxonomy = dataclasses.replace(project.taxonomy, topic_clusters=(*project.taxonomy.topic_clusters, *subs))

    def gamma_node(also: list[str]) -> graph_data.GraphNode:
        update = {"cluster": "c2a", "also_clusters": also}
        gamma = project.works[GAMMA].model_copy(update={"classification": project.works[GAMMA].classification.model_copy(update=update)})
        graph = graph_data.project_graph(dataclasses.replace(project, taxonomy=taxonomy, works=dict(project.works) | {GAMMA: gamma}))
        assert [cluster.key for cluster in graph.clusters] == ["c1", "c2", "c3", None]  # sub-themes are no clusters of the page
        return next(node for node in graph.nodes if node.id == GAMMA)

    node = gamma_node(["c2", "c1a", "c3", "c1"])  # own root, a sub-theme of c1, c3, c1 again
    assert node.work is not None
    assert (node.cluster, node.work.also_clusters, node.subtheme, node.subtheme_key) == ("c2", ("c1", "c3"), "Sub A", "c2a")
    assert (node.also_subtheme, node.also_subtheme_key) == (None, None)  # a sub-theme of another cluster is no second one
    node = gamma_node(["c1a", "c2c", "c2b"])  # two siblings: the first authored wins over taxonomy order, key order and the last
    assert (node.cluster, node.subtheme_key, node.also_subtheme, node.also_subtheme_key) == ("c2", "c2a", "Sub D", "c2c")


def test_a_tie_of_summed_incidences_falls_to_the_taxonomy_order() -> None:
    """Six incidences of weight 0.1 through one block tie with six through two blocks, whatever partial sums round to."""
    one = _work("2020_One_Work", 2020, "c1", relations=[_relation(number, "uses_block", "Ka") for number in range(1, 7)])
    two = _work("2021_Two_Work", 2021, "c2", relations=[_relation(number, "uses_block", "Kb" if number <= 3 else "Kc") for number in range(1, 7)])
    weights = schema.EdgeTypeWeights(cites=1, compares=1, uses=1, extends=1, hierarchy=1, block=0.1, describes=1, refers=1)
    settings = schema.ProjectSettings(schema_version=3, name="t", title="T", language="en", search_allowed=False, edge_type_weights=weights)
    blocks = tuple(schema.BuildingBlock(id=key, name=key, description="d") for key in ("Ka", "Kb", "Kc"))
    groups = (schema.MethodGroup(id="G1", name="G", description="d", members=["Ka", "Kb", "Kc"]),)
    clusters = tuple(schema.TopicCluster(key=key, label=key, short=key) for key in ("c1", "c2"))
    taxonomy = store.Taxonomy((), clusters, groups, blocks, (), (), ())
    graph = graph_data.project_graph(store.Project(settings, taxonomy, {work.key: work for work in (one, two)}, {}))
    placed = {node.id: node.cluster for node in graph.nodes}
    assert (placed["block:Ka"], placed["block:Kb"], placed["group:G1"]) == ("c1", "c2", "c1")


def test_a_node_takes_the_sub_theme_with_the_largest_support_among_the_works_of_its_cluster() -> None:
    """Sub-themes: c1b before c1a in the taxonomy; wa in c1a, wb in c1b, wr in c1 without one, wo in c2."""

    def work(key: str, cluster: str, uses: dict[str, int]) -> schema.Work:
        relations = [_relation(number, "uses_block", block) for number, block in enumerate((b for b, n in uses.items() for _ in range(n)), 1)]
        return _work(key, 2020, cluster, relations=relations)

    works = [
        work("2020_A_Work", "c1a", {"Ka": 2, "Kb": 1, "Kd": 1, "Kf": 1}),
        work("2020_B_Work", "c1b", {"Ka": 1, "Kb": 1, "Ke": 2}),
        work("2020_R_Work", "c1", {"Kc": 1}),
        work("2020_O_Work", "c2", {"Kd": 3}),
    ]
    weights = schema.EdgeTypeWeights(cites=1, compares=1, uses=1, extends=1, hierarchy=1, block=1, describes=3, refers=1)
    settings = schema.ProjectSettings(schema_version=3, name="t", title="T", language="en", search_allowed=False, edge_type_weights=weights)

    def resource(key: str, links: list[tuple[str, str, str]]) -> schema.Resource:
        work_links = [{"id": ident, "work": work, "role": role, "reason": "r", "locator": _locator(f"{work}.pdf")} for ident, work, role in links]
        return schema.Resource.model_validate({"key": key, "kind": "dataset", "name": "H", "description": "d", "work_links": work_links})

    heavy = resource("heavy-set", [("l1", "2020_A_Work", "describes"), ("l2", "2020_B_Work", "uses"), ("l3", "2020_B_Work", "uses")])
    light = resource("light-set", [("l1", "2020_A_Work", "describes"), ("l2", "2020_B_Work", "uses")])
    blocks = tuple(schema.BuildingBlock(id=f"K{letter}", name=letter, description="d") for letter in "abcdef")
    groups = (schema.MethodGroup(id="G1", name="G", description="d", members=["Ke", "Kf"]),)
    clusters = (
        schema.TopicCluster(key="c1", label="C1", short="c1"),
        schema.TopicCluster(key="c2", label="C2", short="c2"),
        schema.TopicCluster(key="c1b", label="Sub B", short="b", parent="c1"),
        schema.TopicCluster(key="c1a", label="Sub A", short="a", parent="c1"),
    )
    taxonomy = store.Taxonomy((), clusters, groups, blocks, (), (), ())
    graph = graph_data.project_graph(
        store.Project(settings, taxonomy, {item.key: item for item in works}, {item.key: item for item in (heavy, light)})
    )
    placed = {node.id: (node.cluster, node.subtheme_key, node.subtheme) for node in graph.nodes}
    second = {node.id: (node.also_subtheme_key, node.also_subtheme) for node in graph.nodes}
    assert placed["resource:heavy-set"] == ("c1", "c1a", "Sub A")  # summed weights 3 against 1 + 1, not 1 link against 2
    assert second["resource:heavy-set"] == ("c1b", "Sub B")  # the runner-up, 2 against 3
    assert second["resource:light-set"] == (None, None)  # a weak runner-up, 1 against 3, is none
    assert second["block:Kf"] == (None, None)  # a single supporting sub-theme leaves no runner-up
    assert placed["2020_A_Work"] == ("c1", "c1a", "Sub A")  # a work keeps its own sub-theme
    assert placed["block:Ka"] == ("c1", "c1a", "Sub A")  # support 2 against 1
    assert placed["block:Kb"] == ("c1", "c1b", "Sub B")  # a tie falls to the taxonomy order, not to the key
    assert placed["block:Kc"] == ("c1", None, None)  # its only work has no sub-theme
    assert placed["block:Kd"] == ("c2", None, None)  # the works of the other cluster do not count
    assert placed["group:G1"] == ("c1", "c1b", "Sub B")  # through its members: 2 for c1b against 1 for c1a
    assert placed["block:Kf"] == ("c1", "c1a", "Sub A")


@pytest.mark.parametrize(
    ("first", "runner_up", "second"),
    [(20, 13, None), (3, 2, "c1b"), (10, 7, "c1b")],
    ids=["just-below", "exactly-two-thirds", "just-above"],
)
def test_a_runner_up_is_second_from_two_thirds_of_the_first_support_on(first: int, runner_up: int, second: str | None) -> None:
    """Links of weight 0.7 to one block: 3 * 1.4 falls below 2 * 2.1 in floating point, which must not decide the boundary."""

    def work(key: str, links: int, **classification: object) -> schema.Work:
        relations = [_relation(number, "uses_block", "Ka") for number in range(1, links + 1)]
        return _work(key, 2020, None, relations=relations, classification={"core": False} | classification)

    works = [work("2020_A_Work", first, cluster="c1a", also_clusters=["c1c"]), work("2020_B_Work", runner_up, cluster="c1b")]
    weights = schema.EdgeTypeWeights(cites=1, compares=1, uses=1, extends=1, hierarchy=1, block=0.7, describes=1, refers=1)
    settings = schema.ProjectSettings(schema_version=3, name="t", title="T", language="en", search_allowed=False, edge_type_weights=weights)
    subs = tuple(schema.TopicCluster(key=key, label=key, short=key, parent="c1") for key in ("c1a", "c1b", "c1c"))
    clusters = (schema.TopicCluster(key="c1", label="c1", short="c1"), *subs)
    taxonomy = store.Taxonomy((), clusters, (), (schema.BuildingBlock(id="Ka", name="a", description="d"),), (), (), ())
    graph = graph_data.project_graph(store.Project(settings, taxonomy, {item.key: item for item in works}, {}))
    named = {node.id: (node.subtheme_key, node.also_subtheme_key) for node in graph.nodes}
    assert named["block:Ka"] == ("c1a", second)
    assert named["2020_A_Work"] == ("c1a", "c1c")  # authored: no threshold, although no work supports c1c


def test_an_excluded_work_leaves_the_projection_with_every_relation_that_touches_it() -> None:
    project = _project()
    graph = graph_data.project_graph(dataclasses.replace(project, exclusions=(schema.Exclusion(id=ALPHA, reason="off topic"),)))
    assert ALPHA not in {node.id for node in graph.nodes}
    assert not [relation.id for relation in graph.relations if ALPHA in (relation.source, relation.target)]  # Beta's r1 and link l1 gone
    assert not [edge for edge in graph.edges if ALPHA in (edge.source, edge.target)]
    assert not [item.id for item in graph.evidence if item.id.startswith(f"{ALPHA}/") or item.id == "resource:demo-set/work_links[l1]"]
    assert next(relation for relation in graph.relations if relation.id == "block:K1/hierarchy[K2]").evidence == ()  # Alpha's B1 gone
    assert (graph.diagnostics.invalid_references, graph.chronology, graph.implementations) == ((), (BETA, GAMMA, DELTA), ())


def test_an_excluded_resource_leaves_the_projection_with_its_links_and_an_excluded_candidate_changes_nothing(graph: graph_data.GraphData) -> None:
    excluded = [schema.Exclusion(id=name, reason="off topic") for name in ("demo-set", "W77")]
    shown = graph_data.project_graph(dataclasses.replace(_project(), exclusions=tuple(excluded)))
    gone = "resource:demo-set"
    assert {node.id for node in graph.nodes} - {node.id for node in shown.nodes} == {gone}
    assert not [item.id for item in (*shown.relations, *shown.evidence) if item.id.startswith(gone)]
    assert not [edge for edge in shown.edges if gone in (edge.source, edge.target)]
    assert graph_data.project_graph(dataclasses.replace(_project(), exclusions=(excluded[1],))) == graph


def test_a_matrix_colour_is_written_as_its_two_values() -> None:
    project = _project()
    code = schema.MatrixCode(code="R", meaning="r", colour=schema.Colour(light="#176356", dark="#77d6bd"))
    settings = project.settings.model_copy(update={"matrices": [schema.MatrixSpec(key="m", label="M", codes=[code])]})
    document = json.loads(graph_data.to_json(graph_data.project_graph(dataclasses.replace(project, settings=settings))))
    assert document["vocabulary"]["matrices"][0]["colours"] == [["R", {"light": "#176356", "dark": "#77d6bd"}]]


def test_a_keyword_group_with_its_own_menu_leaves_the_keyword_groups() -> None:
    project = _project()
    keywords = (schema.KeywordGroup(group="Topics", terms=["cloud"]), schema.KeywordGroup(group="Region", terms=["south", "north"], menu=True))
    vocabulary = graph_data.project_graph(dataclasses.replace(project, taxonomy=dataclasses.replace(project.taxonomy, keywords=keywords))).vocabulary
    assert (vocabulary.keyword_groups, vocabulary.keyword_menus) == ((("Topics", ("cloud",)),), (("Region", ("south", "north")),))


def test_shuffled_inputs_give_byte_identical_json_and_node_ids_round_trip(graph: graph_data.GraphData) -> None:
    shuffled = graph_data.project_graph(_project(shuffled=True))
    assert graph_data.to_json(shuffled) == graph_data.to_json(graph)
    for node in graph.nodes:
        assert graph_data.split_node_id(node.id) == (node.kind, node.key)
    assert graph_data.split_node_id(graph_data.node_id("block", "a:b|c")) == ("block", "a:b|c")
    assert "|" not in graph_data.node_id("resource", "x|y")
    with pytest.raises(ValueError, match="no known kind"):
        graph_data.split_node_id("tier:K1")
