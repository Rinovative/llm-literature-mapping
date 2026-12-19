"""Search a project in OpenAlex by queries or by the references and citations of given works, and record every hit.

Responsibilities:
  - Add the arguments of `search` and its handler to the parser `cli_main` gives
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, and warn in one line without it
  - Run the queries, or the snowball of the named works (every work with an OpenAlex id when none is named), with the
    run's cache folder `<cache>/<run>`, and print the counts and the path of the report that lists the new candidates

Design principles:
  - Thin orchestration: the checks, the requests, the ledger records and the report live in
    `llm_literature_mapping.sources.search`
  - A refused input or a failed request exits with status 1 and the error on stderr; the key is never printed

This module does NOT:
  - Write a file itself, draft queries, decide which candidates matter or print values of the environment file

Notes:
  Usage:
    llm-literature-mapping search --project P --cache C --run ID --query TEXT [--query TEXT ...] [--env-file F]
    llm-literature-mapping search --project P --cache C --run ID --snowball [WORK_OR_OPENALEX_ID ...] [--env-file F]
  Replay:
    a run id reuses `<cache>/<run>`, so a rerun answers from the answers that run captured and a run a failed request
    ended goes on from them; a fresh capture takes a new run id.

"""

import argparse
import os
import sys
from pathlib import Path

from llm_literature_mapping import common, sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `search` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    start = parser.add_mutually_exclusive_group(required=True)
    start.add_argument("--query", action="append", metavar="TEXT", help="OpenAlex query; repeat it for more queries")
    help_snowball = "work keys or OpenAlex ids whose references and citations are read; none: every work with an OpenAlex id"
    start.add_argument("--snowball", nargs="*", metavar="ID", help=help_snowball)
    parser.add_argument("--run", required=True, help="run id, also the name of its cache subfolder and report")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the search and print its counts, or exit with status 1 on a refused input or a failed request."""
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        if not env.get(sources.http.KEY_VARIABLE):
            print(f"warning: {sources.http.KEY_VARIABLE} is not set; the shared OpenAlex quota without a key is small", file=sys.stderr)
        client = sources.search.run_client(args.cache, args.run, env)
        if args.query is not None:
            result = sources.search.run_queries(args.project, args.run, args.query, client)
        else:
            result = sources.search.run_snowball(args.project, args.run, args.snowball, client)
    except (ValueError, OSError, sources.http.SourceError, common.locks.LockError) as error:
        print(f"search failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in result.counts().items():
        print(f"{name}: {count}")
    print(f"report: {result.path}")
    return 0
