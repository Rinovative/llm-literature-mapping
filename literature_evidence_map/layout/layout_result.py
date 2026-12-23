"""Published result of the map layout: rounded positions, cluster and sub-theme outlines, bundled paths and their hash.

Responsibilities:
  - Run the two-stage layout for a validated graph, finalize every cluster and sub-theme outline, route the bundled
    paths on the finalized cluster outlines and round the published values
  - Hold them in the immutable `MapLayout` and render the document form with its determinism hash

Design principles:
  - An outline is finalized once, here: rounding its vertices one by one can turn a nearly straight run concave, so
    the published polygon is the convex hull of the rounded vertices (`layout_outline.get_hull`: counter-clockwise from
    the lexicographically smallest vertex, collinear and repeated points dropped); the routes take their ports on it as
    the bands do, and captions, bounds, the sub-theme invariant, the metric and the page read exactly this polygon
  - The hash covers exactly the rounded positions and paths of the document, in canonical JSON, so two
    runs on the same graph on one platform give the same hash
  - A non-finite position, outline point, anchor or path coordinate raises instead of reaching the
    published values or the hash (defence behind the bounded input domain)
  - The caller owns persistence: nothing is written here

This module does NOT:
  - Validate input (layout_graph owns that), compute the numerics or write files
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

import numpy as np

from . import layout_bundling as bundling
from . import layout_graph as inputs
from . import layout_outline as outline
from . import layout_twostage as twostage


@dataclass(frozen=True, slots=True)
class MapRegion:
    """Finalized outline of a cluster (convex counter-clockwise polygon, points rounded to 0.1) with its caption."""

    outline: bundling.Path
    label: str


@dataclass(frozen=True, slots=True)
class MapSubregion:
    """Rounded outline of a sub-theme (as a region's) with its caption, cluster key and caption anchor (rounded to 0.1).

    The anchor is the point just below which the page paints the caption's last line (`layout_twostage` notes).
    """

    outline: bundling.Path
    label: str
    cluster: str
    anchor: tuple[float, float]


@dataclass(frozen=True, slots=True)
class MapLayout:
    """Layout of one graph.

    Attributes
    ----------
    positions : Mapping[str, tuple[float, float]]
        Node id to centre, rounded to 0.1.
    regions : Mapping[str, MapRegion]
        Cluster key to region, in sorted key order.
    paths : Mapping[str, tuple[tuple[float, float], ...]]
        ``"source|target"`` to the polyline of every drawn pair.
    sha256 : str
        Hex digest of the canonical JSON of the positions and paths of the document.
    subregions : Mapping[str, MapSubregion]
        Sub-theme key to its region inside its cluster's region, in sorted key order; empty without sub-themes.
    unshared : tuple[str, ...]
        Sorted keys of the clusters laid out without shared nodes because no arrangement was found (`layout_twostage`
        notes); a diagnostic, not part of the document.

    """

    positions: Mapping[str, tuple[float, float]]
    regions: Mapping[str, MapRegion]
    paths: Mapping[str, bundling.Path]
    sha256: str
    subregions: Mapping[str, MapSubregion] = MappingProxyType({})
    unshared: tuple[str, ...] = ()

    def to_document(self) -> dict[str, Any]:
        """Return the JSON-ready document ``{"positions", "regions", "subregions", "paths", "sha256"}``."""

        def points(path: bundling.Path) -> list[list[float]]:
            return [[x, y] for x, y in path]

        return {
            "positions": {node_id: [x, y] for node_id, (x, y) in self.positions.items()},
            "regions": {key: {"outline": points(region.outline), "label": region.label} for key, region in self.regions.items()},
            "subregions": {
                key: {"outline": points(item.outline), "label": item.label, "cluster": item.cluster, "anchor": list(item.anchor)}
                for key, item in self.subregions.items()
            },
            "paths": {key: points(path) for key, path in self.paths.items()},
            "sha256": self.sha256,
        }


def _digest(positions: Mapping[str, tuple[float, float]], paths: Mapping[str, bundling.Path]) -> str:
    canonical = json.dumps({"positions": dict(positions), "paths": dict(paths)}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _finalize(points: inputs.FloatArray) -> bundling.Path:
    """Return the published polygon of an outline: the convex hull of its rounded vertices (module design principles)."""
    hull = outline.get_hull(np.array(bundling.round_points(points), dtype=np.float64))
    return tuple((float(x), float(y)) for x, y in hull)


def compute_map_layout(graph: inputs.LayoutGraph) -> MapLayout:
    """Compute the map layout of a validated graph.

    Parameters
    ----------
    graph : LayoutGraph
        Validated layout input.

    Returns
    -------
    MapLayout
        Positions and sub-theme anchors rounded to 0.1, the finalized region and sub-theme outlines, bundled paths and
        the determinism hash.

    Raises
    ------
    RuntimeError
        The overlap removal of a cluster did not converge, or a position, outline point, anchor or path coordinate
        is not finite.

    """
    node_positions, node_regions, node_subregions, anchors, unshared = twostage.compute_twostage_layout(graph)
    if not all(np.isfinite(values).all() for values in (node_positions, anchors, *node_regions, *node_subregions)):
        msg = "compute_map_layout: node positions, cluster and sub-theme outlines and anchors must be finite before routing"
        raise RuntimeError(msg)
    outlines = [_finalize(points) for points in node_regions]
    # The routes leave each region at a port of its published outline, read back as the bands read it, so both share it.
    paths = bundling.compute_bundled_paths(graph, node_positions, [np.array(points, dtype=np.float64) for points in outlines])
    # The bundler rounds its points; rounding keeps nan and inf, so this check still sees them.
    if not np.isfinite([value for points in paths.values() for point in points for value in point]).all():
        msg = "compute_map_layout: path coordinates must be finite"
        raise RuntimeError(msg)
    round_ = bundling.round_coordinate
    positions = {node.id: (round_(x), round_(y)) for node, (x, y) in zip(graph.nodes, node_positions, strict=True)}
    regions = {key: MapRegion(outline=points, label=graph.clusters[key]) for key, points in zip(sorted(graph.clusters), outlines, strict=True)}
    subregions = {
        key: MapSubregion(outline=_finalize(points), label=item.label, cluster=item.cluster, anchor=(round_(x), round_(y)))
        for (key, item), points, (x, y) in zip(graph.subthemes.items(), node_subregions, anchors, strict=True)
        if len(points)  # a sub-theme that lost all its nodes to the fallback has no region
    }
    return MapLayout(
        positions=MappingProxyType(positions),
        regions=MappingProxyType(regions),
        paths=MappingProxyType(paths),
        sha256=_digest(positions, paths),
        subregions=MappingProxyType(subregions),
        unshared=unshared,
    )
