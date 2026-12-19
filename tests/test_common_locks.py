"""Tests of the `flock` locks of permanent lock files and of the local file system check.

Responsibilities:
  - Check `hold`: it creates the lock file, yields its status and holds the lock until the block ends, leaving the file;
    a lock another process holds, and a second `hold` of the file in this process, refuse with `LockError` (a
    RuntimeError) naming the path and the holder's description; opening and closing the file through another
    descriptor, under its name and a hard link, keeps the lock; any other lock error propagates
  - Check `hold_project`: it holds the project lock like `hold`; any entry named `PENDING` and a run (a file, a folder or
    a symbolic link) refuses with `LockError` naming it and the `recover` command, and the lock is released then
  - Check `require_local` on mount tables of the test (a refusal raises `LockError`): a local type passes; the longest
    mount point that is a prefix of the folder decides, a later line winning a tie (a remote mount on a local one refuses, a local mount on a remote
    one passes), with octal escapes decoded and short lines skipped; a folder under no listed mount refuses
  - Offer `held`, a lock held by another process, to the tests of the lock's callers

Design principles:
  - Another process holds or probes the lock, as a concurrent writer would, so a probe opens no descriptor of the file
    in the process under test
  - The mount table is a file of the test, so no result depends on the machine

This module does NOT:
  - Test the callers' use of the project lock (test_sources_identify, test_sources_import and the review tests)
"""

import contextlib
import errno
import fcntl
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from llm_literature_mapping.common import common_locks as locks

_HOLD = (
    "import fcntl, os, sys; fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT); fcntl.flock(fd, fcntl.LOCK_EX); "
    "print('locked', flush=True); sys.stdin.read()"
)
_PROBE = "import fcntl, os, sys; fcntl.flock(os.open(sys.argv[1], os.O_RDWR), fcntl.LOCK_EX | fcntl.LOCK_NB)"


@contextlib.contextmanager
def held(path: Path) -> Iterator[None]:
    """Hold the `flock` lock of a file in another process while the block runs."""
    holder = subprocess.Popen([sys.executable, "-c", _HOLD, str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)  # noqa: S603 - the test's own interpreter and code
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "locked"
        yield
    finally:
        assert holder.stdin is not None
        holder.stdin.close()
        holder.wait(timeout=30)


def _lockable(path: Path) -> bool:
    """Return whether another process can take the lock of the file right now."""
    return subprocess.run([sys.executable, "-c", _PROBE, str(path)], check=False, capture_output=True).returncode == 0  # noqa: S603 - the test's own interpreter and code


def test_hold_creates_the_lock_file_and_holds_its_lock_until_the_block_ends(tmp_path: Path) -> None:
    path = tmp_path / locks.PROJECT_LOCK
    with locks.hold(path, "a test") as status:
        assert os.path.samestat(status, path.stat())
        assert not _lockable(path)
    assert (_lockable(path), path.read_bytes()) == (True, b"")  # released, and the file stays


def test_hold_refuses_a_lock_another_process_holds(tmp_path: Path) -> None:
    path = tmp_path / locks.PROJECT_LOCK
    with held(path), pytest.raises(locks.LockError, match=r"\.review\.lock is held: another import runs"), locks.hold(path, "another import runs"):
        pass


def test_hold_refuses_a_second_hold_of_the_file_in_this_process(tmp_path: Path) -> None:
    path = tmp_path / locks.PROJECT_LOCK
    with locks.hold(path, "a test"):
        with pytest.raises(locks.LockError, match=r"\.review\.lock is held: a nested import"), locks.hold(path, "a nested import"):
            pass
        assert not _lockable(path)  # closing the refused hold's descriptor kept the first one


def test_hold_keeps_the_lock_while_another_descriptor_of_the_file_opens_and_closes(tmp_path: Path) -> None:
    path, alias = tmp_path / locks.PROJECT_LOCK, tmp_path / "input.pdf"
    with locks.hold(path, "a test"):
        os.link(path, alias)
        for other in (path, alias):  # the file itself and a hard link of it, as an input path of a holder could name it
            other.read_bytes()
        assert not _lockable(path)


def test_hold_passes_any_other_lock_error_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_locks(*_: object) -> None:
        raise OSError(errno.ENOLCK, "no locks available")

    monkeypatch.setattr(fcntl, "flock", no_locks)
    with pytest.raises(OSError, match="no locks available") as caught, locks.hold(tmp_path / "lock", "a test"):
        pass
    assert caught.value.errno == errno.ENOLCK


def test_hold_project_holds_the_project_lock_without_a_crash_marker(tmp_path: Path) -> None:
    with locks.hold_project(tmp_path, "a test") as status:
        assert os.path.samestat(status, (tmp_path / locks.PROJECT_LOCK).stat())
        assert not _lockable(tmp_path / locks.PROJECT_LOCK)
    assert _lockable(tmp_path / locks.PROJECT_LOCK)


@pytest.mark.parametrize("kind", ["file", "folder", "link"])
def test_hold_project_refuses_a_crash_marker_of_any_kind_and_releases_the_lock(tmp_path: Path, kind: str) -> None:
    marker = tmp_path / f"{locks.PENDING}run1"
    {"file": marker.touch, "folder": marker.mkdir, "link": lambda: marker.symlink_to(tmp_path / "missing")}[kind]()
    (tmp_path / f"{locks.PENDING}run0").touch()
    with pytest.raises(locks.LockError, match=r"run0, \.review\.pending\.run1.*review recover"), locks.hold_project(tmp_path, "a test"):
        pytest.fail("the guard must refuse before the block")
    assert _lockable(tmp_path / locks.PROJECT_LOCK)
    (tmp_path / f"{locks.PENDING}run0").unlink()
    marker.rmdir() if kind == "folder" else marker.unlink()
    with locks.hold_project(tmp_path, "a test"):
        pass


@pytest.mark.parametrize(
    ("table", "refused"),
    [
        ("rootfs / ext4 rw 0 0", None),
        ("rootfs / ext4 rw 0 0\npool {folder} zfs rw 0 0\nserver:/share {folder} nfs4 rw 0 0", "lies on nfs4 file system at"),
        ("server:/share / nfs4 rw 0 0\na-short-line\npool {folder} zfs rw 0 0", None),
        ("pool /elsewhere zfs rw 0 0", "lies on no known file system at ?"),
    ],
    ids=["local", "remote-on-local", "local-on-remote", "no-mount"],
)
def test_require_local_takes_the_type_of_the_longest_mount_point_of_the_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, table: str, refused: str | None
) -> None:
    folder = tmp_path / "a b"  # the table writes its space as the escape \040
    folder.mkdir()
    mounts = tmp_path / "mounts"
    mounts.write_text(table.format(folder=os.path.realpath(folder).replace(" ", "\\040")) + "\n", encoding="utf-8")
    monkeypatch.setattr(locks, "MOUNTS", mounts)
    if refused is None:
        locks.require_local(folder)
    else:
        with pytest.raises(locks.LockError, match=re.escape(refused)):
            locks.require_local(folder)
