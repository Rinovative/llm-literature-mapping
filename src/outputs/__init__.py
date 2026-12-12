"""
Rendered outputs of a literature project (docs/PLAN.md sections 4.6 and 4.11).

Provides:
- legacy_browser: `export_layout_input` and `check_page`, which export the layout input of a legacy page and check a page in Chromium
- legacy_map: `embed_map_layout`, which embeds a computed map layout into a legacy literature-network page
- legacy_architecture: `embed_architecture`, which replaces the page's architecture stages by those of a data document
- legacy_lanes: `embed_lane_diagram`, which replaces the page's lower architecture diagram by a lane diagram
- xlsx: `build_xlsx`, the workbook of a project with its six views and unverified statements marked (D2)
"""

from . import outputs_legacy_architecture as legacy_architecture
from . import outputs_legacy_browser as legacy_browser
from . import outputs_legacy_lanes as legacy_lanes
from . import outputs_legacy_map as legacy_map
from . import outputs_xlsx as xlsx

__all__ = [
    "legacy_architecture",
    "legacy_browser",
    "legacy_lanes",
    "legacy_map",
    "xlsx",
]
