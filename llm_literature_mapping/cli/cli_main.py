"""Build the parser tree of `llm-literature-mapping` and run the chosen subcommand.

Responsibilities:
  - Register `init`, `install-vocabulary`, `status`, `import`, `search`, `fetch`, `store`, `build`, `recover-texts`,
    `bib-refresh` and `bib-subset` with the arguments their command modules add, and `--version`
  - Parse the arguments and return the exit status of the chosen subcommand's handler

Design principles:
  - Thin dispatch: each command module adds its own arguments and handler; the operations live in the domain packages

This module does NOT:
  - Choose a project, a cache folder or a placement (login node or Slurm job step), or catch what a handler raises
"""

import argparse
from collections.abc import Sequence
from importlib import metadata

from . import (
    cli_bib_refresh,
    cli_bib_subset,
    cli_build,
    cli_fetch,
    cli_import,
    cli_init,
    cli_install_vocabulary,
    cli_recover_texts,
    cli_search,
    cli_status,
    cli_store,
)

PROGRAM = "llm-literature-mapping"


def build_parser() -> argparse.ArgumentParser:
    """Return the parser of every subcommand; each leaf parser stores its handler as `handler`."""
    parser = argparse.ArgumentParser(prog=PROGRAM, description="Agent-operated literature mapping, one subcommand per mechanical step.")
    parser.add_argument("--version", action="version", version=f"{PROGRAM} {metadata.version(PROGRAM)}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    cli_init.add_arguments(commands.add_parser("init", help="create a new project folder from the empty template"))
    cli_install_vocabulary.add_arguments(commands.add_parser("install-vocabulary", help="install an approved area and method list into a project"))
    cli_status.add_arguments(commands.add_parser("status", help="check a project and report what is filled and what is open"))
    cli_import.add_arguments(commands.add_parser("import", help="import PDFs that no work names into a project"))
    cli_search.add_arguments(commands.add_parser("search", help="search a project in OpenAlex and record the hits as candidates"))
    cli_fetch.add_arguments(commands.add_parser("fetch", help="fetch open-access PDFs of named candidates or works, or of every work without PDF"))
    cli_store.add_arguments(commands.add_parser("store", help="store the agent's findings (works, sections, exclusions) in a project"))
    cli_build.add_arguments(commands.add_parser("build", help="build the literature-network page, the workbook, the deck and the .bib into outputs/"))
    cli_recover_texts.add_arguments(
        commands.add_parser("recover-texts", help="recover the page texts of PDFs without a usable text layer by repair, else OCR")
    )
    cli_bib_refresh.add_arguments(commands.add_parser("bib-refresh", help="refresh the publication data of every work from Crossref and OpenAlex"))
    cli_bib_subset.add_arguments(commands.add_parser("bib-subset", help="cut a built .bib down to the entries a .aux, .tex or key list cites"))
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the subcommand `argv` names (default: the process arguments) and return its exit status."""
    args = build_parser().parse_args(argv)
    return args.handler(args)
