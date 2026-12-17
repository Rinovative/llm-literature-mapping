"""Write a copy of a project folder whose work keys and PDF names are derived again from the current work data.

Responsibilities:
  - Run `project.rekey.rekey_project` on the given folders and print the counts of works, changed keys and changed PDF names

Design principles:
  - Thin orchestration: key derivation, reference rewriting, PDF copies and the publication live in `src.project`
  - A refused input exits with status 1 and the error on stderr; nothing is written then

This module does NOT:
  - Change the source folder or write anything but the new folder

Notes:
  Usage (from the checkout):
    python scripts/rekey_project.py --project P --out O

"""

import argparse
import sys
from pathlib import Path

from src import project


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Copy a project folder with work keys and PDF names derived again from the work data.")
    parser.add_argument("--project", type=Path, required=True, help="project folder (only read)")
    parser.add_argument("--out", type=Path, required=True, help="new project folder (must not exist)")
    return parser.parse_args()


def main() -> None:
    """Re-key the project into the new folder and print its counts, or exit with status 1 on a refused input."""
    args = _arguments()
    try:
        result = project.rekey.rekey_project(args.project, args.out)
    except (ValueError, OSError) as error:
        print(f"re-keying failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"works: {len(result.keys)}")
    print(f"changed keys: {result.changed_keys}")
    print(f"changed PDF names: {result.changed_pdf_names}")
    print(f"folder: {args.out}")


if __name__ == "__main__":
    main()
