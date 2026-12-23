"""
Command line of literature-evidence-map: one program, `literature-evidence-map`, with a subcommand per mechanical step.

Command modules:
- cli_main: the parser tree and the dispatcher behind `main`
- cli_init: `init`, a new project folder from the empty template
- cli_install_vocabulary: `install-vocabulary`, an approved area and method list installed into a project
- cli_status: `status`, the check of a project and what is filled and what is open
- cli_collect: `collect`, existing literature (reference lists, folders, other projects, Zotero collections) gathered into one update file for `store`
- cli_import: `import`, PDFs that no work names into a project
- cli_search: `search`, a query run or a snowball over the references and citations of given works in OpenAlex
- cli_candidates: `candidates`, the open candidates ranked by their links to key works and by their queries, as one report
- cli_fetch: `fetch`, the open-access PDFs of named candidates or works, or of every work without PDF
- cli_texts: `texts`, the page texts, the work list and the reading order as files for reading agents
- cli_store: `store`, the operating agent's findings validated and written into a project
- cli_cite_links: `cite-links`, the citation links between a project's works proposed as an update file for `store`
- cli_build: `build`, the literature-network page, the workbook, the deck and the `.bib` in `outputs/`, in place of the previous ones
- cli_recover_texts: `recover-texts`, the OCR of PDFs without a usable text layer
- cli_bib_refresh: `bib-refresh`, the publication data of every work refreshed from Crossref and OpenAlex
- cli_missing: `missing`, the works without a PDF as a list for Zotero and as a page of links in `outputs/`
- cli_bib_subset: `bib-subset`, a built `.bib` cut down to the entries a paper cites, as a file in `outputs/`
- cli_store_key: `store-key`, an API key the user types unseen in a terminal, checked and kept in the workspace's key file
- cli_zotero_find: `zotero-find`, one round of finding PDFs through the user's Zotero library: found ones filed and deleted there, further works added
"""

from collections.abc import Sequence

__all__: list[str] = []


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line on `argv` (default: the process arguments) and return the exit status."""
    from . import cli_main  # noqa: PLC0415 - importing the package imports no command module

    return cli_main.main(argv)
