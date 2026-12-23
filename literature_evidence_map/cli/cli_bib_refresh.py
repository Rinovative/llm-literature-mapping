"""Refresh the publication data of every work of a project from Crossref and OpenAlex.

Responsibilities:
  - Add the arguments of `bib-refresh` and its handler to the parser `cli_main` gives
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, as `store` does
  - Run the refresh and print one outcome line per work key

Design principles:
  - Thin orchestration: lookups, comparison and writes live in `literature_evidence_map.project.bib_refresh`
  - A project that does not load, a held lock, a project on no
    local file system or a refused cache folder exits with status 1 and the error on stderr; a failed lookup of one work
    is its outcome line, not the command's failure

This module does NOT:
  - Write a file itself, choose a cache folder or print values of the environment file

Notes:
  Usage (on ICE on the login node only: a writer of the project that looks works up in the scholarly APIs):
    literature-evidence-map bib-refresh --project P --cache C [--env-file F]

"""

import argparse
import os
import sys
from pathlib import Path

from literature_evidence_map import project, sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `bib-refresh` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the refresh and print its outcome lines, or exit with status 1 when the project or the cache folder refuses it."""
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        lines = project.bib_refresh.refresh(args.project, args.cache, env=env)
    except (ValueError, OSError, RuntimeError) as error:  # a held lock is a RuntimeError
        print(f"bib-refresh failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for line in lines:
        print(line)
    return 0
