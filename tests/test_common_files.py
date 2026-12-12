"""Tests of the atomic text publication: creation, replacement and the deferred SIGTERM.

Responsibilities:
  - Check that `replace_text` creates and replaces a file and `write_new_text` and `write_new_bytes` refuse an existing
    path, all without a temporary file left behind
  - Check that a SIGTERM noted while the publication step fails still ends with exit status 143 after the cleanup,
    chained from the failure, and that the previous SIGTERM handler is restored

Design principles:
  - The publication step (`os.replace` or `os.link`) is replaced by a fake that raises SIGTERM in the process and then fails,
    so the signal only reaches the handler of the publication, never the test runner

This module does NOT:
  - Dump or load project records (test_project_store owns them)
"""

import os
import signal
from collections.abc import Callable
from pathlib import Path

import pytest

from src import common


def test_replace_text_creates_or_replaces_and_leaves_no_temporary_file(tmp_path: Path) -> None:
    path = tmp_path / "file.txt"
    common.files.replace_text(path, "first")
    common.files.replace_text(path, "second ä")
    assert path.read_text(encoding="utf-8") == "second ä"
    assert [entry.name for entry in tmp_path.iterdir()] == ["file.txt"]
    with pytest.raises(FileExistsError):
        common.files.write_new_text(path, "third")
    assert [entry.name for entry in tmp_path.iterdir()] == ["file.txt"]


def test_write_new_bytes_publishes_the_bytes_and_refuses_an_existing_path(tmp_path: Path) -> None:
    path = tmp_path / "file.bin"
    common.files.write_new_bytes(path, b"\x00\xff data")
    assert path.read_bytes() == b"\x00\xff data"
    with pytest.raises(FileExistsError):
        common.files.write_new_bytes(path, b"other")
    assert path.read_bytes() == b"\x00\xff data"
    assert [entry.name for entry in tmp_path.iterdir()] == ["file.bin"]


@pytest.mark.parametrize(("publish", "step"), [(common.files.replace_text, "replace"), (common.files.write_new_text, "link")])
def test_a_sigterm_during_a_failing_publication_still_exits_after_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, publish: Callable[[Path, str], None], step: str
) -> None:
    def fail(_source: str, _target: Path) -> None:
        signal.raise_signal(signal.SIGTERM)  # handled synchronously by the handler the publication installed
        msg = "injected failure"
        raise OSError(msg)

    before = signal.getsignal(signal.SIGTERM)
    monkeypatch.setattr(os, step, fail)
    with pytest.raises(SystemExit) as caught:
        publish(tmp_path / "file.txt", "text")
    assert caught.value.code == 128 + signal.SIGTERM
    assert isinstance(caught.value.__cause__, OSError)
    assert list(tmp_path.iterdir()) == []
    assert signal.getsignal(signal.SIGTERM) is before
