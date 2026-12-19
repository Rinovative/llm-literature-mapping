"""Store the operating agent's findings in a project: the works, sections and exclusions of one or more update files.

Responsibilities:
  - Add the arguments of `store` and its handler to the parser `cli_main` gives
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, as `import` does
  - Run the update and print its summary: one line per work, the counts of the quote statuses, the exclusions and
    one warning line per work whose filed PDF does not show its title on its first pages

Design principles:
  - Thin orchestration: validation, lookups, locators and writes live in `llm_literature_mapping.project.update`
  - A refused call (every reason listed, nothing written), a held lock or a failed request exits with status 1 and the
    error on stderr; the key is never printed

This module does NOT:
  - Write a file itself, choose a cache folder or print values of the environment file

Notes:
  Usage (on ICE on the login node: a new work is looked up in the scholarly APIs):
    llm-literature-mapping store --project P --cache C [--env-file F] FILE [FILE ...]

"""

import argparse
import os
import sys
from pathlib import Path

from llm_literature_mapping import project, sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `store` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    parser.add_argument("files", type=Path, nargs="+", metavar="FILE", help="update file (YAML with works and exclude)")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the update and print what it stored, or exit with status 1 on a refusal, a held lock or a failed request."""
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        stored = project.update.store_files(args.project, args.cache, args.files, env=env)
    except (ValueError, OSError, RuntimeError) as error:  # a held lock and a failed request are RuntimeErrors
        print(f"store failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for line in stored.lines:
        print(line)
    print(f"quote statuses: {', '.join(f'{status} {count}' for status, count in stored.statuses.items()) or 'none'}")
    if stored.excluded:
        print(f"excluded: {', '.join(stored.excluded)}")
    for warning in stored.warnings:
        print(f"warning: {warning}")
    return 0
