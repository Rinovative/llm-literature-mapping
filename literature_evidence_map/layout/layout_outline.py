"""Rounded convex outlines around sets of rects and the exact distances between rects and outlines.

Responsibilities:
  - Build the outline of a set of rects grown by a margin: the convex hull of their corners, each hull vertex
    rounded by the circle of radius margin sampled at the fixed directions k * ARC_STEP (`get_outline`); the same
    hull (`get_hull`) gives an outline's published form from its rounded vertices (`layout_result`)
  - Measure the distance from every rect to a convex polygon, zero where they meet (`get_distances`)
  - Give the centroid and the support point of an outline, from which ports and caption slots start

Design principles:
  - Deterministic: the hull is built from the sorted, deduplicated points, so the same rects in any order give the
    same polygon, counter-clockwise (positive shoelace area in layout coordinates) from its lexicographically smallest
    vertex
  - The outline is the hull of the corners plus a regular polygon inscribed in the margin circle, so it contains every
    rect grown by the margin minus the arc sag margin * (1 - cos(ARC_STEP / 2)) and lies inside the rects' hull grown
    by the margin; the outline of a subset with a smaller margin therefore lies inside the outline of the whole set
  - Exact geometry: rects and convex polygons meet by the separating-axis test, and the distance of disjoint ones is
    the smallest vertex-to-boundary distance

This module does NOT:
  - Decide which rects form a region, lay out nodes, round published coordinates or draw anything
"""

import numpy as np

from . import layout_graph as inputs

ARC_STEP = 15.0  # degrees between the sampled directions of an outline's rounded corners
_DIRECTIONS = np.radians(np.arange(0.0, 360.0, ARC_STEP))
_CIRCLE = np.stack([np.cos(_DIRECTIONS), np.sin(_DIRECTIONS)], 1)  # the inscribed regular polygon of the unit circle
_CORNERS = [[0, 1], [2, 1], [2, 3], [0, 3]]  # column pairs of the four corners of a rect (x0, y0, x1, y1)
_TINY = 1e-12  # floor of squared edge lengths used as divisors


def get_hull(points: inputs.FloatArray) -> inputs.FloatArray:
    """Return the convex hull (monotone chain) of points (k x 2), counter-clockwise from the lexicographically smallest point.

    Repeated and collinear points are dropped, so every vertex of a hull of three or more points turns strictly left.
    """
    ordered = np.unique(points, axis=0)  # sorted by x, then y
    if len(ordered) < 3:  # noqa: PLR2004 - fewer than three points span no polygon
        return ordered

    def chain(sequence: inputs.FloatArray) -> list[inputs.FloatArray]:
        kept: list[inputs.FloatArray] = []
        for point in sequence:
            while len(kept) > 1:
                (ox, oy), (ax, ay) = kept[-2], kept[-1]
                if (ax - ox) * (point[1] - oy) - (ay - oy) * (point[0] - ox) > 0:
                    break
                kept.pop()
            kept.append(point)
        return kept[:-1]

    return np.array(chain(ordered) + chain(ordered[::-1]))


def get_outline(rects: inputs.FloatArray, margin: float) -> inputs.FloatArray:
    """Return the rounded convex outline of rects (m x 4, x0 y0 x1 y1) grown by `margin` (module design principles).

    Parameters
    ----------
    rects : FloatArray
        At least one rect with positive width and height.
    margin : float
        Positive radius of the rounded corners.

    Returns
    -------
    FloatArray
        The polygon (p x 2), convex and counter-clockwise from its lexicographically smallest vertex.

    """
    corners = get_hull(rects[:, _CORNERS].reshape(-1, 2))
    return get_hull((corners[:, None, :] + margin * _CIRCLE[None, :, :]).reshape(-1, 2))


def get_centroid(outline: inputs.FloatArray) -> inputs.FloatArray:
    """Return the mean of the polygon's vertices, which lies inside a convex polygon."""
    return outline.mean(0)


def get_support(outline: inputs.FloatArray, direction: inputs.FloatArray) -> inputs.FloatArray:
    """Return the first vertex of the polygon farthest along `direction` (a vector, need not be a unit one)."""
    return outline[int(np.argmax(outline @ direction))]


def get_distances(rects: inputs.FloatArray, outline: inputs.FloatArray) -> inputs.FloatArray:
    """Return the distance from every rect (m x 4, a point as a rect of zero size) to a convex polygon, 0.0 where they meet.

    Rect and polygon meet when no separating axis exists among the coordinate axes and the polygon's edge normals; the
    distance of disjoint convex sets is the smallest distance from a vertex of one to the boundary of the other.
    """
    start, edge = outline, np.roll(outline, -1, 0) - outline
    normal = np.stack([edge[:, 1], -edge[:, 0]], 1)  # outward for a counter-clockwise polygon
    corners = rects[:, _CORNERS]  # m x 4 x 2
    meets = (rects[:, 0] <= outline[:, 0].max()) & (rects[:, 2] >= outline[:, 0].min())
    meets &= (rects[:, 1] <= outline[:, 1].max()) & (rects[:, 3] >= outline[:, 1].min())
    meets &= ((corners @ normal.T).min(1) <= (start * normal).sum(1)).all(1)
    gap_x = np.maximum(np.maximum(rects[:, None, 0] - outline[None, :, 0], outline[None, :, 0] - rects[:, None, 2]), 0.0)
    gap_y = np.maximum(np.maximum(rects[:, None, 1] - outline[None, :, 1], outline[None, :, 1] - rects[:, None, 3]), 0.0)
    to_rect = np.hypot(gap_x, gap_y).min(1)
    offset = corners[:, :, None, :] - start  # m x 4 x p x 2
    t = np.clip((offset * edge).sum(-1) / np.maximum((edge * edge).sum(1), _TINY), 0.0, 1.0)
    rest = offset - t[..., None] * edge
    to_edge = np.hypot(rest[..., 0], rest[..., 1]).min((1, 2))
    return np.where(meets, 0.0, np.minimum(to_rect, to_edge))
