"""Recover the page texts of PDFs without a usable text layer, by repairing it or else by OCR (RapidOCR), and print each outcome.

Responsibilities:
  - Add the arguments of `recover-texts` and its handler to the parser `cli_main` gives
  - Run `evidence.text.recover_page_texts` for each PDF in the given order with the CPUs this process may use
    (`os.sched_getaffinity`, in a Slurm job those it allocated) but at most `MAX_THREADS` threads, and print
    `<pdf>: <outcome>` (`repaired`, `recovered`,
    `has_text` or `nothing_recognised`), or `<pdf>: refused: <reason>` for a held lock, a refused cache entry or a
    changed PDF, then continue with the next PDF

Design principles:
  - Thin orchestration: the cache contract, the lock and the engine live in `literature_evidence_map.evidence`
  - SIGTERM and SIGINT raise SystemExit(128 + signal number), so the per-PDF lock is removed when the process is
    cancelled, also by Slurm or its time limit
  - Exit status 0 when no PDF was refused, 1 when one was or the cache folder is missing

This module does NOT:
  - Require a placement: that OCR runs in a Slurm job step on ICE is a site rule (`docs/ice.md`), not checked here
  - Create the cache folder, choose the PDFs, break a held lock or recover a PDF whose cache entry is usable (a
    repaired text layer, an OCR entry or a text layer with text that is not garbled, `evidence.text.usable_pages`)
    unless `--force` names it: a usable entry gives the outcome `has_text` and nothing runs, while a blank or garbled
    text layer is recovered

Notes:
  Usage (`--cache` is the page-text folder itself):
    literature-evidence-map recover-texts --cache C [--force] PDF [PDF ...]
  The repair of a text layer whose word spaces print as one letter of a separator font is tried first (`repaired`), OCR
  only when it does not apply (`recovered`).
  `--force` is the explicit route for named PDFs whose usable text layer prints the title block with broken glyphs: their
  OCR entry replaces the text layer (only a garbled text layer is repaired), and an OCR entry is replaced only by a
  repaired text layer, where the PDF's text layer is garbled, each separator font lowers its page's share of long tokens
  and the repair is usable (else `has_text`); later readers of the page texts read the new entry (checks bound to the
  old one go stale).

"""

import argparse
import os
import signal
import sys
from pathlib import Path
from types import FrameType

from literature_evidence_map import common, evidence

MAX_THREADS = 4  # threads of the recognition at most, however many cores the process may use


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `recover-texts` and its handler to `parser`."""
    parser.add_argument("--cache", type=Path, required=True, help="existing page-text cache folder")
    parser.add_argument(
        "--force", action="store_true", help="recover the named PDFs also where their text layer is usable; an OCR entry only by repair"
    )
    parser.add_argument("pdfs", nargs="+", type=Path, help="PDF files")
    parser.set_defaults(handler=run)


def _exit_on_signal(signum: int, _frame: FrameType | None) -> None:
    """Raise SystemExit(128 + signum), so every `finally` (the per-PDF lock) runs."""
    raise SystemExit(128 + signum)


def run(args: argparse.Namespace) -> int:
    """Recover each PDF in order and print its outcome; return 1 if any was refused."""
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, _exit_on_signal)
    threads = min(len(os.sched_getaffinity(0)), MAX_THREADS)
    refused = False
    for pdf in args.pdfs:
        try:
            outcome = evidence.text.recover_page_texts(pdf, args.cache, threads=threads, force=args.force)
        except FileNotFoundError as error:
            print(f"recovery failed: {error}", file=sys.stderr)
            raise SystemExit(1) from error
        except (ValueError, common.locks.LockError) as error:
            print(f"{pdf}: refused: {error}", flush=True)
            refused = True
            continue
        print(f"{pdf}: {outcome}", flush=True)
    return 1 if refused else 0
