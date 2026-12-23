"""Tests of the map layout on small synthetic graphs: determinism, document contract, paths and quality.

Responsibilities:
  - Check that the layout is reproducible and independent of the input order, and that its document
    carries a position for every node, the drawn-pair paths and a hash over exactly positions and paths
  - Check path geometry (straight inside a cluster, trimmed at the node circles between clusters) and the
    overlap and aspect guarantees on the synthetic graph, plus the single-cluster and edge-free graphs
  - Check that non-finite numerics raise instead of being rounded and hashed
  - Check on a graph of two clusters with weakly linked sub-themes that every published cluster and sub-theme outline
    is strictly convex and counter-clockwise from its lexicographically smallest vertex, that no member lies in another
    sub-theme's outline and that every published sub-theme outline lies inside its cluster's outline
  - Check on the same graph with nodes shared by two sub-themes, and on a five-node cluster with the pairs a+b and a+c,
    that every padded box lies inside the outlines of its cluster and of the sub-themes its node names and stays
    SUB_MARGIN clear of every other sub-theme outline of its cluster, both unrounded and in the published (rounded)
    geometry, each shared node in both outlines, deterministically
  - Check that a cluster whose clearing does not converge is reported and laid out by first sub-themes only, clear of
    foreign outlines, without a region for a sub-theme named only second, deterministically and with the inner layout
    of the other cluster unchanged

Design principles:
  - One synthetic graph (conftest.py) with the structural special cases; the layout is computed once per
    session and only the reruns that a test needs are added; the sub-theme graphs are built in this module, the
    first laid out once per module

This module does NOT:
  - Test the layout acceptance on the example graphs (test_layout_projects) or the metric counters (test_layout_metrics)
"""

import hashlib
import itertools
import json
import math
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from literature_evidence_map import layout

_SCREEN_ASPECT = 2.6
_ROUNDING_SLACK = 0.15  # path points and positions are rounded to 0.1 independently


def _compute(document: dict[str, Any]) -> tuple[layout.graph.LayoutGraph, layout.result.MapLayout]:
    graph = layout.graph.parse_graph(document)
    return graph, layout.result.compute_map_layout(graph)


def test_layout_is_deterministic_and_independent_of_input_order(
    synthetic_document: dict[str, Any],
    synthetic_layout: tuple[layout.graph.LayoutGraph, layout.result.MapLayout],
) -> None:
    _, reference = synthetic_layout
    _, again = _compute(synthetic_document)
    assert again.to_document() == reference.to_document()
    order = np.random.default_rng(3)
    synthetic_document["nodes"] = [synthetic_document["nodes"][i] for i in order.permutation(len(synthetic_document["nodes"]))]
    synthetic_document["edges"] = [synthetic_document["edges"][i] for i in order.permutation(len(synthetic_document["edges"]))]
    _, shuffled = _compute(synthetic_document)
    assert shuffled.to_document() == reference.to_document()


def test_document_holds_positions_regions_paths_and_the_hash_of_positions_and_paths(
    synthetic_layout: tuple[layout.graph.LayoutGraph, layout.result.MapLayout],
) -> None:
    graph, result = synthetic_layout
    document = result.to_document()
    assert list(document) == ["positions", "regions", "subregions", "paths", "sha256"]
    assert document["subregions"] == {}  # the synthetic graph has no sub-themes
    assert set(document["positions"]) == {node.id for node in graph.nodes}
    assert list(document["regions"]) == sorted(graph.clusters)
    assert set(document["regions"]["alpha"]) == {"outline", "label"}
    assert document["regions"]["alpha"]["label"] == "Cluster alpha"
    canonical = json.dumps({"positions": document["positions"], "paths": document["paths"]}, sort_keys=True, separators=(",", ":"))
    assert document["sha256"] == hashlib.sha256(canonical.encode()).hexdigest()
    assert json.loads(json.dumps(document)) == document  # plain JSON types only


def test_every_drawn_pair_has_a_path_from_the_source_circle_to_the_target_circle(
    synthetic_layout: tuple[layout.graph.LayoutGraph, layout.result.MapLayout],
) -> None:
    graph, result = synthetic_layout
    pairs = layout.graph.get_drawn_pairs(graph)
    assert set(result.paths) == {f"{source}|{target}" for source, target in pairs}
    nodes = {node.id: node for node in graph.nodes}
    for source, target in pairs:
        points = result.paths[f"{source}|{target}"]
        if nodes[source].cluster == nodes[target].cluster:
            assert len(points) == 2
        else:
            assert len(points) > 2
        for node_id, point in ((source, points[0]), (target, points[-1])):
            distance = math.dist(point, result.positions[node_id])
            assert distance == pytest.approx(nodes[node_id].radius, abs=_ROUNDING_SLACK)


def test_layout_has_no_overlaps_and_the_target_aspect(
    synthetic_layout: tuple[layout.graph.LayoutGraph, layout.result.MapLayout],
) -> None:
    graph, result = synthetic_layout
    metrics = layout.metrics.measure_layout(graph, result)
    assert (metrics.disc_overlaps, metrics.label_overlaps, metrics.labels_covering_discs) == (0, 0, 0)
    assert metrics.aspect == pytest.approx(_SCREEN_ASPECT, abs=0.05)


def test_single_cluster_graph_is_laid_out(synthetic_document: dict[str, Any]) -> None:
    ids = {node["id"] for node in synthetic_document["nodes"] if node["cluster"] == "alpha"}
    document = {
        **synthetic_document,
        "clusters": {"alpha": synthetic_document["clusters"]["alpha"]},
        "nodes": [node for node in synthetic_document["nodes"] if node["id"] in ids],
        "edges": [edge for edge in synthetic_document["edges"] if edge["source"] in ids and edge["target"] in ids],
    }
    graph, result = _compute(document)
    assert set(result.positions) == ids
    assert set(result.regions) == {"alpha"}
    metrics = layout.metrics.measure_layout(graph, result)
    assert (metrics.disc_overlaps, metrics.label_overlaps, metrics.labels_covering_discs) == (0, 0, 0)
    assert metrics.silhouette == 0.0


def test_graph_without_edges_is_laid_out(synthetic_document: dict[str, Any]) -> None:
    graph, result = _compute({**synthetic_document, "edges": []})
    assert set(result.positions) == {node.id for node in graph.nodes}
    assert not result.paths
    metrics = layout.metrics.measure_layout(graph, result)
    assert (metrics.disc_overlaps, metrics.label_overlaps, metrics.labels_covering_discs, metrics.crossings) == (0, 0, 0, 0)


def _subtheme_document() -> dict[str, Any]:
    """Two clusters, each with three chains of five works as sub-themes (one weak link between neighbouring ones) and two works without."""
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []
    subthemes = {}
    for cluster in ("p", "q"):
        for s in range(3):
            key = f"{cluster}s{s}"
            subthemes[key] = {"label": f"Sub-theme {key}", "cluster": cluster}
            ids = [f"{key}w{i}" for i in range(5)]
            sizes = [{"label_width": 120.0 + 20.0 * ((len(nodes) + i) % 5), "label_height": 40.0 + 10.0 * ((len(nodes) + i) % 3)} for i in range(5)]
            nodes += [
                {"id": ident, "cluster": cluster, "hierarchy": False, "radius": 6, "hit_radius": 10, "subtheme": key} | size
                for ident, size in zip(ids, sizes, strict=True)
            ]
            edges += [{"source": a, "target": b, "type": "cites"} for a, b in itertools.pairwise(ids)] + [
                {"source": ids[0], "target": ids[3], "type": "extends"}
            ]
        nodes += [
            {"id": f"{cluster}free{i}", "cluster": cluster, "hierarchy": False, "radius": 6, "hit_radius": 10, "label_width": 150, "label_height": 40}
            for i in range(2)
        ]
        edges += [{"source": f"{cluster}s{s}w4", "target": f"{cluster}s{s + 1}w0", "type": "cites"} for s in range(2)]
        edges.append({"source": f"{cluster}free0", "target": f"{cluster}s0w2", "type": "cites"})
    edges.append({"source": "ps0w0", "target": "qs0w0", "type": "cites"})
    return {
        "clusters": {"p": {"label": "P"}, "q": {"label": "Q"}},
        "edge_type_weights": {"cites": 1, "extends": 3},
        "label_offset": {"dx": 2, "dy": -14},
        "nodes": nodes,
        "edges": edges,
        "subthemes": subthemes,
    }


@pytest.fixture(scope="module")
def subtheme_layout() -> tuple[layout.graph.LayoutGraph, layout.result.MapLayout]:
    return _compute(_subtheme_document())


def test_every_published_outline_is_strictly_convex_and_counter_clockwise_from_its_smallest_vertex(
    subtheme_layout: tuple[layout.graph.LayoutGraph, layout.result.MapLayout],
) -> None:
    """Rounding the vertices one by one turns some outlines of this graph concave, a cluster's and two sub-themes'."""
    _, result = subtheme_layout
    outlines = [("region", key, item.outline) for key, item in result.regions.items()]
    outlines += [("subregion", key, item.outline) for key, item in result.subregions.items()]
    for kind, key, points in outlines:
        polygon = np.array(points)
        edge = np.roll(polygon, -1, 0) - polygon
        after = np.roll(edge, -1, 0)
        cross = edge[:, 0] * after[:, 1] - edge[:, 1] * after[:, 0]
        winding = float(np.arctan2(cross, (edge * after).sum(1)).sum())
        assert (cross > 0).all(), (kind, key, float(cross.min()))  # every corner turns left ...
        assert winding == pytest.approx(2 * math.pi), (kind, key, winding)  # ... once around: convex, counter-clockwise
        assert points[0] == min(points), (kind, key)  # the deterministic start


def test_sub_themes_get_their_own_regions_inside_their_cluster_regions(
    subtheme_layout: tuple[layout.graph.LayoutGraph, layout.result.MapLayout],
) -> None:
    graph, result = subtheme_layout
    metrics = layout.metrics.measure_layout(graph, result)
    assert metrics.subtheme_intrusion == 0.0  # separated sub-regions: no member lies in another sub-theme's region
    assert (metrics.disc_overlaps, metrics.label_overlaps, metrics.labels_covering_discs) == (0, 0, 0)
    assert {key: region.cluster for key, region in result.subregions.items()} == {key: item.cluster for key, item in graph.subthemes.items()}
    for key, sub in result.subregions.items():  # the published sub-theme outline lies inside its cluster's outline
        assert _inside(np.array(sub.outline), np.array(result.regions[sub.cluster].outline)), key


def _inside(points: np.ndarray, outline: np.ndarray) -> bool:
    """Whether every point (k x 2) lies in the convex polygon, boundary included."""
    return bool((layout.outline.get_distances(np.hstack([points, points]), outline) == 0.0).all())


def _shared_document() -> dict[str, Any]:
    """Extend the sub-theme graph by three nodes of ps1 and ps0, each linked into both chains."""
    document = _subtheme_document()
    shared = [f"pshared{i}" for i in range(3)]
    node = {"cluster": "p", "hierarchy": False, "radius": 6, "hit_radius": 10, "label_width": 130, "label_height": 40}
    document["nodes"] += [node | {"id": ident, "subtheme": "ps1", "also_subtheme": "ps0"} for ident in shared]
    document["edges"] += [{"source": ident, "target": f"ps{s}w2", "type": "cites"} for ident in shared for s in (0, 1)]
    return document


def _pairs_document() -> dict[str, Any]:
    """One cluster with one node each of the sub-themes a, b, c and the pairs a+b, a+c; each pair node links to both, b to a and c."""
    memberships = (("a", None), ("b", None), ("c", None), ("a", "b"), ("a", "c"))  # sub-theme and second sub-theme
    sizes = ((73.7, 42), (179, 63), (120, 33), (162, 53), (194, 48))  # label width and height
    nodes: list[dict[str, Any]] = []
    for i, ((first, second), (width, height)) in enumerate(zip(memberships, sizes, strict=True)):
        node = {"id": str(i), "cluster": "c", "hierarchy": False, "radius": 6, "hit_radius": 10, "label_width": width, "label_height": height}
        nodes.append(node | {"subtheme": first} | ({"also_subtheme": second} if second else {}))
    pairs = ((0, 3), (1, 3), (1, 2), (0, 1), (0, 4), (2, 4))
    return {
        "clusters": {"c": {"label": "C"}},
        "edge_type_weights": {"cites": 1},
        "label_offset": {"dx": 6, "dy": -5},
        "nodes": nodes,
        "edges": [{"source": str(a), "target": str(b), "type": "cites"} for a, b in pairs],
        "subthemes": {key: {"label": key, "cluster": "c"} for key in "abc"},
    }


@pytest.mark.parametrize("build", [_shared_document, _pairs_document], ids=["chains", "pairs"])
def test_shared_nodes_lie_where_their_two_sub_regions_overlap_and_in_no_other(build: Callable[[], dict[str, Any]]) -> None:
    """Every padded box lies in the outlines of its cluster and its node's sub-themes, SUB_MARGIN clear of the others, unrounded and as published."""
    graph = layout.graph.parse_graph(build())
    positions, regions, subregions, _, unshared = layout.twostage.compute_twostage_layout(graph)
    assert unshared == ()  # the clearing converges: no fallback
    again = layout.twostage.compute_twostage_layout(graph)
    assert np.array_equal(positions, again[0])  # deterministic
    assert all(np.array_equal(a, b) for a, b in zip(subregions, again[2], strict=True))
    result = layout.result.compute_map_layout(graph)  # rounds the positions and the outline vertices, each outline then hulled
    keys, clusters = list(graph.subthemes), sorted(graph.clusters)
    published = (
        np.array([result.positions[item.id] for item in graph.nodes]),
        [np.array(result.regions[key].outline) for key in clusters],
        [np.array(result.subregions[key].outline) for key in keys],
    )
    pad = layout.twostage.PAD
    boxes = layout.graph.get_node_boxes(graph) + np.array([-pad, -pad, pad, pad])
    for geometry, (points, own, subs) in (("unrounded", (positions, regions, subregions)), ("published", published)):
        rects = points[:, [0, 1, 0, 1]] + boxes
        for i, item in enumerate(graph.nodes):
            corners = rects[i, [[0, 1], [2, 1], [2, 3], [0, 3]]]
            assert _inside(corners, own[clusters.index(item.cluster)]), (geometry, item.id)
            for s, key in enumerate(keys):
                if graph.subthemes[key].cluster != item.cluster:
                    continue
                if key in (item.subtheme, item.also_subtheme):  # every corner of the box inside the outline
                    assert _inside(corners, subs[s]), (geometry, item.id, key)
                    if item.also_subtheme is not None:  # a shared node itself lies in both outlines
                        assert _inside(points[i : i + 1], subs[s]), (geometry, item.id, key)
                else:  # the box clear of the outline grown by SUB_MARGIN
                    distance = layout.outline.get_distances(rects[i : i + 1], subs[s])[0]
                    assert distance >= layout.twostage.SUB_MARGIN, (geometry, item.id, key, distance)


def test_a_cluster_whose_clearing_does_not_converge_falls_back_to_first_sub_themes(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shared nodes lie in p, laid out before q; one more names a sub-theme no node has as its first."""
    document = _shared_document()
    document["subthemes"]["ps3"] = {"label": "Second only", "cluster": "p"}
    document["nodes"].append(document["nodes"][-1] | {"id": "plast", "also_subtheme": "ps3"})
    graph, shared = _compute(document)
    assert (shared.unshared, "ps3" in shared.subregions) == ((), True)
    monkeypatch.setattr(layout.twostage, "ITER_CLEAR", 0)
    _, result = _compute(document)
    _, again = _compute(document)
    assert (again.to_document(), again.unshared) == (result.to_document(), result.unshared)
    assert result.unshared == ("p",)
    assert set(result.subregions) == set(graph.subthemes) - {"ps3"}
    pad = layout.twostage.PAD
    boxes = layout.graph.get_node_boxes(graph) + np.array([-pad, -pad, pad, pad])
    rects = np.array([result.positions[node.id] for node in graph.nodes])[:, [0, 1, 0, 1]] + boxes
    for key, region in result.subregions.items():
        outline = np.array(region.outline)
        assert _inside(outline, np.array(result.regions[region.cluster].outline)), key
        for node, rect in zip(graph.nodes, rects, strict=True):
            if node.subtheme == key:
                assert _inside(rect[[[0, 1], [2, 1], [2, 3], [0, 3]]], outline), (node.id, key)
            else:
                assert layout.outline.get_distances(rect[None], outline)[0] >= layout.twostage.SUB_MARGIN, (node.id, key)

    def inner(placed: layout.result.MapLayout) -> np.ndarray:
        points = np.array([placed.positions[node.id] for node in graph.nodes if node.cluster == "q"])
        return points - points[0]

    assert inner(result) == pytest.approx(inner(shared), abs=2 * _ROUNDING_SLACK)  # differences of positions rounded to 0.1


def test_non_finite_numerics_are_refused_before_rounding_and_hashing(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_layout: tuple[layout.graph.LayoutGraph, layout.result.MapLayout],
) -> None:
    graph, _ = synthetic_layout
    positions = np.arange(2.0 * len(graph.nodes)).reshape(-1, 2) * 100.0
    positions[0, 0] = np.nan
    regions = [np.array([[0.0, 0.0], [50.0, 0.0], [0.0, 50.0]])] * len(graph.clusters)
    monkeypatch.setattr(layout.twostage, "compute_twostage_layout", lambda _graph: (positions, regions, [], np.zeros((0, 2)), ()))

    def _route(*_args: object) -> None:
        pytest.fail("the bundler must not see non-finite positions")

    monkeypatch.setattr(layout.bundling, "compute_bundled_paths", _route)
    with pytest.raises(RuntimeError, match="must be finite before routing"):
        layout.result.compute_map_layout(graph)
