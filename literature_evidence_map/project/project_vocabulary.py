"""Installation of a project's classification vocabularies: the approved area and method lists, under the project lock.

Responsibilities:
  - Read a vocabulary file (`VocabularyFile`: the approved `areas` and `methods`, each entry a name and when to choose
    it, a method's optionally with its family, a code of the project's `method_families.yaml`)
    and install it as the project's `records/taxonomy/areas.yaml` and `records/taxonomy/methods.yaml` (`install`)
  - Merge it with the installed entries (`merged`): the approved ones current in their order, then every installed one
    the approved list no longer names, kept as retired, so the value a work stores stays valid

Design principles:
  - Fail closed: under the project lock of every writer of the records (`common.locks.hold_project`), on a project that
    loads; the merged taxonomy passes the store's cross-file checks before a file is written, and the project must load
    after; a repeated approved name refuses, and a `taxonomy/` that is a symbolic link (which may lead into another
    project) refuses the load (`project_store.linked_folders`) before anything is written
  - One maintained path: a vocabulary reaches a project only through this installer, never by editing project files
  - Idempotent: installing the same file again writes the same bytes, so an install a crash cut between its two files
    completes when run again

This module does NOT:
  - Judge or rewrite stored classification values, or decide the approved lists (the owner does)

Notes:
  Each file is replaced atomically through the project's slot (`common.paths.SLOT`), which a hard kill can leave and
  which the next holder of the project lock removes before it loads the project, so a rerun completes.

"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from literature_evidence_map import common

from . import project_schema as schema
from . import project_store as store

_HELD = "another writer runs on the project"


class _Approved(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    name: schema.NonBlank
    description: schema.NonBlank


class _ApprovedMethod(_Approved):
    family: str | None = None


class VocabularyFile(BaseModel):
    """Content of an approved vocabulary file: the area and method entries in their order, either list empty for none."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    areas: list[_Approved]
    methods: list[_ApprovedMethod]


@dataclass(frozen=True, slots=True)
class Installed:
    """What an installation left: the current and the retired entry names by vocabulary."""

    current: dict[str, list[str]]
    retired: dict[str, list[str]]


def merged[E: schema.VocabularyEntry](model: type[E], installed: Sequence[E], approved: Sequence[_Approved]) -> list[E]:
    """Return the approved entries as current in their order, then every installed entry they do not name as retired."""
    names = {entry.name for entry in approved}
    current = [model.model_validate(entry.model_dump()) for entry in approved]
    return current + [entry.model_copy(update={"retired": True}) for entry in installed if entry.name not in names]


def install(folder: Path, vocabulary: Path) -> Installed:
    """Install an approved vocabulary file into a project folder.

    Parameters
    ----------
    folder : Path
        The project folder, on a local file system.
    vocabulary : Path
        A YAML file of `VocabularyFile`.

    Returns
    -------
    Installed
        The current and retired names of `areas` and `methods`.

    Raises
    ------
    ValueError
        If the file is no `VocabularyFile`, the project does not load (its `taxonomy/` a symbolic link included,
        `project_store.linked_folders`), or the merged taxonomy is refused (a repeated name, an unknown family); nothing is written then.
    common.locks.LockError
        If another writer holds the project lock.

    """
    approved = VocabularyFile.model_validate(store.read_yaml(vocabulary))
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, _HELD):
        loaded = store.load_project(folder)  # refuses a `taxonomy/` that is a symbolic link, which may lead into another project
        areas = merged(schema.VocabularyEntry, loaded.taxonomy.areas, approved.areas)
        methods = merged(schema.MethodEntry, loaded.taxonomy.methods, approved.methods)
        lists: dict[str, Sequence[schema.VocabularyEntry]] = {"areas": areas, "methods": methods}
        taxonomy = replace(loaded.taxonomy, areas=tuple(areas), methods=tuple(methods))
        store.validate_records(loaded.settings, taxonomy, loaded.works, loaded.resources)
        for name, entries in lists.items():
            store.write_record(folder / common.paths.TAXONOMY / f"{name}.yaml", entries, temporary=folder / common.paths.SLOT)
        store.load_project(folder)
    return Installed(
        current={name: [entry.name for entry in entries if not entry.retired] for name, entries in lists.items()},
        retired={name: [entry.name for entry in entries if entry.retired] for name, entries in lists.items()},
    )
