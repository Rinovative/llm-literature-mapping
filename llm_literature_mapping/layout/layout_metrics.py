"""Quality metrics of a map layout, measured on its rounded positions.

Responsibilities:
  - Count disc overlaps, label-box overlaps and labels covering another node's disc
  - Count edge crossings on the straight centre-to-centre segments of the drawn pairs
  - Report the edge-length spread, the cluster separation (mean silhouette) and the aspect of the bounding box
  - Report the share of sub-theme members lying inside the outline of a sub-theme of their cluster they do not name

Design principles:
  - Metrics are a pure function of the graph and the published layout; floats are rounded to three decimals
  - Crossings use proper intersections only; segments sharing a node are excluded

This module does NOT:
  - Compute or alter a layout, judge thresholds or write files
"""

from dataclasses import dataclass

import numpy as np

from . import layout_graph as inputs
from . import layout_outline as outline
from . import layout_result as result

CHUNK = 256  # segments compared with all others per crossing pass (bounds the pairwise arrays)
METRIC_DECIMALS = 3
MIN_CLUSTERS = 2  # the silhouette compares a node's cluster with another one
_EPS = 1e-12


@dataclass(frozen=True, slots=True)
class LayoutMetrics:
    """Layout quality of one graph.

    Attributes
    ----------
    disc_overlaps : int
        Node pairs whose discs overlap.
    label_overlaps : int
        Node pairs whose label boxes overlap.
    labels_covering_discs : int
        Pairs of a label box and another node's disc that overlap.
    crossings : int
        Proper crossings between straight segments of the drawn pairs.
    edge_length_mean, edge_length_cv : float
        Mean and coefficient of variation of the edge lengths, normalised by the median nearest-neighbour
        spacing; 0.0 for a graph without edges, both nan when that spacing is zero (coincident nodes) and
        the coefficient nan when every drawn pair is coincident.
    silhouette : float
        Mean silhouette of the node positions by cluster; 0.0 for a single cluster.
    aspect : float
        Width over height of the bounding box of discs and labels.
    subtheme_intrusion : float
        Share of the sub-theme members whose position lies inside (or on) the outline of a sub-theme of the same cluster
        that they name neither as sub-theme nor as second sub-theme; 0.0 without sub-themes.

    """

    disc_overlaps: int
    label_overlaps: int
    labels_covering_discs: int
    crossings: int
    edge_length_mean: float
    edge_length_cv: float
    silhouette: float
    aspect: float
    subtheme_intrusion: float


def _orient(p: inputs.FloatArray, q: inputs.FloatArray, r: inputs.FloatArray) -> inputs.FloatArray:
    return np.sign((q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0]))


def _count_crossings(start: inputs.FloatArray, end: inputs.FloatArray, pairs: inputs.IntArray) -> int:
    """Proper crossings among the segments start[k]-end[k]; segments sharing a node are skipped."""
    total = 0
    m = len(start)
    for first in range(0, m, CHUNK):
        i = np.arange(first, min(first + CHUNK, m))[:, None]
        j = np.arange(m)[None, :]
        a, b = start[i], end[i]
        c, d = start[j], end[j]
        hit = (_orient(a, b, c) * _orient(a, b, d) < 0) & (_orient(c, d, a) * _orient(c, d, b) < 0)
        shared = (pairs[i, 0] == pairs[j, 0]) | (pairs[i, 0] == pairs[j, 1]) | (pairs[i, 1] == pairs[j, 0]) | (pairs[i, 1] == pairs[j, 1])
        total += int((hit & ~shared & (j > i)).sum())
    return total


def _silhouette(positions: inputs.FloatArray, cluster_of: inputs.IntArray) -> float:
    """Mean silhouette of the positions by cluster (a node alone in its cluster scores 0)."""
    keys = np.unique(cluster_of)
    if len(keys) < MIN_CLUSTERS:
        return 0.0
    dist = np.hypot(*(positions[:, None, :] - positions[None, :, :]).transpose(2, 0, 1))
    total = np.stack([dist[:, cluster_of == k].sum(1) for k in keys], 1)
    size = np.array([(cluster_of == k).sum() for k in keys], dtype=np.float64)
    own = np.searchsorted(keys, cluster_of)
    others = size[own] - 1
    rows = np.arange(len(positions))
    a = np.where(others > 0, total[rows, own] / np.maximum(others, 1), 0.0)
    total = total / size
    total[rows, own] = np.inf
    b = total.min(1)
    s = np.where(others > 0, (b - a) / np.maximum(np.maximum(a, b), _EPS), 0.0)
    return float(s.mean())


def _label_conflicts(positions: inputs.FloatArray, radius: inputs.FloatArray, labels: inputs.FloatArray) -> tuple[int, int]:
    """Return the number of overlapping label-box pairs and of (label, other node's disc) overlaps."""
    first, second = np.triu_indices(len(positions), 1)
    overlap_x = np.clip(np.minimum(labels[first, 2], labels[second, 2]) - np.maximum(labels[first, 0], labels[second, 0]), 0, None)
    overlap_y = np.clip(np.minimum(labels[first, 3], labels[second, 3]) - np.maximum(labels[first, 1], labels[second, 1]), 0, None)
    nearest_x = np.clip(positions[None, :, 0], labels[:, None, 0], labels[:, None, 2])  # label i, disc j
    nearest_y = np.clip(positions[None, :, 1], labels[:, None, 1], labels[:, None, 3])
    gap = np.hypot(nearest_x - positions[None, :, 0], nearest_y - positions[None, :, 1])
    covers = (gap < radius[None, :]) & ~np.eye(len(positions), dtype=bool)
    return int((overlap_x * overlap_y > 0).sum()), int(covers.sum())


def _edge_length_statistics(positions: inputs.FloatArray, pairs: inputs.IntArray) -> tuple[float, float]:
    """Mean and coefficient of variation of the straight edge lengths over the median nearest-neighbour spacing."""
    if not len(pairs):
        return 0.0, 0.0
    spacing_matrix = np.hypot(*(positions[:, None, :] - positions[None, :, :]).transpose(2, 0, 1))
    np.fill_diagonal(spacing_matrix, np.inf)
    spacing = float(np.median(spacing_matrix.min(1)))
    if spacing == 0.0:  # coincident nodes leave no length scale to normalise by
        return np.nan, np.nan
    length = np.hypot(*(positions[pairs[:, 0]] - positions[pairs[:, 1]]).T) / spacing
    mean = float(length.mean())
    if mean == 0.0:  # every drawn pair is coincident: the spread has no scale either
        return mean, np.nan
    return mean, float(length.std() / mean)


def _subtheme_intrusion(graph: inputs.LayoutGraph, layout: result.MapLayout) -> float:
    """Share of the sub-theme members inside the outline of a sub-theme of their cluster they do not name (0.0 without members)."""
    members = [node for node in graph.nodes if node.subtheme is not None]
    if not members:
        return 0.0
    outlines = {key: np.array(region.outline, dtype=np.float64) for key, region in layout.subregions.items()}

    def intrudes(node: inputs.LayoutNode) -> bool:
        point = np.array([layout.positions[node.id] * 2], dtype=np.float64)  # the position as a rect of zero size
        return any(
            key not in (node.subtheme, node.also_subtheme)
            and region.cluster == node.cluster
            and outline.get_distances(point, outlines[key])[0] == 0.0
            for key, region in layout.subregions.items()
        )

    return sum(map(intrudes, members)) / len(members)


def measure_layout(graph: inputs.LayoutGraph, layout: result.MapLayout) -> LayoutMetrics:
    """Measure the quality of a layout on its rounded positions.

    Parameters
    ----------
    graph : LayoutGraph
        Validated layout input the layout was computed for.
    layout : MapLayout
        Layout holding a position for every node of the graph.

    Returns
    -------
    LayoutMetrics
        Counts, edge-length statistics, silhouette and aspect, floats rounded to three decimals.

    """
    positions = np.array([layout.positions[node.id] for node in graph.nodes], dtype=np.float64)
    radius = np.array([node.radius for node in graph.nodes], dtype=np.float64)
    labels = inputs.get_label_boxes(graph, positions)
    first, second = np.triu_indices(len(positions), 1)
    dist = np.hypot(*(positions[first] - positions[second]).T)
    pairs = inputs.get_pair_indices(graph)
    label_overlaps, labels_covering_discs = _label_conflicts(positions, radius, labels)
    length_mean, length_cv = _edge_length_statistics(positions, pairs)
    x0 = min((positions[:, 0] - radius).min(), labels[:, 0].min())
    x1 = max((positions[:, 0] + radius).max(), labels[:, 2].max())
    y0 = min((positions[:, 1] - radius).min(), labels[:, 1].min())
    y1 = max((positions[:, 1] + radius).max(), labels[:, 3].max())
    return LayoutMetrics(
        disc_overlaps=int((dist < radius[first] + radius[second]).sum()),
        label_overlaps=label_overlaps,
        labels_covering_discs=labels_covering_discs,
        crossings=_count_crossings(positions[pairs[:, 0]], positions[pairs[:, 1]], pairs),
        edge_length_mean=round(length_mean, METRIC_DECIMALS),
        edge_length_cv=round(length_cv, METRIC_DECIMALS),
        silhouette=round(_silhouette(positions, inputs.get_cluster_indices(graph)), METRIC_DECIMALS),
        aspect=round(float((x1 - x0) / (y1 - y0)), METRIC_DECIMALS),
        subtheme_intrusion=round(_subtheme_intrusion(graph, layout), METRIC_DECIMALS),
    )
