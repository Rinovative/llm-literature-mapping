"""Tests of the atomic text publication: creation, replacement and the deferred SIGTERM.

Responsibilities:
  - Check that `replace_text` creates and replaces a file and `write_new_text` and `write_new_bytes` refuse an existing
    path, all without a temporary file left behind, and that `replace_text` publishes through a named temporary file
    created exclusively, so an existing file or symbolic link of that name refuses and stays untouched
  - Check that a publication fsyncs the temporary file and the folder, and that a failed rename keeps the old content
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


def test_replace_text_through_a_named_temporary_file_refuses_an_existing_one(tmp_path: Path) -> None:
    path, temporary, elsewhere = tmp_path / "file.txt", tmp_path / ".file.tmp", tmp_path / "elsewhere.txt"
    common.files.replace_text(path, "first", temporary=temporary.name)
    assert (path.read_text(encoding="utf-8"), [entry.name for entry in tmp_path.iterdir()]) == ("first", ["file.txt"])
    temporary.symlink_to(elsewhere)  # a leftover or an alias under that name is never written through
    with pytest.raises(FileExistsError):
        common.files.replace_text(path, "second", temporary=temporary.name)
    assert (path.read_text(encoding="utf-8"), temporary.is_symlink(), elsewhere.exists()) == ("first", True, False)


def test_write_new_bytes_publishes_the_bytes_and_refuses_an_existing_path(tmp_path: Path) -> None:
    path = tmp_path / "file.bin"
    common.files.write_new_bytes(path, b"\x00\xff data")
    assert path.read_bytes() == b"\x00\xff data"
    with pytest.raises(FileExistsError):
        common.files.write_new_bytes(path, b"other")
    assert path.read_bytes() == b"\x00\xff data"
    assert [entry.name for entry in tmp_path.iterdir()] == ["file.bin"]


def test_replace_text_fsyncs_file_and_folder_and_keeps_the_old_content_when_the_rename_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "file.txt"
    path.write_text("old", encoding="utf-8")
    synced: list[int] = []
    fsync = os.fsync
    monkeypatch.setattr(os, "fsync", lambda descriptor: (synced.append(descriptor), fsync(descriptor)))
    common.files.replace_text(path, "new")
    assert (path.read_text(encoding="utf-8"), len(synced)) == ("new", 2)  # the temporary file, then the folder

    def fail(_source: str, _target: Path) -> None:
        msg = "injected failure"
        raise OSError(msg)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="injected failure"):
        common.files.replace_text(path, "newer")
    assert path.read_text(encoding="utf-8") == "new"
    assert [entry.name for entry in tmp_path.iterdir()] == ["file.txt"]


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
