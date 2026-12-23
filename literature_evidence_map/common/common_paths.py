"""Names of the entries of a literature project folder: the one place that spells them (REFERENCE.md section 2).

Responsibilities:
  - Name the entries the user works with (`OUTPUTS`, `PDFS`, `INBOX` with `ZOTERO`) and `RECORDS`, the one folder that holds everything the
    tool and the agent keep: the settings `PROJECT_FILE`, `TAXONOMY`, `WORKS`, `RESOURCES`, `CANDIDATES`,
    `EXCLUSIONS_FILE`, `FETCHED`, `REPORTS`, `BUILD_STATE`, the optional `ARCHITECTURE_FILE` with `ARCHITECTURE`, the project's lock
    file `LOCK` and write slot `SLOT`, and the `WRITE_FOLDERS` the commands write into
  - Refuse a folder that is no project folder of this version (`require_records`: the layout of version 0.1.0, a
    `RECORDS` that is a symbolic link, no `PROJECT_FILE`), which every reader and writer of a project calls before it
    locks or reads anything

Design principles:
  - Every name is a path relative to the project folder, so a message names the path the user finds; no other module spells
    a project path literally
  - A folder is a project folder iff `PROJECT_FILE` is a file; a reader or writer takes it only with a real `RECORDS`
    folder, so the project's `LOCK` and `SLOT` lie in the folder itself; the 0.1.0 layout (a `project.yaml` directly in
    the folder and no `records/`) is refused with one message, never read or converted

This module does NOT:
  - Create, read, lock or move any file or folder
"""

import os
from pathlib import Path

OUTPUTS = Path("outputs")  # built outputs and `.bib` cuts, beside `PDFS`, so the deck's links `../pdfs/<name>` reach the PDFs
PDFS = Path("pdfs")  # the filed PDFs, named by work key, in the folders of their topic clusters (`project.pdfs`)
INBOX = Path("inbox")  # the PDFs the user adds
ZOTERO = INBOX / "zotero"  # the PDFs `collect` takes from the user's Zotero library
RECORDS = Path("records")  # everything the tool and the agent keep
PROJECT_FILE = RECORDS / "project.yaml"  # the file that makes a folder a project folder
TAXONOMY = RECORDS / "taxonomy"
WORKS = RECORDS / "works"
RESOURCES = RECORDS / "resources"
CANDIDATES = RECORDS / "candidates"  # the candidate ledger, a file per search run
EXCLUSIONS_FILE = RECORDS / "exclusions.yaml"  # the candidates, works and resources left out, with the reasons
READING = RECORDS / "reading"  # the page texts and the reading order for reading agents, replaced by every `texts` call
FETCHED = RECORDS / "fetched"  # the fetched PDFs and their receipts
REPORTS = RECORDS / "reports"
BUILD_STATE = RECORDS / "build_state.json"  # what the next build compares: the checksums of the written outputs and of the works' records
ARCHITECTURE_FILE = RECORDS / "architecture.json"  # optional
ARCHITECTURE = RECORDS / "architecture"  # optional: the lane diagram and the figures
LOCK = RECORDS / ".lock"  # the project lock: every writer holds it through `common.locks.hold_project`
SLOT = RECORDS / ".write.tmp"  # the temporary file of every live write into the project
# the folders the writers write into: real folders, never a link
WRITE_FOLDERS = (WORKS, RESOURCES, TAXONOMY, PDFS, REPORTS, FETCHED, CANDIDATES, READING)


def require_records(folder: Path) -> None:
    """Refuse a folder that is no project folder of this version, so no lock file is created and no slot cleared in it.

    The checks run in this order: the layout of version 0.1.0 (a `project.yaml` directly in the folder, no `RECORDS`
    entry), a `RECORDS` that is a symbolic link, and a `PROJECT_FILE` that is no file. A symbolic link at `PROJECT_FILE`
    counts as the file it leads to, as for `common_locks.enclosing_project`.

    Raises
    ------
    ValueError
        If the folder has the layout of version 0.1.0, with the one self-contained message that names the layout and says
        what to do (what moves into `RECORDS`, which old lock files are deleted); or if `RECORDS` is a symbolic link, which
        would put the project's `LOCK` and `SLOT` into its target.
    FileNotFoundError
        If `PROJECT_FILE` is no file (missing, `RECORDS` missing or without it), so the folder is no project folder.

    """
    if (folder / PROJECT_FILE.name).is_file() and not os.path.lexists(folder / RECORDS):
        msg = (
            f"{folder} has the layout of version 0.1.0 ({PROJECT_FILE.name} directly in the folder); "
            f"this version needs {RECORDS}/: with no command running on it, delete the old lock files .review.lock and .project-write.file.tmp, "
            f"then move every entry except {OUTPUTS}/, {PDFS}/ and {INBOX}/ into {RECORDS}/"
        )
        raise ValueError(msg)
    if (folder / RECORDS).is_symlink():
        msg = f"{folder}: {RECORDS}/ is a symbolic link; a writer writes only into real folders"
        raise ValueError(msg)
    if not (folder / PROJECT_FILE).is_file():
        msg = f"{folder} is not a project folder: {PROJECT_FILE} is missing (init creates a project)"
        raise FileNotFoundError(msg)
