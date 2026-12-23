"""Write the page texts, the work list and the reading order that reading agents need as files into a project's `records/reading/`.

Responsibilities:
  - Add the arguments of `texts` and its handler to the parser `cli_main` gives
  - Run the preparation of the named works, or of every work with a PDF and without a claim, and print the works written
    and left out, the folder and the next step

Design principles:
  - Thin orchestration: the choice of works, the page texts, the reading order and the writes live in
    `literature_evidence_map.extraction.reading`
  - A refusal for the project or the call exits with status 1 and the error on stderr; a work without usable text is
    named and exits with status 0

This module does NOT:
  - Start an agent, store its update files or send a request

Notes:
  Usage (on ICE on the login node, since it holds the project lock):
    literature-evidence-map texts --project P --cache C [KEY ...]

"""

import argparse
import sys
from pathlib import Path

from literature_evidence_map import extraction


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `texts` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("keys", nargs="*", metavar="KEY", help="work keys; none takes every work with a PDF and without a claim")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Write the reading folder and print what it holds, or exit with status 1 on a refusal."""
    try:
        reading = extraction.reading.write_texts(args.project, args.cache, args.keys)
    except (ValueError, OSError, RuntimeError) as error:  # a held lock is a RuntimeError
        print(f"texts failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"texts: {len(reading.works)} works, {sum(reading.works.values())} pages")
    for key, reason in reading.skipped.items():
        print(f"not written: {key}: {reason}")
    print(f"folder: {reading.path}")
    if reading.works:
        print(f"next: give each reading agent this folder and keys of {extraction.reading.WORK_LIST}, then run store on its <key>.yaml files")
    return 0
