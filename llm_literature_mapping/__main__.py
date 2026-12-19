"""Run the command line of llm-literature-mapping as `python -m llm_literature_mapping`.

Responsibilities:
  - Hand the process arguments to the dispatcher `cli.main` and exit with its status

Design principles:
  - One dispatcher: the installed command `llm-literature-mapping` and this module run the same parser tree, for jobs
    that call a chosen interpreter directly

This module does NOT:
  - Parse arguments or import a command module itself
"""

from . import cli

if __name__ == "__main__":
    raise SystemExit(cli.main())
