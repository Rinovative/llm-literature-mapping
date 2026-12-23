"""Shared fixtures of the layout tests: one small synthetic literature graph and its layout.

Responsibilities:
  - Build the synthetic graph document: four clusters (one with a single node), 30 nodes, one node without
    edges, one reverse pair, one pair with two edge types and edges inside and between clusters
  - Compute the layout of that graph once per session for the tests that only read it

Design principles:
  - The document is built from explicit rules without random numbers, so every test sees the same graph
  - Tests that modify a document receive a fresh copy; the shared layout is immutable

This module does NOT:
  - Hold assertions or the layout project fixtures (tests/fixtures/layout belongs to test_layout_projects)
"""

from typing import Any

import pytest

from literature_evidence_map import layout

_EDGE_TYPES = ("cites", "compares", "extends")
_CLUSTER_SIZES = {"alpha": 12, "beta": 9, "gamma": 8, "delta": 1}


def _edge(source: str, target: str, edge_type: str) -> dict[str, str]:
    return {"source": source, "target": target, "type": edge_type}


def build_synthetic_document() -> dict[str, Any]:
    """Return the synthetic graph document (JSON form, a fresh object on every call)."""
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []
    for key, size in _CLUSTER_SIZES.items():
        ids = [f"{key[0]}{i:02d}" for i in range(size)]
        for i, node_id in enumerate(ids):
            serial = len(nodes)
            nodes.append(
                {
                    "id": node_id,
                    "cluster": key,
                    "hierarchy": i == 0 and size > 1,
                    "radius": 5.0 + serial % 5,
                    "hit_radius": 12.0,
                    "label_width": 60.0 + 20.0 * (serial % 7),
                    "label_height": 30.0 + 12.0 * (serial % 4),
                }
            )
        connected = ids[:-1] if key == "gamma" else ids  # g07 stays without edges
        edges += [_edge(connected[i], connected[i + 1], _EDGE_TYPES[i % 3]) for i in range(len(connected) - 1)]
        edges += [_edge(connected[i], connected[i + 3], _EDGE_TYPES[(i + 1) % 3]) for i in range(0, len(connected) - 3, 2)]
    edges += [
        _edge("a01", "a00", "cites"),  # reverse of the chain edge a00 -> a01
        _edge("a02", "a03", "compares"),  # second type on the pair a02 -> a03 (the chain edge is "extends")
        _edge("a03", "b02", "cites"),
        _edge("a05", "g01", "extends"),
        _edge("a10", "b07", "extends"),
        _edge("b04", "g03", "cites"),
        _edge("g02", "a08", "compares"),
        _edge("d00", "a00", "extends"),
        _edge("d00", "b00", "cites"),
    ]
    return {
        "clusters": {key: {"label": f"Cluster {key}"} for key in _CLUSTER_SIZES},
        "edge_type_weights": {"cites": 1, "compares": 2, "extends": 3, "unused": 5},
        "label_offset": {"dx": 52, "dy": -14},
        "nodes": nodes,
        "edges": edges,
    }


@pytest.fixture
def synthetic_document() -> dict[str, Any]:
    """Return a fresh synthetic graph document that the test may modify."""
    return build_synthetic_document()


@pytest.fixture(scope="session")
def synthetic_layout() -> tuple[layout.graph.LayoutGraph, layout.result.MapLayout]:
    """Return the parsed synthetic graph and its layout, computed once per session."""
    graph = layout.graph.parse_graph(build_synthetic_document())
    return graph, layout.result.compute_map_layout(graph)
