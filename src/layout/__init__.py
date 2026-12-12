"""
Deterministic map layout of a literature graph (docs/PLAN.md section 4.7).

Provides:
- graph: validated input contract (`parse_graph`, `LayoutGraph`) and the quantities derived from it
- twostage: cluster regions by coupling, then node positions inside them
- bundling: straight paths inside a cluster, bundled paths between clusters
- result: `compute_map_layout`, the rounded `MapLayout` and its document with the determinism hash
- metrics: `measure_layout`, the layout quality metrics of the D7 tests
"""

from . import layout_bundling as bundling
from . import layout_graph as graph
from . import layout_metrics as metrics
from . import layout_result as result
from . import layout_twostage as twostage

__all__ = ["bundling", "graph", "metrics", "result", "twostage"]
