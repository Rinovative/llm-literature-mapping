"""Revise a legacy literature-network page: embed the map layout, the architecture stages and the lane diagram.

Responsibilities:
  - Read the page, the layout input graph and the architecture data document, validate the document with the
    architecture module's own check, then read its stage and manual-only figures
  - Compute the map layout and chain the three pure embeddings of `llm_literature_mapping.outputs` in a fixed order
  - Write the revised page atomically to a new output path

Design principles:
  - Thin orchestration: every validation and transformation lives in `llm_literature_mapping.layout` and `llm_literature_mapping.outputs`
  - Never overwrites: no entry may exist at the output yet (the page or a symbolic link included), and it is written into
    its folder's real path, which must lie outside every project folder (`common.locks.resolve_new`); figure paths are
    relative to the data document and must stay inside its folder; `llm_literature_mapping.common.files` publishes it
    atomically

This module does NOT:
  - Change the page in place, fetch any data or decide stage, lane or figure content

Notes:
  Usage (from the checkout, inside a Slurm allocation because the layout computation is not trivial):
    python scripts/migration/revise_legacy_graph.py --page P --layout-input G --architecture A --output O
  Order: map layout (`legacy_map`), stages (`legacy_architecture`), lane diagram (`legacy_lanes`).

"""

import argparse
import json
from pathlib import Path
from typing import Any

from llm_literature_mapping import common, layout, outputs


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Embed map layout, architecture stages and lane diagram into a legacy page.")
    parser.add_argument("--page", type=Path, required=True, help="legacy literature-network page (read only)")
    parser.add_argument("--layout-input", type=Path, required=True, help="layout input graph document (JSON)")
    parser.add_argument("--architecture", type=Path, required=True, help="architecture data document (JSON)")
    parser.add_argument("--output", type=Path, required=True, help="new file for the revised page")
    return parser.parse_args()


def _read_json(path: Path) -> Any:  # noqa: ANN401 - a JSON document of any shape; the embedders validate it
    return json.loads(path.read_text(encoding="utf-8"))


def _figures(architecture: dict[str, Any], folder: Path) -> dict[str, str]:
    """Read each stage's and each manual-only module's figure once every path is a relative path inside the data document's folder."""
    root, paths = folder.resolve(), {}
    entries = [(stage["id"], stage["figure"]) for stage in architecture["stages"]] + list(architecture.get("manual_figures", {}).items())
    for key, relative in entries:
        path = (root / relative).resolve()
        if Path(relative).is_absolute() or not path.is_relative_to(root):
            msg = f"figure {key!r}: path {relative!r} is not a relative path inside the folder of the data document"
            raise ValueError(msg)
        paths[key] = path
    return {key: path.read_text(encoding="utf-8") for key, path in paths.items()}


def main() -> None:
    """Run the revision chain and write the revised page."""
    args = _arguments()
    output, owner = common.locks.resolve_new(args.output)  # an existing entry, the page or a symbolic link included, raises FileExistsError
    if owner is not None:
        msg = f"output {args.output} lies in the project folder {owner}; the legacy tools write only outside projects"
        raise SystemExit(msg)
    graph_document = _read_json(args.layout_input)
    architecture = _read_json(args.architecture)
    outputs.legacy_architecture.check_document(architecture)  # a malformed document is refused before any figure is read
    figures = _figures(architecture, args.architecture.parent)
    map_layout = layout.result.compute_map_layout(layout.graph.parse_graph(graph_document))
    html = args.page.read_text(encoding="utf-8")
    html = outputs.legacy_map.embed_map_layout(html, map_layout.to_document(), graph_document["edge_type_weights"])
    html = outputs.legacy_architecture.embed_architecture(html, architecture, figures)
    html = outputs.legacy_lanes.embed_lane_diagram(html, architecture["lanes"], architecture["state_module"], architecture["state_inputs"])
    common.files.write_new_text(output, html)
    print(f"revised page written to {args.output}")


if __name__ == "__main__":
    main()
