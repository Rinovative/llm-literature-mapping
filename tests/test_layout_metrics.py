"""Tests of the layout quality metrics on hand-built layouts, one counter at a time.

Responsibilities:
  - Check each counter (disc overlaps, label overlaps, labels covering discs, crossings) on a layout in
    which only that conflict exists
  - Check the edge-length statistics (equal and unequal edges, undefined for coincident nodes), the
    silhouette of separated clusters, the bounding-box aspect and the share of sub-theme members inside
    the outline of a sub-theme they do not name (their second sub-theme's outline is none)

Design principles:
  - Layouts are constructed directly as `MapLayout` with exact coordinates, so the expected values are
    derived by hand and no layout computation runs
  - Nodes have radius 2 and hit radius 3; a label box starts 13 right of and 10 above its node centre and
    is empty unless the test gives it a size

This module does NOT:
  - Compute a layout or test the layout thresholds (test_layout_projects)
"""

import math
from collections.abc import Mapping, Sequence

import pytest

from literature_evidence_map import layout

_Node = tuple[str, float, float]  # id, x, y


def _measure(
    nodes: Sequence[_Node],
    edges: Sequence[tuple[str, str]] = (),
    *,
    labels: Mapping[str, tuple[float, float]] | None = None,
    second_cluster: Sequence[str] = (),
) -> layout.metrics.LayoutMetrics:
    """Measure the layout of the nodes; `labels` gives label sizes by node id, `second_cluster` the ids of cluster d."""
    sizes = labels or {}
    document = {
        "clusters": {"c": {"label": "C"}, "d": {"label": "D"}},
        "edge_type_weights": {"t": 1},
        "label_offset": {"dx": 10, "dy": -10},
        "nodes": [
            {
                "id": node_id,
                "cluster": "d" if node_id in second_cluster else "c",
                "hierarchy": False,
                "radius": 2,
                "hit_radius": 3,
                "label_width": sizes.get(node_id, (0, 0))[0],
                "label_height": sizes.get(node_id, (0, 0))[1],
            }
            for node_id, _, _ in nodes
        ],
        "edges": [{"source": source, "target": target, "type": "t"} for source, target in edges],
    }
    if not second_cluster:
        del document["clusters"]["d"]
    graph = layout.graph.parse_graph(document)
    placed = layout.result.MapLayout(positions={node_id: (x, y) for node_id, x, y in nodes}, regions={}, paths={}, sha256="")
    return layout.metrics.measure_layout(graph, placed)


def _conflicts(metrics: layout.metrics.LayoutMetrics) -> tuple[int, int, int]:
    return metrics.disc_overlaps, metrics.label_overlaps, metrics.labels_covering_discs


def test_overlapping_discs_count_once_per_pair() -> None:
    assert _conflicts(_measure([("a", 0, 0), ("b", 3, 0), ("c", 100, 0)])) == (1, 0, 0)


def test_two_overlapping_labels_count_once() -> None:
    metrics = _measure([("a", 0, 0), ("b", 0, 5)], labels={"a": (100, 20), "b": (100, 20)})
    assert _conflicts(metrics) == (0, 1, 0)


def test_label_over_another_nodes_disc_counts() -> None:
    metrics = _measure([("a", 0, 0), ("b", 50, 0)], labels={"a": (100, 20)})  # a's label spans x 13 to 113, y -10 to 10
    assert _conflicts(metrics) == (0, 0, 1)


def test_crossing_segments_count_once_and_segments_sharing_a_node_do_not() -> None:
    square = [("a", 0, 0), ("b", 100, 100), ("c", 0, 100), ("d", 100, 0)]
    assert _measure(square, [("a", "b"), ("c", "d")]).crossings == 1
    star = [("x", 50, 50), ("a", 0, 0), ("b", 100, 0), ("c", 50, 100)]
    assert _measure(star, [("x", "a"), ("x", "b"), ("x", "c")]).crossings == 0


def test_two_far_apart_clusters_give_a_silhouette_close_to_one() -> None:
    nodes = [("n1", 0, 0), ("n2", 10, 0), ("n3", 10000, 0), ("n4", 10010, 0)]
    assert _measure(nodes, second_cluster=["n3", "n4"]).silhouette == pytest.approx(1.0, abs=0.01)


def test_edge_length_statistics_and_aspect() -> None:
    nodes = [("a", 0, 0), ("b", 10, 0), ("c", 20, 0)]
    metrics = _measure(nodes, [("a", "b"), ("b", "c")])
    assert (metrics.edge_length_mean, metrics.edge_length_cv) == (1.0, 0.0)  # both edges equal the nearest-neighbour spacing
    assert _measure(nodes).edge_length_mean == 0.0  # no edges
    assert metrics.aspect == pytest.approx(35 / 12, abs=0.001)  # discs and empty labels: x from -2 to 33, y from -10 to 2


def test_unequal_edge_lengths_give_their_normalised_mean_and_cv() -> None:
    metrics = _measure([("a", 0, 0), ("b", 10, 0), ("c", 30, 0)], [("a", "b"), ("b", "c")])
    assert (metrics.edge_length_mean, metrics.edge_length_cv) == (1.5, 0.333)  # lengths 1 and 2 over the median spacing 10


def test_a_member_inside_another_sub_themes_region_counts_toward_the_intrusion_share() -> None:
    node = {"cluster": "c", "hierarchy": False, "radius": 2, "hit_radius": 3, "label_width": 0, "label_height": 0}
    graph = layout.graph.parse_graph(
        {
            "clusters": {"c": {"label": "C"}},
            "edge_type_weights": {},
            "label_offset": {"dx": 10, "dy": -10},
            "nodes": [
                node | {"id": "a", "subtheme": "s1"},
                node | {"id": "b", "subtheme": "s2"},
                node | {"id": "c", "subtheme": "s2"},
                node | {"id": "d"},
                node | {"id": "e", "subtheme": "s2", "also_subtheme": "s1"},
            ],
            "edges": [],
            "subthemes": {"s1": {"label": "S1", "cluster": "c"}, "s2": {"label": "S2", "cluster": "c"}},
        }
    )
    square = ((-50.0, -50.0), (50.0, -50.0), (50.0, 50.0), (-50.0, 50.0))  # counter-clockwise outlines
    band = ((-20.0, -30.0), (220.0, -30.0), (220.0, 30.0), (-20.0, 30.0))
    regions = {"s1": layout.result.MapSubregion(square, "S1", "c", (0.0, -62.0)), "s2": layout.result.MapSubregion(band, "S2", "c", (100.0, -42.0))}
    # a lies in s2's outline, d has no sub-theme, e lies in s1's outline, its second sub-theme: no intrusion
    positions = {"a": (0.0, 0.0), "b": (100.0, 0.0), "c": (200.0, 0.0), "d": (40.0, 0.0), "e": (30.0, 0.0)}
    placed = layout.result.MapLayout(positions=positions, regions={}, paths={}, sha256="", subregions=regions)
    assert layout.metrics.measure_layout(graph, placed).subtheme_intrusion == pytest.approx(1 / 4, abs=0.001)


@pytest.mark.filterwarnings("error")  # the undefined statistics must not come out of a numpy 0 / 0
def test_coincident_nodes_leave_the_edge_length_statistics_undefined() -> None:
    metrics = _measure([("a", 5, 5), ("b", 5, 5)], [("a", "b")])
    assert metrics.disc_overlaps == 1
    assert math.isnan(metrics.edge_length_mean)
    assert math.isnan(metrics.edge_length_cv)
    spread = _measure([("a", 5, 5), ("b", 5, 5), ("c", 15, 5), ("d", 25, 5), ("e", 35, 5)], [("a", "b")])
    assert spread.edge_length_mean == 0.0  # median spacing 10, the only edge has length 0
    assert math.isnan(spread.edge_length_cv)
