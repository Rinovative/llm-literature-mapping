"""Creation of a new, empty literature project folder: the one template every project fills.

Responsibilities:
  - Write `records/project.yaml` (`schema_version` 2, the folder name as `name`, the title and language, all three
    outputs, search allowed, the edge type weights `EDGE_TYPE_WEIGHTS`, every other field at its schema default), the
    seven taxonomy files of `project_store.Taxonomy` as empty lists (the vocabularies `areas` and `methods` stay absent),
    the empty folders the commands write into (`common.paths.WRITE_FOLDERS`, `inbox/` and `outputs/`) and the empty
    candidate ledger (`records/candidates/exclusions.yaml` holding `[]`, which the ledger's load requires)
  - Check that the staged folder loads (`project_store.load_project`) and publish it whole

Design principles:
  - All or nothing: the project is staged in a private folder beside the target, then published by claiming the
    target with `mkdir` and one rename onto that claimed empty folder, so an entry that appears there meanwhile, an
    empty folder included, refuses; on any failure the staging folder is removed and the claim released
  - The new folder's parent must exist, lie outside every project (`common.locks.require_outside`) and on a local file
    system (`common.locks.require_local`, the check every writer of the project makes), else nothing is created

This module does NOT:
  - Fill the taxonomy, tiers or matrix, import PDFs or search (the agent and the other commands do)

"""

import contextlib
import dataclasses
import shutil
import tempfile
from pathlib import Path
from types import MappingProxyType

from llm_literature_mapping import common

from . import project_candidates as candidates
from . import project_schema as schema
from . import project_store as store

# The default edge-type weights of a new project (REFERENCE.md section 4); every edge type the schema knows.
EDGE_TYPE_WEIGHTS = MappingProxyType(
    {"cites": 1.0, "compares": 2.0, "uses": 2.0, "extends": 3.0, "hierarchy": 3.0, "block": 2.0, "describes": 2.0, "refers": 1.0}
)
_FOLDERS = (*common.paths.WRITE_FOLDERS, common.paths.INBOX, common.paths.OUTPUTS)


def _stage(staging: Path, name: str, title: str, language: schema.Language) -> None:
    """Write the empty project into the staging folder."""
    settings = schema.ProjectSettings.model_validate(
        {
            "schema_version": 2,
            "name": name,
            "title": title,
            "language": language,
            "outputs": ["html", "xlsx", "pptx"],
            "search_allowed": True,
            "edge_type_weights": dict(EDGE_TYPE_WEIGHTS),
        }
    )
    for folder in _FOLDERS:
        (staging / folder).mkdir(parents=True)  # `records/` is made with its first folder
    store.write_record(staging / common.paths.PROJECT_FILE, settings)
    for field in dataclasses.fields(store.Taxonomy):
        if field.name not in store.VOCABULARIES:
            store.write_record(staging / common.paths.TAXONOMY / f"{field.name}.yaml", [])
    store.write_record(staging / common.paths.CANDIDATES / candidates.EXCLUSIONS, [])
    store.load_project(staging)  # the template loads, or nothing is published


def init_project(folder: Path, title: str, language: schema.Language) -> None:
    """Create the new project folder with the empty template (module responsibilities).

    Raises
    ------
    FileExistsError
        If an entry exists at the folder (a symbolic link included), before anything is written, or appears before the
        publication.
    FileNotFoundError
        If the folder's parent does not exist.
    common.locks.LockError
        If the parent lies inside a project folder or on no local file system (`common.locks.require_local`); before
        anything is written.
    ValueError
        If the title or the folder name gives no valid `project.yaml`.

    """
    if folder.exists(follow_symlinks=False):
        msg = f"{folder} exists; a project is created only as a new folder"
        raise FileExistsError(msg)
    parent = folder.parent.resolve()
    if not parent.is_dir():
        msg = f"{folder.parent} is no existing folder; create it first"
        raise FileNotFoundError(msg)
    common.locks.require_outside(parent)
    common.locks.require_local(parent)  # every writer of the project refuses a folder there, so the project is not created
    target = parent / folder.name
    staging = Path(tempfile.mkdtemp(prefix=f".{folder.name}.init-", dir=parent))
    try:
        _stage(staging, folder.name, title, language)
        common.files.sync_tree(staging)
        try:
            target.mkdir()  # claims the name; any entry that appeared meanwhile refuses
        except FileExistsError as error:
            msg = f"{folder} appeared while the project was staged; nothing was published"
            raise FileExistsError(msg) from error
        try:
            staging.rename(target)  # replaces only the empty folder claimed above
        except BaseException:
            with contextlib.suppress(OSError):
                target.rmdir()
            raise
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    common.files.sync_path(parent)
