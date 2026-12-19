"""Run the text recovery (repair, else OCR) of `llm-literature-mapping review recover-texts` on ICE, only in a Slurm job step.

Responsibilities:
  - Parse the arguments of `review recover-texts`, so `--help` and an argument error behave as argparse's anywhere
  - Refuse to run the recovery outside a Slurm job step on a compute node (exit 2), as `provision_native.sh` does
  - Run the recovery of `review recover-texts` on the parsed arguments and exit with its status (0, or 1 when a PDF
    was refused or the cache folder is missing; 128 + signal number when SIGTERM or SIGINT ends it)

Design principles:
  - Thin launcher: the arguments, the recovery, its per-PDF outcomes, CPU sizing and signal handling live in
    `llm_literature_mapping.cli.cli_recover_texts`; this file adds only the ICE placement rule, checked before any OCR

This module does NOT:
  - Submit a Slurm job, choose the PDFs or the cache folder

Notes:
  Usage (from the checkout, inside a Slurm job step; `--cache` is the page-text folder itself):
    python ice/recover_texts.py --cache C [--force] PDF [PDF ...]

"""

import argparse
import os
import re
import sys

from llm_literature_mapping.cli import cli_recover_texts


def _in_slurm_step() -> bool:
    """Return whether this runs in a Slurm job step: slurmd sets SLURMD_NODENAME there, an salloc shell lacks it."""
    return re.fullmatch(r"[0-9]+", os.environ.get("SLURM_JOB_ID", "")) is not None and bool(os.environ.get("SLURMD_NODENAME"))


def main() -> None:
    """Parse the arguments, then exit with status 2 outside a Slurm job step, else with the status of the recovery."""
    parser = argparse.ArgumentParser(
        description="Recover the page texts of PDFs without a usable text layer by repair, else OCR, in a Slurm job step."
    )
    cli_recover_texts.add_arguments(parser)
    args = parser.parse_args()
    if not _in_slurm_step():
        print("recover_texts.py runs OCR only inside a Slurm job step on a compute node (batch script or srun step)", file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(cli_recover_texts.run(args))


if __name__ == "__main__":
    main()
