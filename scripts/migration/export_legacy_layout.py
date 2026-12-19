"""Export the layout input graph of a legacy literature-network page.

Responsibilities:
  - Run the page in headless Chromium through `llm_literature_mapping.outputs` and write its layout input document as JSON
  - Print the node, edge and cluster counts

Design principles:
  - Thin orchestration: the export and its validation live in `llm_literature_mapping.outputs`; `llm_literature_mapping.common.files` publishes
    atomically
  - Never overwrites: no entry may exist at the output yet (a symbolic link included), and it is written into its
    folder's real path, which must lie outside every project folder (`common.locks.resolve_new`); the page is only read

This module does NOT:
  - Compute the layout, change the page or choose the edge-type weights

Notes:
  Usage (from the checkout; on ICE inside a Slurm job with `PLAYWRIGHT_BROWSERS_PATH=../runtime/playwright`):
    python scripts/migration/export_legacy_layout.py --page P --output O
  The output is the `--layout-input` of `scripts/migration/revise_legacy_graph.py`.

"""

import argparse
import json
from pathlib import Path

from llm_literature_mapping import common, outputs


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export the layout input graph of a legacy literature-network page.")
    parser.add_argument("--page", type=Path, required=True, help="legacy literature-network page (read only)")
    parser.add_argument("--output", type=Path, required=True, help="new file for the layout input document (JSON)")
    return parser.parse_args()


def main() -> None:
    """Export the layout input and write it to a new file."""
    args = _arguments()
    output, owner = common.locks.resolve_new(args.output)  # an existing entry, a symbolic link included, raises FileExistsError
    if owner is not None or not output.parent.is_dir():
        msg = f"output {args.output} must be a new file in an existing folder outside every project folder"
        raise SystemExit(msg)
    document = outputs.legacy_browser.export_layout_input(args.page)
    common.files.write_new_text(output, json.dumps(document, ensure_ascii=False, indent=1) + "\n")
    print(f"{len(document['nodes'])} nodes, {len(document['edges'])} edges, {len(document['clusters'])} clusters written to {args.output}")


if __name__ == "__main__":
    main()
