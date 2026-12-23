"""Import PDFs into a project: attach each to the work its own DOI identifies, file it as a new work, or list it with its reason.

Responsibilities:
  - Add the arguments of `import` and its handler to the parser `cli_main` gives
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, and warn in one line without it
  - Run the import of the given PDF files and folders (by default the project's `inbox/` and `records/fetched/`) and print the
    counts per outcome, the number of filed PDFs removed from those two folders and the report path; the report lists
    each PDF left where it is with its reason and the commands of a pending text recovery, whose import names the same
    `--env-file`

Design principles:
  - Thin orchestration: the identification, the decisions, the records, the filed and removed PDFs and the report live
    in `literature_evidence_map.sources.importer`
  - A refusal for the project or the call (a held lock, a given path that does not exist, a cache folder inside any
    project or missing, a project that does not load, a failed write) exits with status 1 and the error on stderr; a
    PDF that cannot be read, identified or filed is listed with its reason in the report and exits with status 0; the
    key is never printed

This module does NOT:
  - Write a file itself, choose a cache folder, print values of the environment file or submit a Slurm job

Notes:
  Usage (on ICE on the login node: the identification calls the scholarly APIs):
    literature-evidence-map import --project P --cache C [--env-file F] [PATH ...]
  A `no_text` PDF first needs the text recovery the report names (`literature-evidence-map recover-texts`, on ICE
  in a Slurm job step); a new import then takes it.

"""

import argparse
import os
import sys
from pathlib import Path

from literature_evidence_map import common, sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `import` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    parser.add_argument(
        "paths", type=Path, nargs="*", metavar="PATH", help="PDF file or folder (read recursively); none takes inbox/ and records/fetched/"
    )
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the import and print its counts, or exit with status 1 on a refusal for the project or the call."""
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        if not env.get(sources.http.KEY_VARIABLE):
            print(f"warning: {sources.http.KEY_VARIABLE} is not set; the shared OpenAlex quota without a key is small", file=sys.stderr)
        report = sources.importer.import_pdfs(args.project, args.paths, args.cache, env=env, env_file=args.env_file)
    except (ValueError, OSError, RuntimeError) as error:  # a held lock is a RuntimeError
        print(f"import failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in report.counts().items():
        print(f"{name}: {count}")
    print(f"removed from {common.paths.INBOX}/ and {common.paths.FETCHED}/: {report.removed()}")
    print(f"report: {report.path}")
    return 0
