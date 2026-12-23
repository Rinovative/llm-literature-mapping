"""Subset of a built `.bib`: the entries a paper cites, written into the project's `outputs/`.

Responsibilities:
  - Read the cited keys of a `.aux`, a `.tex` or a key list (`outputs_citations.read_keys`) and select their blocks from
    a `.bib` a build wrote (`outputs_bib.select`)
  - Publish the subset as `outputs/<full-stem>-<input-stem>-cited.bib` under the project lock like an output of a build
    (`outputs_build.publish`), and return its path with the cited keys the full `.bib` lacks

Design principles:
  - Everything that can refuse for the input (a wildcard, an unreadable include, a `.bib` this tool did not write)
    refuses before the lock is taken
  - An earlier subset of the name is replaced; one changed by hand since is kept under another name, by the build state
  - The selected blocks are copied verbatim, so the subset is the paper's snapshot of the build it names; the known
    keys are written also when some are unknown

This module does NOT:
  - Render an entry, look anything up, load the project's records or choose the time (the caller passes it)

"""

import datetime as dt
import os
from pathlib import Path

from literature_evidence_map import common

from . import outputs_bib as bib
from . import outputs_build as build
from . import outputs_citations as citations


def write_subset(project: Path, full: Path, cited: Path, *, now: dt.datetime) -> tuple[Path, tuple[str, ...], Path | None]:
    """Write the entries of `full` that `cited` names as a `.bib` into the project's `outputs/`, in place of an earlier one of its name.

    Parameters
    ----------
    project : Path
        Project folder on a local file system; its real path is locked and written into.
    full : Path
        A `.bib` a build of this tool wrote.
    cited : Path
        The paper's `.aux` or `.tex`, or a list of keys (any other suffix).
    now : datetime.datetime
        The time that names a kept file.

    Returns
    -------
    tuple[Path, tuple[str, ...], Path | None]
        The written file, the cited keys `full` does not hold, once each in order of first citation, and where an earlier
        subset changed by hand is kept (None without one).

    Raises
    ------
    ValueError
        If `cited` uses a wildcard, `full` is no `.bib` this tool wrote, or the subset's path holds no regular file.
    OSError
        If a file cannot be read.
    common.locks.LockError
        If another writer holds the project lock, the project lies on no local file system, or the folder is no project.

    """
    selected, unknown = bib.select(full.read_bytes(), citations.read_keys(cited))
    folder = Path(os.path.realpath(project))
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, build.HELD):
        path = build.own_target(folder, common.paths.OUTPUTS, f"{full.stem}-{cited.stem}-cited.bib")
        kept = build.publish(folder, build.read_state(folder), path, selected, now)
    return path, unknown, kept
