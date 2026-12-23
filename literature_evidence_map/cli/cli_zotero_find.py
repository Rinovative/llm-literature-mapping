"""Run one round of finding PDFs through the user's Zotero library: file what was found, delete it there, put further works in.

Responsibilities:
  - Add the arguments of `zotero-find`, of which `--at-once` is refused below 1, and its handler to the parser `cli_main` gives
  - Read the Zotero API key from the environment, or from `--env-file` lines `NAME=value`, run the round and print one line each for
    the filed, deleted and added works, the entries searched, those without a find, the works left, the collection, every
    note and what to do next

Design principles:
  - Thin orchestration: the round lives in `literature_evidence_map.sources.zotero_find`
  - A round that found nothing exits with status 0; a refusal for the project, the key or the collection, a held lock and
    a failed request exit with status 1 and the error on stderr; the key is never printed

This module does NOT:
  - Wait for Zotero, repeat the round or print values of the environment file

Notes:
  Usage (on ICE on the login node):
    literature-evidence-map zotero-find --project P --cache C [--env-file F] [--at-once N]

"""

import argparse
import os
import sys
from pathlib import Path

from literature_evidence_map import sources


def _bound(text: str) -> int:
    """Return the value of `--at-once`; below 1 no round would ever put a work in."""
    if not text.isdecimal() or int(text) < 1:
        msg = f"{text!r} is no whole number from 1 on"
        raise argparse.ArgumentTypeError(msg)
    return int(text)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `zotero-find` and its handler to `parser`."""
    parser.add_argument("--project", type=Path, required=True, help="project folder")
    parser.add_argument("--cache", type=Path, required=True, help="existing cache folder outside every project folder")
    parser.add_argument("--env-file", type=Path, help=f"file with NAME=value lines, among them {sources.zotero.KEY_VARIABLE}")
    default = sources.zotero_find.AT_ONCE
    parser.add_argument("--at-once", type=_bound, default=default, metavar="N", help=f"entries that wait for a search at most (default {default})")
    parser.set_defaults(handler=run)


def _next(done: sources.zotero_find.Round) -> str:
    """Return what to do after the round."""
    if done.searching or done.left:
        return "call zotero-find again later; Zotero searches while it runs on the user's computer"
    if done.not_found:
        tag = sources.zotero_find.NOT_FOUND
        return f"the user adds the PDFs of the {done.not_found} entries tagged {tag} by hand (Zotero Connector), then call zotero-find again"
    return "settle what the notes name, then call zotero-find again" if done.open else "nothing waits in Zotero"


def run(args: argparse.Namespace) -> int:
    """Run the round and print its outcome, or exit with status 1 on a refusal, a held lock or a failed request."""
    try:
        env = dict(os.environ) | (sources.http.read_env_file(args.env_file) if args.env_file else {})
        done = sources.zotero_find.find(args.project, args.cache, at_once=args.at_once, env=env)
    except (ValueError, OSError, RuntimeError) as error:  # a held lock and a failed request are RuntimeErrors
        print(f"zotero-find failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    print(f"filed: {len(done.filed)}{f' ({", ".join(done.filed)})' if done.filed else ''}")
    print(f"deleted: {done.deleted}")
    print(f"added: {done.added}")
    print(f"searching: {done.searching}")
    print(f"not found: {done.not_found}")
    print(f"not put in yet: {done.left}")
    print(f"collection: {done.collection}")
    for note in done.notes:
        print(f"note: {note}")
    print(f"next: {_next(done)}")
    return 0
