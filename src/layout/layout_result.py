"""Published result of the map layout: rounded positions, cluster regions, bundled paths and their hash.

Responsibilities:
  - Run the two-stage layout and the bundling for a validated graph and round the published values
  - Hold them in the immutable `MapLayout` and render the document form with its determinism hash

Design principles:
  - The hash covers exactly the rounded positions and paths of the document, in canonical JSON, so two
    runs on the same graph on one platform give the same hash
  - A non-finite position, region value or path coordinate raises instead of reaching the published values
    or the hash (defence behind the bounded input domain)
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
from . import layout_twostage as twostage


@dataclass(frozen=True, slots=True)
class MapRegion:
    """Axis-aligned ellipse of a cluster (centre and semi-axes, rounded to 0.1) with its caption."""

    x: float
    y: float
    rx: float
    ry: float
    label: str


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

    """

    positions: Mapping[str, tuple[float, float]]
    regions: Mapping[str, MapRegion]
    paths: Mapping[str, bundling.Path]
    sha256: str

    def to_document(self) -> dict[str, Any]:
        """Return the JSON-ready document ``{"positions", "regions", "paths", "sha256"}``."""
        return {
            "positions": {node_id: [x, y] for node_id, (x, y) in self.positions.items()},
            "regions": {
                key: {"x": region.x, "y": region.y, "rx": region.rx, "ry": region.ry, "label": region.label} for key, region in self.regions.items()
            },
            "paths": {key: [[x, y] for x, y in points] for key, points in self.paths.items()},
            "sha256": self.sha256,
        }


def _digest(positions: Mapping[str, tuple[float, float]], paths: Mapping[str, bundling.Path]) -> str:
    canonical = json.dumps({"positions": dict(positions), "paths": dict(paths)}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def compute_map_layout(graph: inputs.LayoutGraph) -> MapLayout:
    """Compute the map layout of a validated graph.

    Parameters
    ----------
    graph : LayoutGraph
        Validated layout input.

    Returns
    -------
    MapLayout
        Positions and regions rounded to 0.1, bundled paths and the determinism hash.

    Raises
    ------
    RuntimeError
        The overlap removal of a cluster did not converge, or a position, region value or path coordinate
        is not finite.

    """
    node_positions, node_regions = twostage.compute_twostage_layout(graph)
    if not (np.isfinite(node_positions).all() and np.isfinite(node_regions).all()):
        msg = "compute_map_layout: node positions and cluster regions must be finite before routing"
        raise RuntimeError(msg)
    paths = bundling.compute_bundled_paths(graph, node_positions, node_regions)
    # The bundler rounds its points; rounding keeps nan and inf, so this check still sees them.
    if not np.isfinite([value for points in paths.values() for point in points for value in point]).all():
        msg = "compute_map_layout: path coordinates must be finite"
        raise RuntimeError(msg)
    round_ = bundling.round_coordinate
    positions = {node.id: (round_(x), round_(y)) for node, (x, y) in zip(graph.nodes, node_positions, strict=True)}
    regions = {
        key: MapRegion(x=round_(x), y=round_(y), rx=round_(rx), ry=round_(ry), label=graph.clusters[key])
        for key, (x, y, rx, ry) in zip(sorted(graph.clusters), node_regions, strict=True)
    }
    return MapLayout(
        positions=MappingProxyType(positions),
        regions=MappingProxyType(regions),
        paths=MappingProxyType(paths),
        sha256=_digest(positions, paths),
    )
