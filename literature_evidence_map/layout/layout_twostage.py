"""Two-stage layout of the topic-cluster map: cluster regions by coupling, then the nodes inside them.

Responsibilities:
  - Place the cluster centres by stress majorization on the weighted quotient graph (strongest pair on
    the horizontal axis), size elliptic frames from the node boxes and rotate the centre layout to the
    angle whose separated frames come closest to the target screen aspect
  - Lay out every cluster by stress majorization on weighted shortest-path distances with weak anchors
    (external edges toward the facing border, hierarchy nodes inside, other nodes outside); a cluster with
    sub-themes nested, each group of members in its own region (module notes)
  - Remove box overlaps along the stress directions, regrow and separate the frames and stretch the
    cluster positions along one axis until the bounding box of all boxes has the target aspect
  - Draw the published regions as rounded outlines around the boxes (`layout_outline`): one per cluster around all its
    boxes, one per sub-theme around the boxes of every node naming it with its caption anchor, and keep the other
    groups of a cluster clear of a sub-theme's outline

Design principles:
  - Deterministic: nodes arrive sorted by id, one numpy default_rng(0) is consumed cluster by cluster in
    sorted cluster order and no clock or set iteration order enters; the result is reproducible for one
    platform and numpy build
  - Edge-type weights act twice: a heavier edge is shorter in the shortest-path distances and stiffer in
    the stress weights
  - One box per node covers disc and label, so separated boxes exclude disc, label and label-on-disc overlaps
  - The ellipses are internal frames only, never published: an outline lies inside its frame grown by the outline's
    margin, so frames separated by MARGIN keep the cluster outlines at least MARGIN - 2 * ELLIPSE_MARGIN apart; axis-
    aligned separated boxes and frames stay separated under the final stretch
  - Sub-themes only add: a cluster with a single group of members takes exactly the plain path, so a graph
    without sub-themes keeps its layout bit for bit, and a nested cluster draws as many random numbers as a
    plain one, so the clusters after it see the same draws; without second sub-themes no clearing pass runs, so
    such a graph keeps its node positions
  - Shared nodes never stop the layout: a cluster whose clearing does not converge is laid out again from the same
    generator state with every node in its first sub-theme only, and its key is returned (module notes)

This module does NOT:
  - Round coordinates, route edges, compute quality metrics or read and write files

Notes:
  Nested layout of a cluster with sub-themes: its members form one group per pair of named sub-themes, i.e. one per
  sub-theme, one per unordered pair (sub-theme, second sub-theme) for the shared nodes and one for the members
  without (hierarchy nodes, resources, works without sub-theme); a cluster with a single group is laid out plainly.
  The groups take the roles the clusters have at the top level: frames sized from their boxes (PACK, ASPECT),
  centres by stress on their coupling through the cluster's internal edges (the coupling pulls a pair group toward
  both sub-themes' groups), separated by SUB_GAP; every group is laid out by the plain per-cluster layout on its
  frame, its internal edges only (an edge to another group pulls toward that group's frame), and its overlaps
  removed. The enclosing ellipses of the laid-out groups (margin SUB_MARGIN) are then separated by SUB_GAP, moving
  each group rigidly. A sub-theme's region is the outline (margin SUB_MARGIN) of the boxes of every node naming it,
  so it holds its own group and its pair groups; with shared nodes, passes then move whole groups rigidly out of the
  outlines they do not name (by the support functions of the convex outlines, until SUB_GAP lies between them),
  recompute the outlines and separate the groups again until no box comes within SUB_MARGIN + GAP of a foreign
  outline. When ITER_CLEAR passes do not get there, the cluster falls back: the second sub-themes of its nodes are
  dropped for its layout, sub-theme outlines and caption anchors (below, its nodes name their first sub-theme only),
  so its separated groups need no clearing; a sub-theme no node names first then has no region. The other clusters
  keep their inner layouts, because the fallback consumes the same draws.
  Invariant: no padded box intersects the outline of a sub-theme of its cluster that its node does not name, grown by
  SUB_MARGIN (the margin an outline keeps around its own boxes; GAP above it covers the 0.1 rounding of the published
  positions and vertices, so no foreign label touches an outline), and every box lies inside the outlines
  of the sub-themes its node names and of its cluster, so a shared node lies where its two outlines overlap. A
  cluster's outline (margin ELLIPSE_MARGIN around all its boxes) holds its sub-theme outlines by construction. A
  sub-theme's caption anchor lies SUB_MARGIN above the top centre of the bounding box of the boxes of its nodes naming
  only it (of all its nodes if none does).

"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from . import layout_graph as inputs
from . import layout_outline as outline

SEED = 0  # the only random source: initial positions inside the clusters
PAD = 6.0  # clearance kept around every node box (disc plus label)
PACK = 2.2  # region area / summed node-box area
ASPECT = 1.6  # initial region rx / ry (node boxes are wide)
COUPLE_C = 1.5  # target centre distance 1 + C / (1 + w / mean_w)
MARGIN = 160.0  # clearance between cluster regions (support-function test)
RHO_IN, RHO_OUT = 0.3, 0.8  # preferred radius (unit region) of hierarchy nodes / other nodes
ALPHA_EXT, ALPHA_RAD = 0.15, 0.10  # anchor weights relative to the mean stress weight per node
FILL = 0.85  # inner layouts are scaled to this radius of the unit region
ITER_C, ITER_IN, ITER_SEP, ITER_PUSH = 300, 300, 2000, 5000  # centres, inner stress, region separation, overlap passes
GAP = 1.0  # extra clearance a push leaves between two boxes (on top of PAD)
SCREEN = 2.6  # target aspect of the bounding box of all boxes (desktop map panes are about 3.4 to 3.8 wide)
ROT_STEP = 5  # degrees between candidate rotations of the cluster-centre layout
ELLIPSE_MARGIN = 40.0  # added to both semi-axes of a cluster's frame and the corner radius of its outline
SUB_MARGIN = 12.0  # added to both semi-axes of a group's frame and the corner radius of a sub-theme's outline
SUB_GAP = 30.0  # clearance between the group regions of a cluster with sub-themes (support-function test)
ITER_CLEAR = 200  # passes that move the groups of a cluster out of the sub-regions they do not name
TARGET_MEDIAN_DISTANCE = 0.8  # median target distance inside a cluster (unit region)
EXTERNAL_TARGET_RADIUS = 0.9  # radius (unit region) toward which nodes with external edges are pulled
STRETCH_DOUBLINGS, STRETCH_BISECTIONS = 12, 50  # bracket and bisection steps of the final stretch
_EPS = 1e-9  # floor of distances and norms used as divisors
_TINY = 1e-12  # floor of divisors that are exact zeros otherwise
_TOLERANCE = 1e-6  # overlap tolerance of the separation tests

_Anchor = tuple[inputs.FloatArray, Callable[[inputs.FloatArray], inputs.FloatArray]]


@dataclass(frozen=True, slots=True)
class _Problem:
    """Arrays shared by the per-cluster layouts (indices follow the graph node order)."""

    cluster_of: inputs.IntArray  # region index per node (in a nested layout: group index, -1 outside the cluster)
    hierarchy: NDArray[np.bool_]
    edges: inputs.IntArray  # drawn pairs as node-index rows (m x 2)
    weights: inputs.FloatArray  # pair weight per row of edges
    centres: inputs.FloatArray  # region centres (K x 2)
    radii: inputs.FloatArray  # region semi-axes (K x 2)


class _ClearingError(RuntimeError):
    """The groups of a cluster could not be moved out of the sub-regions they do not name."""


def _smacof(
    dist: inputs.FloatArray,
    weights: inputs.FloatArray,
    x: inputs.FloatArray,
    iters: int,
    anchors: Sequence[_Anchor] = (),
) -> inputs.FloatArray:
    """Stress majorization with pair weights and quadratic anchors (alpha per node, target(X))."""
    wsum = weights.sum(1)
    for _ in range(iters):
        diff = x[:, None, :] - x[None, :, :]
        current = np.maximum(np.hypot(diff[..., 0], diff[..., 1]), _EPS)
        num = (weights[:, :, None] * (x[None, :, :] + (dist / current)[:, :, None] * diff)).sum(1)
        den = wsum.copy()
        for alpha, target in anchors:
            num += alpha[:, None] * target(x)
            den = den + alpha
        x = np.where(den[:, None] > 0, num / np.maximum(den, _TINY)[:, None], x)
    return x


def _inv_sq(dist: inputs.FloatArray) -> inputs.FloatArray:
    """Stress weights 1 / D^2 for every positive target distance, 0 elsewhere."""
    weights = np.zeros_like(dist)
    weights[dist > 0] = dist[dist > 0] ** -2.0
    return weights


def _rot(angle: float) -> inputs.FloatArray:
    """Matrix that rotates by -angle (row vectors are multiplied with its transpose)."""
    return np.array([[np.cos(angle), np.sin(angle)], [-np.sin(angle), np.cos(angle)]])


def _coupling_matrix(graph: inputs.LayoutGraph, keys: Sequence[str]) -> inputs.FloatArray:
    index = {key: i for i, key in enumerate(keys)}
    matrix = np.zeros((len(keys), len(keys)))
    for (a, b), weight in inputs.get_cluster_coupling(graph).items():
        matrix[index[a], index[b]] = matrix[index[b], index[a]] = weight
    return matrix


def _centres(coupling: inputs.FloatArray) -> inputs.FloatArray:
    """Cluster centres in unit scale, strongest pair on the +x axis, reflection fixed."""
    k = len(coupling)
    if k == 1:  # a single cluster sits at the origin
        return np.zeros((k, 2))
    coupled = coupling > 0
    mean_w = coupling[coupled].mean() if coupled.any() else 1.0
    dist = 1.0 + COUPLE_C / (1.0 + coupling / mean_w)
    np.fill_diagonal(dist, 0.0)
    centering = np.eye(k) - 1.0 / k
    vals, vecs = np.linalg.eigh(-0.5 * centering @ (dist**2) @ centering)
    x = _smacof(dist, _inv_sq(dist), vecs[:, -2:] * np.sqrt(np.maximum(vals[-2:], _EPS)), ITER_C)
    first, second = np.unravel_index(int(np.argmax(np.triu(coupling, 1))), coupling.shape)
    axis = x[second] - x[first]
    x = (x - x.mean(0)) @ _rot(float(np.arctan2(axis[1], axis[0]))).T
    if (x[:, 1] * np.arange(1, k + 1)).sum() < 0:
        x[:, 1] *= -1
    return x


def _separate(centres: inputs.FloatArray, rx: inputs.FloatArray, ry: inputs.FloatArray, margin: float = MARGIN) -> inputs.FloatArray:
    """Push ellipse centres apart until the support-function test separates every pair with the margin."""
    centres = centres.copy()
    for _ in range(ITER_SEP):
        moved = False
        for i in range(len(centres)):
            for j in range(i + 1, len(centres)):
                d = centres[j] - centres[i]
                dist = float(np.hypot(d[0], d[1]))
                u = d / dist if dist > 0 else np.array([1.0, 0.0])
                need = np.hypot(rx[i] * u[0], ry[i] * u[1]) + np.hypot(rx[j] * u[0], ry[j] * u[1]) + margin
                if dist < need - _TOLERANCE:
                    centres[i] -= (need - dist) / 2 * u
                    centres[j] += (need - dist) / 2 * u
                    moved = True
        if not moved:
            break
    return centres


def _aspect(lo: inputs.FloatArray, hi: inputs.FloatArray) -> float:
    return float((hi[0] - lo[0]) / (hi[1] - lo[1]))


def _frame(centres: inputs.FloatArray, rx: inputs.FloatArray, ry: inputs.FloatArray) -> inputs.FloatArray:
    """Scale the unit centre layout to the regions, rotate it and separate the regions.

    The rotation is the candidate angle whose separated ellipses come closest to SCREEN (ties: smallest angle).
    """
    if len(centres) > 1:  # a single cluster has no pair distances to scale by
        first, second = np.triu_indices(len(centres), 1)
        size = np.sqrt(rx * ry)
        gap = np.hypot(*(centres[first] - centres[second]).T)
        centres = centres * np.median((size[first] + size[second]) / gap)
    radii = np.stack([rx, ry], 1)

    def error(separated: inputs.FloatArray) -> float:
        return round(abs(np.log(_aspect((separated - radii).min(0), (separated + radii).max(0)) / SCREEN)), 6)

    candidates = [_separate(centres @ _rot(np.radians(deg)).T, rx, ry) for deg in range(0, 180, ROT_STEP)]
    return min(candidates, key=error)  # the first minimum wins ties, i.e. the smallest angle


def _shortest_paths(edges: inputs.IntArray, weights: inputs.FloatArray, n: int) -> inputs.FloatArray:
    """All-pairs path lengths on the undirected cluster graph (edge length weight ** -0.5, Floyd-Warshall).

    Unreachable pairs get the largest finite length plus one.
    """
    paths = np.full((n, n), np.inf)
    np.fill_diagonal(paths, 0.0)
    length = weights**-0.5
    np.minimum.at(paths, (edges[:, 0], edges[:, 1]), length)
    np.minimum.at(paths, (edges[:, 1], edges[:, 0]), length)
    for via in range(n):
        np.minimum(paths, paths[:, via, None] + paths[None, via, :], out=paths)
    finite = np.isfinite(paths)
    paths[~finite] = paths[finite].max() + 1.0
    return paths


def _inner(k: int, members: inputs.IntArray, problem: _Problem, rng: np.random.Generator) -> inputs.FloatArray:
    """Positions of cluster k's members in the unit region (radius FILL)."""
    n = len(members)
    if n == 1:
        return np.zeros((1, 2))
    cluster_of, edges = problem.cluster_of, problem.edges
    local = np.full(len(cluster_of), -1)
    local[members] = np.arange(n)
    inside = (cluster_of[edges[:, 0]] == k) & (cluster_of[edges[:, 1]] == k)
    pair, weight = local[edges[inside]], problem.weights[inside]
    paths = _shortest_paths(pair, weight, n)
    dist = paths * (TARGET_MEDIAN_DISTANCE / np.median(paths[~np.eye(n, dtype=bool)]))
    stress = _inv_sq(dist)
    stress[pair[:, 0], pair[:, 1]] *= weight  # adjacent pairs: weight w / D^2
    stress[pair[:, 1], pair[:, 0]] = stress[pair[:, 0], pair[:, 1]]
    external = edges[(cluster_of[edges[:, 0]] == k) ^ (cluster_of[edges[:, 1]] == k)]
    from_inside = cluster_of[external[:, 0]] == k
    own = np.where(from_inside, external[:, 0], external[:, 1])
    other = np.where(from_inside, external[:, 1], external[:, 0])
    facing = (problem.centres[cluster_of[other]] - problem.centres[k]) / problem.radii[k]
    facing /= np.maximum(np.hypot(facing[:, 0], facing[:, 1]), _EPS)[:, None]
    direction = np.zeros((n, 2))
    np.add.at(direction, local[own], facing)
    norm = np.hypot(direction[:, 0], direction[:, 1])
    external_target = EXTERNAL_TARGET_RADIUS * direction / np.maximum(norm, _EPS)[:, None]
    rho = np.where(problem.hierarchy[members], RHO_IN, RHO_OUT)[:, None]
    base = stress.sum(1).mean()
    anchors: list[_Anchor] = [
        (np.where(norm > 0, ALPHA_EXT * base, 0.0), lambda _x: external_target),
        (np.full(n, ALPHA_RAD * base), lambda x: rho * x / np.maximum(np.hypot(x[:, 0], x[:, 1]), _EPS)[:, None]),
    ]
    x = _smacof(dist, stress, rng.uniform(-0.5, 0.5, (n, 2)), ITER_IN, anchors)
    return x * (FILL / max(float(np.hypot(x[:, 0], x[:, 1]).max()), _EPS))


def _clear(
    centres: inputs.FloatArray,
    placed: inputs.FloatArray,
    group: inputs.IntArray,
    names: inputs.IntArray,
    frames: inputs.FloatArray,
) -> inputs.FloatArray:
    """Group centres at which no member's box comes within SUB_MARGIN of a sub-region its node does not name (module notes).

    `placed` are the members' padded boxes (m x 4) as laid out, where their groups have the enclosing ellipses `frames`
    (cx, cy, rx, ry per group), `centres` the separated group centres and `names` the sub-theme and second sub-theme
    per member (-1: none). A pass recomputes the sub-region outlines from the current boxes, moves every group with a
    box closer than SUB_MARGIN + GAP to the outline of a sub-region it does not name rigidly along the line from that
    outline's centroid to its own outline's centroid until the support functions of the two convex outlines leave
    SUB_GAP between them (SUB_GAP > SUB_MARGIN, so the grown outline is cleared too), and separates the group frames
    again; it repeats until a pass changes nothing.

    Raises
    ------
    _ClearingError
        The passes did not converge within ITER_CLEAR; `compute_twostage_layout` then drops the second sub-themes.

    """
    centres = centres.copy()
    subthemes = np.unique(names[names >= 0])
    named = [set(names[group == g].ravel().tolist()) for g in range(len(centres))]  # one pair of names per group
    # A box clears a foreign outline grown by the margin an outline keeps around its own boxes, plus GAP: the published
    # geometry rounds positions and vertices by at most 0.05 each, which must not turn a box just outside into one inside.
    reach = SUB_MARGIN + GAP
    for _ in range(ITER_CLEAR):
        rects = placed + (centres - frames[:, :2])[group][:, [0, 1, 0, 1]]
        regions = {s: outline.get_outline(rects[(names == s).any(1)], SUB_MARGIN) for s in subthemes.tolist()}
        own = [outline.get_outline(rects[group == g], SUB_MARGIN) for g in range(len(centres))]
        moved = False
        for g in range(len(centres)):
            for s, region in regions.items():
                if s in named[g] or not (outline.get_distances(rects[group == g], region) < reach).any():
                    continue
                d = outline.get_centroid(own[g]) - outline.get_centroid(region)
                dist = float(np.hypot(d[0], d[1]))
                u = d / dist if dist > 0 else np.array([1.0, 0.0])
                step = max(float((region @ u).max() + SUB_GAP - (own[g] @ u).min()), _TOLERANCE) * u
                centres[g] += step
                own[g] = own[g] + step
                moved = True
        separated = _separate(centres, frames[:, 2], frames[:, 3], SUB_GAP)
        if not moved and np.array_equal(separated, centres):
            return centres
        centres = separated
    msg = f"clearing the groups out of the sub-regions they do not name did not converge in {ITER_CLEAR} passes"
    raise _ClearingError(msg)


def _nested(  # noqa: PLR0913 - the arrays of one cluster
    members: inputs.IntArray,
    group: inputs.IntArray,
    names: inputs.IntArray,
    problem: _Problem,
    boxes: inputs.FloatArray,
    rng: np.random.Generator,
) -> inputs.FloatArray:
    """Overlap-free positions of a cluster's members relative to its centre, each group in its own region (module notes).

    `group` numbers the groups of the members from 0, `names` holds the sub-theme and second sub-theme of all nodes
    (n x 2, -1: none) and `boxes` the padded node boxes of all nodes. The groups draw from rng in turn, together exactly
    the draws of the members as one cluster.
    """
    box_centre, area = (boxes[:, :2] + boxes[:, 2:]) / 2, (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    n_groups = len(np.unique(group))
    group_of = np.full(len(problem.cluster_of), -1)
    group_of[members] = group
    inside = (group_of[problem.edges[:, 0]] >= 0) & (group_of[problem.edges[:, 1]] >= 0)
    edges, weights = problem.edges[inside], problem.weights[inside]
    coupling = np.zeros((n_groups, n_groups))
    across = group_of[edges[:, 0]] != group_of[edges[:, 1]]
    np.add.at(coupling, (group_of[edges[across, 0]], group_of[edges[across, 1]]), weights[across])
    coupling += coupling.T
    rx = np.sqrt(np.bincount(group, area[members], n_groups) * PACK * ASPECT / np.pi)
    ry = rx / ASPECT
    centres = _centres(coupling)
    first, second = np.triu_indices(n_groups, 1)
    size = np.sqrt(rx * ry)
    centres *= np.median((size[first] + size[second]) / np.maximum(np.hypot(*(centres[first] - centres[second]).T), _EPS))
    radii = np.stack([rx, ry], 1)
    sub = _Problem(group_of, problem.hierarchy, edges, weights, _separate(centres, rx, ry, SUB_GAP), radii)
    placed, ellipses = np.zeros((len(members), 2)), np.zeros((n_groups, 4))
    for g in range(n_groups):
        own = members[group == g]
        if len(own) == 1:  # `_inner` draws nothing for a single node: draw its share, so the cluster draws as a plain one
            rng.uniform(-0.5, 0.5, (1, 2))
        inner = _inner(g, own, sub, rng)
        placed[group == g] = _push(sub.centres[g] + inner * radii[g] - box_centre[own], boxes[own])
        ellipses[g] = _enclosing_ellipse(placed[group == g][:, [0, 1, 0, 1]] + boxes[own], SUB_MARGIN)
    # The planned regions only estimate the groups' extent: separating the enclosing ellipses of the laid-out groups
    # keeps every group's boxes, and so its sub-region, clear of the others.
    separated = _separate(ellipses[:, :2], ellipses[:, 2], ellipses[:, 3], SUB_GAP)
    if (names[members, 1] >= 0).any():  # shared nodes widen two sub-regions over their own group: clear the others out
        separated = _clear(separated, placed[:, [0, 1, 0, 1]] + boxes[members], group, names[members], ellipses)
    return placed + (separated - ellipses[:, :2])[group] - (separated.min(0) + separated.max(0)) / 2


def _lay_out(  # noqa: PLR0913 - the arrays of one cluster
    k: int,
    members: inputs.IntArray,
    names: inputs.IntArray,
    problem: _Problem,
    boxes: inputs.FloatArray,
    rng: np.random.Generator,
) -> inputs.FloatArray:
    """Overlap-free positions of cluster k's members, nested when they form two or more groups (arguments as in `_nested`)."""
    # Group key per member: its unordered pair of sub-themes, (first, second + 1) in lexicographic order; without a second
    # sub-theme the key orders as the sub-theme alone. Members without sub-theme form one group.
    own = names[members]
    shared = own[:, 1] >= 0
    first, second = np.where(shared, own.min(1), own[:, 0]), np.where(shared, own.max(1), -1)
    groups, group = np.unique(first * (names.max() + 2) + second + 1, return_inverse=True)
    if len(groups) > 1:
        return problem.centres[k] + _nested(members, group, names, problem, boxes, rng)
    box_centre = (boxes[members, :2] + boxes[members, 2:]) / 2  # relative to the node centre
    return _push(problem.centres[k] + _inner(k, members, problem, rng) * problem.radii[k] - box_centre, boxes[members])


def _push(positions: inputs.FloatArray, boxes: inputs.FloatArray) -> inputs.FloatArray:
    """Overlap removal along the stress directions.

    Each overlapping pair of boxes moves apart along the line joining the box centres by the factor that
    just separates it (plus GAP), half each; each node takes the mean of its pair moves (Jacobi; the mean
    expands less than the sum) and the pass repeats until no pair overlaps.
    """
    positions = positions.copy()
    half, centre = (boxes[:, 2:] - boxes[:, :2]) / 2, (boxes[:, :2] + boxes[:, 2:]) / 2
    first, second = np.triu_indices(len(positions), 1)
    need = half[first] + half[second]
    for _ in range(ITER_PUSH):
        d = (positions[second] + centre[second]) - (positions[first] + centre[first])
        over = (np.abs(d) < need - _TOLERANCE).all(1)
        if not over.any():
            return positions
        d, size = d[over], need[over] + GAP
        d[np.abs(d).max(1) < _EPS] = [1e-3, 0.0]  # coincident centres: separate along +x
        factor = np.min(np.where(np.abs(d) > _TINY, size / np.maximum(np.abs(d), _TINY), np.inf), 1)
        move = (factor - 1)[:, None] * d / 2
        displacement = np.zeros_like(positions)
        np.add.at(displacement, first[over], -move)
        np.add.at(displacement, second[over], move)
        counts = np.bincount(np.r_[first[over], second[over]], minlength=len(positions))
        positions += displacement / np.maximum(counts, 1)[:, None]
    msg = f"overlap removal did not converge in {ITER_PUSH} passes"
    raise RuntimeError(msg)


def _enclosing_ellipse(rects: inputs.FloatArray, margin: float = ELLIPSE_MARGIN) -> inputs.FloatArray:
    """Axis-aligned ellipse (cx, cy, rx, ry) around the bounding-box centre of rects (m x 4) containing every corner."""
    x0, y0, x1, y1 = rects[:, 0].min(), rects[:, 1].min(), rects[:, 2].max(), rects[:, 3].max()
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    a, b = max((x1 - x0) / 2, 1.0), max((y1 - y0) / 2, 1.0)
    corner_x, corner_y = rects[:, [0, 2]] - cx, rects[:, [1, 3]] - cy
    scale = math.sqrt(float((((corner_x[:, :, None] / a) ** 2) + ((corner_y[:, None, :] / b) ** 2)).max()))
    return np.array([cx, cy, scale * a + margin, scale * b + margin])


def _subregions(rects: inputs.FloatArray, names: inputs.IntArray, n_subthemes: int) -> tuple[list[inputs.FloatArray], inputs.FloatArray]:
    """Outline (margin SUB_MARGIN) and caption anchor per sub-theme of the padded boxes `rects` of every node naming it.

    `names` holds the sub-theme and second sub-theme per node (n x 2, -1: none). The anchor lies SUB_MARGIN above the
    top centre of the bounding box of the boxes of the nodes naming only this sub-theme (of all its nodes if none does).
    A sub-theme no node names (after a fallback) gets an empty outline and the anchor (0, 0).
    """
    outlines, anchors = [], np.zeros((n_subthemes, 2))
    for s in range(n_subthemes):
        member = (names == s).any(1)
        if not member.any():
            outlines.append(np.zeros((0, 2)))
            continue
        outlines.append(outline.get_outline(rects[member], SUB_MARGIN))
        alone = rects[member & (names[:, 1] < 0)]
        top = alone if len(alone) else rects[member]
        anchors[s] = ((top[:, 0].min() + top[:, 2].max()) / 2, top[:, 1].min() - SUB_MARGIN)
    return outlines, anchors


def _regions(
    positions: inputs.FloatArray,
    boxes: inputs.FloatArray,
    cluster_of: inputs.IntArray,
    n_clusters: int,
) -> inputs.FloatArray:
    """Enclosing ellipse (cx, cy, rx, ry) per cluster."""
    return np.array(
        [_enclosing_ellipse(positions[cluster_of == k][:, [0, 1, 0, 1]] + boxes[cluster_of == k]) for k in range(n_clusters)],
    )


def _stretch(
    positions: inputs.FloatArray,
    boxes: inputs.FloatArray,
    cluster_of: inputs.IntArray,
    regions: inputs.FloatArray,
) -> inputs.FloatArray:
    """Return the per-cluster shift that stretches the cluster centres about their midpoint along x (or y).

    The stretch grows until the bounding box of all boxes has aspect SCREEN.
    """
    mid = (regions[:, :2].min(0) + regions[:, :2].max(0)) / 2

    def shift(scale: float, axis: int) -> inputs.FloatArray:
        shifted = np.zeros((len(regions), 2))
        shifted[:, axis] = (scale - 1) * (regions[:, axis] - mid[axis])
        return shifted

    def aspect(shifted: inputs.FloatArray) -> float:
        rects = positions[:, [0, 1, 0, 1]] + boxes + np.tile(shifted[cluster_of], 2)
        return _aspect(rects[:, :2].min(0), rects[:, 2:].max(0))

    axis = 0 if aspect(shift(1.0, 0)) < SCREEN else 1  # widen a tall map, heighten a wide one

    def short(scale: float) -> bool:  # stretch not yet enough
        return (aspect(shift(scale, axis)) < SCREEN) == (axis == 0)

    lo, hi = 1.0, 1.0
    for _ in range(STRETCH_DOUBLINGS):  # bracket (a single cluster cannot be stretched: stays at 2^12, a no-op)
        if not short(hi):
            break
        lo, hi = hi, hi * 2
    for _ in range(STRETCH_BISECTIONS):
        middle = (lo + hi) / 2
        lo, hi = (middle, hi) if short(middle) else (lo, middle)
    return shift(hi, axis)


def compute_twostage_layout(
    graph: inputs.LayoutGraph,
) -> tuple[inputs.FloatArray, list[inputs.FloatArray], list[inputs.FloatArray], inputs.FloatArray, tuple[str, ...]]:
    """Compute node positions, cluster outlines, sub-theme outlines and sub-theme caption anchors of the two-stage layout.

    Parameters
    ----------
    graph : LayoutGraph
        Validated layout input.

    Returns
    -------
    tuple[FloatArray, list[FloatArray], list[FloatArray], FloatArray, tuple[str, ...]]
        Node positions (n x 2, graph node order), cluster outlines (p x 2 each, margin ELLIPSE_MARGIN, sorted
        cluster-key order), sub-theme outlines (p x 2 each, margin SUB_MARGIN, sorted sub-theme-key order, each inside
        its cluster's outline; empty for a sub-theme that lost all its nodes to the fallback) and the sub-theme caption
        anchors (S x 2, same order), all unrounded; the sorted keys of the clusters that fell back to first sub-themes
        only (module notes).

    Raises
    ------
    RuntimeError
        The overlap removal of a cluster did not converge.

    """
    rng = np.random.default_rng(SEED)
    keys = sorted(graph.clusters)
    n_clusters = len(keys)
    cluster_of = inputs.get_cluster_indices(graph)
    boxes = inputs.get_node_boxes(graph) + np.array([-PAD, -PAD, PAD, PAD])
    box_area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    area = np.bincount(cluster_of, box_area, n_clusters) * PACK
    rx = np.sqrt(area * ASPECT / np.pi)
    ry = rx / ASPECT
    centres = _frame(_centres(_coupling_matrix(graph, keys)), rx, ry)
    names = np.stack([inputs.get_subtheme_indices(graph), inputs.get_also_subtheme_indices(graph)], 1)
    problem = _Problem(
        cluster_of=cluster_of,
        hierarchy=np.array([node.hierarchy for node in graph.nodes], dtype=np.bool_),
        edges=inputs.get_pair_indices(graph),
        weights=np.array(list(inputs.get_pair_weights(graph).values()), dtype=np.float64),
        centres=centres,
        radii=np.stack([rx, ry], 1),
    )
    positions = np.zeros((len(graph.nodes), 2))
    unshared: list[str] = []
    for k in range(n_clusters):
        members, state = np.flatnonzero(cluster_of == k), rng.bit_generator.state
        try:
            positions[members] = _lay_out(k, members, names, problem, boxes, rng)
        except _ClearingError:  # fall back to the first sub-themes, on the same draws (module notes)
            rng.bit_generator.state = state
            names[members, 1] = -1
            unshared.append(keys[k])
            positions[members] = _lay_out(k, members, names, problem, boxes, rng)
    # Regrow each frame around its boxes and separate the frames; the boxes move with their frame, so separated frames
    # keep boxes, and the outlines drawn around them (module notes), of different clusters apart.
    frames = _regions(positions, boxes, cluster_of, n_clusters)
    shift = _separate(frames[:, :2], frames[:, 2], frames[:, 3]) - frames[:, :2]
    shift += _stretch(positions + shift[cluster_of], boxes, cluster_of, frames + np.hstack([shift, np.zeros((n_clusters, 2))]))
    positions = positions + shift[cluster_of]
    rects = positions[:, [0, 1, 0, 1]] + boxes
    regions = [outline.get_outline(rects[cluster_of == k], ELLIPSE_MARGIN) for k in range(n_clusters)]
    subregions, anchors = _subregions(rects, names, len(graph.subthemes))
    return positions, regions, subregions, anchors, tuple(unshared)
