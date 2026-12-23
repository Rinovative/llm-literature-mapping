"""Tests of the atomic text publication: creation, replacement and the deferred SIGTERM and SIGINT.

Responsibilities:
  - Check that `replace_text` and `replace_bytes` replace a file and `write_new_text` and `write_new_bytes` refuse an existing
    path, all without a temporary file left behind, and that `replace_text` publishes through a named temporary file
    created exclusively, so an existing file or symbolic link of that name refuses and stays untouched
  - Check that a publication fsyncs the temporary file and the folder, and that a failed rename keeps the old content
  - Check that `ensure_folders` creates a missing folder with its missing parents and syncs it and every folder above
    it up to the mount point (`sync_path`), deepest first, also when they exist (a retry), and refuses a file at the
    path; that `sync_path` ends at a folder above it that it can neither open nor write and refuses the folder itself or
    a writable folder above it that it cannot open (skipped as root); that `sync_tree` fsyncs every file and folder of a
    tree, each folder after its entries
  - Check that a SIGTERM or SIGINT noted while the publication step fails still ends with exit status 128 plus its
    number after the cleanup, chained from the failure, and that the previous handler is restored, also when an
    interrupt cuts the installation of the two handlers short; that a block error with a noted signal reaches stderr
    with its traceback exactly once, and still ends with the signal's exit when stderr is broken, its writer raising an
    error or a SystemExit; that of two signals noted in one block the first decides the exit

Design principles:
  - The publication step (`os.replace` or `os.link`) is replaced by a fake that raises the signal in the process and then
    fails, so the signal only reaches the handler of the publication
  - The test installs handlers of its own for both signals (SystemExit(128 + signal), as the recovery script does), so a
    signal the publication fails to defer ends the test, never the test runner

This module does NOT:
  - Dump or load project records (test_project_store owns them)
"""

import os
import signal
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import NoReturn

import pytest

from literature_evidence_map import common

_SIGNALS = (signal.SIGTERM, signal.SIGINT)


def _stop(signum: int, _frame: object) -> NoReturn:
    raise SystemExit(128 + signum)


@pytest.fixture
def stopping_handlers() -> Iterator[None]:
    """Install `_stop` for SIGTERM and SIGINT during the test and restore the runner's handlers afterwards."""
    previous = {number: signal.signal(number, _stop) for number in _SIGNALS}
    yield
    for number, handler in previous.items():
        signal.signal(number, handler)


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
    common.files.replace_text(path, "first", temporary=temporary)
    assert (path.read_text(encoding="utf-8"), [entry.name for entry in tmp_path.iterdir()]) == ("first", ["file.txt"])
    temporary.symlink_to(elsewhere)  # a leftover or an alias under that name is never written through
    with pytest.raises(FileExistsError):
        common.files.replace_text(path, "second", temporary=temporary)
    assert (path.read_text(encoding="utf-8"), temporary.is_symlink(), elsewhere.exists()) == ("first", True, False)


def test_write_new_bytes_refuses_an_existing_path_and_replace_bytes_replaces_it(tmp_path: Path) -> None:
    path = tmp_path / "file.bin"
    common.files.write_new_bytes(path, b"\x00\xff data")
    assert path.read_bytes() == b"\x00\xff data"
    with pytest.raises(FileExistsError):
        common.files.write_new_bytes(path, b"other")
    assert path.read_bytes() == b"\x00\xff data"
    common.files.replace_bytes(path, b"\xfe other", temporary=tmp_path / ".file.tmp")
    assert path.read_bytes() == b"\xfe other"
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


@pytest.mark.parametrize("first", [True, False], ids=["first-call", "retry"])
def test_ensure_folders_creates_what_is_missing_and_syncs_each_path_up_to_its_mount_point_on_every_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, first: bool
) -> None:
    folder = tmp_path / "existing" / "new1" / "new2"
    (tmp_path / "existing").mkdir()
    if not first:  # an earlier call created them and was killed before its sync
        folder.mkdir(parents=True)
    synced, sync = [], common.files.sync_folder
    monkeypatch.setattr(common.files, "sync_folder", lambda path: (synced.append(path), sync(path)))
    common.files.ensure_folders(folder)
    chain = [folder.resolve(), *folder.resolve().parents]
    mount = next(path for path in chain if os.path.ismount(path))
    assert (folder.is_dir(), synced) == (True, chain[: chain.index(mount) + 1])  # deepest first, the existing folders too
    (tmp_path / "file").write_text("", encoding="utf-8")
    with pytest.raises(FileExistsError):
        common.files.ensure_folders(tmp_path / "file")


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens every folder")
@pytest.mark.parametrize("closed", ["unwritable-ancestor", "writable-ancestor", "the-folder"])
def test_sync_path_ends_at_an_ancestor_it_can_neither_open_nor_write_and_refuses_any_other_folder_it_cannot_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, closed: str
) -> None:
    folder = tmp_path / "traversed" / "project" / "new"
    folder.mkdir(parents=True)
    locked = folder if closed == "the-folder" else tmp_path / "traversed"
    synced, sync = [], common.files.sync_folder
    monkeypatch.setattr(common.files, "sync_folder", lambda path: (sync(path), synced.append(path)))
    locked.chmod(0o311 if closed == "writable-ancestor" else 0o111)  # searchable, never opened: as a root-owned 0711 folder above a project
    try:
        if closed == "unwritable-ancestor":  # the caller can have created no entry in it or above it
            common.files.sync_path(folder)
        else:
            with pytest.raises(PermissionError):
                common.files.sync_path(folder)
    finally:
        locked.chmod(0o755)
    assert synced == ([] if closed == "the-folder" else [folder.resolve(), folder.resolve().parent])


def test_sync_tree_flushes_every_file_and_folder_of_a_tree_each_folder_after_its_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tree = tmp_path / "tree"
    (tree / "sub").mkdir(parents=True)
    for path in (tree / "a.txt", tree / "sub" / "b.txt"):
        path.write_text("x", encoding="utf-8")
    synced, fsync = [], os.fsync
    monkeypatch.setattr(os, "fsync", lambda descriptor: (synced.append(os.fstat(descriptor).st_ino), fsync(descriptor)))
    common.files.sync_tree(tree)
    inode = {path.name: path.stat().st_ino for path in [tree, *tree.rglob("*")]}
    assert sorted(synced) == sorted(inode.values())
    assert synced.index(inode["tree"]) > max(synced.index(inode[name]) for name in ("a.txt", "sub"))
    assert synced.index(inode["sub"]) > synced.index(inode["b.txt"])


@pytest.mark.usefixtures("stopping_handlers")
@pytest.mark.parametrize("signum", _SIGNALS, ids=["sigterm", "sigint"])
@pytest.mark.parametrize(("publish", "step"), [(common.files.replace_text, "replace"), (common.files.write_new_text, "link")])
def test_a_signal_during_a_failing_publication_still_exits_after_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, publish: Callable[[Path, str], None], step: str, signum: signal.Signals
) -> None:
    def fail(_source: str, _target: Path) -> None:
        signal.raise_signal(signum)  # handled synchronously by the handler the publication installed
        msg = "injected failure"
        raise OSError(msg)

    before = signal.getsignal(signum)
    monkeypatch.setattr(os, step, fail)
    with pytest.raises(SystemExit) as caught:
        publish(tmp_path / "file.txt", "text")
    assert caught.value.code == 128 + signum
    assert isinstance(caught.value.__cause__, OSError)
    assert list(tmp_path.iterdir()) == []
    assert signal.getsignal(signum) is before


@pytest.mark.usefixtures("stopping_handlers")
def test_a_block_error_with_a_noted_signal_reaches_stderr_before_the_signal_exit(capsys: pytest.CaptureFixture[str]) -> None:
    error = ValueError("the block's own message")

    def fail() -> NoReturn:
        signal.raise_signal(signal.SIGINT)  # noted by the handler `deferred_signals` installed
        raise error

    with pytest.raises(SystemExit) as caught, common.files.deferred_signals():
        fail()
    assert (caught.value.code, caught.value.__cause__) == (128 + signal.SIGINT, error)
    stderr = capsys.readouterr().err
    assert stderr.count("ValueError: the block's own message") == 1
    assert stderr.startswith("Traceback")


@pytest.mark.usefixtures("stopping_handlers")
@pytest.mark.parametrize("raised", [BrokenPipeError, SystemExit])  # SystemExit, not an interrupt, which would stop the session
def test_a_block_error_with_a_noted_signal_still_ends_with_the_signal_exit_when_stderr_is_broken(
    monkeypatch: pytest.MonkeyPatch, raised: type[BaseException]
) -> None:
    error = ValueError("the block's own message")

    def broken(_text: str) -> int:
        raise raised

    def fail() -> NoReturn:
        signal.raise_signal(signal.SIGTERM)  # noted by the handler `deferred_signals` installed
        raise error

    monkeypatch.setattr(sys, "stderr", SimpleNamespace(write=broken))
    with pytest.raises(SystemExit) as caught, common.files.deferred_signals():
        fail()
    assert (caught.value.code, caught.value.__cause__) == (128 + signal.SIGTERM, error)


@pytest.mark.usefixtures("stopping_handlers")
def test_the_first_of_two_signals_noted_in_a_block_decides_its_exit() -> None:
    def signal_twice() -> None:
        signal.raise_signal(signal.SIGINT)  # first: its exit, not that of the later SIGTERM
        signal.raise_signal(signal.SIGTERM)

    with pytest.raises(SystemExit) as caught, common.files.deferred_signals():
        signal_twice()
    assert (caught.value.code, caught.value.__cause__) == (128 + signal.SIGINT, None)


@pytest.mark.usefixtures("stopping_handlers")
def test_an_interrupt_between_the_two_installations_restores_the_installed_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    install = signal.signal

    def interrupted(number: signal.Signals, handler: object) -> object:
        if number == signal.SIGINT:  # the interrupt the previous SIGINT handler raises before the second installation
            raise KeyboardInterrupt
        return install(number, handler)

    before = signal.getsignal(signal.SIGTERM)
    monkeypatch.setattr(signal, "signal", interrupted)
    with pytest.raises(KeyboardInterrupt), common.files.deferred_signals():
        pass
    assert signal.getsignal(signal.SIGTERM) is before
