"""Build the parser tree of `literature-evidence-map` and run the chosen subcommand.

Responsibilities:
  - Register `init`, `install-vocabulary`, `status`, `collect`, `import`, `search`, `candidates`, `fetch`, `texts`,
    `store`, `cite-links`, `build`, `recover-texts`, `bib-refresh`, `bib-subset`, `missing`, `zotero-find` and
    `store-key` with the arguments their command modules add, and `--version`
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
    cli_candidates,
    cli_cite_links,
    cli_collect,
    cli_fetch,
    cli_import,
    cli_init,
    cli_install_vocabulary,
    cli_missing,
    cli_recover_texts,
    cli_search,
    cli_status,
    cli_store,
    cli_store_key,
    cli_texts,
    cli_zotero_find,
)

PROGRAM = "literature-evidence-map"


def build_parser() -> argparse.ArgumentParser:
    """Return the parser of every subcommand; each leaf parser stores its handler as `handler`."""
    parser = argparse.ArgumentParser(prog=PROGRAM, description="Agent-operated literature mapping, one subcommand per mechanical step.")
    parser.add_argument("--version", action="version", version=f"{PROGRAM} {metadata.version(PROGRAM)}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    cli_init.add_arguments(commands.add_parser("init", help="create a new project folder from the empty template"))
    cli_install_vocabulary.add_arguments(commands.add_parser("install-vocabulary", help="install an approved area and method list into a project"))
    cli_status.add_arguments(commands.add_parser("status", help="check a project and report what is filled and what is open"))
    cli_collect.add_arguments(commands.add_parser("collect", help="gather lists, folders, projects and Zotero collections into a file for store"))
    cli_import.add_arguments(commands.add_parser("import", help="import PDFs that no work names into a project"))
    cli_search.add_arguments(commands.add_parser("search", help="search a project in OpenAlex and record the hits as candidates"))
    cli_candidates.add_arguments(commands.add_parser("candidates", help="rank the open candidates by key works and queries and list the first ones"))
    cli_fetch.add_arguments(commands.add_parser("fetch", help="fetch open-access PDFs of named candidates or works, or of every work without PDF"))
    cli_texts.add_arguments(commands.add_parser("texts", help="write the page texts and the reading order of works as files for reading agents"))
    cli_store.add_arguments(commands.add_parser("store", help="store the agent's findings (works, resources, exclusions) in a project"))
    cli_cite_links.add_arguments(commands.add_parser("cite-links", help="propose the citation links between a project's works, each with a quote"))
    cli_build.add_arguments(commands.add_parser("build", help="build the knowledge graph page, the workbook, the deck and the .bib into outputs/"))
    cli_recover_texts.add_arguments(
        commands.add_parser("recover-texts", help="recover the page texts of PDFs without a usable text layer by repair, else OCR")
    )
    cli_bib_refresh.add_arguments(commands.add_parser("bib-refresh", help="refresh the publication data of every work from Crossref and OpenAlex"))
    cli_bib_subset.add_arguments(commands.add_parser("bib-subset", help="cut a built .bib down to the entries a .aux, .tex or key list cites"))
    cli_missing.add_arguments(commands.add_parser("missing", help="list the works without a PDF for Zotero and as a page of links"))
    cli_store_key.add_arguments(commands.add_parser("store-key", help="ask the user in a terminal for an API key and keep it"))
    cli_zotero_find.add_arguments(commands.add_parser("zotero-find", help="file the PDFs the user's Zotero found and put further works in"))
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the subcommand `argv` names (default: the process arguments) and return its exit status."""
    args = build_parser().parse_args(argv)
    return args.handler(args)
