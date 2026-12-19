"""Build the parser tree of `llm-literature-mapping` and run the chosen subcommand.

Responsibilities:
  - Register `import`, `search`, `fetch`, `review run|apply|recover|identify|recover-texts` and `screen run` with the
    arguments their command modules add
  - Parse the arguments and return the exit status of the chosen subcommand's handler

Design principles:
  - Thin dispatch: each command module adds its own arguments and handler; the operations live in the domain packages
  - `screen run` is `review run` with the screening pass fixed; a screening run is applied and recovered by
    `review apply|recover`, which check the run's saved plan under its locks
  - The planned commands `init`, `status`, `build` and `check` get a parser entry only once they are built

This module does NOT:
  - Choose a project, a cache folder or a placement (login node or Slurm job step), or catch what a handler raises
"""

import argparse
from collections.abc import Sequence

from . import cli_fetch, cli_identify, cli_import, cli_recover_texts, cli_review, cli_search

PROGRAM = "llm-literature-mapping"


def build_parser() -> argparse.ArgumentParser:
    """Return the parser of every subcommand; each leaf parser stores its handler as `handler`."""
    parser = argparse.ArgumentParser(prog=PROGRAM, description="Agent-operated literature mapping, one subcommand per mechanical step.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    cli_import.add_arguments(commands.add_parser("import", help="import PDFs that no work names into a project"))
    cli_search.add_arguments(commands.add_parser("search", help="search a project in OpenAlex and record the hits as candidates"))
    cli_fetch.add_arguments(commands.add_parser("fetch", help="fetch open-access PDFs of a project's included candidates"))
    review = commands.add_parser("review", help="review runs of statements, title pages and candidates, identification, text recovery")
    actions = review.add_subparsers(dest="action", required=True, metavar="ACTION")
    for action, text in cli_review.ACTIONS.items():
        cli_review.add_arguments(actions.add_parser(action, help=text), action, screening=False)
    cli_identify.add_arguments(actions.add_parser("identify", help="identify works in OpenAlex and Crossref"))
    cli_recover_texts.add_arguments(
        actions.add_parser("recover-texts", help="recover the page texts of PDFs without a usable text layer by repair, else OCR")
    )
    screen = commands.add_parser("screen", help="screen the search's candidates against the inclusion criteria (applied by `review apply`)")
    screens = screen.add_subparsers(dest="action", required=True, metavar="ACTION")
    cli_review.add_arguments(screens.add_parser("run", help=cli_review.ACTIONS["run"]), "run", screening=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the subcommand `argv` names (default: the process arguments) and return its exit status."""
    args = build_parser().parse_args(argv)
    return args.handler(args)
