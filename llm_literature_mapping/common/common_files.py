"""Atomic publication of a text or binary file, under a new path or in place of an existing file.

Responsibilities:
  - Write a text (UTF-8) or bytes through a temporary file in the target folder and publish it in one step: `write_new_text`
    and `write_new_bytes` link it to a path that does not exist yet, `replace_text` renames a text over a path that may exist,
    through a temporary file of a random name or of the name its caller gives
  - Flush a folder's entries to disk (`sync_folder`), for callers that order several publications against a crash
  - Defer SIGTERM and SIGINT while a block runs and act on the first one noted after it (`deferred_signals`), for the
    publication here and for callers whose block must not be cut short (the per-PDF lock of evidence_text)

Design principles:
  - `write_new_text` and `write_new_bytes` never overwrite: the hard link fails when the path exists, unlike a rename
  - A reader sees the old or the new content of the path, never a partial text
  - Durable on return: the temporary file is fsynced before its publication and the folder after it, so a crash after
    the call never loses the new name or finds it with partial content
  - Leaves no temporary file behind: SIGTERM and SIGINT (a Slurm cancellation or time limit, an interrupt) are deferred
    while one exists, and a deferred signal ends the process after the cleanup also when the write or the publication
    failed, whose traceback then goes to stderr (`deferred_signals`); a temporary name the caller gives is created
    exclusively, so an existing file or symbolic link of that name is never written

This module does NOT:
  - Create folders, choose paths or keep a backup of the replaced file
"""

import contextlib
import os
import signal
import tempfile
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO, Any

_SIGNALS = (signal.SIGTERM, signal.SIGINT)  # a Slurm cancellation or time limit, an interrupt


def sync_folder(folder: Path) -> None:
    """Flush the entries of a folder to disk (`fsync` of the directory), so a created, renamed or removed name survives a crash."""
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _signal_of(error: BaseException | None) -> int | None:
    """Return the signal whose exit an error is (a SystemExit with the int code 128 + SIGTERM or SIGINT), else None."""
    code = error.code if isinstance(error, SystemExit) else None
    return code - 128 if type(code) is int and code - 128 in _SIGNALS else None


@contextlib.contextmanager
def deferred_signals() -> Iterator[None]:
    """Only note SIGTERM and SIGINT while the block runs; then restore the previous handlers and act on the first one noted.

    Raises
    ------
    SystemExit
        With 128 plus the number of the first signal noted, once the block has ended and the previous handlers are back;
        chained from the exception that left the block, if any, whose traceback is first written to stderr, best effort
        (Python prints nothing for an int exit code; a failed write never replaces the exit). Without a noted signal,
        that exception propagates as is; a signal's exit that leaves the block (an inner deferral's, its cause already
        on stderr) always does. An exception raised while a signal's exit propagated (a cleanup in its `finally`)
        counts that signal as noted first and is written with that exit's chain (a handler's exit can carry an error
        nothing wrote), without it if the exit has a cause (a deferral's, already on stderr), so no traceback reaches
        stderr twice.

    Notes
    -----
    A handler, not a signal mask, because library threads (numpy) would otherwise receive the process-directed signal.
    Call it from the main thread only (`signal.signal` refuses elsewhere). A signal that arrives between the two
    `signal.signal` calls of the installation or the restoration still meets the previous handler of its number, which
    can stop the block before it runs or replace the pending exit (leaving the other noting handler installed), or a
    noting handler no longer read, which drops it; only a process-wide noting handler would close this window.

    """
    noted: list[int] = []
    previous: dict[signal.Signals, Any] = {}
    try:  # installed inside: an interrupt between the two installations still restores the one already installed
        for installed in _SIGNALS:
            previous[installed] = signal.signal(installed, lambda signum, _frame: noted.append(signum))
        yield
    except BaseException as error:
        if _signal_of(error) is not None:  # a signal's exit left the block (an inner deferral's, or one raised again): it ends the process
            raise
        context = error.__context__
        if context is not None and (earlier := _signal_of(context)) is not None:  # raised while that exit propagated, which it does not replace
            noted.insert(0, earlier)
            if context.__cause__ is not None:  # a deferral's exit, its chain on stderr already; a handler's can carry an unwritten error
                error.__suppress_context__ = True
        if noted:  # the deferred signal still ends the process, with the failure as its cause, whose message Python would not print
            with contextlib.suppress(BaseException):  # best effort: a failed report (a broken stderr), whatever it raises, never replaces the exit
                traceback.print_exception(error)
            raise SystemExit(128 + noted[0]) from error
        raise
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
    if noted:
        raise SystemExit(128 + noted[0])


def _publish(path: Path, data: str | bytes, publish: Callable[[str, Path], object], temporary: str | None = None) -> None:
    """Write the text (UTF-8) or bytes to a fsynced temporary file next to the path, publish it (a link or a rename), fsync the folder.

    The temporary file has the given name, created exclusively, else a fresh random one. SIGTERM and SIGINT are deferred
    from before it exists until it is removed again.
    """
    with deferred_signals():
        handle: IO[bytes] = (
            tempfile.NamedTemporaryFile("wb", dir=path.parent, suffix=".tmp", delete=False)  # noqa: SIM115 - closed below, before the publication
            if temporary is None
            else (path.parent / temporary).open("xb")  # exclusive: an existing name, a symbolic link included, refuses
        )
        try:
            with handle:
                handle.write(data.encode("utf-8") if isinstance(data, str) else data)
                handle.flush()
                os.fsync(handle.fileno())  # the content is durable before its name is
            publish(handle.name, path)
            sync_folder(path.parent)
        finally:
            Path(handle.name).unlink(missing_ok=True)  # a rename already moved it


def write_new_text(path: Path, text: str) -> None:
    """Publish the text atomically under a path that does not exist yet.

    Parameters
    ----------
    path : Path
        New file; its folder must exist.
    text : str
        Content, written as UTF-8.

    Raises
    ------
    FileExistsError
        If the path exists.
    SystemExit
        With 128 plus the signal number when SIGTERM or SIGINT arrived during the write, after the temporary file is gone;
        also when the write or the link failed, then chained from that error, whose traceback goes to stderr first.

    Notes
    -----
    SIGTERM and SIGINT are only noted (`deferred_signals`) from before the temporary file exists until it is removed
    again, so a cancellation or an interrupt never strands it; a noted signal ends the process right after. Call it from
    the main thread only.

    """
    _publish(path, text, os.link)  # fails if the path exists, unlike a rename


def write_new_bytes(path: Path, data: bytes) -> None:
    """Publish the bytes atomically under a path that does not exist yet.

    Parameters
    ----------
    path : Path
        New file; its folder must exist.
    data : bytes
        Content, written as given.

    Raises
    ------
    FileExistsError
        If the path exists.
    SystemExit
        As for `write_new_text`.

    Notes
    -----
    The signal handling is that of `write_new_text`; call it from the main thread only.

    """
    _publish(path, data, os.link)


def replace_text(path: Path, text: str, *, temporary: str | None = None) -> None:
    """Publish the text atomically under a path that may exist; an existing file is replaced.

    Parameters
    ----------
    path : Path
        New or existing file; its folder must exist.
    text : str
        Content, written as UTF-8.
    temporary : str | None
        Name of the temporary file in the path's folder, created exclusively, so a caller that names it can find and
        remove what a killed process left there; None draws a fresh random name.

    Raises
    ------
    FileExistsError
        If a file or symbolic link of the temporary name exists; it stays untouched.
    SystemExit
        With 128 plus the signal number when SIGTERM or SIGINT arrived during the write, after the temporary file is gone;
        also when the write or the rename failed, then chained from that error, whose traceback goes to stderr first.

    Notes
    -----
    The signal handling is that of `write_new_text`. When the write fails, the previous content of the path stays.
    The new file has the permissions of a temporary file (owner only), not those of the file it replaces.

    """
    _publish(path, text, os.replace, temporary)
