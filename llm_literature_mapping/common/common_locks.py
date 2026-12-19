"""Locks of permanent lock files (`fcntl.flock`) and the check for a local file system they rely on.

Responsibilities:
  - Hold the exclusive `fcntl.flock` lock of a permanent lock file through a descriptor of its own for a block and yield
    the file's status (`hold`); a lock another holder has, in this process or another, refuses
  - Refuse a folder whose mount has no file system type of `LOCAL_TYPES` (`require_local`), where `flock` is known to work
  - Name the project lock file `PROJECT_LOCK`, the mutex of every writer of a project's records, and the review apply's
    crash marker `PENDING`; `hold_project` is the lock of the writers other than that apply and its recovery and refuses
    while a marker exists, so a killed apply is always recoverable

Design principles:
  - A lock file is created once and never deleted or renamed, so every holder locks the same file
  - The lock belongs to the open file description of `hold`'s descriptor, not to the process: it excludes every other
    holder, a nested `hold` or another thread of the same process included, and closing any other descriptor of the
    file, under its own name or a link, keeps it; the descriptor is not inheritable, so no program a holder starts
    keeps the lock
  - Fail closed: a held lock and a file system type outside `LOCAL_TYPES` refuse with `LockError` (a RuntimeError, so a
    caller can report exactly these refusals in one line); any other error of the lock call propagates

This module does NOT:
  - Wait for a lock or break a stale one

Notes:
  Mount table:
    `MOUNTS` (`/proc/mounts`; tests point it at a file of their own). The mount of a folder is the longest mount point
    that is a prefix of the folder's real path, a later line winning a tie (a later mount on a point hides earlier
    ones); the table's octal escapes (a backslash and three octal digits, as for a space) are decoded, and lines with
    fewer than three fields are skipped.

"""

import contextlib
import errno
import fcntl
import os
import re
import shlex
from collections.abc import Iterator
from pathlib import Path

MOUNTS = Path("/proc/mounts")  # the mount table the local file system check reads
LOCAL_TYPES = frozenset({"zfs", "ext4", "xfs", "btrfs", "tmpfs"})  # local file systems, where flock is reliable; any other type refuses
PROJECT_LOCK = ".review.lock"  # `<project>/.review.lock`: the review's apply and recover hold it, every other writer through `hold_project`
PENDING = ".review.pending."  # `<project>/.review.pending.<run>`: the crash marker of a review apply; `hold_project` refuses while one exists
_OCTAL = re.compile(r"\\([0-7]{3})")  # the escapes of /proc/mounts (a space is \040)
_FIELDS = 3  # device, mount point and type


class LockError(RuntimeError):
    """A lock the caller cannot take: held by another holder, or a folder on a file system where `flock` is not relied on."""


def require_local(folder: Path) -> None:
    """Refuse a folder whose mount (the longest mount-point prefix of its real path) has no type of `LOCAL_TYPES`.

    Raises
    ------
    LockError
        If the mount's type is outside `LOCAL_TYPES` or no mount of the table holds the folder.

    """
    real, mount, kind = os.path.realpath(folder), "", None
    for line in MOUNTS.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) < _FIELDS:
            continue
        point = _OCTAL.sub(lambda match: chr(int(match[1], 8)), fields[1])
        if (real == point or real.startswith(point.rstrip("/") + "/")) and len(point) >= len(mount):  # a later mount on a point hides earlier ones
            mount, kind = point, fields[2]
    if kind not in LOCAL_TYPES:
        allowed = ", ".join(sorted(LOCAL_TYPES))
        msg = f"{folder} lies on {kind or 'no known'} file system at {mount or '?'}; flock locks are taken only on {allowed}"
        raise LockError(msg)


@contextlib.contextmanager
def hold(path: Path, held: str) -> Iterator[os.stat_result]:
    """Hold the exclusive `flock` lock of a permanent lock file through a descriptor of its own and yield its status; a held one refuses.

    Parameters
    ----------
    path : Path
        The lock file; it is created (mode 0644) when missing and never removed.
    held : str
        What a held lock means, for the refusal (for example "another import runs on the project").

    Raises
    ------
    LockError
        If another holder has the lock, another `hold` of this process included; the message names the path and `held`.
    OSError
        If the file cannot be opened or the lock call fails otherwise.

    """
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)  # created once, never removed; not inheritable
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno not in {errno.EWOULDBLOCK, errno.EAGAIN}:  # flock's code for a lock held elsewhere (one number on Linux)
                raise
            msg = f"{path} is held: {held}"
            raise LockError(msg) from error
        yield os.fstat(descriptor)
    finally:
        os.close(descriptor)  # releases the lock


@contextlib.contextmanager
def hold_project(project: Path, held: str) -> Iterator[os.stat_result]:
    """Hold the project lock for a writer of the records and refuse, under it, while a review apply is pending recovery.

    Parameters
    ----------
    project : Path
        The project folder.
    held : str
        What a held lock means, for the refusal.

    Raises
    ------
    LockError
        If the lock is held (as `hold`), or an entry of any kind named `PENDING` and a run, a symbolic link included,
        exists directly in the project; the message names each and the `recover` command.

    """
    with hold(project / PROJECT_LOCK, held) as status:
        if pending := sorted(entry.name for entry in project.iterdir() if entry.name.startswith(PENDING)):  # a link or a folder of the name counts
            names = ", ".join(pending)
            command = f"llm-literature-mapping review recover --project {shlex.quote(str(project))} --run <run>"
            msg = f"{project} holds {names}: complete the pending review apply first with `{command}`"
            raise LockError(msg)
        yield status
