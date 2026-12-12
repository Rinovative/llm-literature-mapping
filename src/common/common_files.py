"""Atomic publication of a text or binary file, under a new path or in place of an existing file.

Responsibilities:
  - Write a text (UTF-8) or bytes through a temporary file in the target folder and publish it in one step: `write_new_text`
    and `write_new_bytes` link it to a path that does not exist yet, `replace_text` renames a text over a path that may exist

Design principles:
  - `write_new_text` and `write_new_bytes` never overwrite: the hard link fails when the path exists, unlike a rename
  - A reader sees the old or the new content of the path, never a partial text
  - Leaves no temporary file behind: SIGTERM (a Slurm cancellation or time limit) is deferred while one exists, and a
    deferred SIGTERM ends the process after the cleanup also when the write or the publication failed

This module does NOT:
  - Create folders, choose paths or keep a backup of the replaced file
"""

import os
import signal
import tempfile
from collections.abc import Callable
from pathlib import Path


def _publish(path: Path, data: str | bytes, publish: Callable[[str, Path], object]) -> None:
    """Write the text (as UTF-8) or bytes to a temporary file next to the path and publish it with the given step (a link or a rename)."""
    noted: list[int] = []
    previous = signal.signal(signal.SIGTERM, lambda signum, _frame: noted.append(signum))
    try:
        handle = tempfile.NamedTemporaryFile("wb", dir=path.parent, suffix=".tmp", delete=False)  # noqa: SIM115 - closed below, before the publication
        try:
            with handle:
                handle.write(data.encode("utf-8") if isinstance(data, str) else data)
            publish(handle.name, path)
        finally:
            Path(handle.name).unlink(missing_ok=True)  # a rename already moved it
    except Exception as error:
        if noted:  # the deferred SIGTERM still ends the process, with the failure as its cause
            raise SystemExit(128 + noted[0]) from error
        raise
    finally:
        signal.signal(signal.SIGTERM, previous)
    if noted:
        raise SystemExit(128 + noted[0])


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
        With 128 plus the signal number when SIGTERM arrived during the write, after the temporary file is gone; also when the
        write or the link failed, then chained from that error.

    Notes
    -----
    SIGTERM is only noted from before the temporary file exists until it is removed again, so a cancellation never
    strands it; a noted signal ends the process right after. A handler, not a signal mask, because library threads
    (numpy) would otherwise receive the process-directed signal. Call it from the main thread only.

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


def replace_text(path: Path, text: str) -> None:
    """Publish the text atomically under a path that may exist; an existing file is replaced.

    Parameters
    ----------
    path : Path
        New or existing file; its folder must exist.
    text : str
        Content, written as UTF-8.

    Raises
    ------
    SystemExit
        With 128 plus the signal number when SIGTERM arrived during the write, after the temporary file is gone; also when the
        write or the rename failed, then chained from that error.

    Notes
    -----
    The signal handling is that of `write_new_text`. When the write fails, the previous content of the path stays.
    The new file has the permissions of a temporary file (owner only), not those of the file it replaces.

    """
    _publish(path, text, os.replace)
