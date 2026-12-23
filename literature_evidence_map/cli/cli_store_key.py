"""Ask the user in a terminal for an API key, without showing it, and keep it in the workspace's key file, or check the one there.

Responsibilities:
  - Add the arguments of `store-key` and its handler to the parser `cli_main` gives
  - In a terminal ask for the key unseen, have it checked and kept, and print what it opens
  - Without one, where nobody can be asked, check the key that stands in the file and print what it opens

Design principles:
  - Thin orchestration: the check and the file live in `literature_evidence_map.sources.keys`
  - The key is typed or pasted by the user and by nobody else: an agent can start the command in a terminal of the user, or
    have a key checked that the user put into the file, but never pass one; it is no argument either, which a shell would remember
  - An empty or cancelled input, a terminal that cannot hide it, a refused key and a failed check keep the file as it is
    and exit with status 1

This module does NOT:
  - Print a key or any part of it

Notes:
  Usage (in a terminal the user types in, or by an agent to check the key in the file):
    literature-evidence-map store-key zotero --env-file <workspace>/.secrets/api.env

"""

import argparse
import getpass
import sys
import warnings
from pathlib import Path

from literature_evidence_map import sources


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `store-key` and its handler to `parser`."""
    parser.add_argument("service", choices=sources.keys.SERVICES, help="whose key it is")
    parser.add_argument("--env-file", type=Path, required=True, help="the key file, made when missing")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    """Ask for the key, check and keep it, or check the one in the file; exit with status 1 and leave the file as it is when that fails."""
    asks = sys.stdin.isatty()
    try:
        if asks:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)  # it would go on and show the key
                key = getpass.getpass(f"{args.service} key (paste it, nothing is shown, then Enter): ").strip()
        elif not (key := sources.http.read_env_file(args.env_file).get(sources.keys.VARIABLES[args.service], "")):
            msg = f"no {args.service} key stands in {args.env_file}; in a terminal the command asks the user for one"
            raise ValueError(msg)  # noqa: TRY301 - printed below like every other refusal
        opened = sources.keys.check(args.service, key)
        if asks:
            sources.keys.save(args.env_file, args.service, key)
    except (ValueError, OSError, RuntimeError, EOFError, KeyboardInterrupt, getpass.GetPassWarning) as error:  # a failed request is a RuntimeError
        reason = "no key was given" if isinstance(error, EOFError | KeyboardInterrupt) else error
        print(f"store-key failed{', nothing is kept' if asks else ''}: {reason}", file=sys.stderr)
        raise SystemExit(1) from None  # no traceback, whose frames hold the key
    print(f"{'kept' if asks else 'the key stands'} in {args.env_file}; the key opens {opened}")
    return 0
