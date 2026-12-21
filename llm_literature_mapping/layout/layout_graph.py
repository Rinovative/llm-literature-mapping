"""Validated input contract of the map layout and the pure quantities derived from it.

Responsibilities:
  - Parse the JSON form of a literature graph fail-closed into frozen dataclasses (nodes sorted by id,
    edges sorted by source, target and type, the optional sub-themes by key, each in its nodes' cluster, a node
    naming at most two) without touching the caller's document
  - Derive drawn pairs, pair weights, weighted cluster coupling, node boxes, label boxes and index arrays
    (cluster, sub-theme and second sub-theme per node)

Design principles:
  - The closed domain is validated once here; the numeric modules rely on it and never re-check
  - Numbers are bounded so the layout arithmetic stays finite; the bounds are compared before the float
    conversion, so no JSON integer can overflow
  - Errors name the field path: TypeError for a wrong JSON type, ValueError for every other violation
  - Every derived quantity is a pure function of the graph with a deterministic order

This module does NOT:
  - Read or write files, compute positions or know any layout constant
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, NoReturn

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.intp]

PATH_SEPARATOR = "|"  # joins source and target id in the key of a drawn pair
# Inclusive bounds of the numbers; they keep every product and sum of the layout numerics far from overflow.
MAX_GEOMETRY = 1e4  # pixels: largest radius, hit radius, label width and height, and label offset magnitude
MIN_WEIGHT, MAX_WEIGHT = 1e-3, 1e3  # range of an edge-type weight

_TOP_KEYS = frozenset({"clusters", "edge_type_weights", "label_offset", "nodes", "edges"})
_NODE_KEYS = frozenset({"id", "cluster", "hierarchy", "radius", "hit_radius", "label_width", "label_height"})
_EDGE_KEYS = frozenset({"source", "target", "type"})
_SUBTHEMES, _SUBTHEME = "subthemes", "subtheme"  # optional keys of the document and of a node (absent: no sub-themes)
_ALSO = "also_subtheme"  # optional key of a node: its second sub-theme


@dataclass(frozen=True, slots=True)
class LayoutNode:
    """One node: its cluster, hierarchy role, disc radii and label size.

    Attributes
    ----------
    id : str
        Unique identifier without the path separator.
    cluster : str
        Key of the topic cluster the node belongs to.
    hierarchy : bool
        True for guiding questions, method groups and building blocks (kept near the cluster centre).
    radius : float
        Radius of the drawn disc.
    hit_radius : float
        Radius of the hit area; the label starts right of it.
    label_width, label_height : float
        Size of the label box.
    subtheme : str | None
        Key of the node's sub-theme inside its cluster, None without one.
    also_subtheme : str | None
        Key of a second sub-theme of the same cluster (only beside `subtheme`, never equal to it), None without one.

    """

    id: str
    cluster: str
    hierarchy: bool
    radius: float
    hit_radius: float
    label_width: float
    label_height: float
    subtheme: str | None = None
    also_subtheme: str | None = None


@dataclass(frozen=True, slots=True)
class LayoutSubtheme:
    """A sub-theme: its caption label and the key of the cluster it lies in."""

    label: str
    cluster: str


@dataclass(frozen=True, slots=True)
class LayoutEdge:
    """One edge record: source and target node id and its edge type."""

    source: str
    target: str
    type: str


@dataclass(frozen=True, slots=True)
class LayoutGraph:
    """Immutable layout input.

    Attributes
    ----------
    clusters : Mapping[str, str]
        Cluster key to caption label.
    edge_type_weights : Mapping[str, float]
        Edge type to weight; a larger weight pulls the nodes closer together.
    label_dx, label_dy : float
        Offset of the label box from the node centre, in addition to the hit radius for x.
    nodes : tuple[LayoutNode, ...]
        Nodes sorted by id.
    edges : tuple[LayoutEdge, ...]
        Edge records sorted by source, target and type; duplicate and reverse records are kept.
    subthemes : Mapping[str, LayoutSubtheme]
        Sub-theme key to its label and cluster, sorted by key; every sub-theme has a node.

    """

    clusters: Mapping[str, str]
    edge_type_weights: Mapping[str, float]
    label_dx: float
    label_dy: float
    nodes: tuple[LayoutNode, ...]
    edges: tuple[LayoutEdge, ...]
    subthemes: Mapping[str, LayoutSubtheme] = MappingProxyType({})


def _wrong_type(path: str, expected: str, value: object) -> NoReturn:
    msg = f"{path}: expected {expected}, got {type(value).__name__}"
    raise TypeError(msg)


def _invalid(path: str, rule: str) -> NoReturn:
    msg = f"{path}: {rule}"
    raise ValueError(msg)


def _mapping(value: object, path: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        _wrong_type(path, "an object", value)
    return value


def _sequence(value: object, path: str) -> Sequence[Any]:
    if not isinstance(value, list | tuple):
        _wrong_type(path, "an array", value)
    return value


def _exact_keys(mapping: Mapping[str, Any], expected: frozenset[str], path: str) -> None:
    if set(mapping) != expected:
        _invalid(path, f"keys must be exactly {sorted(expected)}, got {sorted(map(str, mapping))}")


def _string(value: object, path: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        _wrong_type(path, "a string", value)
    if not value and not allow_empty:
        _invalid(path, "must not be empty")
    return value


def _number(value: object, path: str, low: float, high: float, *, low_open: bool = False) -> float:
    """Return a finite JSON number in [low, high] (low excluded if low_open) as a float.

    The bounds are compared with the original value before the float conversion, so an integer beyond the float
    range fails the upper bound instead of overflowing.
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        _wrong_type(path, "a number", value)
    if isinstance(value, float) and not math.isfinite(value):
        _invalid(path, "must be finite")
    if value <= low if low_open else value < low:
        _invalid(path, f"must be {'>' if low_open else '>='} {low:g}")
    if value > high:
        _invalid(path, f"must be <= {high:g}")
    return float(value)


def _parse_clusters(value: object) -> dict[str, str]:
    clusters = _mapping(value, "clusters")
    if not clusters:
        _invalid("clusters", "must not be empty")
    parsed: dict[str, str] = {}
    for key, entry in clusters.items():
        path = f"clusters.{key}"
        _string(key, f"clusters key {key!r}")
        record = _mapping(entry, path)
        _exact_keys(record, frozenset({"label"}), path)
        parsed[key] = _string(record["label"], f"{path}.label", allow_empty=True)
    return parsed


def _parse_weights(value: object) -> dict[str, float]:
    weights = _mapping(value, "edge_type_weights")
    parsed: dict[str, float] = {}
    for key, weight in weights.items():
        _string(key, f"edge_type_weights key {key!r}")
        parsed[key] = _number(weight, f"edge_type_weights.{key}", MIN_WEIGHT, MAX_WEIGHT)
    return parsed


def _parse_offset(value: object) -> tuple[float, float]:
    offset = _mapping(value, "label_offset")
    _exact_keys(offset, frozenset({"dx", "dy"}), "label_offset")
    return (
        _number(offset["dx"], "label_offset.dx", -MAX_GEOMETRY, MAX_GEOMETRY),
        _number(offset["dy"], "label_offset.dy", -MAX_GEOMETRY, MAX_GEOMETRY),
    )


def _parse_subthemes(value: object, clusters: Mapping[str, str]) -> dict[str, LayoutSubtheme]:
    subthemes = _mapping(value, _SUBTHEMES)
    parsed: dict[str, LayoutSubtheme] = {}
    for key, entry in subthemes.items():
        path = f"{_SUBTHEMES}.{key}"
        _string(key, f"{_SUBTHEMES} key {key!r}")
        record = _mapping(entry, path)
        _exact_keys(record, frozenset({"label", "cluster"}), path)
        cluster = _string(record["cluster"], f"{path}.cluster")
        if cluster not in clusters:
            _invalid(f"{path}.cluster", f"unknown cluster {cluster!r}")
        parsed[key] = LayoutSubtheme(label=_string(record["label"], f"{path}.label", allow_empty=True), cluster=cluster)
    return parsed


def _parse_node(value: object, path: str, clusters: Mapping[str, str], subthemes: Mapping[str, LayoutSubtheme]) -> LayoutNode:
    entry = _mapping(value, path)
    _exact_keys(entry, _NODE_KEYS | ({_SUBTHEME, _ALSO} & set(entry)), path)
    node_id = _string(entry["id"], f"{path}.id")
    if PATH_SEPARATOR in node_id:
        _invalid(f"{path}.id", f"must not contain {PATH_SEPARATOR!r}")
    cluster = _string(entry["cluster"], f"{path}.cluster")
    if cluster not in clusters:
        _invalid(f"{path}.cluster", f"unknown cluster {cluster!r}")
    hierarchy = entry["hierarchy"]
    if not isinstance(hierarchy, bool):
        _wrong_type(f"{path}.hierarchy", "a boolean", hierarchy)
    subtheme = None
    if _SUBTHEME in entry:
        subtheme = _string(entry[_SUBTHEME], f"{path}.{_SUBTHEME}")
        if subtheme not in subthemes:
            _invalid(f"{path}.{_SUBTHEME}", f"unknown sub-theme {subtheme!r}")
        if subthemes[subtheme].cluster != cluster:
            _invalid(f"{path}.{_SUBTHEME}", f"sub-theme {subtheme!r} lies in cluster {subthemes[subtheme].cluster!r}, not in {cluster!r}")
    also = None
    if _ALSO in entry:
        also, where = _string(entry[_ALSO], f"{path}.{_ALSO}"), f"{path}.{_ALSO}"
        if subtheme is None:
            _invalid(where, "needs a first sub-theme under 'subtheme'")
        if also not in subthemes:
            _invalid(where, f"unknown second sub-theme {also!r}")
        if subthemes[also].cluster != cluster:
            _invalid(where, f"second sub-theme {also!r} lies in cluster {subthemes[also].cluster!r}, not in {cluster!r}")
        if also == subtheme:
            _invalid(where, f"second sub-theme {also!r} repeats the first")
    return LayoutNode(
        id=node_id,
        cluster=cluster,
        hierarchy=hierarchy,
        radius=_number(entry["radius"], f"{path}.radius", 0.0, MAX_GEOMETRY, low_open=True),
        hit_radius=_number(entry["hit_radius"], f"{path}.hit_radius", 0.0, MAX_GEOMETRY, low_open=True),
        label_width=_number(entry["label_width"], f"{path}.label_width", 0.0, MAX_GEOMETRY),
        label_height=_number(entry["label_height"], f"{path}.label_height", 0.0, MAX_GEOMETRY),
        subtheme=subtheme,
        also_subtheme=also,
    )


def _parse_nodes(value: object, clusters: Mapping[str, str], subthemes: Mapping[str, LayoutSubtheme]) -> list[LayoutNode]:
    entries = _sequence(value, "nodes")
    if not entries:
        _invalid("nodes", "must not be empty")
    nodes = [_parse_node(entry, f"nodes[{i}]", clusters, subthemes) for i, entry in enumerate(entries)]
    seen: set[str] = set()
    for i, node in enumerate(nodes):
        if node.id in seen:
            _invalid(f"nodes[{i}].id", f"duplicate id {node.id!r}")
        seen.add(node.id)
    return nodes


def _parse_endpoint(value: object, path: str, node_ids: set[str]) -> str:
    node_id = _string(value, path)
    if node_id not in node_ids:
        _invalid(path, f"unknown node id {node_id!r}")
    return node_id


def _parse_edge(value: object, path: str, node_ids: set[str], weights: Mapping[str, float]) -> LayoutEdge:
    entry = _mapping(value, path)
    _exact_keys(entry, _EDGE_KEYS, path)
    source = _parse_endpoint(entry["source"], f"{path}.source", node_ids)
    target = _parse_endpoint(entry["target"], f"{path}.target", node_ids)
    if source == target:
        _invalid(path, "source and target must differ")
    edge_type = _string(entry["type"], f"{path}.type")
    if edge_type not in weights:
        _invalid(f"{path}.type", f"unknown edge type {edge_type!r}")
    return LayoutEdge(source=source, target=target, type=edge_type)


def parse_graph(document: Mapping[str, Any]) -> LayoutGraph:
    """Validate the JSON form of a literature graph and copy it into a `LayoutGraph`.

    Parameters
    ----------
    document : Mapping[str, Any]
        Object with exactly the keys ``clusters``, ``edge_type_weights``, ``label_offset``, ``nodes`` and
        ``edges``, optionally ``subthemes`` (key to ``label`` and ``cluster``), as `json.loads` returns it; a node
        optionally names its sub-theme under ``subtheme`` and, beside it, a second one under ``also_subtheme``. It is
        never mutated.

    Returns
    -------
    LayoutGraph
        Immutable graph with nodes sorted by id and edges sorted by (source, target, type).

    Raises
    ------
    TypeError
        A value has the wrong JSON type (a boolean is never a number); the message names the field path.
    ValueError
        Any other violation of the closed domain (keys, emptiness, ranges, references, uniqueness, a node's
        sub-theme in another cluster than the node, a second sub-theme without a first or equal to it); the message
        names the field path and, for a range, the violated bound.

    Notes
    -----
    Radii are in (0, MAX_GEOMETRY], label sizes in [0, MAX_GEOMETRY], both label offsets in
    [-MAX_GEOMETRY, MAX_GEOMETRY] and edge-type weights in [MIN_WEIGHT, MAX_WEIGHT].

    """
    top = _mapping(document, "document")
    _exact_keys(top, _TOP_KEYS | ({_SUBTHEMES} & set(top)), "document")
    clusters = _parse_clusters(top["clusters"])
    weights = _parse_weights(top["edge_type_weights"])
    label_dx, label_dy = _parse_offset(top["label_offset"])
    subthemes = _parse_subthemes(top.get(_SUBTHEMES, {}), clusters)
    nodes = _parse_nodes(top["nodes"], clusters, subthemes)
    node_ids = {node.id for node in nodes}
    edge_entries = _sequence(top["edges"], "edges")
    edges = [_parse_edge(entry, f"edges[{i}]", node_ids, weights) for i, entry in enumerate(edge_entries)]
    empty = sorted(set(clusters) - {node.cluster for node in nodes})
    if empty:
        _invalid(f"clusters.{empty[0]}", "cluster has no node")
    unused = sorted(set(subthemes) - {key for node in nodes for key in (node.subtheme, node.also_subtheme)})
    if unused:
        _invalid(f"{_SUBTHEMES}.{unused[0]}", "sub-theme has no node")
    return LayoutGraph(
        clusters=MappingProxyType(dict(sorted(clusters.items()))),
        edge_type_weights=MappingProxyType(dict(sorted(weights.items()))),
        label_dx=label_dx,
        label_dy=label_dy,
        nodes=tuple(sorted(nodes, key=lambda node: node.id)),
        edges=tuple(sorted(edges, key=lambda edge: (edge.source, edge.target, edge.type))),
        subthemes=MappingProxyType(dict(sorted(subthemes.items()))),
    )


def get_drawn_pairs(graph: LayoutGraph) -> tuple[tuple[str, str], ...]:
    """Return the sorted unique ``(source, target)`` pairs of the edge records, direction as recorded."""
    return tuple(sorted({(edge.source, edge.target) for edge in graph.edges}))


def get_pair_weights(graph: LayoutGraph) -> dict[tuple[str, str], float]:
    """Return the weight of every drawn pair: the largest type weight among the records joining its nodes.

    Records in either direction count, so a pair and its reverse pair carry the same weight.
    """
    best: dict[tuple[str, str], float] = {}
    for edge in graph.edges:
        key = (min(edge.source, edge.target), max(edge.source, edge.target))
        best[key] = max(best.get(key, 0.0), graph.edge_type_weights[edge.type])
    return {pair: best[min(pair), max(pair)] for pair in get_drawn_pairs(graph)}


def get_cluster_coupling(graph: LayoutGraph) -> dict[tuple[str, str], float]:
    """Return the summed type weight of the edge records between two different clusters.

    Keys are sorted cluster-key pairs; edges inside a cluster do not count and every record counts once.
    """
    cluster_of = {node.id: node.cluster for node in graph.nodes}
    total: dict[tuple[str, str], float] = {}
    for edge in graph.edges:
        a, b = cluster_of[edge.source], cluster_of[edge.target]
        if a != b:
            key = (min(a, b), max(a, b))
            total[key] = total.get(key, 0.0) + graph.edge_type_weights[edge.type]
    return dict(sorted(total.items()))


def get_cluster_indices(graph: LayoutGraph) -> IntArray:
    """Return the index of every node's cluster in the sorted cluster keys (graph node order)."""
    index = {key: i for i, key in enumerate(sorted(graph.clusters))}
    return np.array([index[node.cluster] for node in graph.nodes], dtype=np.intp)


def get_subtheme_indices(graph: LayoutGraph) -> IntArray:
    """Return the index of every node's sub-theme in the sorted sub-theme keys, -1 without one (graph node order)."""
    index = {key: i for i, key in enumerate(graph.subthemes)}
    return np.array([-1 if node.subtheme is None else index[node.subtheme] for node in graph.nodes], dtype=np.intp)


def get_also_subtheme_indices(graph: LayoutGraph) -> IntArray:
    """Return the index of every node's second sub-theme in the sorted sub-theme keys, -1 without one (graph node order)."""
    index = {key: i for i, key in enumerate(graph.subthemes)}
    return np.array([-1 if node.also_subtheme is None else index[node.also_subtheme] for node in graph.nodes], dtype=np.intp)


def get_pair_indices(graph: LayoutGraph) -> IntArray:
    """Return the drawn pairs as rows of node indices (m x 2), in the order of `get_drawn_pairs`."""
    index = {node.id: i for i, node in enumerate(graph.nodes)}
    rows = [(index[source], index[target]) for source, target in get_drawn_pairs(graph)]
    return np.array(rows, dtype=np.intp).reshape(-1, 2)


def get_node_boxes(graph: LayoutGraph) -> FloatArray:
    """Return per node the box (x0, y0, x1, y1) relative to its centre: the union of the disc box and the label box."""
    dx, dy = graph.label_dx, graph.label_dy
    return np.array(
        [
            [
                min(-node.radius, node.hit_radius + dx),
                min(-node.radius, dy),
                max(node.radius, node.hit_radius + dx + node.label_width),
                max(node.radius, dy + node.label_height),
            ]
            for node in graph.nodes
        ],
        dtype=np.float64,
    )


def get_label_boxes(graph: LayoutGraph, positions: FloatArray) -> FloatArray:
    """Return the absolute label boxes (x0, y0, x1, y1) for node positions (n x 2, graph node order)."""
    hit = np.array([node.hit_radius for node in graph.nodes], dtype=np.float64)
    width = np.array([node.label_width for node in graph.nodes], dtype=np.float64)
    height = np.array([node.label_height for node in graph.nodes], dtype=np.float64)
    x0 = positions[:, 0] + hit + graph.label_dx
    y0 = positions[:, 1] + graph.label_dy
    return np.stack([x0, y0, x0 + width, y0 + height], axis=1)
