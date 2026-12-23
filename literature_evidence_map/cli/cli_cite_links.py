"""Propose a project's citation links, new ones and stored ones without a quote, as an update file for `store` with quotes from the citing PDFs.

Responsibilities:
  - Add the arguments of `cite-links` and its handler to the parser `cli_main` gives
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, as `search` does
  - Run the match and print its counts, the paths of the report and the update file, and the `store` command that files it

Design principles:
  - Thin orchestration: the match, the requests and the two files live in `literature_evidence_map.sources.citations`
  - Nothing is stored: the agent looks at the list first
  - A refused input, a held lock or a failed request exits with status 1 and the error on stderr; the key is never printed

This module does NOT:
  - Write a file itself, store a relation or print values of the environment file

Notes:
  Usage (on ICE on the login node: it holds the project lock and asks OpenAlex):
    literature-evidence-map cite-links --project P --cache C [--env-file F] [KEY ...]

"""

import argparse
import os
import shlex
import sys
from pathlib import Path

from literature_evidence_map import sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `cite-links` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    parser.add_argument("keys", nargs="*", metavar="KEY", help="works the pairs must cite or be cited by; none: every shown work")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the match and print what it proposes, or exit with status 1 on a refusal, a held lock or a failed request."""
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        links = sources.citations.propose(args.project, args.cache, args.keys, env=env)
    except (ValueError, OSError, RuntimeError) as error:  # a held lock and a failed request are RuntimeErrors
        print(f"cite-links failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in links.counts().items():
        print(f"{name}: {count}")
    print(f"report: {args.project / sources.citations.REPORT_FILE}")
    if links.proven or links.stored_proven:
        env_file = ["--env-file", str(args.env_file)] if args.env_file else []
        update = str(args.project / sources.citations.UPDATE_FILE)
        command = ["literature-evidence-map", "store", "--project", str(args.project), "--cache", str(args.cache), *env_file, update]
        print(f"nothing is stored yet; read the report, then: {shlex.join(command)}")
    return 0
