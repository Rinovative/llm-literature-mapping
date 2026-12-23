"""Gather existing literature (reference lists, PDF folders, other literature projects, Zotero collections) into one update file for `store`.

Responsibilities:
  - Add the arguments of `collect` and its handler to the parser `cli_main` gives
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, and warn in one line without
    it; the Zotero key of a source `zotero:<collection>` stands in the same place
  - Run the collection of the given sources, or of the project's setting `literature`, and print the counts, what could not
    be read, the report path and the next commands

Design principles:
  - Thin orchestration: the reading, the joining, the title lookups and the files live in
    `literature_evidence_map.sources.collect`
  - A refusal for the project or the call and a failed request exit with status 1 and the error on stderr; a source that
    cannot be read and an open work are named and exit with status 0; the key is never printed

This module does NOT:
  - File a work or a PDF (`store` and `import` do), choose a cache folder or print values of the environment file

Notes:
  Usage (on ICE on the login node: a work without id is looked up in OpenAlex by its title):
    literature-evidence-map collect --project P --cache C [--env-file F] [SOURCE ...]

"""

import argparse
import os
import sys
from pathlib import Path

from literature_evidence_map import sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `collect` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    help_sources = ".bib, .ris or .yaml list, literature project, folder or zotero:COLLECTION; none takes `literature` of the project's settings"
    parser.add_argument("sources", type=Path, nargs="*", metavar="SOURCE", help=help_sources)
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the collection and print its counts and the next commands, or exit with status 1 on a refusal or a failed request."""
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        if not env.get(sources.http.KEY_VARIABLE):
            print(f"warning: {sources.http.KEY_VARIABLE} is not set; the shared OpenAlex quota without a key is small", file=sys.stderr)
        collected = sources.collect.collect(args.project, args.sources, args.cache, env=env, env_file=args.env_file)
    except (ValueError, OSError, RuntimeError) as error:  # a held lock and a failed request are RuntimeErrors
        print(f"collect failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in collected.counts().items():
        print(f"{name}: {count}")
    print(f"PDFs for works held without one: {collected.attached}")
    print(f"PDFs for import: {len(collected.pdfs)}")
    for source in collected.sources:
        for note in source.notes:
            print(f"{source.path}: {note}")
    print(f"report: {collected.path}")
    for command in collected.commands:
        print(f"next: {command}")
    return 0
