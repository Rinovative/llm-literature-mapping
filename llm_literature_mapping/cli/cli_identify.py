"""Identify the works of a project folder in OpenAlex and Crossref and write the bibliographic data and citation edges.

Responsibilities:
  - Add the arguments of `review identify` and its handler to the parser `cli_main` gives
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, and warn in one line without it
  - Read the accepted identity proposals of `--proposals` (a review run's `identification_proposals.yaml`), replayed
    against the project by the review (`review.run.accepted`, the page texts in `<cache>/pages`), without a request
  - Run the identification of the chosen works and print the counts and the report path

Design principles:
  - Thin orchestration: lookups, the write policy, the records and the report live in `llm_literature_mapping.sources`
  - A refused input or a failed request exits with status 1 and the error on stderr; the key is never printed

This module does NOT:
  - Write a file itself, choose a cache folder or print values of the environment file

Notes:
  Usage:
    llm-literature-mapping review identify --project P --cache C [--works K [K ...]] [--proposals FILE] [--env-file F]

"""

import argparse
import os
import sys
from pathlib import Path

from llm_literature_mapping import common, review, sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `review identify` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("--works", nargs="+", help="work keys (default: every work)")
    parser.add_argument("--proposals", type=Path, help="identification_proposals.yaml of a review run (accepted identity proposals)")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the identification and print its counts, or exit with status 1 on a refused input or a failed request."""
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        if not env.get(sources.http.KEY_VARIABLE):
            print(f"warning: {sources.http.KEY_VARIABLE} is not set; the shared OpenAlex quota without a key is small", file=sys.stderr)
        proposals = review.run.accepted(args.proposals, args.project, args.cache / "pages") if args.proposals else None
        report = sources.identify.identify_works(args.project, args.cache, keys=args.works, proposals=proposals, env=env)
    except (ValueError, OSError, sources.http.SourceError, common.locks.LockError) as error:
        print(f"identification failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in report.counts().items():
        print(f"{name}: {count}")
    print(f"report: {report.path}")
    return 0
