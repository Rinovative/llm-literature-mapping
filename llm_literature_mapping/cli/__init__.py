"""
Command line of llm-literature-mapping: one program, `llm-literature-mapping`, with a subcommand per mechanical step.

Command modules:
- cli_main: the parser tree and the dispatcher behind `main`
- cli_import: `import`, PDFs that no work names into a project
- cli_search: `search`, a query run or a snowball round in OpenAlex
- cli_fetch: `fetch`, the open-access PDFs of the included candidates
- cli_review: `review run|apply|recover` and `screen run`, the review runner and its apply
- cli_identify: `review identify`, the identification of a project's works
- cli_recover_texts: `review recover-texts`, the OCR of PDFs without a usable text layer
"""

from collections.abc import Sequence

__all__: list[str] = []


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line on `argv` (default: the process arguments) and return the exit status."""
    from . import cli_main  # noqa: PLC0415 - importing the package imports no command module

    return cli_main.main(argv)
