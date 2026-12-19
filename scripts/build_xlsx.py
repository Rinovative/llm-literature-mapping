"""Build the workbook of a literature project folder.

Responsibilities:
  - Call `build_xlsx` of `llm_literature_mapping.outputs.outputs_xlsx` for one project folder, its page-text cache and a new output path
  - Print the rows per sheet, each work whose bibliography or classification is not checked with the reason, and the
    number of marked (not checked) cells

Design principles:
  - Thin orchestration: the sheets and their marking live in `llm_literature_mapping.outputs`; the file is published atomically and never replaces one

This module does NOT:
  - Change the project, create the output or cache folder or choose the output path

Notes:
  Usage (from the checkout):
    python scripts/build_xlsx.py --project P --cache K --out O
  By convention O is `<P>/outputs/<name>.xlsx`, so the relative PDF links `../pdfs/<name>` reach the PDFs of the project;
  the build then holds the project lock, so it runs on the login node, and K lies outside every project.

"""

import argparse
from pathlib import Path

from llm_literature_mapping import outputs


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the workbook of a literature project.")
    parser.add_argument("--project", type=Path, required=True, help="project folder (read only)")
    parser.add_argument("--cache", type=Path, required=True, help="existing page-text cache folder")
    parser.add_argument("--out", type=Path, required=True, help="new workbook path; its folder must exist")
    return parser.parse_args()


def main() -> None:
    """Build the workbook and print its summary."""
    args = _arguments()
    summary = outputs.xlsx.build_xlsx(args.project, args.out, args.cache)
    for sheet, rows in summary.rows.items():
        print(f"{sheet}: {rows} rows")
    for key, problem in summary.unchecked_bibliographies.items():
        print(f"bibliography unchecked\t{key}\t{problem}")
    for key, problem in summary.unchecked_classifications.items():
        print(f"classification unchecked\t{key}\t{problem}")
    unchecked = (
        f"unchecked bibliographies: {len(summary.unchecked_bibliographies)}; unchecked classifications: {len(summary.unchecked_classifications)}"
    )
    print(f"marked cells: {summary.marked_cells}; {unchecked}; workbook {args.out}")


if __name__ == "__main__":
    main()
