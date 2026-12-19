"""Installation of a project's classification vocabularies: the approved area and method lists, under the project lock.

Responsibilities:
  - Read a vocabulary file (`VocabularyFile`: the approved `areas` and `methods`, each entry a name and when to choose
    it) and install it as the project's `taxonomy/areas.yaml` and `taxonomy/methods.yaml` (`install`)
  - Merge it with the installed entries (`merged`): the approved ones current in their order, then every installed one
    the approved list no longer names, kept as retired, so the value a work stores stays valid

Design principles:
  - Fail closed: under the project lock of every writer of the records (`common.locks.hold_project`), on a project that
    loads; the merged taxonomy passes the store's cross-file checks before a file is written, and the project must load
    after; a repeated approved name refuses, and a `taxonomy/` that is a symbolic link (which may lead into another
    project) refuses before anything is removed or written
  - One maintained path: a vocabulary reaches a project only through this installer or a review apply that adds an
    entry its worker and checker agreed on (`review_apply`), never by editing project files
  - Idempotent: installing the same file again writes the same bytes, so an install a crash cut between its two files
    completes when run again

This module does NOT:
  - Judge or rewrite stored classification values, or decide the approved lists (the owner does)

Notes:
  Each file is replaced atomically through the temporary file `taxonomy/.<name>.yaml.installing` (`TEMPORARY`,
  `common.files.replace_text` with its name), which a hard kill can leave and which the store refuses as a stray
  file; the next installation removes it under the project lock before it loads the project, so it completes.

"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from llm_literature_mapping import common

from . import project_schema as schema
from . import project_store as store

_HELD = "another review apply or recover, identification, import or vocabulary installation runs on the project"
TEMPORARY = ".{}.yaml.installing"  # the temporary file of a vocabulary's replacement in `taxonomy/`, by vocabulary name


class _Approved(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    name: schema.NonBlank
    description: schema.NonBlank


class VocabularyFile(BaseModel):
    """Content of an approved vocabulary file: the area and method entries in their order, either list empty for none."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    areas: list[_Approved]
    methods: list[_Approved]


@dataclass(frozen=True, slots=True)
class Installed:
    """What an installation left: the current and the retired entry names by vocabulary."""

    current: dict[str, list[str]]
    retired: dict[str, list[str]]


def merged(installed: Sequence[schema.VocabularyEntry], approved: Sequence[_Approved]) -> list[schema.VocabularyEntry]:
    """Return the approved entries as current in their order, then every installed entry they do not name as retired."""
    names = {entry.name for entry in approved}
    current = [schema.VocabularyEntry(name=entry.name, description=entry.description) for entry in approved]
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
        If the file is no `VocabularyFile`, the project's `taxonomy/` is a symbolic link (checked under the lock before
        anything is removed or written), the project does not load, or the merged taxonomy is refused (a repeated
        name); nothing is written then.
    common.locks.LockError
        If another writer holds the project lock or a review apply awaits its recovery.

    """
    approved = VocabularyFile.model_validate(store.read_yaml(vocabulary))
    common.locks.require_local(folder)
    with common.locks.hold_project(folder, _HELD):
        if (folder / "taxonomy").is_symlink():  # a direct child that is no link lies inside the project the lock holds
            msg = f"{folder / 'taxonomy'} is a symbolic link; the installer writes only inside the locked project; nothing was written"
            raise ValueError(msg)
        for name in store.VOCABULARIES:  # what a killed installation left, which no other writer creates (module notes)
            (folder / "taxonomy" / TEMPORARY.format(name)).unlink(missing_ok=True)
        loaded = store.load_project(folder)
        lists = {name: merged(getattr(loaded.taxonomy, name), getattr(approved, name)) for name in store.VOCABULARIES}
        taxonomy = replace(loaded.taxonomy, areas=tuple(lists["areas"]), methods=tuple(lists["methods"]))
        store.validate_records(loaded.settings, taxonomy, loaded.works, loaded.resources)
        for name, entries in lists.items():
            common.files.replace_text(folder / "taxonomy" / f"{name}.yaml", store.dump_record(entries), temporary=TEMPORARY.format(name))
        store.load_project(folder)
    return Installed(
        current={name: [entry.name for entry in entries if not entry.retired] for name, entries in lists.items()},
        retired={name: [entry.name for entry in entries if entry.retired] for name, entries in lists.items()},
    )
