"""Report the state of a literature project: an invalid project with every error, else what is filled and what is open.

Responsibilities:
  - Add the arguments of `status` and its handler to the parser `cli_main` gives
  - Print every error of an invalid project (or candidate ledger) and exit with status 1: this is the project check
  - Otherwise print the counts of `outputs_status.project_status`, the keys behind each open count and one line per
    hint (`outputs_status.project_hints`: name, count, names), each list at most `NAMES_SHOWN` names long and then
    `and N more (all in the check report)`; the core works without slide texts only when the outputs name `pptx`, the
    number of other files behind an import folder that holds some, and the works per tier, per cluster and sub-theme
    and per guiding question and the relations per role on one line each, only when the project has them

Design principles:
  - Read only: no lock and no write, so it runs beside a writer; the counts live in `literature_evidence_map.outputs.status`
  - Short for the agent that reads it: counts first, a bounded list per line; the full lists are in the check report
  - A hint refuses nothing and leaves the exit status alone

This module does NOT:
  - Read page texts, verify quotes or fix anything it reports

Notes:
  Usage:
    literature-evidence-map status --project P

"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from literature_evidence_map import outputs

NAMES_SHOWN = 10  # names a line of `status` shows before it points to the check report


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `status` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder (read only)")
    parser.set_defaults(handler=run)


def _limited(names: Sequence[str]) -> list[str]:
    """Return the first `NAMES_SHOWN` names, then one entry that counts the others and points to the check report."""
    shown = list(names[:NAMES_SHOWN])
    return [*shown, f"and {len(names) - NAMES_SHOWN} more (all in the check report)"] if len(names) > NAMES_SHOWN else shown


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
    if state.without_slide_texts is not None:
        print(f"core works without slide texts: {len(state.without_slide_texts)}")
    held = "no ledger" if state.candidates is None else f"{state.candidates[0]} ({state.candidates[1]} held by a work)"
    print(f"candidates: {held}")
    others = {folder: f" ({count} other file{'' if count == 1 else 's'})" for folder, count in state.other_files.items()}
    print(f"PDFs not yet imported: {', '.join(f'{folder}/ {count}{others.get(folder, "")}' for folder, count in state.waiting.items())}")
    for label, counts in (
        ("works per tier", state.per_tier),
        ("works per cluster", state.per_cluster),
        ("works per guiding question", state.per_question),
        ("relations per role", state.per_role),
    ):
        if counts:
            print(f"{label}: {'; '.join(f'{name} {count}' for name, count in counts)}")
    refused = [f"{key}\t{'; '.join(problems)}" for key, problems in state.refused_classifications.items()]
    for label, lines in (
        ("bibliography not found", state.not_found),
        ("classification refused", refused),
        ("core work without slide texts", state.without_slide_texts or ()),
    ):
        for line in _limited(lines):
            print(f"{label}\t{line}")
    for hint in state.hints:
        print("\t".join(["hint", hint.name, str(hint.count), *([", ".join(_limited(hint.names))] if hint.names else [])]))
    return 0
