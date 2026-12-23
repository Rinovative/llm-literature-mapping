"""Build the outputs of a literature project: the literature-network page, the workbook, the deck and the `.bib`, in place of the last build's.

Responsibilities:
  - Add the arguments of `build` and its handler to the parser `cli_main` gives
  - Run the build at the local time, the deck dated `--date` (default today), and print the summaries of the workbook and
    the deck, one line per output changed by hand with the name it is kept under, and one line per written file (the
    check report last)

Design principles:
  - Thin orchestration: lock, load, builders and publication live in `literature_evidence_map.outputs.build`
  - A refusal (an invalid project, a held lock, a builder's error) exits with status 1 and the error on stderr

This module does NOT:
  - Choose which outputs to build (`outputs` of `records/project.yaml` does)

Notes:
  Usage (on ICE on the login node: the build holds the project lock):
    literature-evidence-map build --project P --cache C [--date YYYY-MM-DD]
  C is the cache folder whose `pages/` holds the page texts the deck's figures read.

"""

import argparse
import datetime as dt
import sys
from pathlib import Path

from literature_evidence_map import outputs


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
        for label in page.unshared:
            print(f"map: cluster {label}: sub-themes drawn without shared nodes (no arrangement found)")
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
    for path, kept in result.kept.items():
        print(f"{path.name} was not as a build recorded it; kept as {kept}")
    for path in (*result.files, result.report):
        print(f"wrote {path} ({path.stat().st_size} bytes)")
    return 0
