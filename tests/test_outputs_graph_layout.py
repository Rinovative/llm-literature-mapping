"""Tests of the overview geometry computed at build time from the projection of a project.

Responsibilities:
  - Exercise the small-graph branches: an empty projection (no solver call), a singleton and a disconnected graph
  - Pass the sub-theme of every node, not only of a work, to the layout input
  - Size a work's label for the block of title, citation and keywords that the page draws, each line with its role
  - On one graph with an oversized cluster: no node, label or label-on-disc overlap, captions clear of nodes, labels,
    other captions and other regions, one band per unordered cluster pair with its directed members and type counts,
    whose trunk ends at the ports that the routes of its pair take
  - Refuse a drawn pair without a route; give byte-identical JSON for shuffled inputs and a hash that covers captions
    and follows the serialised document
  - Keep the bands of cluster keys that hold the path separator apart, place a caption whose preferred slots are all
    blocked, and keep every published line within the width budget of its box, a cut one ending in the ellipsis
  - Publish the Unassigned region with the key None after the authored clusters in regions and bands, never its layout
    key, and keep an authored cluster keyed like the old reserved string `_unassigned` apart from it

Design principles:
  - Projections are built in memory from the graph shape only (nodes, edges, clusters, weights)
  - Clearance and bounds are checked componentwise on the serialised geometry, the coordinates the page reads

This module does NOT:
  - Test the layout numerics (test_layout_*) or the projection of a project (test_outputs_graph_data)
"""

import dataclasses
import hashlib
import itertools
import json
import math
from collections.abc import Sequence
from typing import Any

import numpy as np
import pytest

from literature_evidence_map import layout
from literature_evidence_map.outputs import outputs_graph_data as graph_data
from literature_evidence_map.outputs import outputs_graph_layout as graph_layout

WEIGHTS = (("cites", 1.0), ("extends", 3.0))
_KINDS: dict[str, graph_data.NodeKind] = {"w": "work", "b": "block", "g": "group", "q": "question", "r": "resource"}
_TOLERANCE = 1e-9  # float slack of a width or height summed from published values
# A small square region enclosed by four larger ones (x, y, half side): every clear exterior slot is nearer to one of them.
_ENCLOSED = [(0.0, 0.0, 50.0), (450.0, 0.0, 200.0), (-450.0, 0.0, 200.0), (0.0, 450.0, 200.0), (0.0, -450.0, 200.0)]


def _square(x: float, y: float, half: float) -> np.ndarray:
    """Counter-clockwise square outline around (x, y)."""
    return np.array([[x - half, y - half], [x + half, y - half], [x + half, y + half], [x - half, y + half]])


def _graph(
    nodes: Sequence[tuple[str, str | None]], edges: list[tuple[str, str, str]], clusters: tuple[str | None, ...] = ("c1", "c2", "c3")
) -> graph_data.GraphData:
    """Projection with node (id, cluster; None: Unassigned) whose kind is the id's first letter, and edges (source, target, type)."""
    weight = dict(WEIGHTS)
    return graph_data.GraphData(
        title="T",
        language="en",
        labels=graph_data.Labels(unassigned="Unassigned"),
        edge_type_weights=WEIGHTS,
        clusters=tuple(graph_data.Cluster(key=key, label=f"Cluster {key} of the test map", short=key, size=0) for key in clusters),
        nodes=tuple(
            graph_data.GraphNode(
                id=ident,
                kind=_KINDS[ident[0]],
                key=ident,
                legacy_id=None,
                label=f"Label {ident} with several words in it",
                description="",
                cluster=cluster,
                hierarchy=_KINDS[ident[0]] in ("block", "group", "question"),
            )
            for ident, cluster in nodes
        ),
        edges=tuple(graph_data.GraphEdge(source=s, target=t, type=kind, weight=weight[kind], relations=()) for s, t, kind in edges),
        relations=(),
        evidence=(),
        chronology=(),
        diagnostics=graph_data.Diagnostics(self_references=(), invalid_references=()),
    )


def _spread() -> graph_data.GraphData:
    """Return an oversized cluster c1 (a chain of 40 works), a small c2 and c3, edges both ways between c1 and c2."""
    works = [f"w{i:02d}" for i in range(40)]
    nodes = [(work, "c1") for work in works] + [("b0", "c2"), ("b1", "c2"), ("g0", "c2"), ("q0", "c3"), ("r0", "c3")]
    edges = [(a, b, "cites") for a, b in itertools.pairwise(works)] + [("b0", "g0", "extends"), ("q0", "r0", "cites")]
    edges += [("w00", "b0", "extends"), ("b1", "w05", "cites"), ("w00", "b0", "cites"), ("b0", "q0", "cites")]
    return _graph(nodes, edges)


@pytest.fixture(scope="module")
def spread() -> tuple[graph_data.GraphData, graph_layout.OverviewGeometry]:
    graph = _spread()
    return graph, graph_layout.compute_overview(graph)


def _document(geometry: graph_layout.OverviewGeometry) -> dict[str, Any]:
    """Return the serialised geometry, as the page reads it."""
    return json.loads(graph_layout.to_json(geometry))


def _overlap(a: Sequence[float], b: Sequence[float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _inside(box: Sequence[float], bounds: Sequence[float]) -> bool:
    """Whether the bounds hold the box, compared componentwise."""
    return bounds[0] <= box[0] and bounds[1] <= box[1] and box[2] <= bounds[2] and box[3] <= bounds[3]


def _gap(box: Sequence[float], outline: np.ndarray) -> float:
    """Distance from the box to the convex outline; 0.0 means they meet."""
    return float(layout.outline.get_distances(np.array([box], dtype=np.float64), outline)[0])


def _assert_clear(geometry: graph_layout.OverviewGeometry) -> None:
    """Every published caption box misses every hit disc box, label box, other caption and other region; bounds hold all."""
    document = _document(geometry)
    nodes, regions = list(document["nodes"].values()), document["regions"]
    discs = [[n["x"] - n["hit_radius"], n["y"] - n["hit_radius"], n["x"] + n["hit_radius"], n["y"] + n["hit_radius"]] for n in nodes]
    labels = [node["box"] for node in nodes if node["box"] is not None]
    outlines = [np.array(region["outline"], dtype=np.float64) for region in regions]
    captions = [region["box"] for region in regions]
    assert all(box is not None for box in captions)
    extents = [[*outline.min(0), *outline.max(0)] for outline in outlines]
    assert all(_inside(box, document["bounds"]) for box in discs + labels + extents + captions)
    for index, caption in enumerate(captions):
        others = [other for other in range(len(regions)) if other != index]
        assert not any(_overlap(caption, box) for box in discs + labels)
        assert not any(_overlap(caption, captions[other]) for other in others)
        assert all(_gap(caption, outlines[other]) > 0 for other in others)


def _assert_no_overlaps(geometry: graph_layout.OverviewGeometry) -> None:
    """No two published discs or label boxes overlap and no published label box covers another node's disc."""
    for a, b in itertools.permutations(_document(geometry)["nodes"].values(), 2):
        assert math.hypot(a["x"] - b["x"], a["y"] - b["y"]) >= a["radius"] + b["radius"]
        if a["box"] is not None:
            nearest = np.clip([b["x"], b["y"]], a["box"][:2], a["box"][2:])
            assert math.hypot(nearest[0] - b["x"], nearest[1] - b["y"]) >= b["radius"]
            assert b["box"] is None or not _overlap(a["box"], b["box"])


def test_an_empty_projection_gives_the_empty_geometry_without_the_solver(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(_graph: object) -> None:
        raise AssertionError

    monkeypatch.setattr(layout.result, "compute_map_layout", refuse)
    geometry = graph_layout.compute_overview(_graph([], []))
    assert (geometry.bounds, geometry.nodes, geometry.regions, geometry.paths, geometry.bands) == (None, {}, (), {}, ())
    assert len(geometry.sha256) == 64


def test_a_singleton_gets_its_region_and_a_clear_caption() -> None:
    graph = _graph([("w0", "c1")], [])
    geometry = graph_layout.compute_overview(graph)
    assert [region.cluster for region in geometry.regions] == ["c1"]  # empty clusters get no geometry
    assert (geometry.nodes["w0"].lines, geometry.nodes["w0"].roles) == (("Label w0 with several words", "in it"), ("title", "title"))
    _assert_clear(geometry)


def test_the_sub_theme_of_any_node_reaches_the_layout_input_with_its_label_and_cluster() -> None:
    graph = _graph([("w0", "c1"), ("b0", "c1"), ("b1", "c1")], [("w0", "b0", "extends")], ("c1",))
    nodes = tuple(node if node.id == "b1" else dataclasses.replace(node, subtheme="Sub A", subtheme_key="c1a") for node in graph.nodes)
    prepared = graph_layout.get_layout_graph(dataclasses.replace(graph, nodes=nodes))
    assert {node.id: node.subtheme for node in prepared.nodes} == {"w0": "c1a", "b0": "c1a", "b1": None}  # a block follows like a work
    assert (prepared.subthemes["c1a"].label, prepared.subthemes["c1a"].cluster) == ("Sub A", "c1")


def test_a_work_label_is_the_block_of_title_citation_and_keywords() -> None:
    graph = _graph([("w0", "c1")], [], ("c1",))
    terms = ("Constraint Projection", "Learned Constraints", "Iterative Correction")
    empty: dict[str, Any] = dict.fromkeys(("authors", "method_tags", "also_clusters", "specific_terms", "code", "weights", "access"), ())
    empty |= dict.fromkeys(("year", "date", "doi", "url", "pdf", "tier", "area", "contribution", "method", "method_short", "links_note"))
    citation = "Rubanova, Sanchez-Gonzalez et al. (2022)"
    facts = graph_data.WorkFacts(
        title="Title", citation_label=citation, bibliography_found=True, core=False, keywords=(*terms, "Graphs"), display_keywords=terms, **empty
    )
    node = dataclasses.replace(graph.nodes[0], label="Constraint-based Graph Network Simulator", work=facts)
    published = graph_layout.compute_overview(dataclasses.replace(graph, nodes=(node,))).nodes["w0"]
    assert list(zip(published.roles, published.lines, strict=True)) == [  # as the page breaks it
        ("title", "Constraint-based Graph"),
        ("title", "Network Simulator"),
        ("citation", "Rubanova, Sanchez-Gonzalez et al."),
        ("citation", "(2022)"),
        ("keywords", "Constraint Projection"),
        ("keywords", "Learned Constraints"),
        ("keywords", "Iterative Correction +1"),
    ]


def test_a_disconnected_graph_gets_straight_paths_and_no_band() -> None:
    graph = _graph([("w0", "c1"), ("w1", "c1"), ("w2", "c1"), ("w3", "c2"), ("w4", "c2")], [("w0", "w1", "cites"), ("w3", "w4", "extends")])
    geometry = graph_layout.compute_overview(graph)
    assert geometry.bands == ()
    assert sorted(geometry.paths) == ["w0|w1", "w3|w4"]
    assert all(len(path) == 2 for path in geometry.paths.values())
    _assert_no_overlaps(geometry)
    _assert_clear(geometry)


def test_an_oversized_cluster_keeps_nodes_and_labels_apart(spread: tuple[graph_data.GraphData, graph_layout.OverviewGeometry]) -> None:
    _assert_no_overlaps(spread[1])


def test_captions_keep_clear_of_nodes_labels_captions_and_other_regions(spread: tuple[graph_data.GraphData, graph_layout.OverviewGeometry]) -> None:
    _assert_clear(spread[1])


def test_one_band_per_cluster_pair_keeps_its_directed_members(spread: tuple[graph_data.GraphData, graph_layout.OverviewGeometry]) -> None:
    geometry = spread[1]
    assert [band.clusters for band in geometry.bands] == [("c1", "c2"), ("c2", "c3")]
    band = geometry.bands[0]
    assert band.pairs == ("b1|w05", "w00|b0")  # both directions, each as recorded; two records share w00|b0
    assert dict(band.types) == {"cites": 2, "extends": 1}
    assert len(band.path) == 2
    assert all(len(geometry.paths[pair]) > 2 for pair in band.pairs)  # bundled routes
    assert len(geometry.paths["w00|w01"]) == 2  # straight inside a cluster


def test_a_band_leaves_each_region_at_the_port_the_routes_of_its_pair_take(monkeypatch: pytest.MonkeyPatch) -> None:
    route, port, round_ = layout.bundling.compute_bundled_paths, layout.bundling.get_port, layout.bundling.round_coordinate
    routing: list[bool] = [False]
    taken: set[tuple[float, float]] = set()  # the ports the router puts into the control points of its routes

    def record(own: np.ndarray, other: np.ndarray) -> np.ndarray:
        point = port(own, other)
        if routing[0]:
            taken.add((round_(float(point[0])), round_(float(point[1]))))
        return point

    def routed(graph: layout.graph.LayoutGraph, positions: np.ndarray, regions: Sequence[np.ndarray]) -> dict[str, layout.bundling.Path]:
        routing[0] = True
        try:
            return route(graph, positions, regions)
        finally:
            routing[0] = False

    monkeypatch.setattr(layout.bundling, "get_port", record)
    monkeypatch.setattr(layout.bundling, "compute_bundled_paths", routed)
    geometry = graph_layout.compute_overview(_spread())
    assert len(geometry.bands) == 2
    assert taken == {point for band in geometry.bands for point in band.path}


def test_cluster_keys_holding_the_path_separator_keep_their_bands_apart() -> None:
    clusters = ("a", "a|b", "b|c", "c")  # joined with "|", the pairs (a, b|c) and (a|b, c) would both read a|b|c
    graph = _graph([("w0", "a"), ("w1", "a|b"), ("w2", "b|c"), ("w3", "c")], [("w0", "w2", "cites"), ("w1", "w3", "extends")], clusters)
    geometry = graph_layout.compute_overview(graph)
    assert [(band.clusters, band.pairs) for band in geometry.bands] == [(("a", "b|c"), ("w0|w2",)), (("a|b", "c"), ("w1|w3",))]
    assert [region.cluster for region in geometry.regions] == list(clusters)


def test_the_unassigned_region_is_published_as_none_after_the_authored_clusters() -> None:
    nodes = [("w0", "c2"), ("w1", "c2"), ("w2", "c1"), ("w3", "c1"), ("w4", None), ("w5", None)]
    inside = [("w0", "w1", "cites"), ("w2", "w3", "cites"), ("w4", "w5", "cites")]
    across = [("w3", "w1", "cites"), ("w4", "w2", "extends"), ("w0", "w5", "cites")]  # c1-c2, None-c1, c2-None
    graph = _graph(nodes, inside + across, (None, "c2", "c1"))
    geometry = graph_layout.compute_overview(graph)
    text = graph_layout.to_json(geometry)
    document = json.loads(text)
    assert [region["cluster"] for region in document["regions"]] == ["c1", "c2", None]  # authored keys sorted, then None
    bands = [(band["clusters"], band["pairs"]) for band in document["bands"]]
    assert bands == [(["c1", "c2"], ["w3|w1"]), (["c1", None], ["w4|w2"]), (["c2", None], ["w0|w5"])]
    (internal,) = set(graph_layout.get_layout_graph(graph).clusters) - {"c1", "c2"}  # the Unassigned region's layout key
    assert internal not in text
    _assert_clear(geometry)


def test_an_authored_cluster_keyed_like_the_old_reserved_string_stays_apart_from_the_unassigned_region() -> None:
    graph = _graph([("w0", "_unassigned"), ("w1", None)], [("w0", "w1", "cites")], ("_unassigned", None))
    geometry = graph_layout.compute_overview(graph)
    assert [region.cluster for region in geometry.regions] == ["_unassigned", None]
    assert [(band.clusters, band.pairs) for band in geometry.bands] == [(("_unassigned", None), ("w0|w1",))]


def test_a_drawn_pair_without_route_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    original = layout.bundling.compute_bundled_paths

    def drop(graph: layout.graph.LayoutGraph, positions: np.ndarray, regions: Sequence[np.ndarray]) -> dict[str, layout.bundling.Path]:
        paths = original(graph, positions, regions)
        del paths["b1|w05"]
        return paths

    monkeypatch.setattr(layout.bundling, "compute_bundled_paths", drop)
    with pytest.raises(RuntimeError, match=r"no route, first: b1\|w05"):
        graph_layout.compute_overview(_spread())


@pytest.mark.parametrize(
    ("squares", "size", "gap", "blocked"),
    [([(0.0, 0.0, 10.0)], (10.0, 2.0), 1.0, [(-100.0, -100.0, 100.0, 100.0)]), (_ENCLOSED, (600.0, 300.0), 25.0, [])],
    ids=["every-preferred-slot-blocked", "enclosed-by-larger-regions"],
)
def test_a_caption_without_a_clear_preferred_slot_falls_back_to_a_clear_exterior_slot(
    squares: list[tuple[float, float, float]], size: tuple[float, float], gap: float, blocked: list[tuple[float, ...]]
) -> None:
    outlines = [_square(*square) for square in squares]
    box = graph_layout._caption(0, outlines, size, gap, np.array(blocked).reshape(-1, 4))
    assert box is not None
    grown = (box[0] - gap, box[1] - gap, box[2] + gap, box[3] + gap)
    assert (box[2] - box[0], box[3] - box[1]) == pytest.approx(size)
    assert _gap(box, outlines[0]) > 0  # outside its own region
    assert not any(_overlap(grown, other) for other in blocked)
    assert all(_gap(grown, other) > 0 for other in outlines[1:])


def test_every_line_fits_the_width_budget_of_its_published_box_and_a_cut_ends_in_the_ellipsis() -> None:
    graph = _graph([("w0", "c1")], [], ("c1",))
    node = dataclasses.replace(graph.nodes[0], label="W" * 40 + " Wide" * 30)
    cluster = dataclasses.replace(graph.clusters[0], label="Mmmm " * 20)
    document = _document(graph_layout.compute_overview(dataclasses.replace(graph, nodes=(node,), clusters=(cluster,))))
    (region,) = document["regions"]
    label = document["nodes"]["w0"]
    title = document["label_metrics"]["title"]
    assert label["lines"][0] == "W" * title["max_chars"]  # a longer word is broken
    for block, metrics in ((label, [title] * len(label["lines"])), (region, [document["caption_metrics"]] * len(region["lines"]))):
        x0, y0, x1, y1 = block["box"]
        budget = x1 - x0 - 2 * metrics[0]["halo"]  # the width budget of every line of the block (paint contract)
        assert len(block["lines"]) == metrics[0]["max_lines"]
        assert block["lines"][-1].endswith(graph_layout.ELLIPSIS)  # the cut text ends in the ellipsis ...
        assert all(len(line) <= item["max_chars"] for line, item in zip(block["lines"], metrics, strict=True))  # ... which counts within its line
        assert all(len(line) * item["char_width"] <= budget + _TOLERANCE for line, item in zip(block["lines"], metrics, strict=True))
        assert sum(item["line_height"] for item in metrics) <= y1 - y0 - 2 * metrics[0]["halo"] + _TOLERANCE


def test_shuffled_inputs_give_the_same_bytes_and_the_hash_covers_captions(spread: tuple[graph_data.GraphData, graph_layout.OverviewGeometry]) -> None:
    graph, geometry = spread
    shuffled = dataclasses.replace(graph, nodes=graph.nodes[::-1], edges=graph.edges[1::2] + graph.edges[::2], clusters=graph.clusters[::-1])
    assert graph_layout.to_json(graph_layout.compute_overview(shuffled)) == graph_layout.to_json(geometry)
    clusters = tuple(dataclasses.replace(cluster, label=f"Renamed {cluster.label}") for cluster in graph.clusters)
    renamed = graph_layout.compute_overview(dataclasses.replace(graph, clusters=clusters))
    assert renamed.nodes == geometry.nodes  # the layout does not read captions ...
    assert renamed.sha256 != geometry.sha256  # ... but the hash covers them


def test_the_published_hash_follows_the_serialised_document() -> None:
    geometry = graph_layout.compute_overview(_graph([("w0", "c1"), ("w1", "c2")], [("w0", "w1", "cites")]))
    before = _document(geometry)
    nodes = geometry.nodes
    assert isinstance(nodes, dict)
    del nodes["w1"]  # a caller changes a published mapping after the build
    after = _document(geometry)
    for document in (before, after):
        digest = document.pop("sha256")
        canonical = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        assert digest == hashlib.sha256(canonical.encode()).hexdigest()
    assert before != after
