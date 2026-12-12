"""Revise a legacy literature-network page: embed the map layout, the architecture stages and the lane diagram.

Responsibilities:
  - Read the page, the layout input graph and the architecture data document with its stage figures
  - Compute the map layout and chain the three pure embeddings of `src.outputs` in a fixed order
  - Write the revised page atomically to a new output path

Design principles:
  - Thin orchestration: every validation and transformation lives in `src.layout` and `src.outputs`
  - Never overwrites: the output must not exist yet and must not be the page; figure paths are relative to the
    data document and must stay inside its folder; `src.common.files` publishes it atomically

This module does NOT:
  - Change the page in place, fetch any data or decide stage, lane or figure content

Notes:
  Usage (from the checkout, inside a Slurm allocation because the layout computation is not trivial):
    python scripts/revise_legacy_graph.py --page P --layout-input G --architecture A --output O
  Order: map layout (`legacy_map`), stages (`legacy_architecture`), lane diagram (`legacy_lanes`).

"""

import argparse
import json
from pathlib import Path
from typing import Any

from src import common, layout, outputs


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
    """Read each stage's figure; its path is relative to the data document and must stay inside its folder."""
    root, figures = folder.resolve(), {}
    for stage in architecture["stages"]:
        path = (root / stage["figure"]).resolve()
        if Path(stage["figure"]).is_absolute() or not path.is_relative_to(root):
            msg = f"stage {stage['id']!r}: figure {stage['figure']!r} is not a relative path inside the folder of the data document"
            raise ValueError(msg)
        figures[stage["id"]] = path.read_text(encoding="utf-8")
    return figures


def main() -> None:
    """Run the revision chain and write the revised page."""
    args = _arguments()
    if args.output.resolve() == args.page.resolve() or args.output.exists():
        msg = f"output {args.output} must be a new file, not the page or an existing file"
        raise SystemExit(msg)
    graph_document = _read_json(args.layout_input)
    architecture = _read_json(args.architecture)
    figures = _figures(architecture, args.architecture.parent)
    map_layout = layout.result.compute_map_layout(layout.graph.parse_graph(graph_document))
    html = args.page.read_text(encoding="utf-8")
    html = outputs.legacy_map.embed_map_layout(html, map_layout.to_document(), graph_document["edge_type_weights"])
    html = outputs.legacy_architecture.embed_architecture(html, architecture, figures)
    html = outputs.legacy_lanes.embed_lane_diagram(html, architecture["lanes"], architecture["state_module"], architecture["state_inputs"])
    common.files.write_new_text(args.output, html)
    print(f"revised page written to {args.output}")


if __name__ == "__main__":
    main()
