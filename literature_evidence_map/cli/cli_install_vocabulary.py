"""Install an approved area and method vocabulary into a literature project.

Responsibilities:
  - Add the arguments of `install-vocabulary` and its handler to the parser `cli_main` gives
  - Run `project.vocabulary.install` on the given project folder and vocabulary file and print the current and retired
    entries of each vocabulary

Design principles:
  - Thin orchestration: reading, merging, validation, the lock and the writes live in `literature_evidence_map.project`
  - A refused input exits with status 1 and the error on stderr; nothing is written then

This module does NOT:
  - Change any classification value of a work

Notes:
  Usage (on ICE on the login node, like the other project commands):
    literature-evidence-map install-vocabulary --project P --vocabulary V
  V holds `areas:` and `methods:`, each a list of `{name, description}`, a method's optionally with `family`, a code of the
  project's `method_families.yaml`; an installed entry V no longer names stays retired.

"""

import argparse
import sys
from pathlib import Path

from literature_evidence_map import common, project


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `install-vocabulary` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--vocabulary", type=Path, required=True, help="approved vocabulary file (areas, methods)")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Install the vocabulary and print its entries, or exit with status 1 on a refused input."""
    try:
        installed = project.vocabulary.install(args.project, args.vocabulary)
    except (ValueError, OSError, common.locks.LockError) as error:
        print(f"installation failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, entries in installed.current.items():
        print(f"{name}: {len(entries)} current, retired {installed.retired[name] or 'none'}")
    return 0
