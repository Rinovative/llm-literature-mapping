"""Write the one-time copy of a migrated project folder in which every work gets its final names from its stored record.

Responsibilities:
  - Run `project.rekey.rekey_project` on the given folders and print the counts of works, changed keys, changed PDF
    names and retained works, and the path of the re-key report

Design principles:
  - Thin orchestration: key derivation, reference rewriting, PDF copies and the publication live in `llm_literature_mapping.project`
  - A refused input exits with status 1 and the error on stderr; nothing is written then

This module does NOT:
  - Change the source folder (it is read under its project lock, so on the login node) or write anything but the new
    folder

Notes:
  Usage (from the checkout):
    python scripts/migration/rekey_project.py --project P --out O
  Migration only: the source is the quiescent migration snapshot after the metadata apply; a folder holding a re-key
  report is refused.

"""

import argparse
import sys
from pathlib import Path

from llm_literature_mapping import common, project


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Copy a migrated project folder once, with final names from its records.")
    parser.add_argument("--project", type=Path, required=True, help="project folder (only read)")
    parser.add_argument("--out", type=Path, required=True, help="new project folder (must not exist)")
    return parser.parse_args()


def main() -> None:
    """Re-key the project into the new folder and print its counts, or exit with status 1 on a refused input."""
    args = _arguments()
    try:
        result = project.rekey.rekey_project(args.project, args.out)
    except (ValueError, OSError, common.locks.LockError) as error:  # a held source lock too
        print(f"re-keying failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"works: {len(result.keys)}")
    print(f"changed keys: {result.changed_keys}")
    print(f"changed PDF names: {result.changed_pdf_names}")
    print(f"retained: {len(result.retained)}")
    print(f"folder: {args.out}; report: {args.out / 'reports' / 'rekey.md'}")


if __name__ == "__main__":
    main()
