"""Tests of the map layout on small synthetic graphs: determinism, document contract, paths and quality.

Responsibilities:
  - Check that the layout is reproducible and independent of the input order, and that its document
    carries a position for every node, the drawn-pair paths and a hash over exactly positions and paths
  - Check path geometry (straight inside a cluster, trimmed at the node circles between clusters) and the
    overlap and aspect guarantees on the synthetic graph, plus the single-cluster and edge-free graphs
  - Check that non-finite numerics raise instead of being rounded and hashed

Design principles:
  - One synthetic graph (conftest.py) with the structural special cases; the layout is computed once per
    session and only the reruns that a test needs are added

This module does NOT:
  - Test the D7 acceptance on the real projects (test_layout_projects) or the metric counters (test_layout_metrics)
"""

import hashlib
import json
import math
from typing import Any

import numpy as np
import pytest

from llm_literature_mapping import layout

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
    assert list(document) == ["positions", "regions", "paths", "sha256"]
    assert set(document["positions"]) == {node.id for node in graph.nodes}
    assert list(document["regions"]) == sorted(graph.clusters)
    assert set(document["regions"]["alpha"]) == {"x", "y", "rx", "ry", "label"}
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


def test_non_finite_numerics_are_refused_before_rounding_and_hashing(
    monkeypatch: pytest.MonkeyPatch,
    synthetic_layout: tuple[layout.graph.LayoutGraph, layout.result.MapLayout],
) -> None:
    graph, _ = synthetic_layout
    positions = np.arange(2.0 * len(graph.nodes)).reshape(-1, 2) * 100.0
    positions[0, 0] = np.nan
    regions = np.tile([0.0, 0.0, 50.0, 50.0], (len(graph.clusters), 1))
    monkeypatch.setattr(layout.twostage, "compute_twostage_layout", lambda _graph: (positions, regions))

    def _route(*_args: object) -> None:
        pytest.fail("the bundler must not see non-finite positions")

    monkeypatch.setattr(layout.bundling, "compute_bundled_paths", _route)
    with pytest.raises(RuntimeError, match="must be finite before routing"):
        layout.result.compute_map_layout(graph)
