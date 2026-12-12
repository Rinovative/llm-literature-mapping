"""Build the revised legacy graph page of a migrated project from its records, with a round-trip comparison.

Responsibilities:
  - Load the project, its legacy sidecar `reports/legacy_unmapped.json` and the `graph_columns` of its migration config
  - Project the records onto the page payloads, write them into a copy of the template page and compare the template's
    own payloads with the written ones
  - Write the Markdown report, print the counts per rule and payload key and exit 1 on any unexplained difference

Design principles:
  - Thin orchestration: projection, writing and comparison live in `src.outputs`; every input is required, none has a fallback
  - Never overwrites: page and report go to new files through `src.common.files`

This module does NOT:
  - Change the template, the project or the config, or check the page in a browser

Notes:
  Usage (from the checkout; a light step for the login node):
    python scripts/build_legacy_graph.py --template T --project P --config C --out O [--pdf-base ../pdfs/] [--report R]

"""

import argparse
import json
import sys
from pathlib import Path

from src import common, migration, outputs, project

_SIDECAR = Path("reports") / "legacy_unmapped.json"


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Write a migrated project's records into its revised legacy graph page.")
    parser.add_argument("--template", type=Path, required=True, help="revised legacy page used as template (read only)")
    parser.add_argument("--project", type=Path, required=True, help="migrated project folder with reports/legacy_unmapped.json")
    parser.add_argument("--config", type=Path, required=True, help="migration config of the project (its graph_columns)")
    parser.add_argument("--out", type=Path, required=True, help="new file for the page")
    parser.add_argument("--pdf-base", default="../pdfs/", help="path of the filed PDFs relative to the page (default ../pdfs/)")
    parser.add_argument("--report", type=Path, help="new file for the Markdown round-trip report")
    return parser.parse_args()


def main() -> None:
    """Project, write, compare and report; exit 1 when a difference is unexplained."""
    args = _arguments()
    loaded = project.store.load_project(args.project)
    sidecar = json.loads((args.project / _SIDECAR).read_text(encoding="utf-8"))
    if not isinstance(sidecar, dict):
        msg = f"{args.project / _SIDECAR}: the legacy sidecar is not a JSON object"
        raise SystemExit(msg)
    config = migration.run.load_config(args.config)
    payloads = outputs.legacy_dataset.project_payloads(loaded, sidecar, graph_columns=config.graph_columns, pdf_base=args.pdf_base)
    reference = outputs.legacy_page.read_payloads(args.template)
    written = outputs.legacy_page.write_page(args.template, payloads, args.out)
    report = outputs.legacy_roundtrip.compare(reference, written, loaded, graph_columns=config.graph_columns, pdf_base=args.pdf_base)
    if args.report is not None:
        common.files.write_new_text(args.report, outputs.legacy_roundtrip.render_markdown(report))
    print(f"page written to {args.out}")
    for (rule, key), count in report.counts.items():
        print(f"{rule}\t{key}\t{count}")
    print(f"unexplained\t{len(report.unexplained)}")
    sys.exit(0 if report.ok else 1)


if __name__ == "__main__":
    main()
