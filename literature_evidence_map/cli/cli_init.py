"""Create a new literature project from the one template: `records/project.yaml`, empty taxonomy files and the working folders.

Responsibilities:
  - Add the arguments of `init` and its handler to the parser `cli_main` gives
  - Create the project and print what the agent fills next

Design principles:
  - Thin orchestration: the template and its all-or-nothing publication live in `literature_evidence_map.project.init`
  - A refusal (an existing path, a missing parent, a parent inside a project) exits with status 1 and the error on stderr

This module does NOT:
  - Fill the taxonomy or run another command

Notes:
  Usage (on ICE on the login node, like the other project commands):
    literature-evidence-map init --project P --title T --language de|en

"""

import argparse
import sys
from pathlib import Path
from typing import get_args

from literature_evidence_map import common, project


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `init` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="new project folder; its parent must exist")
    parser.add_argument("--title", required=True, help="project title the outputs show")
    parser.add_argument("--language", required=True, choices=get_args(project.schema.Language), help="language of the outputs")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Create the project and print the next steps, or exit with status 1 on a refusal."""
    try:
        project.init.init_project(args.project, args.title, args.language)
    except (ValueError, OSError, RuntimeError) as error:  # a parent inside a project is a LockError, a RuntimeError
        print(f"init failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"created {args.project}")
    taxonomy, settings, inbox = common.paths.TAXONOMY, common.paths.PROJECT_FILE, common.paths.INBOX
    print(f"next: fill {taxonomy}/*.yaml (topic clusters, guiding questions, method groups ...) and the tiers and matrices in {settings}")
    print(f"then: import (PDFs in {inbox}/), search, store; status shows what is still open")
    return 0
