"""Tests of the layout input contract: fail-closed parsing and the derived pair, coupling and box quantities.

Responsibilities:
  - Check that every distinct refusal of the closed domain raises its exception type and names its field path
    (also a node's sub-theme in another cluster and each refusal of a second sub-theme), that a second sub-theme
    round-trips and counts as use of its sub-theme, and that values on the numeric bounds are admitted
  - Check ordering and copy semantics of the parsed graph and the pure helpers built on it (node boxes as
    the union of disc and label)

Design principles:
  - One representative per distinct treatment of the closed domain; the valid document is the synthetic
    graph of conftest.py, modified in one place per case

This module does NOT:
  - Run a layout (test_layout_result and test_layout_projects own that)
"""

import copy
from typing import Any

import numpy as np
import pytest

from literature_evidence_map import layout

_DELETE = object()


def _mutated(document: dict[str, Any], path: tuple[str | int, ...], value: object) -> object:
    """Set (or delete) the entry at path inside the document and return the document."""
    if not path:
        return value
    target: Any = document
    for step in path[:-1]:
        target = target[step]
    if value is _DELETE:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return document


_REFUSALS: list[tuple[tuple[str | int, ...], object, type[Exception], str]] = [
    ((), ["not", "an", "object"], TypeError, r"document: expected an object"),
    (("extra",), 1, ValueError, r"document: keys must be exactly"),
    (("nodes", 3, "radius"), _DELETE, ValueError, r"nodes\[3\]: keys must be exactly"),
    (("clusters",), {}, ValueError, r"clusters: must not be empty"),
    (("clusters",), {"": {"label": "x"}}, ValueError, r"clusters key '': must not be empty"),
    (("clusters", "alpha", "extra"), 1, ValueError, r"clusters\.alpha: keys must be exactly"),
    (("clusters", "alpha", "label"), 5, TypeError, r"clusters\.alpha\.label: expected a string"),
    (("clusters", "omega"), {"label": "Omega"}, ValueError, r"clusters\.omega: cluster has no node"),
    (("edge_type_weights", "cites"), 9e-4, ValueError, r"edge_type_weights\.cites: must be >= 0\.001"),
    (("edge_type_weights", "cites"), 1000.5, ValueError, r"edge_type_weights\.cites: must be <= 1000"),
    (("edge_type_weights", "cites"), True, TypeError, r"edge_type_weights\.cites: expected a number, got bool"),
    (("label_offset", "extra"), 1, ValueError, r"label_offset: keys must be exactly"),
    (("label_offset", "dx"), float("nan"), ValueError, r"label_offset\.dx: must be finite"),
    (("label_offset", "dy"), -10_000.5, ValueError, r"label_offset\.dy: must be >= -10000"),
    (("nodes", 1, "label_height"), 10_000.5, ValueError, r"nodes\[1\]\.label_height: must be <= 10000"),
    (("nodes", 1, "hit_radius"), 10**400, ValueError, r"nodes\[1\]\.hit_radius: must be <= 10000"),
    (("nodes",), [], ValueError, r"nodes: must not be empty"),
    (("nodes",), "nodes", TypeError, r"nodes: expected an array"),
    (("nodes", 2, "id"), "a|b", ValueError, r"nodes\[2\]\.id: must not contain '\|'"),
    (("nodes", 2, "id"), "a00", ValueError, r"nodes\[2\]\.id: duplicate id 'a00'"),
    (("nodes", 1, "cluster"), "omega", ValueError, r"nodes\[1\]\.cluster: unknown cluster 'omega'"),
    (("nodes", 1, "hierarchy"), 1, TypeError, r"nodes\[1\]\.hierarchy: expected a boolean"),
    (("nodes", 1, "radius"), 0, ValueError, r"nodes\[1\]\.radius: must be > 0"),
    (("nodes", 1, "label_width"), -1, ValueError, r"nodes\[1\]\.label_width: must be >= 0"),
    (("edges", 0, "extra"), 1, ValueError, r"edges\[0\]: keys must be exactly"),
    (("edges", 0, "target"), "zzz", ValueError, r"edges\[0\]\.target: unknown node id 'zzz'"),
    (("edges", 0, "target"), "a00", ValueError, r"edges\[0\]: source and target must differ"),
    (("edges", 0, "type"), "mystery", ValueError, r"edges\[0\]\.type: unknown edge type 'mystery'"),
]


@pytest.mark.parametrize(("path", "value", "error", "match"), _REFUSALS, ids=[match for *_, match in _REFUSALS])
def test_parse_graph_refuses_domain_violation(
    synthetic_document: dict[str, Any],
    path: tuple[str | int, ...],
    value: object,
    error: type[Exception],
    match: str,
) -> None:
    document = _mutated(synthetic_document, path, value)
    with pytest.raises(error, match=match):
        layout.graph.parse_graph(document)


def test_parse_graph_refuses_a_sub_theme_outside_the_cluster_of_its_node(synthetic_document: dict[str, Any]) -> None:
    synthetic_document["subthemes"] = {"s1": {"label": "Sub", "cluster": "beta"}}
    synthetic_document["nodes"][1]["subtheme"] = "s1"  # a01 lies in cluster alpha
    with pytest.raises(ValueError, match=r"nodes\[1\]\.subtheme: sub-theme 's1' lies in cluster 'beta', not in 'alpha'"):
        layout.graph.parse_graph(synthetic_document)


_SECOND_SUBTHEMES = {"s1": {"label": "S1", "cluster": "alpha"}, "s2": {"label": "S2", "cluster": "alpha"}, "t1": {"label": "T1", "cluster": "beta"}}
_SECOND_REFUSALS: list[tuple[dict[str, str], str]] = [
    ({"also_subtheme": "s2"}, r"nodes\[1\]\.also_subtheme: needs a first sub-theme"),
    ({"subtheme": "s1", "also_subtheme": "zz"}, r"nodes\[1\]\.also_subtheme: unknown second sub-theme 'zz'"),
    ({"subtheme": "s1", "also_subtheme": "t1"}, r"nodes\[1\]\.also_subtheme: second sub-theme 't1' lies in cluster 'beta', not in 'alpha'"),
    ({"subtheme": "s1", "also_subtheme": "s1"}, r"nodes\[1\]\.also_subtheme: second sub-theme 's1' repeats the first"),
]


@pytest.mark.parametrize(("names", "match"), _SECOND_REFUSALS, ids=[match for _, match in _SECOND_REFUSALS])
def test_parse_graph_refuses_a_second_sub_theme_that_breaks_its_contract(
    synthetic_document: dict[str, Any], names: dict[str, str], match: str
) -> None:
    synthetic_document["subthemes"] = _SECOND_SUBTHEMES
    synthetic_document["nodes"][1] |= names  # a01 lies in cluster alpha
    with pytest.raises(ValueError, match=match):
        layout.graph.parse_graph(synthetic_document)


def test_a_second_sub_theme_round_trips_and_counts_as_use_of_its_sub_theme(synthetic_document: dict[str, Any]) -> None:
    synthetic_document["subthemes"] = {key: _SECOND_SUBTHEMES[key] for key in ("s1", "s2")}
    synthetic_document["nodes"][1] |= {"subtheme": "s1", "also_subtheme": "s2"}  # s2 is named by no other node
    graph = layout.graph.parse_graph(synthetic_document)
    node = next(node for node in graph.nodes if node.id == "a01")
    assert (node.subtheme, node.also_subtheme) == ("s1", "s2")
    assert layout.graph.get_also_subtheme_indices(graph).tolist() == [1 if item.id == "a01" else -1 for item in graph.nodes]


def test_parse_graph_accepts_the_synthetic_document(synthetic_document: dict[str, Any]) -> None:
    graph = layout.graph.parse_graph(synthetic_document)
    assert len(graph.nodes) == 30
    assert len(graph.edges) == len(synthetic_document["edges"])
    assert list(graph.clusters) == ["alpha", "beta", "delta", "gamma"]
    assert graph.edge_type_weights["unused"] == 5  # a type without edges is allowed
    assert (graph.label_dx, graph.label_dy) == (52, -14)
    assert graph.nodes[0].hierarchy is True


def test_parse_graph_admits_values_on_the_bounds(synthetic_document: dict[str, Any]) -> None:
    bound = layout.graph.MAX_GEOMETRY
    synthetic_document["edge_type_weights"].update(cites=layout.graph.MIN_WEIGHT, unused=layout.graph.MAX_WEIGHT)
    synthetic_document["label_offset"] = {"dx": bound, "dy": -bound}
    synthetic_document["nodes"][0].update(radius=bound, hit_radius=bound, label_width=bound, label_height=bound)
    graph = layout.graph.parse_graph(synthetic_document)
    assert (graph.label_dx, graph.label_dy, graph.nodes[0].radius) == (bound, -bound, bound)
    assert graph.edge_type_weights["cites"] == layout.graph.MIN_WEIGHT


def test_parse_graph_sorts_whatever_the_input_order(synthetic_document: dict[str, Any]) -> None:
    graph = layout.graph.parse_graph(synthetic_document)
    synthetic_document["nodes"].reverse()
    synthetic_document["edges"].reverse()
    assert layout.graph.parse_graph(synthetic_document) == graph
    assert [node.id for node in graph.nodes] == sorted(node.id for node in graph.nodes)
    keys = [(edge.source, edge.target, edge.type) for edge in graph.edges]
    assert keys == sorted(keys)


def test_parse_graph_copies_and_never_mutates_the_document(synthetic_document: dict[str, Any]) -> None:
    original = copy.deepcopy(synthetic_document)
    graph = layout.graph.parse_graph(synthetic_document)
    assert synthetic_document == original
    synthetic_document["clusters"]["alpha"]["label"] = "changed"
    synthetic_document["edge_type_weights"]["cites"] = 99
    assert graph.clusters["alpha"] == "Cluster alpha"
    assert graph.edge_type_weights["cites"] == 1
    with pytest.raises(TypeError):
        graph.clusters["alpha"] = "again"


def _small_graph(edges: list[tuple[str, str, str]]) -> layout.graph.LayoutGraph:
    def node(node_id: str, cluster: str) -> dict[str, Any]:
        return {"id": node_id, "cluster": cluster, "hierarchy": False, "radius": 5, "hit_radius": 12, "label_width": 100, "label_height": 30}

    return layout.graph.parse_graph(
        {
            "clusters": {"x": {"label": "X"}, "y": {"label": "Y"}},
            "edge_type_weights": {"cites": 1, "compares": 2, "extends": 3},
            "label_offset": {"dx": 52, "dy": -14},
            "nodes": [node("n1", "x"), node("n2", "x"), node("n3", "y")],
            "edges": [{"source": s, "target": t, "type": k} for s, t, k in edges],
        },
    )


def test_pair_weights_take_the_largest_weight_over_both_directions() -> None:
    graph = _small_graph([("n1", "n2", "cites"), ("n2", "n1", "extends"), ("n1", "n3", "compares"), ("n1", "n3", "cites")])
    assert layout.graph.get_drawn_pairs(graph) == (("n1", "n2"), ("n1", "n3"), ("n2", "n1"))
    assert layout.graph.get_pair_weights(graph) == {("n1", "n2"): 3, ("n1", "n3"): 2, ("n2", "n1"): 3}


def test_cluster_coupling_sums_only_edges_between_different_clusters() -> None:
    graph = _small_graph([("n1", "n2", "extends"), ("n1", "n3", "compares"), ("n3", "n2", "cites"), ("n1", "n3", "cites")])
    assert layout.graph.get_cluster_coupling(graph) == {("x", "y"): 2 + 1 + 1}


def test_boxes_cover_disc_and_label() -> None:
    graph = _small_graph([])
    positions = np.array([[10.0, 20.0], [0.0, 0.0], [0.0, 0.0]])
    assert layout.graph.get_node_boxes(graph)[0].tolist() == [-5, -14, 12 + 52 + 100, 16]
    assert layout.graph.get_label_boxes(graph, positions)[0].tolist() == [10 + 12 + 52, 20 - 14, 10 + 12 + 52 + 100, 20 - 14 + 30]


@pytest.mark.parametrize(
    ("radius", "hit_radius", "dx", "label_width", "box"),
    [
        (5, 5, -100, 20, [-95, -5, 5, 5]),  # label from x -95 to -75
        (100, 1, 0, 2, [-100, -100, 100, 100]),  # label from x 1 to 3
    ],
    ids=["label starts left of the disc", "disc reaches beyond the label's right edge"],
)
def test_node_box_is_the_union_of_disc_and_label_box(radius: float, hit_radius: float, dx: float, label_width: float, box: list[float]) -> None:
    node = {"id": "n", "cluster": "x", "hierarchy": False, "radius": radius, "hit_radius": hit_radius, "label_width": label_width, "label_height": 10}
    graph = layout.graph.parse_graph(
        {"clusters": {"x": {"label": "X"}}, "edge_type_weights": {}, "label_offset": {"dx": dx, "dy": -5}, "nodes": [node], "edges": []},
    )
    assert layout.graph.get_node_boxes(graph)[0].tolist() == box  # the label spans y -5 to 5
