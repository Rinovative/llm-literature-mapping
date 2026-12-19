"""
Command line of llm-literature-mapping: one program, `llm-literature-mapping`, with a subcommand per mechanical step.

Command modules:
- cli_main: the parser tree and the dispatcher behind `main`
- cli_init: `init`, a new project folder from the empty template
- cli_install_vocabulary: `install-vocabulary`, an approved area and method list installed into a project
- cli_status: `status`, the check of a project and what is filled and what is open
- cli_import: `import`, PDFs that no work names into a project
- cli_search: `search`, a query run or a snowball over the references and citations of given works in OpenAlex
- cli_fetch: `fetch`, the open-access PDFs of named candidates or works, or of every work without PDF
- cli_store: `store`, the operating agent's findings validated and written into a project
- cli_build: `build`, the literature-network page, the workbook, the deck and the `.bib` as new dated files in `outputs/`
- cli_recover_texts: `recover-texts`, the OCR of PDFs without a usable text layer
- cli_bib_refresh: `bib-refresh`, the publication data of every work refreshed from Crossref and OpenAlex
- cli_bib_subset: `bib-subset`, a built `.bib` cut down to the entries a paper cites, as a new dated file in `outputs/`
"""

from collections.abc import Sequence

__all__: list[str] = []


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line on `argv` (default: the process arguments) and return the exit status."""
    from . import cli_main  # noqa: PLC0415 - importing the package imports no command module

    return cli_main.main(argv)
