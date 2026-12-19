"""Tests of the command line `llm-literature-mapping`: the screening subcommand and the module entry point.

Responsibilities:
  - Check that `screen run` delegates to the review runner with the screening pass fixed and refuses `--works`
  - Check that `python -m llm_literature_mapping` runs the same parser tree

Design principles:
  - The runner is substituted by a recorder; its own behaviour belongs to test_review_run

This module does NOT:
  - Check the `review` subcommands, the apply of a screening run through `review apply` included (test_review_run), or
    the other commands (their source tests)
"""

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from llm_literature_mapping import cli
from llm_literature_mapping.review import review_run


def _recorder(seen: list[tuple[str, tuple[Any, ...], dict[str, Any]]], name: str, result: object) -> Callable[..., object]:
    def called(*args: Any, **kwargs: Any) -> object:  # noqa: ANN401 - recorded as given
        seen.append((name, args, kwargs))
        return result

    return called


def test_screen_run_fixes_the_screening_pass_and_takes_no_works(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
    result = review_run.RunResult(report=tmp_path / "report.md", proposals=tmp_path / "p.yaml", stopped={})
    monkeypatch.setattr(review_run, "run", _recorder(seen, "run", result))
    assert cli.main(["screen", "run", "--project", "P", "--run", "R", "--cache", "C", "--search-run", "q1"]) == 0
    ((_, args, options),) = seen
    assert args == (Path("P"), Path("R"), Path("C"))
    assert (options["items"], options["works"], options["rescreen"], options["search_run"]) == ("screening", None, False, "q1")
    with pytest.raises(SystemExit) as refused:
        cli.main(["screen", "run", "--project", "P", "--run", "R", "--cache", "C", "--works", "a"])
    assert refused.value.code == 2


def test_the_module_runs_the_command_line() -> None:
    checkout = Path(__file__).resolve().parents[1]  # where `-m` finds the package, wherever pytest runs
    result = subprocess.run(
        [sys.executable, "-m", "llm_literature_mapping", "screen", "--help"], cwd=checkout, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert "usage: llm-literature-mapping screen" in result.stdout
