"""Tests of the `flock` locks of permanent lock files and of the local file system check.

Responsibilities:
  - Check `hold`: it creates the lock file, yields its status and holds the lock until the block ends, leaving the file;
    a lock another process holds, and a second `hold` of the file in this process, refuse with `LockError` (a
    RuntimeError) naming the path and the holder's description; opening and closing the file through another
    descriptor, under its name and a hard link, keeps the lock; any other lock error propagates; a symbolic link
    (dangling or not), a folder or a FIFO at the lock path refuses with `LockError`, and nothing is created through a link
  - Check `hold_project`: it holds the project lock like `hold`; any entry named `PENDING` and a run (a file, a folder or
    a symbolic link) refuses with `LockError` naming it and the `recover` command, and the lock is released then; a
    regular file at the slot (a half write, or a hard link of a published file) is removed by name only, a folder or
    symbolic link there refuses and stays, and a hold that another process's lock refuses leaves the slot alone
  - Check `enclosing_project`: the nearest folder holding `project.yaml` of a path, through a symlinked parent, else None
  - Check `temporary_folder`: the process temporary folder as `tempfile` gives it (TMPDIR), refused with `LockError` when
    it resolves into a project folder, through a symbolic link too; a set `TMPDIR`, `TEMP` or `TMP` inside a project
    refuses before `tempfile`, its folder not chosen yet, writes its probe file there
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
import tempfile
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


@pytest.mark.parametrize("kind", ["dangling-link", "link-to-a-file", "folder", "fifo"])
def test_hold_refuses_a_lock_path_that_is_a_symbolic_link_or_no_regular_file_and_creates_nothing_through_it(tmp_path: Path, kind: str) -> None:
    path, target = tmp_path / "run" / ".apply.lock", tmp_path / "other" / "works" / "stray"  # a link there leads into another project
    path.parent.mkdir()
    target.parent.mkdir(parents=True)
    if kind == "link-to-a-file":
        target.write_bytes(b"")
    {
        "dangling-link": lambda: path.symlink_to(target),
        "link-to-a-file": lambda: path.symlink_to(target),
        "folder": path.mkdir,
        "fifo": lambda: os.mkfifo(path),
    }[kind]()
    with pytest.raises(locks.LockError, match="no regular file"), locks.hold(path, "a test"):
        pytest.fail("the lock file check must refuse before the block")
    assert (os.path.lexists(path), target.exists()) == (True, kind == "link-to-a-file")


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


@pytest.mark.parametrize("kind", ["file", "hard-link", "folder", "link"])
def test_hold_project_clears_a_regular_file_at_the_slot_and_refuses_any_other_entry(tmp_path: Path, kind: str) -> None:
    slot, published = tmp_path / locks.SLOT, tmp_path / "published.yaml"
    published.write_text("committed", encoding="utf-8")
    {
        "file": lambda: slot.write_text("half", encoding="utf-8"),
        "hard-link": lambda: os.link(published, slot),  # what a kill right after a no-clobber link leaves
        "folder": slot.mkdir,
        "link": lambda: slot.symlink_to(published),
    }[kind]()
    if kind in {"folder", "link"}:
        with pytest.raises(locks.LockError, match="no regular file"), locks.hold_project(tmp_path, "a test"):
            pytest.fail("the slot check must refuse before the block")
        assert (os.path.lexists(slot), _lockable(tmp_path / locks.PROJECT_LOCK)) == (True, True)
    else:
        with locks.hold_project(tmp_path, "a test"):
            assert not os.path.lexists(slot)
    assert published.read_text(encoding="utf-8") == "committed"  # only the slot's name goes


def test_a_refused_hold_project_leaves_the_slot_of_the_holder(tmp_path: Path) -> None:
    slot = tmp_path / locks.SLOT
    slot.write_text("being written by the holder", encoding="utf-8")
    with held(tmp_path / locks.PROJECT_LOCK), pytest.raises(locks.LockError, match="is held"), locks.hold_project(tmp_path, "a second writer"):
        pass
    assert slot.read_text(encoding="utf-8") == "being written by the holder"


@pytest.mark.parametrize("inside", [False, True], ids=["outside", "inside-through-a-link"])
def test_temporary_folder_is_the_process_temporary_folder_unless_it_resolves_into_a_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, inside: bool
) -> None:
    project = tmp_path / "project"
    (project / "works").mkdir(parents=True)
    (project / locks.PROJECT_FILE).write_text("name: demo\n", encoding="utf-8")
    (tmp_path / "scratch").mkdir()
    (tmp_path / "tmp").symlink_to(project / "works" if inside else tmp_path / "scratch", target_is_directory=True)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))  # what TMPDIR sets
    if inside:
        with pytest.raises(locks.LockError, match="inside the project folder"):
            locks.temporary_folder()
    else:
        assert locks.temporary_folder() == tmp_path / "tmp"


@pytest.mark.parametrize("name", ["TMPDIR", "TEMP", "TMP"])
def test_temporary_folder_refuses_a_variable_inside_a_project_before_tempfile_writes_its_probe_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    project = tmp_path / "project"
    (project / "works").mkdir(parents=True)
    (project / locks.PROJECT_FILE).write_text("name: demo\n", encoding="utf-8")
    for variable in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv(name, str(project / "works"))  # a program the writer starts inherits it too
    monkeypatch.setattr(tempfile, "tempdir", None)  # not chosen yet: the first call writes a probe file into a candidate
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "unlink", lambda _path: None)  # as a kill right after the probe's write leaves it
        with pytest.raises(locks.LockError, match="inside the project folder"):
            locks.temporary_folder()
    assert list((project / "works").iterdir()) == []


def test_enclosing_project_finds_the_nearest_project_folder_through_symbolic_links(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "outputs").mkdir(parents=True)
    (project / locks.PROJECT_FILE).write_text("name: demo\n", encoding="utf-8")
    (tmp_path / "link").symlink_to(project / "outputs", target_is_directory=True)
    found = [locks.enclosing_project(path) for path in (project, project / "outputs" / "new.xlsx", tmp_path / "link" / "new.xlsx", tmp_path)]
    assert found == [project.resolve(), project.resolve(), project.resolve(), None]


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
