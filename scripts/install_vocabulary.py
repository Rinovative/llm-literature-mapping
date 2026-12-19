"""Install an approved area and method vocabulary into a literature project.

Responsibilities:
  - Run `project.vocabulary.install` on the given project folder and vocabulary file and print the current and retired
    entries of each vocabulary

Design principles:
  - Thin orchestration: reading, merging, validation, the lock and the writes live in `llm_literature_mapping.project`
  - A refused input exits with status 1 and the error on stderr; nothing is written then

This module does NOT:
  - Change any classification value of a work

Notes:
  Usage (from the checkout):
    python scripts/install_vocabulary.py --project P --vocabulary V
  V holds `areas:` and `methods:`, each a list of `{name, description}`; an installed entry V no longer names stays retired.

"""

import argparse
import sys
from pathlib import Path

from llm_literature_mapping import common, project


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Install an approved area and method vocabulary into a literature project.")
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--vocabulary", type=Path, required=True, help="approved vocabulary file (areas, methods)")
    return parser.parse_args()


def main() -> None:
    """Install the vocabulary and print its entries, or exit with status 1 on a refused input."""
    args = _arguments()
    try:
        installed = project.vocabulary.install(args.project, args.vocabulary)
    except (ValueError, OSError, common.locks.LockError) as error:
        print(f"installation failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, entries in installed.current.items():
        print(f"{name}: {len(entries)} current, retired {installed.retired[name] or 'none'}")


if __name__ == "__main__":
    main()
