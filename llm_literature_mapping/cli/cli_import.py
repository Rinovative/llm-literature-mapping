"""Import PDFs that no work of a project names: attach each to its work, or take it through the intake and file it as a new work.

Responsibilities:
  - Add the arguments of `import` and its handler to the parser `cli_main` gives
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, and warn in one line without it
  - Run the import of the given PDF files and folders (inbox or fetched, possibly none) and of every candidate the intake
    retains, and print the counts per outcome and the report path; the report lists each pending PDF with its reason
    and the commands of a pending text recovery

Design principles:
  - Thin orchestration: the identification, the intake with its title-page check, the decisions, the records, the
    filed PDFs and the report live in `llm_literature_mapping.sources.importer`
  - A refusal for the project or the call (a held lock, a given path that does not exist, a cache folder inside any
    project or missing, a project that does not load, a failed write) exits with status 1 and the error on stderr; an
    existing PDF that cannot be read or fails a request or check is pending with its reason in the report and exits
    with status 0; the key is never printed

This module does NOT:
  - Write a file itself, choose a cache folder, print values of the environment file or submit a Slurm job

Notes:
  Usage (on ICE on the login node: the title-page check calls the agent CLIs):
    llm-literature-mapping import --project P --cache C [--env-file F] [PATH ...]
  An import without PATH advances every pending PDF of the intake; an import with PATH advances only the retained PDFs
  it gives (as a file or inside a given folder) and makes no identification request and no agent call for the others,
  so no stopped title-page check restarts its agent calls for an unrelated PDF. Its publication still decides the
  others: a retained identified PDF can attach to its work without PDF or meet a holder conflict, and a ready one is
  published. One pending `OCR pending` first needs the text recovery the report names
  (`llm-literature-mapping review recover-texts`, on ICE `ice/recover_texts.py` in a Slurm job step).

"""

import argparse
import os
import sys
from pathlib import Path

from llm_literature_mapping import sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `import` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    parser.add_argument(
        "paths",
        type=Path,
        nargs="*",
        metavar="PATH",
        help="PDF file or folder (read recursively), whose pending PDFs are retried; none retries the whole intake",
    )
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Run the import and print its counts, or exit with status 1 on a refusal for the project or the call."""
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        if not env.get(sources.http.KEY_VARIABLE):
            print(f"warning: {sources.http.KEY_VARIABLE} is not set; the shared OpenAlex quota without a key is small", file=sys.stderr)
        report = sources.importer.import_pdfs(args.project, args.paths, args.cache, env=env)
    except (ValueError, OSError, RuntimeError) as error:  # a held lock is a RuntimeError
        print(f"import failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in report.counts().items():
        print(f"{name}: {count}")
    print(f"report: {report.path}")
    return 0
