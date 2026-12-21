"""Edge paths of the map layout: straight inside a cluster, bundled between clusters.

Responsibilities:
  - Route every drawn pair: a straight segment inside a cluster, otherwise the control polygon
    [source, port of the source region, port of the target region, target] straightened with beta and
    sampled as a clamped uniform cubic B-spline (d3.curveBasis)
  - Trim every path at both node circles and round its points to one decimal without repeated points

Design principles:
  - Closed form without iteration: the same positions and regions always give the same paths
  - A port is where the ray from a region outline's centroid toward the other region's centroid leaves the outline
    (the centroid of a convex polygon lies inside it, so the ray always leaves through one edge)

This module does NOT:
  - Compute positions or regions, draw bands or write files
"""

import math
from collections.abc import Sequence

import numpy as np

from . import layout_graph as inputs
from . import layout_outline as outline

BETA = 0.85  # straightening of the bundled control polygon (d3.curveBundle)
SAMPLES = 4  # per B-spline segment; four control points give 5 segments, hence 21 points
COORDINATE_DECIMALS = 1  # decimals of every published coordinate
_BASIS = np.array([[1, 4, 1, 0], [-3, 0, 3, 0], [3, -6, 3, 0], [-1, 3, -3, 1]], dtype=np.float64) / 6.0

Path = tuple[tuple[float, float], ...]


def round_coordinate(value: float) -> float:
    """Round to `COORDINATE_DECIMALS` decimals and turn -0.0 into 0.0."""
    return round(float(value), COORDINATE_DECIMALS) + 0.0


def get_port(own: inputs.FloatArray, other: inputs.FloatArray) -> inputs.FloatArray:
    """Return where the ray from the centroid of outline `own` toward the centroid of outline `other` leaves `own`.

    Both are convex counter-clockwise polygons (p x 2); the ray leaves through the first edge whose outward normal
    faces its direction.
    """
    centre = outline.get_centroid(own)
    direction = outline.get_centroid(other) - centre
    norm = float(np.hypot(direction[0], direction[1]))
    direction = direction / norm if norm > 0 else np.array([1.0, 0.0])
    edge = np.roll(own, -1, 0) - own
    normal = np.stack([edge[:, 1], -edge[:, 0]], 1)
    facing = normal @ direction
    reach = ((own - centre) * normal).sum(1)[facing > 0] / facing[facing > 0]
    return centre + float(reach.min()) * direction


def _basis(control: inputs.FloatArray) -> inputs.FloatArray:
    """Sample the clamped uniform cubic B-spline of the control points into a polyline."""
    padded = np.vstack([control[:1], control[:1], control, control[-1:], control[-1:]])
    t = np.arange(SAMPLES) / SAMPLES
    powers = np.stack([t**0, t, t**2, t**3], 1)
    segments = [powers @ _BASIS @ padded[i : i + 4] for i in range(len(padded) - 3)]
    return np.vstack([*segments, control[-1:]])


def _trim_start(points: inputs.FloatArray, centre: inputs.FloatArray, radius: float) -> inputs.FloatArray:
    """Cut the polyline's start at the circle (centre, radius)."""
    dist = np.hypot(*(points - centre).T)
    k = int(np.argmax(dist > radius))
    if k == 0:
        return points  # start already outside, or everything inside (overlapping discs)
    a, f = points[k - 1], points[k] - points[k - 1]
    e = a - centre
    qa, qb, qc = f @ f, 2 * (e @ f), e @ e - radius * radius
    s = (-qb + math.sqrt(max(qb * qb - 4 * qa * qc, 0.0))) / (2 * qa)
    return np.vstack([a + s * f, points[k:]])


def round_points(points: inputs.FloatArray) -> Path:
    """Round the points of a polyline or polygon and drop points repeating their predecessor after rounding."""
    rounded = [(round_coordinate(x), round_coordinate(y)) for x, y in points]
    return tuple(p for k, p in enumerate(rounded) if k == 0 or p != rounded[k - 1])


def compute_bundled_paths(graph: inputs.LayoutGraph, positions: inputs.FloatArray, regions: Sequence[inputs.FloatArray]) -> dict[str, Path]:
    """Compute the drawn polyline of every drawn pair.

    Parameters
    ----------
    graph : LayoutGraph
        Validated layout input.
    positions : FloatArray
        Node positions (n x 2, graph node order).
    regions : Sequence[FloatArray]
        Cluster outlines (p x 2 each, sorted cluster-key order).

    Returns
    -------
    dict[str, Path]
        ``"source|target"`` to the polyline points, rounded to one decimal, trimmed at both node circles;
        two points inside a cluster, a sampled spline between clusters.

    """
    cluster_of = inputs.get_cluster_indices(graph)
    radius = [node.radius for node in graph.nodes]
    paths: dict[str, Path] = {}
    pairs = inputs.get_drawn_pairs(graph)
    for (source, target), (i, j) in zip(pairs, inputs.get_pair_indices(graph), strict=True):
        if cluster_of[i] == cluster_of[j]:
            points = np.vstack([positions[i], positions[j]])
        else:
            region_i, region_j = regions[int(cluster_of[i])], regions[int(cluster_of[j])]
            control = np.vstack([positions[i], get_port(region_i, region_j), get_port(region_j, region_i), positions[j]])
            line = control[0] + (control[-1] - control[0]) * (np.arange(4)[:, None] / 3)
            points = _basis(BETA * control + (1 - BETA) * line)
        points = _trim_start(_trim_start(points, positions[i], radius[i])[::-1], positions[j], radius[j])[::-1]
        paths[f"{source}{inputs.PATH_SEPARATOR}{target}"] = round_points(points)
    return paths
