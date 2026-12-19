"""Report the state of a literature project: an invalid project with every error, else what is filled and what is open.

Responsibilities:
  - Add the arguments of `status` and its handler to the parser `cli_main` gives
  - Print every error of an invalid project (or candidate ledger) and exit with status 1: this is the project check
  - Otherwise print the counts of `outputs_status.project_status` and the keys behind each open count

Design principles:
  - Read only: no lock and no write, so it runs beside a writer; the counts live in `llm_literature_mapping.outputs.status`

This module does NOT:
  - Read page texts, verify quotes or fix anything it reports

Notes:
  Usage:
    llm-literature-mapping status --project P

"""

import argparse
import sys
from pathlib import Path

from llm_literature_mapping import outputs


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `status` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder (read only)")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Print the state of the project, or its errors with exit status 1."""
    try:
        state = outputs.status.project_status(args.project)
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"works: {state.works} ({state.with_pdf} with PDF, {state.without_pdf} without); resources: {state.resources}")
    print(f"excluded works: {state.excluded}")
    print(f"evidence items: {', '.join(f'{status} {count}' for status, count in state.evidence.items())}")
    print(f"bibliography not found: {len(state.not_found)}")
    print(f"classification refused: {len(state.refused_classifications)}")
    print(f"core works without slide texts: {len(state.without_slide_texts)}")
    held = "no ledger" if state.candidates is None else f"{state.candidates[0]} ({state.candidates[1]} held by a work)"
    print(f"candidates: {held}")
    print(f"PDFs not yet imported: {', '.join(f'{folder}/ {count}' for folder, count in state.waiting.items())}")
    for key in state.not_found:
        print(f"bibliography not found\t{key}")
    for key, problems in state.refused_classifications.items():
        print(f"classification refused\t{key}\t{'; '.join(problems)}")
    for key in state.without_slide_texts:
        print(f"core work without slide texts\t{key}")
    return 0
