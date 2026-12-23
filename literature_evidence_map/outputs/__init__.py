"""
Rendered outputs of a literature project (REFERENCE.md section 6).

Provides:
- bib: `render` and `select`, the `.bib` of a project's shown works with its diagnostics, and the verbatim selection of
  its entries by key
- bib_subset: `write_subset`, a built `.bib` cut down to the entries a paper cites, as a file in `outputs/`
- build: `build_outputs`, the page, the workbook, the deck and the `.bib` of a project written into
  its `outputs/`, with the check report in `records/reports/`, under the project lock
- citations: `read_keys`, the keys a LaTeX `.aux` or `.tex` file or a key list cites
- checks: `item_status` and `bibliography_found` with `STATUS_LABELS` and `BIBLIOGRAPHY_LABELS`, the one rule by which
  the outputs mark what the code could not confirm (`unverified`, `missing`) and a bibliography not found in OpenAlex or Crossref
- graph_data: `project_graph` and `to_json`, the projection of a project onto the nodes, edges, relation records and
  evidence items of the literature-network page, with `node_id` and `split_node_id`
- graph_layout: `compute_overview`, `get_layout_graph` and `to_json`, the overview geometry of a projection: positions, label
  and caption boxes, regions, routes, bands, bounds and their hash
- graph_payloads: `page_payloads`, the adapter of a projection and its overview geometry onto the payloads the page's
  renderer reads, with the evidence status of every shown item
- graph_page: `render_page`, the self-contained offline literature-network page of a projection and its overview geometry,
  and its diagnostics
- missing: `write_missing`, the works without a PDF as a `.bib` for a reference manager and as a page of links by publisher
- report: `render_report` and `record_hashes`, the check report of a build: counts, open items, hints, 10 statements to
  check against the PDF and the works new or changed since the previous build
- slides: `build_slides` and `has_texts`, the deck of a project from one template: overview tables, detail slides and
  figure slides
- status: `project_status`, the counts of a project's state: works, evidence items by status and what is still open
- xlsx: `build_xlsx`, the workbook of a project with its six views and unverified items marked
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
from . import outputs_missing as missing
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
    "missing",
    "report",
    "slides",
    "status",
    "xlsx",
]
