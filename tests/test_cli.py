"""Tests of the command line `llm-literature-mapping`: the registration of `recover-texts` and the module entry point.

Responsibilities:
  - Check that `recover-texts` is a top-level command whose handler gets the parsed arguments
  - Check that `python -m llm_literature_mapping` runs the same parser tree

Design principles:
  - The handler is substituted by a recorder; the recovery itself belongs to test_recover_texts

This module does NOT:
  - Check the other commands (their source tests)
"""

import argparse
import subprocess
import sys
from pathlib import Path

import pytest

from llm_literature_mapping import cli
from llm_literature_mapping.cli import cli_recover_texts


def test_recover_texts_is_a_top_level_command(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[argparse.Namespace] = []

    def recorded(args: argparse.Namespace) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(cli_recover_texts, "run", recorded)
    assert cli.main(["recover-texts", "--cache", "C", "a.pdf"]) == 0
    (args,) = seen
    assert (args.cache, args.force, args.pdfs) == (Path("C"), False, [Path("a.pdf")])


def test_the_module_runs_the_command_line() -> None:
    checkout = Path(__file__).resolve().parents[1]  # where `-m` finds the package, wherever pytest runs
    result = subprocess.run(
        [sys.executable, "-m", "llm_literature_mapping", "recover-texts", "--help"], cwd=checkout, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert "usage: llm-literature-mapping recover-texts" in result.stdout
