"""Write the works of a project without a PDF as a list for Zotero and as a page of links to click through.

Responsibilities:
  - Add the arguments of `missing` and its handler to the parser `cli_main` gives
  - Write both files and print the number of works, the paths and the names files changed by hand are kept under

Design principles:
  - Thin orchestration: the choice of the works, the page, the lock and the publication live in `literature_evidence_map.outputs.missing`
  - A project that does not load and a held lock exit with status 1 and the error on stderr

This module does NOT:
  - Look for a PDF (`fetch`) or put the works into Zotero (`zotero-find`)

Notes:
  Usage (on ICE on the login node: a writer of the project that holds its lock):
    literature-evidence-map missing --project P

"""

import argparse
import datetime as dt
import sys
from pathlib import Path

from literature_evidence_map import outputs


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `missing` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Write the list and the page and print their paths, or exit with status 1 on a refusal."""
    try:
        count, written, kept = outputs.missing.write_missing(args.project, now=dt.datetime.now().astimezone())
    except (ValueError, OSError, RuntimeError) as error:  # a held lock is a RuntimeError
        print(f"missing failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"works without a PDF: {count}")
    for path in kept:
        print(f"changed by hand, kept as {path}")
    for path in written:
        print(f"wrote {path}")
    return 0
