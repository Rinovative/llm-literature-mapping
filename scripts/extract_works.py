"""Extraction of the judgement fields of new works: prepare the agent's task for a batch or ingest its answers.

Responsibilities:
  - `prepare`: write the page texts and the extraction task of the named batch and print each work's page and candidate counts
  - `ingest`: check the answers, publish `extraction_report.md` next to them, write the accepted items and print the totals
    by outcome and the report path

Design principles:
  - Thin orchestration: the task, the checks, the report and the record writes live in `src.extraction`
  - A refused input, an existing report included, exits with status 1 and the error on stderr

This module does NOT:
  - Write a file itself, call an agent or choose the works of a batch

Notes:
  Usage (from the checkout):
    python scripts/extract_works.py prepare --project P --works K [K ...] --out D --cache C
    python scripts/extract_works.py ingest --project P --answers D --cache C

"""

import argparse
import sys
from pathlib import Path

from src import extraction


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extraction of the judgement fields of new works.")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="write the task and page files of a batch")
    prepare.add_argument("--works", nargs="+", required=True, help="work keys of the batch")
    prepare.add_argument("--out", type=Path, required=True, help="task folder")
    ingest = commands.add_parser("ingest", help="check the answers and write the accepted items")
    ingest.add_argument("--answers", type=Path, required=True, help="task folder with the answer file")
    for command in (prepare, ingest):
        command.add_argument("--project", type=Path, required=True, help="project folder")
        command.add_argument("--cache", type=Path, required=True, help="existing page-text cache folder")
    return parser.parse_args()


def main() -> None:
    """Run the chosen half and print its counts, or exit with status 1 on a refused input."""
    args = _arguments()
    try:
        if args.command == "prepare":
            for work in extraction.works.prepare_extraction(args.project, args.works, args.out, args.cache).works:
                print(f"{work.key}: {work.pages} pages, {len(work.candidates)} relation candidates")
            return
        report = extraction.works.ingest_extraction(args.project, args.answers, args.cache)
    except (ValueError, OSError) as error:
        print(f"extraction failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for outcome, count in report.totals().items():
        print(f"{outcome}: {count}")
    print(f"report: {report.path}")


if __name__ == "__main__":
    main()
