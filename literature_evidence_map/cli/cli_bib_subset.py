"""Cut a built `.bib` down to the entries a paper cites, as one file in the project's `outputs/` in place of an earlier cut.

Responsibilities:
  - Add the arguments of `bib-subset` and its handler to the parser `cli_main` gives
  - Write the subset, print its path and the name an earlier one changed by hand is kept under, and list the cited keys
    the full `.bib` lacks once on stderr

Design principles:
  - Thin orchestration: key reading, selection, lock and publication live in `literature_evidence_map.outputs.bib_subset`
  - Unknown keys exit with status 1 after the known ones are written; a refusal (a wildcard, an unreadable input, a
    `.bib` this tool did not write, a held lock) exits with status 1 and the error on stderr

This module does NOT:
  - Build the full `.bib` (`build` does)

Notes:
  Usage (on ICE on the login node: a writer of the project that holds its lock):
    literature-evidence-map bib-subset --project P FULL.bib PAPER.aux|PAPER.tex|KEYS.txt

"""

import argparse
import datetime as dt
import sys
from pathlib import Path

from literature_evidence_map import outputs


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `bib-subset` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("full", type=Path, metavar="FULL.bib", help="a .bib a build of this tool wrote")
    parser.add_argument("cited", type=Path, metavar="INPUT", help="the paper's .aux or .tex, or a file of keys separated by commas or whitespace")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Write the subset and print its path; return 1 when a cited key is unknown, exit with status 1 on a refusal."""
    try:
        path, unknown, kept = outputs.bib_subset.write_subset(args.project, args.full, args.cited, now=dt.datetime.now().astimezone())
    except (ValueError, OSError, RuntimeError) as error:  # a held lock is a LockError, a RuntimeError
        print(f"bib-subset failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    if kept is not None:
        print(f"{path.name} was not as this command recorded it; kept as {kept}")
    print(f"wrote {path} ({path.stat().st_size} bytes)")
    if unknown:
        print(f"keys not in {args.full} ({len(unknown)}): {', '.join(unknown)}", file=sys.stderr)
        return 1
    return 0
