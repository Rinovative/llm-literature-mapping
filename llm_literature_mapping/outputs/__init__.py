"""
Rendered outputs of a literature project (docs/PLAN.md sections 4.6 and 4.11).

Provides:
- bib: `render` and `select`, the `.bib` of a project's shown works with its diagnostics, and the verbatim selection of
  its entries by key
- bib_subset: `write_subset`, a built `.bib` cut down to the entries a paper cites, as a new dated file in `outputs/`
- build: `build_outputs`, the page, the workbook, the deck and the `.bib` of a project written as new dated files into
  its `outputs/`, with the check report in `reports/`, under the project lock
- citations: `read_keys`, the keys a LaTeX `.aux` or `.tex` file or a key list cites
- checks: `item_status` and `bibliography_found` with `STATUS_LABELS` and `BIBLIOGRAPHY_LABELS`, the one rule by which
  the outputs mark what the code could not confirm («ungeprüft», «fehlt») and a bibliography not found in OpenAlex or Crossref
- graph_data: `project_graph` and `to_json`, the projection of a project onto the nodes, edges, relation records and
  evidence items of the literature-network page, with `node_id` and `split_node_id`
- graph_layout: `compute_overview`, `get_layout_graph` and `to_json`, the overview geometry of a projection: positions, label
  and caption boxes, regions, routes, bands, bounds and their hash
- graph_payloads: `page_payloads`, the adapter of a projection and its overview geometry onto the payloads the page's
  renderer reads, with the evidence status of every shown item
- graph_page: `render_page`, the self-contained offline literature-network page of a projection and its overview geometry
  (the interface of the page accepted for project A), and its diagnostics
- legacy_browser: `export_layout_input` and `check_page`, which export the layout input of a legacy page and check a page in Chromium
- legacy_map: `embed_map_layout`, which embeds a computed map layout into a legacy literature-network page
- legacy_architecture: `embed_architecture`, which replaces the page's architecture stages by those of a data document
- legacy_lanes: `embed_lane_diagram`, which replaces the page's lower architecture diagram by a lane diagram
- legacy_dataset: `project_payloads` and `derive_legend`, the projection of a migrated project onto a legacy page's payloads
- legacy_page: `read_payloads` and `write_page`, which read and replace those payloads in a revised legacy page
- legacy_roundtrip: `applies`, `compare` and `render_markdown`, the round trip of a migration snapshot that explains every difference by a named rule
- report: `render_report` and `report_name`, the check report of a build: counts, open items, 10 statements to check
  against the PDF and the works new or changed since the previous report
- slides: `build_slides` and `has_texts`, the deck of a project from one template: overview tables, detail slides and
  figure slides
- status: `project_status`, the counts of a project's state: works, evidence items by status and what is still open
- xlsx: `build_xlsx`, the workbook of a project with its six views and unverified items marked (D2)
"""

from . import outputs_bib as bib
from . import outputs_bib_subset as bib_subset
from . import outputs_build as build
from . import outputs_checks as checks
from . import outputs_citations as citations
from . import outputs_graph_data as graph_data
from . import outputs_graph_layout as graph_layout
from . import outputs_graph_page as graph_page
from . import outputs_graph_payloads as graph_payloads
from . import outputs_legacy_architecture as legacy_architecture
from . import outputs_legacy_browser as legacy_browser
from . import outputs_legacy_dataset as legacy_dataset
from . import outputs_legacy_lanes as legacy_lanes
from . import outputs_legacy_map as legacy_map
from . import outputs_legacy_page as legacy_page
from . import outputs_legacy_roundtrip as legacy_roundtrip
from . import outputs_report as report
from . import outputs_slides as slides
from . import outputs_status as status
from . import outputs_xlsx as xlsx

__all__ = [
    "bib",
    "bib_subset",
    "build",
    "checks",
    "citations",
    "graph_data",
    "graph_layout",
    "graph_page",
    "graph_payloads",
    "legacy_architecture",
    "legacy_browser",
    "legacy_dataset",
    "legacy_lanes",
    "legacy_map",
    "legacy_page",
    "legacy_roundtrip",
    "report",
    "slides",
    "status",
    "xlsx",
]
