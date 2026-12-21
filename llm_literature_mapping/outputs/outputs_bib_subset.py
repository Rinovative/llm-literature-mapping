"""Subset of a built `.bib`: the entries a paper cites, written as a new dated file into the project's `outputs/`.

Responsibilities:
  - Read the cited keys of a `.aux`, a `.tex` or a key list (`outputs_citations.read_keys`) and select their blocks from
    a `.bib` a build wrote (`outputs_bib.select`)
  - Publish the subset as `outputs/<full-stem>-<input-stem>-cited_<YYYY-MM-DD_HHMM>.bib` under the project lock through
    the project's write slot, and return its path with the cited keys the full `.bib` lacks

Design principles:
  - Everything that can refuse (a wildcard, an unreadable include, a `.bib` this tool did not write) refuses before the
    lock is taken; the name is checked like a build's (`outputs_build.new_target`), so an existing file refuses and
    nothing is replaced
  - The selected blocks are copied verbatim, so the subset is the paper's snapshot of the build it names; the known
    keys are written also when some are unknown

This module does NOT:
  - Render an entry, look anything up, load the project's records or choose the time (the caller passes it)

"""

import datetime as dt
import os
from pathlib import Path

from llm_literature_mapping import common

from . import outputs_bib as bib
from . import outputs_build as build
from . import outputs_citations as citations


def write_subset(project: Path, full: Path, cited: Path, *, now: dt.datetime) -> tuple[Path, tuple[str, ...]]:
    """Write the entries of `full` that `cited` names as a new `.bib` into the project's `outputs/`.

    Parameters
    ----------
    project : Path
        Project folder on a local file system; its real path is locked and written into.
    full : Path
        A `.bib` a build of this tool wrote.
    cited : Path
        The paper's `.aux` or `.tex`, or a list of keys (any other suffix).
    now : datetime.datetime
        The time that names the file.

    Returns
    -------
    tuple[Path, tuple[str, ...]]
        The written file and the cited keys `full` does not hold, once each in order of first citation.

    Raises
    ------
    ValueError
        If `cited` uses a wildcard or `full` is no `.bib` this tool wrote.
    OSError
        If a file cannot be read; `FileExistsError` if the subset's name exists.
    common.locks.LockError
        If another writer holds the project lock, the project lies on no local file system, or the folder is no project.

    """
    selected, unknown = bib.select(full.read_bytes(), citations.read_keys(cited))
    folder = Path(os.path.realpath(project))
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, build.HELD):
        path = build.new_target(folder, common.paths.OUTPUTS, f"{full.stem}-{cited.stem}-cited_{now.strftime(build.STAMP)}.bib")
        common.files.write_new_bytes(path, selected, temporary=folder / common.paths.SLOT)
    return path, unknown
