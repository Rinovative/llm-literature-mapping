"""Fetch the open-access PDFs of named candidates or of the works without PDF for the import and list the rest for the inbox.

Responsibilities:
  - Add the arguments of `fetch` and its handler to the parser `cli_main` gives
  - Run the fetch of the project and print its counts and the path of `reports/fetch.md`, which holds the import
    command for the fetched PDFs and one manual line per chosen candidate without one

Design principles:
  - Thin orchestration: the choice of candidates, the lookups of works without one, downloads, checks, receipts and
    report live in `llm_literature_mapping.sources.fetch`
  - A refusal for the project (lock held, no local file system, project, ledger or a receipt that does not load, a name
    that is no candidate or work, another file under a PDF's name, a `fetched/` or `reports/` that is a symbolic link or
    no folder) exits with status 1 and the error on stderr; a failed or rejected download is an outcome in the report and
    exits with status 0

This module does NOT:
  - Import the fetched PDFs, write a file itself or take an API key

Notes:
  Usage (on ICE on the login node, like the search and the import; never through Slurm, since the project lock does not
  exclude a writer on another node):
    llm-literature-mapping fetch --project P [CANDIDATE_OR_WORK_KEY ...]
  Without a name every work without PDF that has an OpenAlex id or a DOI is chosen; a work without candidate is looked
  up in OpenAlex first. A rerun skips candidates whose PDF is fetched and verifies, never tries a rejected location
  again and retries a failed (transient) one.

"""

import argparse
import sys
from pathlib import Path

from llm_literature_mapping import common, sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `fetch` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    help_names = "candidate ids or work keys; none: every work without PDF that has an OpenAlex id or a DOI"
    parser.add_argument("names", nargs="*", metavar="ID", help=help_names)
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the fetch and print its counts, or exit with status 1 on a refusal for the project."""
    try:
        report = sources.fetch.run_fetch(args.project, sources.fetch.Downloader(), args.names)
    except (ValueError, OSError, common.locks.LockError) as error:
        print(f"fetch failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in report.counts().items():
        print(f"{name}: {count}")
    print(f"report: {report.path}")
    return 0
