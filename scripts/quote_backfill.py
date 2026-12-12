"""Quote back-fill of legacy statements: prepare the agent's task files or ingest its answers.

Responsibilities:
  - `prepare`: write the page texts and the quote task of the named works and print their statement and page counts
  - `ingest`: check the answers, publish `ingest_report.md` next to them, write the accepted locators and print the totals
    by outcome and the report path

Design principles:
  - Thin orchestration: statements, checks, the report and the record writes live in `src.extraction`
  - A refused input, an existing report included, exits with status 1 and the error on stderr

This module does NOT:
  - Write a file itself, call an agent or choose the works

Notes:
  Usage (from the checkout):
    python scripts/quote_backfill.py prepare --project P --works K [K ...] --out D --cache C
    python scripts/quote_backfill.py ingest --project P --answers D --cache C

"""

import argparse
import sys
from pathlib import Path

from src import extraction


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Quote back-fill of legacy statements.")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="write the task and page files of works")
    prepare.add_argument("--works", nargs="+", required=True, help="work keys")
    prepare.add_argument("--out", type=Path, required=True, help="task folder")
    ingest = commands.add_parser("ingest", help="check the answers and write the locators")
    ingest.add_argument("--answers", type=Path, required=True, help="task folder with the answer files")
    for command in (prepare, ingest):
        command.add_argument("--project", type=Path, required=True, help="project folder")
        command.add_argument("--cache", type=Path, required=True, help="existing page-text cache folder")
    return parser.parse_args()


def main() -> None:
    """Run the chosen half and print its counts, or exit with status 1 on a refused input."""
    args = _arguments()
    try:
        if args.command == "prepare":
            for task in extraction.quotes.prepare_quotes(args.project, args.works, args.out, args.cache):
                print(f"{task.work}: {len(task.statements)} statements, {task.pages} pages")
            return
        report = extraction.quotes.ingest_quotes(args.project, args.answers, args.cache)
    except (ValueError, OSError) as error:
        print(f"quote back-fill failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    for outcome, count in report.totals().items():
        print(f"{outcome}: {count}")
    print(f"report: {report.path}")


if __name__ == "__main__":
    main()
