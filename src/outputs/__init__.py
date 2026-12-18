"""
Rendered outputs of a literature project (docs/PLAN.md sections 4.6 and 4.11).

Provides:
- checks: `current_bindings`, `cited_work`, `checked`, `bibliography_problem(s)` and `bibliography_state`, the review's
  checked rule with the current binding of the PDF an item cites (also read-only from the cache), why a work's
  bibliography counts as unchecked and how it is verified (by agent, by code or not)
- graph_data: `project_graph` and `to_json`, the projection of a project onto the nodes, edges, relation records and
  evidence items of the literature-network page, with `node_id` and `split_node_id`
- graph_layout: `compute_overview`, `get_layout_graph` and `to_json`, the overview geometry of a projection: positions, label
  and caption boxes, regions, routes, bands, bounds and their hash
- legacy_browser: `export_layout_input` and `check_page`, which export the layout input of a legacy page and check a page in Chromium
- legacy_map: `embed_map_layout`, which embeds a computed map layout into a legacy literature-network page
- legacy_architecture: `embed_architecture`, which replaces the page's architecture stages by those of a data document
- legacy_lanes: `embed_lane_diagram`, which replaces the page's lower architecture diagram by a lane diagram
- legacy_dataset: `project_payloads` and `derive_legend`, the projection of a migrated project onto a legacy page's payloads
- legacy_page: `read_payloads` and `write_page`, which read and replace those payloads in a revised legacy page
- legacy_roundtrip: `applies`, `compare` and `render_markdown`, the round trip of a migration snapshot that explains every difference by a named rule
- xlsx: `build_xlsx`, the workbook of a project with its six views and unchecked items marked (D2)
"""

from . import outputs_checks as checks
from . import outputs_graph_data as graph_data
from . import outputs_graph_layout as graph_layout
from . import outputs_legacy_architecture as legacy_architecture
from . import outputs_legacy_browser as legacy_browser
from . import outputs_legacy_dataset as legacy_dataset
from . import outputs_legacy_lanes as legacy_lanes
from . import outputs_legacy_map as legacy_map
from . import outputs_legacy_page as legacy_page
from . import outputs_legacy_roundtrip as legacy_roundtrip
from . import outputs_xlsx as xlsx

__all__ = [
    "checks",
    "graph_data",
    "graph_layout",
    "legacy_architecture",
    "legacy_browser",
    "legacy_dataset",
    "legacy_lanes",
    "legacy_map",
    "legacy_page",
    "legacy_roundtrip",
    "xlsx",
]
