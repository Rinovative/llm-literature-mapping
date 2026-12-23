"""Overview geometry of the literature-network page, computed at build time (`docs/development.md`).

Responsibilities:
  - Turn the projection of a project into the layout input (`get_layout_graph`): disc radii by node kind, label boxes
    from fixed text metrics, the layout edges with their type weights and the clusters that hold nodes, the Unassigned
    region under its layout key, and the sub-themes of the works with their label and cluster
  - Run the existing two-stage layout and bundling and publish rounded node positions with their label lines and
    boxes, the cluster outlines with their keys and centres, the sub-theme outlines with their keys, clusters, caption
    anchors and caption lines,
    straight within-cluster paths and bundled cross-cluster routes (`compute_overview`)
  - Add one band per unordered cluster pair (its two cluster keys, its directed member pairs, its record counts by
    edge type and a trunk between the two region ports) and one caption per region, whose box keeps clear of every
    node, label, other caption and other region
  - Bound the whole geometry and hash it; serialise it as canonical JSON (`to_json`)

Design principles:
  - Fail closed: a drawn pair without a route raises instead of publishing; caption placement always ends in a clear
    slot (module notes) and would otherwise raise naming the cluster key
  - The layout keeps string cluster keys: the Unassigned region (cluster key None) enters it under one layout key, the
    largest string cluster key of the projection with `~` appended, which sorts after every authored key and so equals
    none of them; every published region and band carries None for it, never that key
  - Canonical: the layout input is sorted by id; regions, bands and caption placement follow the canonical cluster
    order (authored keys sorted as strings, the Unassigned region after them), which is the layout's own sorted key
    order; the hash is taken from the exact canonical JSON that `to_json` publishes, so shuffled unordered inputs give
    the same bytes; the only random source is the layout's own seed
  - Paint contract: the text metrics that size the boxes are published with the geometry (per line role for labels)
    and no font is pinned; every published line has a width budget derived from its box, and the painter never paints
    a line wider than its budget (`TextMetrics`); every text box includes the halo and is rounded outwards
  - An empty projection gives the empty geometry without invoking the solver

This module does NOT:
  - Load a project, render the page or decide which labels a zoom level hides
  - Summarise a large project (no summary mode)

Notes:
  Text blocks: line i of a block with box (x0, y0, x1, y1) occupies the band from y0 + halo + i * line_height to one
  line height lower; a node label starts at x0 + halo, a caption is centred on (x0 + x1) / 2. A label's first line is
  centred on its node. Lines hold at most `max_chars` characters (a longer word is broken), a block at most `max_lines`
  lines, the last one ending in an ellipsis when text was cut; the ellipsis is one character of that line. Every line
  of a block has the width budget x1 - x0 - 2 * halo, at least its character count times the `char_width` of its role.
  Labels: a work's label is the block the page draws, its title, its citation and its keyword lines (the display
  keywords joined by ` · ` while a line fits, the count of further keywords after the last), each part wrapped and cut
  with the metrics of its role; every other node's label is its name with the metrics of its kind. All roles share the
  line height and the halo, so the one label offset of the layout centres every first line on its node.
  Captions: the font size grows with the larger side of the map so that a caption stays readable at fit; slots lie
  outside the region outline at fixed outward directions, each from the outline's support point in that direction, and
  at fixed distances, sorted by a preference for the side facing away from the map centre (the mean of the outline
  centroids) and upwards, and the first clear slot wins; clear means clear of discs, labels, earlier captions and every
  other outline (box against convex polygon, exact), and a preferred slot's centre lies nearer its own outline than any
  other. When none is clear, a fallback tries the same directions at every whole step out to the first ring beyond all
  blocked boxes and outlines, which is therefore always clear; it ranks a slot whose centre is nearer to another
  outline after the others instead of excluding it, and the caption stays in the record of its own region.
  Regions: every published region and sub-region is the finalized outline of the layout (the convex hull of its rounded
  vertices, `layout_result`); a region's centre is the rounded centroid of its published outline, a sub-region's caption
  anchor the layout's. A band's trunk joins the ports of the two published outlines, the ports the routes of its pair
  take as their second and next-to-last control points.

"""

import dataclasses
import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from literature_evidence_map import layout

from . import outputs_graph_data as graph_data

Box = tuple[float, float, float, float]  # x0, y0, x1, y1
SEPARATOR = layout.graph.PATH_SEPARATOR  # joins the source and target id of a path key (node ids never hold it)
ELLIPSIS = "…"
LABEL_GAP = 2.0  # between a node's hit radius and its label box
# Disc radius and hit radius per node kind; the method hierarchy is drawn larger towards its root.
NODE_RADII: Mapping[graph_data.NodeKind, tuple[float, float]] = {
    "work": (6.0, 10.0),
    "resource": (6.0, 10.0),
    "block": (8.5, 11.0),
    "group": (11.0, 13.0),
    "question": (13.0, 15.0),
}
CAPTION_MIN_FONT = 15.0
CAPTION_FONT_FRACTION = 0.01  # caption font size over the larger side of the node and region bounds
CAPTION_LINE, CAPTION_CHAR, CAPTION_HALO, CAPTION_GAP = 1.12, 0.6, 0.125, 0.25  # per caption font size
CAPTION_MAX_CHARS, CAPTION_MAX_LINES = 22, 3
CAPTION_ANGLES = 24  # slot directions around a region
CAPTION_STEPS = (0, 1, 2, 3, 5, 8, 13)  # slot distances beyond the ellipse, in caption heights
CAPTION_STEP_COST = 0.45  # preference cost of one step outwards (an angle costs at most pi)
CAPTION_UP, CAPTION_OUT = 0.3, 0.7  # preference weights of the angle to the top and to the outward direction
_SCALE = 10**layout.bundling.COORDINATE_DECIMALS
_ROUTE_POINTS = 2  # fewest points of a drawn route
_UNASSIGNED_SUFFIX = "~"  # appended to the largest string cluster key to name the Unassigned region in the layout input


@dataclass(frozen=True, slots=True)
class TextMetrics:
    """Fixed metrics of a text block, published with the geometry for the painter.

    `char_width` is the width budgeted per character when a box is sized, not a bound on painted glyphs. Paint contract:
    every line of a block has the width budget x1 - x0 - 2 * halo of the block's published box (x0, y0, x1, y1); the
    painter measures each painted line and compresses one that is wider to its budget (SVG `textLength` with
    `lengthAdjust`, only on overflow), so it never paints a line wider than its budget. The ellipsis that ends a cut
    block is part of its line and counts within that line's budget.
    """

    font_size: float
    line_height: float
    char_width: float
    halo: float
    max_chars: int
    max_lines: int


LABEL_LINE, LABEL_HALO = 18.8, 5.0  # line height and halo of every label role (module notes)
KEYWORD_JOIN = " · "
# Label metrics per line role, sized for the page's fonts: the title, citation and keyword lines of a work label, the name
# of every other node by its kind; a semibold character is budgeted 0.6 of its font size, any other 0.55.
LABEL_METRICS: Mapping[str, TextMetrics] = {
    "title": TextMetrics(16.0, LABEL_LINE, 9.6, LABEL_HALO, 27, 4),
    "citation": TextMetrics(14.0, LABEL_LINE, 7.7, LABEL_HALO, 34, 2),
    "keywords": TextMetrics(13.5, LABEL_LINE, 7.425, LABEL_HALO, 35, 3),
    "question": TextMetrics(17.0, LABEL_LINE, 10.2, LABEL_HALO, 25, 4),
    "group": TextMetrics(15.0, LABEL_LINE, 8.25, LABEL_HALO, 27, 4),
    "block": TextMetrics(15.0, LABEL_LINE, 8.25, LABEL_HALO, 24, 4),
    "resource": TextMetrics(15.0, LABEL_LINE, 8.25, LABEL_HALO, 26, 4),
}


# Only the line limits of a sub-region caption apply here: the page paints it at a fixed screen size inside its region.
_SUBREGION_WRAP = TextMetrics(font_size=0.0, line_height=0.0, char_width=0.0, halo=0.0, max_chars=28, max_lines=2)


@dataclass(frozen=True, slots=True)
class NodeGeometry:
    """Centre, disc and hit radius of a node with its label lines, the role of each line and the label box (None without label text)."""

    x: float
    y: float
    radius: float
    hit_radius: float
    lines: tuple[str, ...]
    roles: tuple[str, ...]
    box: Box | None


@dataclass(frozen=True, slots=True)
class Region:
    """Outline of a cluster (key None: the Unassigned region), its centre, caption lines and box (None for an empty caption).

    The centre (x, y) is the outline's centroid, rounded; the page moves its camera there.
    """

    cluster: str | None
    x: float
    y: float
    outline: layout.bundling.Path
    lines: tuple[str, ...]
    box: Box | None


@dataclass(frozen=True, slots=True)
class Subregion:
    """Outline of a sub-theme inside the outline of its cluster, with its key, label, caption anchor and caption lines."""

    key: str
    cluster: str | None
    label: str
    outline: layout.bundling.Path
    anchor: tuple[float, float]
    lines: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Band:
    """Aggregate of the drawn pairs between two clusters: their keys in canonical order, trunk, directed member pairs and record counts by type."""

    clusters: tuple[str | None, str | None]
    path: layout.bundling.Path
    pairs: tuple[str, ...]
    types: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class OverviewGeometry:
    """The published overview geometry.

    `bounds` encloses the hit discs, label boxes, region outlines and caption boxes (None for an empty projection);
    `regions` holds one region per cluster that holds nodes and `bands` one band per unordered cluster pair, both in
    canonical cluster order (module design principles); `subregions` one region per sub-theme with nodes, by key;
    `unshared` names the clusters laid out with every node in its first sub-theme only (`layout_twostage` notes).
    """

    label_metrics: Mapping[str, TextMetrics]
    caption_metrics: TextMetrics
    bounds: Box | None
    nodes: Mapping[str, NodeGeometry]
    regions: tuple[Region, ...]
    paths: Mapping[str, layout.bundling.Path]
    bands: tuple[Band, ...]
    subregions: tuple[Subregion, ...] = ()
    unshared: tuple[str | None, ...] = ()

    @property
    def sha256(self) -> str:
        """Hex digest of the canonical JSON of all fields as they are now, the hash that `to_json` publishes."""
        return _digest(dataclasses.asdict(self))


def _wrap(*paragraphs: str, metrics: TextMetrics) -> tuple[str, ...]:
    """Break each paragraph into lines of whole words (a longer word in pieces) and cut the block after `max_lines` lines.

    Every paragraph starts a line. A cut ends the last line in the ellipsis, which replaces the last character of a full
    line: the ellipsis counts as one of the line's at most `max_chars` characters and so within the line's width budget.
    """
    lines: list[str] = []
    for paragraph in paragraphs:
        first = len(lines)
        for word in paragraph.split():
            for start in range(0, len(word), metrics.max_chars):
                piece = word[start : start + metrics.max_chars]
                if len(lines) > first and len(lines[-1]) + 1 + len(piece) <= metrics.max_chars:
                    lines[-1] += f" {piece}"
                else:
                    lines.append(piece)
    if len(lines) > metrics.max_lines:
        lines = lines[: metrics.max_lines]
        lines[-1] = lines[-1][: metrics.max_chars - 1] + ELLIPSIS
    return tuple(lines)


def _keywords(work: graph_data.WorkFacts) -> tuple[str, ...]:
    """Return the keyword paragraphs of a work label as the page composes them (module notes)."""
    lines: list[str] = []
    for term in work.display_keywords:
        if lines and len(lines[-1] + KEYWORD_JOIN + term) <= LABEL_METRICS["keywords"].max_chars:
            lines[-1] += KEYWORD_JOIN + term
        else:
            lines.append(term)
    if lines and (extra := len(work.keywords) - len(work.display_keywords)) > 0:
        lines[-1] += f" +{extra}"
    return tuple(lines)


def _label(node: graph_data.GraphNode) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return the label lines of a node and the role of each (module notes)."""
    parts: list[tuple[str, tuple[str, ...]]] = [("title" if node.kind == "work" else node.kind, (node.label,))]
    if node.work is not None:
        parts += [("citation", (node.work.citation_label,)), ("keywords", _keywords(node.work))]
    lines: list[str] = []
    roles: list[str] = []
    for role, paragraphs in parts:
        found = _wrap(*paragraphs, metrics=LABEL_METRICS[role])
        lines += found
        roles += [role] * len(found)
    return tuple(lines), tuple(roles)


def _size(lines: tuple[str, ...], metrics: tuple[TextMetrics, ...]) -> tuple[float, float]:
    """Width and height of a text block whose line i has metrics i, including the halo; (0, 0) without lines."""
    if not lines:
        return 0.0, 0.0
    halo = 2 * metrics[0].halo
    width = max(len(line) * item.char_width for line, item in zip(lines, metrics, strict=True))
    return width + halo, sum(item.line_height for item in metrics) + halo


def _outward(box: np.ndarray) -> Box:
    """Round a box outwards to the published coordinate decimals."""
    x0, y0, x1, y1 = (float(value) * _SCALE for value in box)
    return (math.floor(x0) / _SCALE + 0.0, math.floor(y0) / _SCALE + 0.0, math.ceil(x1) / _SCALE + 0.0, math.ceil(y1) / _SCALE + 0.0)


def _caption_metrics(extent: float) -> TextMetrics:
    font = round(max(CAPTION_MIN_FONT, CAPTION_FONT_FRACTION * extent), 1)
    line, char, halo = (round(factor * font, 2) for factor in (CAPTION_LINE, CAPTION_CHAR, CAPTION_HALO))
    return TextMetrics(font, line, char, halo, CAPTION_MAX_CHARS, CAPTION_MAX_LINES)


def _overlaps(boxes: np.ndarray, others: np.ndarray) -> np.ndarray:
    """Per row of boxes (C x 4): whether it overlaps any of the others (M x 4) with positive area."""
    a, b = boxes[:, None, :], others[None, :, :]
    return ((a[..., 0] < b[..., 2]) & (b[..., 0] < a[..., 2]) & (a[..., 1] < b[..., 3]) & (b[..., 1] < a[..., 3])).any(1)


def _extent(outline: np.ndarray) -> np.ndarray:
    """Bounding box (x0, y0, x1, y1) of a polygon (p x 2)."""
    return np.concatenate([outline.min(0), outline.max(0)])


def _caption(index: int, outlines: list[np.ndarray], size: tuple[float, float], gap: float, blocked: np.ndarray) -> np.ndarray | None:
    """Box of the first clear caption slot of region `index` (module notes); None only if even the last ring is not.

    A slot is clear when its box, grown by the gap, meets no blocked box and no other region's outline. A preferred
    slot must also have its centre nearer to its own outline than to any other; a fallback slot whose centre is not is
    only ranked after those whose centre is.
    """
    width, height = size
    own, others = outlines[index], [item for k, item in enumerate(outlines) if k != index]
    centroids = np.array([layout.outline.get_centroid(item) for item in outlines])
    away = centroids[index] - centroids.mean(0)
    out = math.atan2(away[1], away[0]) if len(outlines) > 1 and math.hypot(*away) > 1 else -math.pi / 2
    angle = (np.arange(CAPTION_ANGLES) * (2 * math.pi / CAPTION_ANGLES))[:, None]
    nx, ny = np.cos(angle), np.sin(angle)  # outward directions, each from the outline's support point in it
    support = np.array([layout.outline.get_support(own, np.array([x, y])) for x, y in zip(nx[:, 0], ny[:, 0], strict=True)])

    def turn(target: float) -> np.ndarray:
        return np.abs(np.arctan2(np.sin(angle - target), np.cos(angle - target)))

    def distances(boxes: np.ndarray, items: list[np.ndarray]) -> np.ndarray:
        return np.stack([layout.outline.get_distances(boxes, item) for item in items], 1) if items else np.zeros((len(boxes), 0))

    grow = np.array([-gap, -gap, gap, gap])
    extent = np.vstack([blocked, *(_extent(item) for item in outlines)])
    # Along its outward direction, every slot box of ring `last` (grown by the gap) starts farther from its support point
    # than the diagonal of the extent of all blocked boxes and outlines, so it meets none of them: the fallback ends there.
    last = int((math.hypot(*(extent[:, 2:].max(0) - extent[:, :2].min(0))) + gap) // (height + gap)) + 1
    for steps, fallback in ((np.array(CAPTION_STEPS), False), (np.arange(last + 1), True)):
        reach = np.abs(nx) * width / 2 + np.abs(ny) * height / 2 + gap + steps[None, :] * (height + gap)
        mx, my = (support[:, :1] + nx * reach).ravel(), (support[:, 1:] + ny * reach).ravel()
        preference = (CAPTION_UP * turn(-math.pi / 2) + CAPTION_OUT * turn(out) + CAPTION_STEP_COST * steps[None, :]).ravel()
        boxes = np.stack([mx - width / 2, my - height / 2, mx + width / 2, my + height / 2], 1)
        clash = _overlaps(boxes + grow, blocked) | (distances(boxes + grow, others) == 0.0).any(1)
        centres = np.stack([mx, my, mx, my], 1)
        near = layout.outline.get_distances(centres, own)
        foreign = (distances(centres, others) < near[:, None]).any(1)
        if not fallback:
            clash |= foreign
        order = np.lexsort((np.arange(len(preference)), preference, foreign))
        clear = order[~clash[order]]
        if len(clear):
            return boxes[clear[0]]
    return None


def _bands(graph: layout.graph.LayoutGraph, regions: Mapping[str, layout.result.MapRegion], published: Mapping[str, str | None]) -> tuple[Band, ...]:
    """One band per unordered cluster pair joined by at least one edge record, with the published keys of its layout keys.

    Sorted by the pair of layout keys, which is the canonical order: the Unassigned region's layout key sorts last.
    """
    cluster_of = {node.id: node.cluster for node in graph.nodes}
    pairs: defaultdict[tuple[str, str], set[str]] = defaultdict(set)
    types: defaultdict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for edge in graph.edges:
        a, b = cluster_of[edge.source], cluster_of[edge.target]
        if a != b:
            key = (min(a, b), max(a, b))
            pairs[key].add(f"{edge.source}{SEPARATOR}{edge.target}")
            types[key][edge.type] += 1
    outlines = {key: np.array(region.outline, dtype=np.float64) for key, region in regions.items()}
    round_ = layout.bundling.round_coordinate
    bands: list[Band] = []
    for a, b in sorted(pairs):
        trunk = [layout.bundling.get_port(outlines[a], outlines[b]), layout.bundling.get_port(outlines[b], outlines[a])]
        path = tuple((round_(x), round_(y)) for x, y in trunk)
        bands.append(Band((published[a], published[b]), path, tuple(sorted(pairs[a, b])), dict(sorted(types[a, b].items()))))
    return tuple(bands)


def _canonical(document: Mapping[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical(document).encode()).hexdigest()


def unassigned_key(graph: graph_data.GraphData) -> str:
    """Return the layout key of the Unassigned region: the largest string cluster key of the projection with the suffix.

    As a proper extension it is greater than that key and so than every string key, listed or on a node: it sorts after
    all of them and equals none.
    """
    keys = [cluster.key for cluster in graph.clusters] + [node.cluster for node in graph.nodes]
    return max((key for key in keys if key is not None), default="") + _UNASSIGNED_SUFFIX


def get_layout_graph(graph: graph_data.GraphData) -> layout.graph.LayoutGraph:
    """Return the validated layout input of a non-empty projection.

    The Unassigned region (cluster key None) takes its layout key, which sorts after every authored key (module design
    principles).

    Raises
    ------
    ValueError
        If the layout input violates its contract (no node, a node id holding the separator, a node in a cluster the
        projection does not list, an edge type without weight).

    """
    unassigned = unassigned_key(graph)

    def layout_key(key: str | None) -> str:
        return unassigned if key is None else key

    labels = {layout_key(cluster.key): cluster.label for cluster in graph.clusters}
    nodes, subthemes = [], {}
    for node in graph.nodes:
        radius, hit_radius = NODE_RADII[node.kind]
        lines, roles = _label(node)
        width, height = _size(lines, tuple(LABEL_METRICS[role] for role in roles))
        sizes = {"radius": radius, "hit_radius": hit_radius, "label_width": width, "label_height": height}
        nodes.append({"id": node.id, "cluster": layout_key(node.cluster), "hierarchy": node.hierarchy} | sizes)
        if node.subtheme_key is not None:
            nodes[-1]["subtheme"] = node.subtheme_key
            subthemes[node.subtheme_key] = {"label": node.subtheme or "", "cluster": layout_key(node.cluster)}
        if node.also_subtheme_key is not None:
            nodes[-1]["also_subtheme"] = node.also_subtheme_key
            subthemes[node.also_subtheme_key] = {"label": node.also_subtheme or "", "cluster": layout_key(node.cluster)}
    used = sorted({layout_key(node.cluster) for node in graph.nodes} & set(labels))
    document: dict[str, Any] = {
        "clusters": {key: {"label": labels[key]} for key in used},
        "edge_type_weights": dict(graph.edge_type_weights),
        "label_offset": {"dx": LABEL_GAP, "dy": -(LABEL_HALO + LABEL_LINE / 2)},
        "nodes": nodes,
        "edges": [{"source": edge.source, "target": edge.target, "type": edge.type} for edge in graph.edges],
    }
    return layout.graph.parse_graph(document | ({"subthemes": subthemes} if subthemes else {}))


def compute_overview(graph: graph_data.GraphData) -> OverviewGeometry:
    """Compute the overview geometry of a projection.

    Parameters
    ----------
    graph : GraphData
        The projection of a project (`outputs_graph_data.project_graph`); only nodes, edges, clusters and the edge-type
        weights are read.

    Returns
    -------
    OverviewGeometry
        Nodes, regions with their cluster keys and captions, paths of all drawn pairs, bands, bounds and the hash over
        all of them; the empty geometry for a projection without nodes.

    Raises
    ------
    ValueError
        The layout input violates its contract (`get_layout_graph`).
    RuntimeError
        The layout failed, a drawn pair has no route, or a region has no clear caption slot (ruled out for a finite
        layout by the outermost caption ring).

    """
    if not graph.nodes:
        return OverviewGeometry(LABEL_METRICS, _caption_metrics(0.0), None, {}, (), {}, ())
    lgraph, unassigned = get_layout_graph(graph), unassigned_key(graph)
    mapped = layout.result.compute_map_layout(lgraph)
    keys = [f"{source}{SEPARATOR}{target}" for source, target in layout.graph.get_drawn_pairs(lgraph)]
    missing = [key for key in keys if len(mapped.paths.get(key, ())) < _ROUTE_POINTS]
    if missing:
        msg = f"{len(missing)} drawn pairs have no route, first: {missing[0]}"
        raise RuntimeError(msg)
    positions = np.array([mapped.positions[node.id] for node in lgraph.nodes], dtype=np.float64)
    hit = np.array([node.hit_radius for node in lgraph.nodes], dtype=np.float64)[:, None]
    labels = layout.graph.get_label_boxes(lgraph, positions)
    outlines = [np.array(region.outline, dtype=np.float64) for region in mapped.regions.values()]
    blocked = np.vstack([np.hstack([positions - hit, positions + hit]), labels])
    extent = np.vstack([blocked, *(_extent(item) for item in outlines)])
    lo, hi = extent[:, :2].min(0), extent[:, 2:].max(0)
    metrics = _caption_metrics(float((hi - lo).max()))
    published = {key: None if key == unassigned else key for key in mapped.regions}  # the Unassigned region back to None
    regions: list[Region] = []
    round_ = layout.bundling.round_coordinate
    for index, key in enumerate(mapped.regions):  # sorted layout keys: the canonical order and the order of the outlines
        region, lines = mapped.regions[key], _wrap(lgraph.clusters[key], metrics=metrics)
        box = None
        if lines:
            found = _caption(index, outlines, _size(lines, (metrics,) * len(lines)), CAPTION_GAP * metrics.font_size, blocked)
            if found is None:
                msg = f"no caption slot of region {published[key]!r} is clear of nodes, labels, captions and other regions"
                raise RuntimeError(msg)
            blocked = np.vstack([blocked, found])
            extent = np.vstack([extent, found])
            box = _outward(found)
        x, y = layout.outline.get_centroid(outlines[index])
        regions.append(Region(published[key], round_(x), round_(y), region.outline, lines, box))
    texts = {node.id: _label(node) for node in graph.nodes}
    nodes = {
        node.id: NodeGeometry(
            *mapped.positions[node.id], node.radius, node.hit_radius, *texts[node.id], _outward(label) if texts[node.id][0] else None
        )
        for node, label in zip(lgraph.nodes, labels, strict=True)
    }
    bounds = _outward(np.concatenate([extent[:, :2].min(0), extent[:, 2:].max(0)]))
    subregions = tuple(
        Subregion(key, published[item.cluster], item.label, item.outline, item.anchor, _wrap(item.label, metrics=_SUBREGION_WRAP))
        for key, item in mapped.subregions.items()
    )
    bands = _bands(lgraph, mapped.regions, published)
    unshared = tuple(published[key] for key in mapped.unshared)
    return OverviewGeometry(LABEL_METRICS, metrics, bounds, nodes, tuple(regions), dict(mapped.paths), bands, subregions, unshared)


def to_json(geometry: OverviewGeometry) -> str:
    """Return the geometry as canonical JSON (sorted keys, no spaces, UTF-8 text), its hash under `sha256`.

    The hash is taken from the exact document written next to it, so it stays true to the bytes even if a caller
    changed a published mapping after the build.
    """
    document = dataclasses.asdict(geometry)
    return _canonical(document | {"sha256": _digest(document)})
