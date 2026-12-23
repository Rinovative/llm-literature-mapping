"""Rank the open candidates of a project and write the first ones with their abstracts to one report.

Responsibilities:
  - Add the arguments of `candidates` and its handler to the parser `cli_main` gives
  - Print the counts, the candidates most key works cite (at most `MOST_CITED`) and the path of the report, and say when
    the ranking rests on the queries alone

Design principles:
  - Thin orchestration: the ranking, the project lock and the report live in `literature_evidence_map.sources.rank`
  - A refused project exits with status 1 and the error on stderr

This module does NOT:
  - Request anything, change the ledger or decide which candidates matter

Notes:
  Usage:
    literature-evidence-map candidates --project P [--top N]

"""

import argparse
import sys
from pathlib import Path

from literature_evidence_map import common, sources

MOST_CITED = 10


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `candidates` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--top", type=int, default=sources.rank.DEFAULT_TOP, metavar="N", help="candidates the report lists (default: %(default)s)")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Write the report and print its summary, or exit with status 1 on a refused input."""
    try:
        ranking = sources.rank.run_candidates(args.project, args.top)
    except (ValueError, OSError, common.locks.LockError) as error:
        print(f"candidates failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in ranking.counts().items():
        print(f"{name}: {count}")
    if not ranking.linked:
        print(sources.rank.NO_LINKS)
    cited = [item for item in ranking.ranked if item.cited_by]
    for item in sorted(cited, key=lambda item: -item.cited_by)[:MOST_CITED]:
        print(f"cited by {item.cited_by} key works\t{item.candidate.id}\t{item.candidate.title}")
    print(f"report: {args.project / sources.rank.REPORT}")
    return 0
