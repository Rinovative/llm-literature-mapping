"""Copy of a project folder whose work keys and PDF names are derived again from the current work data (plan decision D6).

Responsibilities:
  - Derive every work's key and PDF name in one `project_keys.assign_names` call from its year, citation label and title,
    the works whose key equals their unsuffixed key first (so a changed work never takes such a key) and then the others,
    each group in the sorted order of the current keys: collision suffixes are deterministic and every PDF name is chosen
    with all keys reserved
  - Rewrite every reference to a work key, a PDF name or an implementation id of the form `<key>-i<n>` in settings,
    taxonomy, works and resources (of their audit only the path selectors), copy the declared PDFs under their new names
    and write `reports/rekey.tsv`
  - Publish the copy under a new path only after `load_project` accepted it, and return the mapping and change counts

Design principles:
  - The source is only read: it must load with `load_project`, no record may hold checks (a check's digest binds the old
    keys, so a re-key runs before the review), no two works may declare the same PDF name, and every entry of its
    `pdfs/` must be a PDF a work declares
  - The target is resolved before anything is written and every write uses the resolved path, so `..` never reaches the source
  - Fail closed and atomic: the copy is built in a sibling `<target>.partial-<random>`, removed again on any failure, and
    published by one rename onto the target, which must not exist before the build nor right before the rename
  - A PDF is hashed after its copy; a record that names a sha256 must match it
  - References are rewritten on the JSON dumps of the records and validated again by the schema; an unchanged key maps to
    itself, while the references in its records and its PDF name are still derived again
  - The audit is history: an entry is copied as it is, but for the implementation-id selectors of its path, which follow
    the renamed implementation; its readings (value, field and source) and `previous` keep the old names

This module does NOT:
  - Change `legacy_id` of a work, an implementation id of another form, or anything in the source folder
  - Copy reports, outputs or caches of the source, or decide when a project is re-keyed

Notes:
  Rewritten references:
    `Work.key` and its file name; `metadata.pdf.name`; `relations[].target` except for `uses_block`;
    `relations[].legacy.from_implementation` and `.to_implementation`; `implementations[].legacy_id`; the `ref` of every
    `SourceRef` field with artifact pdf outside the audit (the quote locators of the extraction, the sources of
    alternatives); `alternatives[].field` and `audit[].field` selectors `[<id>]`;
    `exclusions` of `project.yaml`; `hierarchy[].evidence` of `taxonomy/building_blocks.yaml`; `described_by.work` and
    `work_links[].work` of a resource.
  Alternative values:
    A string of `alternatives[].value` is renamed only at a reference position. Its position is the alternative's field
    path without selectors, continued by the key of each nested dict entry (a list item keeps its list's position); its
    siblings are the other entries of that dict, or for the whole value the fields of the record node that holds it. The
    reference positions are the schema fields that hold a name: a work key at `relations.target` (unless a sibling `role`
    is `uses_block`), `described_by.work` and `work_links.work`; an implementation id at `implementations.legacy_id`
    and `relations.legacy.from_implementation` and `.to_implementation`; a PDF name at `metadata.pdf.name`, and at the
    `ref` of a `SourceRef` by the schema (the type at the position, followed through fields, mapping values and list
    items from the record's model) whose sibling `artifact` is `pdf`. Every other string, a field of the record itself (its
    own `legacy_id`), a matrix column, an implementation's `target` link or SourceRef-shaped JSON in a text field
    included, stays as it is, even when it equals an old name.
  `reports/rekey.tsv`: header `old_key new_key old_pdf_name new_pdf_name`, one row per work sorted by old key, empty PDF
  names for a work without a PDF record.

"""

import hashlib
import re
import shutil
import tempfile
import types
import typing
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel

from src import common

from . import project_keys as keys
from . import project_schema as schema
from . import project_store as store

_SELECTOR = re.compile(r"\[([A-Za-z0-9_-]+)\]")  # a list-item selector inside a field path (project_schema)
_IMPLEMENTATION = re.compile(r"^implementations\[([A-Za-z0-9_-]+)\]")  # the selector of a work's implementation list, the only one renamed
# The reference positions of an alternative value (module notes): the schema fields that hold a work key or an implementation id
_KEY_POSITIONS = frozenset({("relations", "target"), ("described_by", "work"), ("work_links", "work")})
_ID_POSITIONS = frozenset(
    {("implementations", "legacy_id"), ("relations", "legacy", "from_implementation"), ("relations", "legacy", "to_implementation")}
)


@dataclass(frozen=True, slots=True)
class RekeyResult:
    """Outcome of `rekey_project`.

    Attributes
    ----------
    keys : Mapping[str, str]
        Old key to new key of every work, sorted by old key.
    changed_keys : int
        Number of works whose key changed.
    changed_pdf_names : int
        Number of works with a PDF record whose PDF name changed.

    """

    keys: Mapping[str, str]
    changed_keys: int
    changed_pdf_names: int


@dataclass(frozen=True, slots=True)
class _Renames:
    """Old to new name of every work key, every recorded PDF name and every implementation id of the form `<key>-i<n>`."""

    keys: Mapping[str, str]
    pdfs: Mapping[str, str]
    ids: Mapping[str, str]

    def id(self, value: str) -> str:
        return self.ids.get(value, value)


def _unwrapped(annotation: object) -> object:
    """Return the annotation without `Annotated`, `None` and list wrappers (a list item keeps its list's position)."""
    while True:
        origin, args = typing.get_origin(annotation), typing.get_args(annotation)
        if origin in (typing.Annotated, list):
            annotation = args[0]
        elif origin in (typing.Union, types.UnionType) and len(kept := [arg for arg in args if arg is not type(None)]) == 1:
            annotation = kept[0]
        else:
            return annotation


def _schema_type(model: type[BaseModel], path: tuple[str, ...]) -> object:
    """Return the schema type at a position of a record (field names, mapping keys), or None where the schema has no such field."""
    node: object = model
    for step in path:
        node = _unwrapped(node)
        if isinstance(node, type) and issubclass(node, BaseModel) and step in node.model_fields:
            node = node.model_fields[step].annotation
        elif typing.get_origin(node) is dict:
            node = typing.get_args(node)[1]
        else:
            return None
    return _unwrapped(node)


def _renamed(value: object, path: tuple[str, ...], siblings: Mapping[str, object], renames: _Renames, model: type[BaseModel]) -> object:
    """Return an alternative's JSON value with its strings at reference positions renamed (module notes), the others kept.

    `path` is the position of the value as field names and dict keys in a record of `model`; `siblings` are the other
    entries of the dict, or the fields of the record node, that hold it.
    """
    if isinstance(value, list):
        return [_renamed(item, path, siblings, renames, model) for item in value]
    if isinstance(value, dict):
        return {name: _renamed(item, (*path, name), value, renames, model) for name, item in value.items()}
    if not isinstance(value, str):
        return value
    if path in _KEY_POSITIONS and not (path == ("relations", "target") and siblings.get("role") == "uses_block"):
        return renames.keys.get(value, value)
    if path in _ID_POSITIONS:
        return renames.id(value)
    pdf_ref = path[-1] == "ref" and _schema_type(model, path[:-1]) is schema.SourceRef and siblings.get("artifact") == "pdf"
    if path == ("metadata", "pdf", "name") or pdf_ref:
        return renames.pdfs.get(value, value)
    return value


def _renamed_path(path: str, renames: _Renames) -> str:
    """Return the path with the id of its leading `implementations[...]` selector renamed; any other selector stays."""
    return _IMPLEMENTATION.sub(lambda match: f"implementations[{renames.id(match[1])}]", path)


def _rename_alternative(record: BaseModel, alternative: dict[str, Any], renames: _Renames) -> None:
    """Rewrite the field path and the value of an alternative's dump (module notes)."""
    parent = alternative["field"].rpartition(".")[0]
    owner = schema.resolve_field(record, parent) if parent else record  # the schema resolved the record's own alternatives
    siblings = dict(owner) if isinstance(owner, BaseModel) else {}
    path = tuple(_SELECTOR.sub("", alternative["field"]).split("."))
    alternative["value"] = _renamed(alternative["value"], path, siblings, renames, type(record))
    alternative["field"] = _renamed_path(alternative["field"], renames)


def _rename_shared(record: BaseModel, data: dict[str, Any], renames: _Renames) -> None:
    """Rewrite the alternatives and audit paths of the dump and the `ref` of every PDF `SourceRef` the record holds outside its audit."""
    for alternative in data["alternatives"]:
        _rename_alternative(record, alternative, renames)
    for entry in data["audit"]:  # history: its readings and `previous` keep the old names (module notes)
        entry["field"] = _renamed_path(entry["field"], renames)
    # Each node of the record beside its dump, without the audit subtree; JSON values hold no model.
    pending: list[tuple[object, Any]] = [(getattr(record, name), data[name]) for name in type(record).model_fields if name != "audit"]
    while pending:
        node, dumped = pending.pop()
        if isinstance(node, schema.SourceRef) and node.artifact == "pdf":
            dumped["ref"] = renames.pdfs.get(node.ref, node.ref)
        elif isinstance(node, BaseModel):
            pending += [(getattr(node, name), dumped[name]) for name in type(node).model_fields]
        elif isinstance(node, list):
            pending += zip(node, dumped, strict=True)
        elif isinstance(node, dict):
            pending += [(value, dumped[key]) for key, value in node.items()]


def _rekeyed_work(work: schema.Work, renames: _Renames) -> schema.Work:
    data = work.model_dump(mode="json")
    data["key"] = renames.keys[work.key]
    if work.metadata.pdf is not None:
        data["metadata"]["pdf"]["name"] = renames.pdfs[work.metadata.pdf.name]
    for implementation in data["implementations"]:
        implementation["legacy_id"] = renames.id(implementation["legacy_id"])
    for relation in data["relations"]:
        if relation["role"] != "uses_block":
            relation["target"] = renames.keys[relation["target"]]
        for side in ("from_implementation", "to_implementation"):
            if relation["legacy"] is not None and relation["legacy"][side] is not None:
                relation["legacy"][side] = renames.id(relation["legacy"][side])
    _rename_shared(work, data, renames)
    return schema.Work.model_validate(data)


def _rekeyed_resource(resource: schema.Resource, renames: _Renames) -> schema.Resource:
    data = resource.model_dump(mode="json")
    if data["described_by"] is not None:
        data["described_by"]["work"] = renames.keys[data["described_by"]["work"]]
    for link in data["work_links"]:
        link["work"] = renames.keys[link["work"]]
    _rename_shared(resource, data, renames)
    return schema.Resource.model_validate(data)


def _pdf_files(source: Path, declared: Mapping[str, str]) -> list[Path]:
    """Return the files of the source's `pdfs/`; refuse an entry that is no PDF a work declares."""
    folder = source / "pdfs"
    entries = sorted(folder.iterdir()) if folder.exists() else []
    undeclared = [path.name for path in entries if path.name not in declared or not path.is_file()]
    if undeclared:
        msg = f"{folder}: entries that no work declares as its PDF: {', '.join(undeclared)}"
        raise ValueError(msg)
    return entries


def _write(partial: Path, project: store.Project, renames: _Renames, pdfs: list[Path]) -> None:
    """Write the re-keyed folder into the empty partial folder and prove it with `load_project`."""
    for name in ("taxonomy", "works", "resources", "reports", "pdfs"):
        (partial / name).mkdir()
    store.write_record(
        partial / "project.yaml", project.settings.model_copy(update={"exclusions": [renames.keys[key] for key in project.settings.exclusions]})
    )
    blocks = tuple(
        block.model_copy(
            update={"hierarchy": [step.model_copy(update={"evidence": list(map(renames.id, step.evidence))}) for step in block.hierarchy]}
        )
        for block in project.taxonomy.building_blocks
    )
    for item in fields(store.Taxonomy):
        records = blocks if item.name == "building_blocks" else getattr(project.taxonomy, item.name)
        store.write_record(partial / "taxonomy" / f"{item.name}.yaml", records)
    for work in project.works.values():
        store.write_record(partial / "works" / f"{renames.keys[work.key]}.yaml", _rekeyed_work(work, renames))
    for key, resource in project.resources.items():
        store.write_record(partial / "resources" / f"{key}.yaml", _rekeyed_resource(resource, renames))
    recorded = {pdf.name: pdf.sha256 for work in project.works.values() if (pdf := work.metadata.pdf) is not None}
    for path in pdfs:
        copy = partial / "pdfs" / renames.pdfs[path.name]
        shutil.copyfile(path, copy)
        with copy.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if recorded[path.name] is not None and digest != recorded[path.name]:
            msg = f"{path}: sha256 {digest} differs from the record's {recorded[path.name]}"
            raise ValueError(msg)
    old_pdfs = {work.key: work.metadata.pdf.name if work.metadata.pdf else "" for work in project.works.values()}
    rows = ["old_key\tnew_key\told_pdf_name\tnew_pdf_name"]
    rows += [f"{old}\t{new}\t{old_pdfs[old]}\t{renames.pdfs.get(old_pdfs[old], '')}" for old, new in renames.keys.items()]
    common.files.write_new_text(partial / "reports" / "rekey.tsv", "\n".join(rows) + "\n")
    store.load_project(partial)


def _publish(partial: Path, target: Path) -> None:
    """Rename the validated partial folder to the target in one step; refuse a target that exists by now."""
    if target.exists(follow_symlinks=False):
        msg = f"{target} appeared during the re-keying; nothing was published"
        raise FileExistsError(msg)
    partial.rename(target)  # rename(2) refuses any entry that appears in between, except an empty folder, which it replaces


def rekey_project(source: Path, target: Path) -> RekeyResult:
    """Write a copy of the project folder whose work keys and PDF names are derived again from the work data.

    Parameters
    ----------
    source : Path
        Project folder; it is only read.
    target : Path
        New project folder outside the source; it is resolved first, only the resolved path is written, and its parent is
        created when missing.

    Returns
    -------
    RekeyResult
        Old key to new key of every work and the counts of changed keys and PDF names.

    Raises
    ------
    FileExistsError
        If the target exists (a dangling symlink included), before anything is written, or appears before the publication.
    ValueError
        If the source does not load, the resolved target lies inside it, two works declare the same PDF name, a citation
        label or year gives no key, an entry of `pdfs/` is no PDF a work declares, a PDF differs from its record's sha256,
        or `load_project` refuses the copy.

    Notes
    -----
    On every failure the partial folder is removed again, so neither the target nor a partial copy remains.

    """
    resolved = target.resolve()  # every write below uses it, so `..` in the target never reaches into the source
    if target.exists(follow_symlinks=False) or resolved.exists(follow_symlinks=False):
        msg = f"{target} exists; the re-keyed copy is written only to a new folder"
        raise FileExistsError(msg)
    if resolved.is_relative_to(source.resolve()):
        msg = f"{target} lies inside the source folder {source}"
        raise ValueError(msg)
    project = store.load_project(source)
    checked = [f"work {record.key}" for record in project.works.values() if record.checks]
    checked += [f"resource {key}" for key, record in project.resources.items() if record.checks]
    if checked:
        msg = f"{source}: {', '.join(checked)} hold checks; a re-key runs before the review, because a check's digest binds the old keys"
        raise ValueError(msg)
    works = list(project.works.values())  # sorted by key
    declared = Counter(work.metadata.pdf.name for work in works if work.metadata.pdf is not None)
    if repeated := sorted(name for name, count in declared.items() if count > 1):
        msg = f"{source}: PDF names declared by more than one work: {', '.join(repeated)}"
        raise ValueError(msg)
    entries = {work.key: (work.metadata.year, keys.parse_citation_label(work.metadata.citation_label), work.metadata.title) for work in works}
    # The works whose key fits their data come first, so no changed work takes it; the stable sort keeps both groups in key order.
    order = sorted(entries, key=lambda old: keys.work_key(*entries[old]) != old)
    names = dict(zip(order, keys.assign_names([entries[old] for old in order], {}), strict=True))
    work_keys = {old: names[old].key for old in entries}  # sorted by old key
    ids = {
        implementation.legacy_id: work_keys[work.key] + match[1]
        for work in works
        for implementation in work.implementations
        if (match := re.fullmatch(rf"{re.escape(work.key)}(-i[0-9]+)", implementation.legacy_id))
    }
    pdf_names = {work.metadata.pdf.name: names[work.key].pdf_name for work in works if work.metadata.pdf is not None}
    renames = _Renames(MappingProxyType(work_keys), MappingProxyType(pdf_names), MappingProxyType(ids))
    pdfs = _pdf_files(source, renames.pdfs)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    partial = Path(tempfile.mkdtemp(prefix=f"{resolved.name}.partial-", dir=resolved.parent))
    try:
        _write(partial, project, renames, pdfs)
        _publish(partial, resolved)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return RekeyResult(
        renames.keys,
        sum(old != new for old, new in work_keys.items()),
        sum(old != new for old, new in pdf_names.items()),
    )
