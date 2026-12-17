"""Recover the page texts of PDFs without a usable text layer by OCR (RapidOCR) inside a Slurm job step and print each outcome.

Responsibilities:
  - Refuse to run outside a Slurm job step on a compute node (exit 2), as `provision_native.sh` does
  - Run `evidence.text.recover_page_texts` for each PDF in the given order with the CPUs Slurm allocated to the job
    (`os.sched_getaffinity`) and print `<pdf>: <outcome>`, or `<pdf>: refused: <reason>` for a held lock, a refused cache
    entry or a changed PDF, then continue with the next PDF

Design principles:
  - Thin orchestration: the cache contract, the lock and the engine live in `src.evidence`
  - SIGTERM and SIGINT raise SystemExit(128 + signal number), so the per-PDF lock is removed when Slurm cancels the job
    or its time limit ends it
  - Exit status 0 when no PDF was refused, 1 when one was or the cache folder is missing, 2 outside a Slurm job step

This module does NOT:
  - Create the cache folder, choose the PDFs, break a held lock or recognise a PDF whose cache entry is usable (an OCR
    entry or a text layer with text that is not garbled, `evidence.text.usable_pages`): a usable text layer is refused
    with the outcome `has_text` and nothing runs, while a blank or garbled one is recovered

Notes:
  Usage (from the checkout, inside a Slurm job step; `--cache` is the page-text folder itself, as for run_review.py):
    python scripts/recover_texts.py --cache C PDF [PDF ...]

"""

import argparse
import os
import re
import signal
import sys
from pathlib import Path
from types import FrameType

from src import common, evidence


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Recover the page texts of PDFs without a usable text layer by OCR in a Slurm job step.")
    parser.add_argument("--cache", type=Path, required=True, help="existing page-text cache folder")
    parser.add_argument("pdfs", nargs="+", type=Path, help="PDF files")
    return parser.parse_args()


def _in_slurm_step() -> bool:
    """Return whether this runs in a Slurm job step: slurmd sets SLURMD_NODENAME there, an salloc shell lacks it."""
    return re.fullmatch(r"[0-9]+", os.environ.get("SLURM_JOB_ID", "")) is not None and bool(os.environ.get("SLURMD_NODENAME"))


def _exit_on_signal(signum: int, _frame: FrameType | None) -> None:
    """Raise SystemExit(128 + signum), so every `finally` (the per-PDF lock) runs."""
    raise SystemExit(128 + signum)


def main() -> None:
    """Recover each PDF in order and print its outcome; exit 1 if any was refused."""
    args = _arguments()
    if not _in_slurm_step():
        print("recover_texts.py runs OCR only inside a Slurm job step on a compute node (batch script or srun step)", file=sys.stderr)
        raise SystemExit(2)
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, _exit_on_signal)
    threads = len(os.sched_getaffinity(0))
    refused = False
    for pdf in args.pdfs:
        try:
            outcome = evidence.text.recover_page_texts(pdf, args.cache, threads=threads)
        except FileNotFoundError as error:
            print(f"recovery failed: {error}", file=sys.stderr)
            raise SystemExit(1) from error
        except (ValueError, common.locks.LockError) as error:
            print(f"{pdf}: refused: {error}", flush=True)
            refused = True
            continue
        print(f"{pdf}: {outcome}", flush=True)
    raise SystemExit(1 if refused else 0)


if __name__ == "__main__":
    main()
