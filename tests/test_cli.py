"""Tests of the command line `literature-evidence-map`: the registration of eight of its commands and the module entry point.

Responsibilities:
  - Check that `recover-texts`, `bib-refresh`, `bib-subset`, `candidates`, `collect`, `texts`, `cite-links` and
    `zotero-find` are top-level commands whose handlers get the parsed arguments
  - Check that `python -m literature_evidence_map` runs the same parser tree

Design principles:
  - The handler is substituted by a recorder; the recovery itself belongs to test_recover_texts, the refresh to
    test_bib_refresh, the subset to test_bib, the ranking to test_sources_rank, the collection to test_sources_collect, the
    texts to test_extraction_reading, the citation links to test_sources_citations, the round with Zotero to test_sources_zotero

This module does NOT:
  - Check the other commands (their source tests)
"""

import argparse
import subprocess
import sys
from pathlib import Path

import pytest

from literature_evidence_map import cli
from literature_evidence_map.cli import (
    cli_bib_refresh,
    cli_bib_subset,
    cli_candidates,
    cli_cite_links,
    cli_collect,
    cli_recover_texts,
    cli_texts,
    cli_zotero_find,
)


def test_recover_texts_is_a_top_level_command(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[argparse.Namespace] = []

    def recorded(args: argparse.Namespace) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(cli_recover_texts, "run", recorded)
    assert cli.main(["recover-texts", "--cache", "C", "a.pdf"]) == 0
    (args,) = seen
    assert (args.cache, args.force, args.pdfs) == (Path("C"), False, [Path("a.pdf")])


def test_bib_refresh_is_a_top_level_command(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[argparse.Namespace] = []

    def recorded(args: argparse.Namespace) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(cli_bib_refresh, "run", recorded)
    assert cli.main(["bib-refresh", "--project", "P", "--cache", "C"]) == 0
    (args,) = seen
    assert (args.project, args.cache) == (Path("P"), Path("C"))


def test_bib_subset_is_a_top_level_command(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[argparse.Namespace] = []

    def recorded(args: argparse.Namespace) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(cli_bib_subset, "run", recorded)
    assert cli.main(["bib-subset", "--project", "P", "full.bib", "paper.aux"]) == 0
    (args,) = seen
    assert (args.project, args.full, args.cited) == (Path("P"), Path("full.bib"), Path("paper.aux"))


def test_candidates_is_a_top_level_command(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[argparse.Namespace] = []

    def recorded(args: argparse.Namespace) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(cli_candidates, "run", recorded)
    assert cli.main(["candidates", "--project", "P", "--top", "7"]) == 0
    (args,) = seen
    assert (args.project, args.top) == (Path("P"), 7)


def test_collect_and_texts_are_top_level_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[argparse.Namespace] = []

    def recorded(args: argparse.Namespace) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(cli_collect, "run", recorded)
    monkeypatch.setattr(cli_texts, "run", recorded)
    assert cli.main(["collect", "--project", "P", "--cache", "C", "refs.bib", "folder"]) == 0
    assert cli.main(["texts", "--project", "P", "--cache", "C", "2020_Kim_Alpha"]) == 0
    assert (seen[0].project, seen[0].cache, seen[0].env_file, seen[0].sources) == (Path("P"), Path("C"), None, [Path("refs.bib"), Path("folder")])
    assert (seen[1].project, seen[1].cache, seen[1].keys) == (Path("P"), Path("C"), ["2020_Kim_Alpha"])


def test_cite_links_is_a_top_level_command(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[argparse.Namespace] = []

    def recorded(args: argparse.Namespace) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(cli_cite_links, "run", recorded)
    assert cli.main(["cite-links", "--project", "P", "--cache", "C", "2020_Smith_Models"]) == 0
    (args,) = seen
    assert (args.project, args.cache, args.env_file, args.keys) == (Path("P"), Path("C"), None, ["2020_Smith_Models"])


def test_zotero_find_is_a_top_level_command(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[argparse.Namespace] = []

    def recorded(args: argparse.Namespace) -> int:
        seen.append(args)
        return 0

    monkeypatch.setattr(cli_zotero_find, "run", recorded)
    assert cli.main(["zotero-find", "--project", "P", "--cache", "C", "--env-file", "F", "--at-once", "7"]) == 0
    (args,) = seen
    assert (args.project, args.cache, args.env_file, args.at_once) == (Path("P"), Path("C"), Path("F"), 7)


def test_the_module_runs_the_command_line() -> None:
    checkout = Path(__file__).resolve().parents[1]  # where `-m` finds the package, wherever pytest runs
    result = subprocess.run(
        [sys.executable, "-m", "literature_evidence_map", "recover-texts", "--help"], cwd=checkout, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert "usage: literature-evidence-map recover-texts" in result.stdout
