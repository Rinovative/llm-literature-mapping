"""Build the revised legacy graph page of a migrated project from its records, with the round-trip comparison where it applies.

Responsibilities:
  - Load the project, its legacy sidecar `reports/legacy_unmapped.json` and the `graph_columns` of its migration config
  - Project the records onto the page payloads and write them into a copy of the template page; a text is unmarked
    only when its item is `verified` (`outputs_checks.item_status`, D2)
  - Print each work whose bibliography was not found in OpenAlex or Crossref (its paper title carries the label of
    `outputs_checks.BIBLIOGRAPHY_LABELS`) and their count, also where the round trip does not apply
  - Where the round trip applies (`legacy_roundtrip.applies`: no check and no audit entry of another run than the
    migration), compare the template's own payloads with the written ones, write the Markdown report, print the counts
    per rule and payload key and exit 1 on any unexplained difference; otherwise print one line saying that the project
    carries review changes, so the round trip (the migration's acceptance) does not apply, and exit 0

Design principles:
  - Thin orchestration: projection, writing and comparison live in `llm_literature_mapping.outputs`; every input is required, none has a fallback
  - Never overwrites: page and report go to new files through `llm_literature_mapping.common.files`
  - Writes outside projects only: page and report are written into their folders' real paths, and one that lies in a
    project folder ends the script with a message, an existing entry (a symbolic link included) with FileExistsError,
    before anything is read (`common.locks.resolve_new`)

This module does NOT:
  - Change the template, the project or the config, or check the page in a browser

Notes:
  Usage (from the checkout; a light step for the login node):
    python scripts/migration/build_legacy_graph.py --template T --project P --config C --out O [--pdf-base ../pdfs/] [--report R]

"""

import argparse
import json
import sys
from pathlib import Path

from llm_literature_mapping import common, migration, outputs, project

_SIDECAR = Path("reports") / "legacy_unmapped.json"


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Write a migrated project's records into its revised legacy graph page.")
    parser.add_argument("--template", type=Path, required=True, help="revised legacy page used as template (read only)")
    parser.add_argument("--project", type=Path, required=True, help="migrated project folder with reports/legacy_unmapped.json")
    parser.add_argument("--config", type=Path, required=True, help="migration config of the project (its graph_columns)")
    parser.add_argument("--out", type=Path, required=True, help="new file for the page")
    parser.add_argument("--pdf-base", default="../pdfs/", help="path of the filed PDFs relative to the page (default ../pdfs/)")
    parser.add_argument("--report", type=Path, help="new file for the Markdown round-trip report, written where the round trip applies")
    return parser.parse_args()


def main() -> None:
    """Project and write; where the round trip applies, compare and report and exit 1 when a difference is unexplained."""
    args = _arguments()
    targets: dict[str, Path] = {}
    for name, path in (("out", args.out), ("report", args.report)):
        if path is not None:
            targets[name], owner = common.locks.resolve_new(path)  # an existing entry, a symbolic link included, raises FileExistsError
            if owner is not None:
                msg = f"{path} lies in the project folder {owner}; the legacy tools write only outside projects"
                raise SystemExit(msg)
    loaded = project.store.load_project(args.project)
    sidecar = json.loads((args.project / _SIDECAR).read_text(encoding="utf-8"))
    if not isinstance(sidecar, dict):
        msg = f"{args.project / _SIDECAR}: the legacy sidecar is not a JSON object"
        raise SystemExit(msg)
    config = migration.run.load_config(args.config)
    columns = config.graph_columns
    payloads = outputs.legacy_dataset.project_payloads(loaded, sidecar, graph_columns=columns, pdf_base=args.pdf_base)
    reference = outputs.legacy_page.read_payloads(args.template)
    written = outputs.legacy_page.write_page(args.template, payloads, targets["out"])
    print(f"page written to {args.out}")
    not_found = [key for key, work in loaded.works.items() if not outputs.checks.bibliography_found(work)]
    for key in not_found:
        print(f"bibliography not found in OpenAlex or Crossref\t{key}")
    print(f"works not found\t{len(not_found)}")
    if not outputs.legacy_roundtrip.applies(loaded):
        print("the project carries review changes, so the round trip (the migration's acceptance) does not apply")
        return
    report = outputs.legacy_roundtrip.compare(reference, written, loaded, graph_columns=columns, pdf_base=args.pdf_base)
    if "report" in targets:
        common.files.write_new_text(targets["report"], outputs.legacy_roundtrip.render_markdown(report))
    for (rule, key), count in report.counts.items():
        print(f"{rule}\t{key}\t{count}")
    print(f"unexplained\t{len(report.unexplained)}")
    sys.exit(0 if report.ok else 1)


if __name__ == "__main__":
    main()
