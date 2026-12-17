"""Import PDFs that no work of a project names: identify each by its own DOI, attach it to its work or file it as a new work.

Responsibilities:
  - Read the OpenAlex API key from the environment, or from `--env-file` lines `NAME=value`, and warn in one line without it
  - Run the import of the given PDF files and folders and print the counts per outcome and the report path

Design principles:
  - Thin orchestration: the identification, the decisions, the records, the filed PDFs and the report live in
    `src.sources.importer`
  - A refused input or a failed request exits with status 1 and the error on stderr; the key is never printed

This module does NOT:
  - Write a file itself, choose a cache folder or print values of the environment file

Notes:
  Usage (from the checkout):
    python scripts/import_pdfs.py --project P --cache C [--env-file F] PATH [PATH ...]

"""

import argparse
import os
import sys
from pathlib import Path

from src import common, sources


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Import PDFs that no work names into a project.")
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside the project folder")
    parser.add_argument("--env-file", type=Path, help="file with NAME=value lines, for example OPENALEX_API_KEY")
    parser.add_argument("paths", type=Path, nargs="+", metavar="PATH", help="PDF file or folder (read recursively)")
    return parser.parse_args()


def main() -> None:
    """Run the import and print its counts, or exit with status 1 on a refused input or a failed request."""
    args = _arguments()
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        if not env.get(sources.http.KEY_VARIABLE):
            print(f"warning: {sources.http.KEY_VARIABLE} is not set; the shared OpenAlex quota without a key is small", file=sys.stderr)
        report = sources.importer.import_pdfs(args.project, args.paths, args.cache, env=env)
    except (ValueError, OSError, sources.http.SourceError, common.locks.LockError) as error:
        print(f"import failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for name, count in report.counts().items():
        print(f"{name}: {count}")
    print(f"report: {report.path}")


if __name__ == "__main__":
    main()
