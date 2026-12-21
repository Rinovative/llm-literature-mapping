"""Build the outputs of a literature project: the literature-network page, the workbook and the deck, as new dated files.

Responsibilities:
  - Add the arguments of `build` and its handler to the parser `cli_main` gives
  - Run the build at the local time, the deck dated `--date` (default today), and print one line per written file (the
    check report last) and the summaries of the workbook and the deck

Design principles:
  - Thin orchestration: lock, load, builders and publication live in `llm_literature_mapping.outputs.build`
  - A refusal (an invalid project, a held lock, an existing file of the same minute, a builder's error) exits with
    status 1 and the error on stderr

This module does NOT:
  - Choose which outputs to build (`outputs` of `records/project.yaml` does) or replace an earlier build

Notes:
  Usage (on ICE on the login node: the build holds the project lock):
    llm-literature-mapping build --project P --cache C [--date YYYY-MM-DD]
  C is the cache folder whose `pages/` holds the page texts the deck's figures read.

"""

import argparse
import datetime as dt
import sys
from pathlib import Path

from llm_literature_mapping import outputs


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `build` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="cache folder with pages/ (outside every project)")
    parser.add_argument("--date", type=dt.date.fromisoformat, help="date the deck shows (default: today)")
    parser.set_defaults(handler=run)


def _print_summaries(result: outputs.build.BuildResult) -> None:
    """Print the page diagnostics and the summaries the workbook and the deck report."""
    if (page := result.page) is not None:
        print(f"page: evidence items {dict(page.evidence)}; works not found: {page.not_found}; data {page.data_bytes} bytes")
    if (workbook := result.xlsx) is not None:
        for sheet, rows in workbook.rows.items():
            print(f"{sheet}: {rows} rows")
        for key in workbook.not_found:
            print(f"bibliography not found in OpenAlex or Crossref\t{key}")
        statements = f"workbook statement items: unverified {workbook.unverified}, missing {workbook.missing}"  # not the page's evidence items
        print(f"marked cells: {workbook.marked_cells}; {statements}; works not found: {len(workbook.not_found)}")
    if (deck := result.slides) is not None:
        for key, slides in deck.works.items():
            print(f"{key}\ttable {slides.deck_slide}\tdetail {slides.detail_slide or '-'}")
        for key in deck.without_texts:
            print(f"core work without slide texts\t{key}")
        for figure in deck.refused:
            print(f"figure refused\t{figure.work}\tpage {figure.page}\t{figure.reason}\t{figure.caption}")
        for what in deck.cut:
            print(f"text cut\t{what}")
        counts = f"core works without slide texts: {len(deck.without_texts)}; refused figures: {len(deck.refused)}"
        print(f"slides: {deck.slides}; {counts}; cut texts: {len(deck.cut)}")


def run(args: argparse.Namespace) -> int:
    """Build the outputs and print what was written, or exit with status 1 on a refusal."""
    now = dt.datetime.now().astimezone()
    try:
        result = outputs.build.build_outputs(args.project, args.cache, now=now, date=args.date or now.date())
    except (ValueError, OSError, RuntimeError) as error:  # a held lock is a LockError, a RuntimeError
        print(f"build failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    _print_summaries(result)
    for path in (*result.files, result.report):
        print(f"wrote {path} ({path.stat().st_size} bytes)")
    return 0
