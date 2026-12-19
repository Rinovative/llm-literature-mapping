"""Search a project in OpenAlex, a query run from an accepted plan or a snowball round after a screening, and record every hit.

Responsibilities:
  - Add the arguments of `search` and its handler to the parser `cli_main` gives
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, and warn in one line without it
  - Load and check the plan file and run a query run, or run a snowball round after the given screening run, with the
    run's cache folder `<cache>/<run>`, and print the counts and the path of the run record

Design principles:
  - Thin orchestration: the plan check, the round's pins, the requests and the run record live in
    `llm_literature_mapping.sources.search`
  - A refused input or a failed request exits with status 1 and the error on stderr; the key is never printed

This module does NOT:
  - Write a file itself, draft queries, screen candidates or print values of the environment file

Notes:
  Usage:
    llm-literature-mapping search --project P --plan FILE --run ID --cache C [--env-file F]
    llm-literature-mapping search --project P --after-screening R --run ID --cache C [--env-file F]
  Replay:
    a run id reuses `<cache>/<run>`, so a repeat answers from the answers that run captured; a fresh capture takes a
    new run id. A repeat that does not reproduce the run's record is refused (`llm_literature_mapping.sources.search`,
    Notes: Replay).

"""

import argparse
import os
import sys
from pathlib import Path

from llm_literature_mapping import common, project, sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `search` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    start = parser.add_mutually_exclusive_group(required=True)
    start.add_argument("--plan", type=Path, help="search plan file of a query run (queries per guiding question, optional seeds)")
    start.add_argument("--after-screening", type=Path, help="applied screening run folder a snowball round follows")
    parser.add_argument("--run", required=True, help="run id, also the name of its cache subfolder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside the project folder")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the search and print its counts, or exit with status 1 on a refused input or a failed request."""
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        if not env.get(sources.http.KEY_VARIABLE):
            print(f"warning: {sources.http.KEY_VARIABLE} is not set; the shared OpenAlex quota without a key is small", file=sys.stderr)
        plan = sources.search.load_plan(args.project, args.plan) if args.plan else None
        client = sources.search.run_client(args.project, args.cache, args.run, env)
        if plan is not None:
            record = sources.search.run_search(args.project, args.run, plan, client)
        else:
            record = sources.search.run_round(args.project, args.run, args.after_screening, client)
    except (ValueError, OSError, sources.http.SourceError, common.locks.LockError) as error:
        print(f"search failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in record.counts.items():
        print(f"{name}: {count}")
    print(f"run record: {args.project / project.candidates.FOLDER / project.candidates.RUNS / args.run / sources.search.RUN_FILE}")
    return 0
