"""Store the operating agent's findings in a project: the works, resources and exclusions of one or more update files.

Responsibilities:
  - Add the arguments of `store` and its handler to the parser `cli_main` gives
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, as `import` does
  - Run the update and print its summary: one line per work and resource with what the call removed from it, the counts
    of the quote statuses, one line per quote not confirmed with its place, the exclusions and one line per warning (a
    failed lookup, a filed PDF that does not show its title on its first pages, a claim's number that none of its quotes
    holds, an assignment no method group connects)

Design principles:
  - Thin orchestration: validation, lookups, locators and writes live in `literature_evidence_map.project.update`
  - A refused call (every reason listed, nothing written), a held lock or a failed request exits with status 1 and the
    error on stderr; the key is never printed

This module does NOT:
  - Write a file itself, choose a cache folder or print values of the environment file

Notes:
  Usage (on ICE on the login node: a new or identified work is looked up in the scholarly APIs):
    literature-evidence-map store --project P --cache C [--env-file F] FILE [FILE ...]
  The help text sums up the merge rules of an update file; `project_update` describes its whole format.

"""

import argparse
import os
import sys
from pathlib import Path

from literature_evidence_map import project, sources

_DESCRIPTION = """Store the works, resources and exclusions of update files, all or nothing.
An entry of works or resources names a stored record by key or a new one by new. A given field replaces the stored one,
a field not given stays, null clears an optional field; slide: null removes the slide. implementations, relations and
work_links replace the stored list, add_implementations, add_relations and add_work_links append to it, update_relations
changes the given fields of stored relations by their id. identify gives a stored work no provider identified yet its
identity: a doi, openalex or arxiv id, or authors and year. The output names everything a call removed."""


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `store`, its description and its handler to `parser`."""
    parser.description = _DESCRIPTION
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    parser.add_argument("files", type=Path, nargs="+", metavar="FILE", help="update file (YAML with works, resources and exclude)")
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
    for quote in stored.unconfirmed:
        print(quote)
    if stored.excluded:
        print(f"excluded: {', '.join(stored.excluded)}")
    for warning in stored.warnings:
        print(f"warning: {warning}")
    return 0
