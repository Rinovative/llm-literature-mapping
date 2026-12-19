"""Locks of permanent lock files (`fcntl.flock`) and the check for a local file system they rely on.

Responsibilities:
  - Hold the exclusive `fcntl.flock` lock of a permanent lock file through a descriptor of its own for a block and yield
    the file's status (`hold`); a lock another holder has, in this process or another, refuses
  - Refuse a folder whose mount has no file system type of `LOCAL_TYPES` (`require_local`), where `flock` is known to work
  - Name the project lock file `PROJECT_LOCK`, the mutex of every writer of a project folder, and the review apply's
    crash marker `PENDING`; `hold_project` is the lock of the writers other than that apply and its recovery and refuses
    while a marker exists, so a killed apply is always recoverable
  - Name the project's one reserved temporary file `SLOT`, through which every live write into the project is staged
    under its lock, and clear what a killed holder left there (`clear_slot`), which every holder of the project lock
    does before it loads or writes: `hold_project`, and the review apply and recovery under their own hold
  - Find the project folder a path resolves into (`enclosing_project`: the nearest folder holding `PROJECT_FILE`); from it
    resolve a new file's or folder's destination in its parent's real path with the project that parent lies in,
    refusing any entry already there (`resolve_new`), and refuse a run folder, cache or new project's parent that lies
    inside any project (`require_outside`), the one check of the writers that hold no project's lock; the process's
    temporary folder passes the same check before a writer stages scratch there or starts a program that inherits
    `TMPDIR` (`temporary_folder`), and so does each set `TMPDIR`, `TEMP` and `TMP` before `tempfile` probes one

Design principles:
  - A lock file is created once and never deleted or renamed, so every holder locks the same file; it is opened and
    created without following a symbolic link, so no lock path creates or locks a file elsewhere
  - The lock belongs to the open file description of `hold`'s descriptor, not to the process: it excludes every other
    holder, a nested `hold` or another thread of the same process included, and closing any other descriptor of the
    file, under its own name or a link, keeps it; the descriptor is not inheritable, so no program a holder starts
    keeps the lock
  - Fail closed: a held lock, a lock path that is no regular file, a file system type outside `LOCAL_TYPES` and a
    folder of `require_outside` inside a project refuse with `LockError` (a RuntimeError, so a caller can report exactly
    these refusals in one line); any other error of the lock call propagates; an entry at
    `SLOT` that is no regular file (a symbolic link, a folder) refuses the same way and stays
  - One slot per project suffices: its writes run one at a time under the lock, and each removes its slot again; after
    a link the slot may share the published file's inode, so the cleanup only unlinks the slot's name

This module does NOT:
  - Wait for a lock or break a stale one
  - Check that a writer holds the lock: the low-level writers (`project_store.write_record`, the candidate ledger) stay
    caller-locked
  - Remove any other leftover of a project: a stray file in `works/`, `candidates/`, `resources/` or `taxonomy/` is
    still refused by the loaders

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
import stat
import tempfile
from collections.abc import Iterator
from pathlib import Path

MOUNTS = Path("/proc/mounts")  # the mount table the local file system check reads
LOCAL_TYPES = frozenset({"zfs", "ext4", "xfs", "btrfs", "tmpfs"})  # local file systems, where flock is reliable; any other type refuses
PROJECT_LOCK = ".review.lock"  # `<project>/.review.lock`: the review's apply and recover hold it, every other writer through `hold_project`
PENDING = ".review.pending."  # `<project>/.review.pending.<run>`: the crash marker of a review apply; `hold_project` refuses while one exists
SLOT = ".project-write.file.tmp"  # `<project>/.project-write.file.tmp`: the temporary file of every live write into the project
PROJECT_FILE = "project.yaml"  # the file that makes a folder a project folder
_OCTAL = re.compile(r"\\([0-7]{3})")  # the escapes of /proc/mounts (a space is \040)
_FIELDS = 3  # device, mount point and type


class LockError(RuntimeError):
    """A lock the caller cannot take: held, no regular file, in a folder where `flock` is not relied on, or inside a project it does not lock."""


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


def enclosing_project(path: Path) -> Path | None:
    """Return the nearest folder at or above the path's real path (symlinked parents resolved) that holds `PROJECT_FILE`, else None."""
    real = Path(os.path.realpath(path))
    return next((folder for folder in (real, *real.parents) if (folder / PROJECT_FILE).is_file()), None)


def resolve_new(path: Path) -> tuple[Path, Path | None]:
    """Return a new file's or folder's path in the real path of its parent, and the project folder that parent lies in, else None.

    The caller writes only to the returned path, so the project found (`enclosing_project`) holds what is written.

    Raises
    ------
    FileExistsError
        If an entry exists at the path, a symbolic link included, dangling or not; before anything is staged.

    """
    target = Path(os.path.realpath(path.parent)) / path.name
    if os.path.lexists(target):
        msg = f"{path} exists; only a new entry is written there (a symbolic link counts)"
        raise FileExistsError(msg)
    return target, enclosing_project(target.parent)


def require_outside(*folders: Path) -> None:
    """Refuse a folder that resolves into a project folder (`enclosing_project`): a run folder, a cache or a new project's parent.

    Their writers hold no project's lock, so each calls this before it creates any folder, lock or file there.

    Raises
    ------
    LockError
        If a folder lies inside a project folder; the message names it and the project.

    """
    for folder in folders:
        if (project := enclosing_project(folder)) is not None:
            msg = f"{folder} lies inside the project folder {project}; run folders, caches and new project folders lie outside every project"
            raise LockError(msg)


def temporary_folder() -> Path:
    """Return the process's temporary folder (`tempfile.gettempdir()`, `TMPDIR` first) once `require_outside` passes it.

    Every writer that stages a scratch file there, or starts a program that inherits `TMPDIR`, calls it first. Each set
    (non-empty) `TMPDIR`, `TEMP` and `TMP` passes `require_outside` before `tempfile.gettempdir()` is called: its first
    call writes a probe file into the first usable one, and a program the writer starts inherits all three unchanged.

    Raises
    ------
    LockError
        If the folder of a set variable or the folder `tempfile` returns lies inside a project folder (`require_outside`).

    """
    require_outside(*(Path(value) for name in ("TMPDIR", "TEMP", "TMP") if (value := os.environ.get(name))))  # empty: unused, as in tempfile
    folder = Path(tempfile.gettempdir())
    require_outside(folder)
    return folder


def clear_slot(project: Path) -> None:
    """Remove the regular file a killed writer left at the project's `SLOT`; call it under the project lock, before any load or write.

    Raises
    ------
    LockError
        If the entry at the slot is no regular file (a symbolic link, a folder or another kind); it stays.

    """
    slot = project / SLOT
    try:
        found = os.lstat(slot)
    except FileNotFoundError:
        return
    if not stat.S_ISREG(found.st_mode):
        msg = f"{slot} is no regular file; the project's write slot holds only what a killed write left: remove that entry by hand"
        raise LockError(msg)
    slot.unlink()  # only the name: after a link it may share the published file's inode


@contextlib.contextmanager
def hold(path: Path, held: str) -> Iterator[os.stat_result]:
    """Hold the exclusive `flock` lock of a permanent lock file through a descriptor of its own and yield its status; a held one refuses.

    Parameters
    ----------
    path : Path
        The lock file; it is created (mode 0644) when missing and never removed; neither the open nor the creation
        follows a symbolic link at the path.
    held : str
        What a held lock means, for the refusal (for example "another import runs on the project").

    Raises
    ------
    LockError
        If another holder has the lock, another `hold` of this process included; the message names the path and `held`.
        Also if the entry at the path is no regular file: a symbolic link (dangling or not, nothing is created through
        it), a folder, a FIFO or a socket.
    OSError
        If the file cannot be opened or the lock call fails otherwise.

    """
    refused = f"{path} is no regular file; a lock file is created and held only as one"
    try:  # created once, never removed; not inheritable; never through a symbolic link, which could lead into another project
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    except OSError as error:
        if error.errno not in {errno.ELOOP, errno.EISDIR, errno.ENXIO}:  # a symbolic link, a folder, a socket
            raise
        raise LockError(refused) from error
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):  # a FIFO opens
            raise LockError(refused)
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
    """Hold the project lock for a writer of the project folder, refuse under it while a review apply is pending recovery, and clear the slot.

    Parameters
    ----------
    project : Path
        The project folder.
    held : str
        What a held lock means, for the refusal.

    Raises
    ------
    LockError
        If the lock is held (as `hold`), an entry of any kind named `PENDING` and a run, a symbolic link included,
        exists directly in the project (the message names each and the `recover` command), or the entry at `SLOT` is no
        regular file (`clear_slot`).

    """
    with hold(project / PROJECT_LOCK, held) as status:
        if pending := sorted(entry.name for entry in project.iterdir() if entry.name.startswith(PENDING)):  # a link or a folder of the name counts
            names = ", ".join(pending)
            command = f"llm-literature-mapping review recover --project {shlex.quote(str(project))} --run <run>"
            msg = f"{project} holds {names}: complete the pending review apply first with `{command}`"
            raise LockError(msg)
        clear_slot(project)
        yield status
