"""One-time copy of a migrated project folder in which every work gets its final key and PDF name from its stored record (D6).

Responsibilities:
  - Name a work from its record: its year, its title and the families of its bibliography (else the last word of each
    display author name) through `project_keys.citation_authors`, whatever its PDF or checks; a work without year, or
    whose key surname has no transliteration, keeps its key and PDF name as a reservation, with the status `UNRESOLVED`
    and its reason
  - Derive the named works' keys and PDF names in one `project_keys.assign_names` call, next to the reservations, the
    works whose key equals their unsuffixed key first (so a changed work never takes such a key) and then the others,
    each group in the sorted order of the current keys
  - Rewrite every reference to a work key, a PDF name or an implementation id of the form `<key>-i<n>` in settings,
    taxonomy, works and resources (of their audit only the path selectors), copy the declared PDFs under their new names,
    write `reports/rekey.tsv` and `reports/rekey.md`, and carry `reports/legacy_unmapped.json` and `reports/pdf_sources.tsv`
    (its key and PDF name columns renamed)
  - Publish the copy under a new path only after `load_project` accepted it, and return the mapping, the change counts
    and the retained works

Design principles:
  - The source is only read and is the quiescent migration snapshot: it must load with
    `load_project`, hold no check beside the four bibliographic ones of a work (a statement check's digest binds old
    names) and no re-key report (the once-only guard), no two works may hold the same key or PDF name without regard to
    case, no retained work may declare the bare `<key>.pdf` of another retained work without PDF (the name
    `assign_names` keeps for it), every entry of its `pdfs/` must be a file a work declares as its PDF, and every row of
    its PDF source list must name a work with an empty PDF name or the one that work declares
  - The target is resolved before anything is written and every write uses the resolved path, so `..` never reaches the
    source; its resolved parent lies outside every project, the source included (`common.locks.require_outside`),
    checked before the partial tree or any lock file is created
  - One state of the source: its project lock (`common.locks.hold_project`, on a local file system) is held from the
    load through the publication, so no writer changes it meanwhile
  - Fail closed and atomic: the copy is built in a sibling `<target>.partial-<random>`, removed again on any failure, and
    published by claiming the target with `mkdir` and one rename onto that claimed empty folder, so an entry that
    appears there before the publication, an empty folder included, refuses; a crash between the claim and the rename
    leaves the empty target, which the next re-key refuses; durable on return: every file and folder of the copy is
    fsynced before the claim, the target's parent with each folder above it up to the mount after the rename
  - A PDF whose bytes differ from its record's sha256 refuses the re-key, hashed during the copy
  - References are rewritten on the JSON dumps of the records and validated again by the schema; an unchanged key maps to
    itself, while the references in its records and its PDF name are still derived again
  - Checks are copied verbatim: the bibliographic digest excludes its locators' sources, so the renamed PDF keeps them
  - The audit is history: an entry is copied as it is, but for the implementation-id selectors of its path, which follow
    the renamed implementation; its readings (value, field and source) and `previous` keep the old names

This module does NOT:
  - Change `legacy_id` of a work, an implementation id of another form, or anything in the source folder (beyond its
    permanent lock file and what a killed writer left at its write slot, which `common.locks.hold_project` clears)
  - Copy other reports, outputs or caches of the source, or decide when a project is re-keyed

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
  `reports/rekey.tsv`: header `old_key new_key old_pdf_name new_pdf_name`, one row per work sorted by old key (a retained
  work maps to itself), empty PDF names for a work without a PDF record. `reports/rekey.md`: the counts and a table of
  the retained works with status and reason.

"""

import contextlib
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

from llm_literature_mapping import common

from . import project_keys as keys
from . import project_schema as schema
from . import project_store as store

UNRESOLVED = "checked, naming unresolved"  # a retained work without year or whose key surname has no transliteration
_REPORTS = (Path("reports") / "rekey.tsv", Path("reports") / "rekey.md")
_HELD = "another writer of the source project runs"
_SIDECAR = Path("reports") / "legacy_unmapped.json"  # the legacy graph's sidecar, keyed by the preserved legacy ids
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
    retained : Mapping[str, tuple[str, str]]
        Key to status (`UNRESOLVED`) and reason of every work that kept its key and PDF name, sorted by key.

    """

    keys: Mapping[str, str]
    changed_keys: int
    changed_pdf_names: int
    retained: Mapping[str, tuple[str, str]]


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
            pending += [(getattr(node, name), dumped[name]) for name in type(node).model_fields if name in dumped]  # a None left out stays out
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
        msg = f"{folder}: entries that are no PDF file a work declares: {', '.join(undeclared)}"
        raise ValueError(msg)
    return entries


def _write(partial: Path, project: store.Project, renames: _Renames, pdfs: list[Path]) -> None:
    """Write the re-keyed records, the renamed PDF copies and `reports/rekey.tsv` into the empty partial folder."""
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
        store.copy_pdf(path, partial / "pdfs" / renames.pdfs[path.name], recorded[path.name])
    old_pdfs = {work.key: work.metadata.pdf.name if work.metadata.pdf else "" for work in project.works.values()}
    rows = ["old_key\tnew_key\told_pdf_name\tnew_pdf_name"]
    rows += [f"{old}\t{new}\t{old_pdfs[old]}\t{renames.pdfs.get(old_pdfs[old], '')}" for old, new in renames.keys.items()]
    common.files.write_new_text(partial / _REPORTS[0], "\n".join(rows) + "\n")


def _carry(source: Path, partial: Path, project: store.Project, renames: _Renames) -> None:
    """Copy the legacy sidecar and the PDF source list of the source, the list with its key and PDF name columns renamed.

    A row must name a work and an empty PDF name or the one that work declares; rows end only with the line break that
    `project_store.pdf_sources_row` writes, so a value may hold another line separator such as U+2028.
    """
    if (source / _SIDECAR).exists():
        shutil.copyfile(source / _SIDECAR, partial / _SIDECAR)
    listed = source / store.PDF_SOURCES
    text = listed.read_text(encoding="utf-8") if listed.exists() else ""
    if not text:
        return
    header, *lines = text.removesuffix("\n").split("\n")
    if tuple(header.split("\t")) != store.PDF_SOURCES_HEADER:
        msg = f"{listed}: the header is not {store.PDF_SOURCES_HEADER}"
        raise ValueError(msg)
    rows = [store.PDF_SOURCES_HEADER]
    for line in lines:
        values = line.split("\t")
        work = project.works.get(values[0]) if len(values) == len(store.PDF_SOURCES_HEADER) else None
        if work is None or values[1] not in ("", work.metadata.pdf.name if work.metadata.pdf else ""):  # the pair, before its renaming
            msg = f"{listed}: the row {line!r} names no work key with an empty PDF name or the one that work declares"
            raise ValueError(msg)
        rows.append((renames.keys[values[0]], renames.pdfs.get(values[1], ""), *values[2:]))
    common.files.write_new_text(partial / store.PDF_SOURCES, "".join(map(store.pdf_sources_row, rows)))


def _report(source: Path, result: RekeyResult) -> str:
    """Return `reports/rekey.md`: the counts and a table of the retained works with status and reason."""
    lines = ["# Re-key", "", f"One-time re-key of `{source.resolve().name}`; this report refuses a second re-key of the copy.", ""]
    lines += [f"- works: {len(result.keys)}", f"- changed keys: {result.changed_keys}", f"- changed PDF names: {result.changed_pdf_names}"]
    lines += [f"- retained: {len(result.retained)}"]
    lines += ["", "| Key | Status | Reason |", "| --- | --- | --- |"]
    rows = ((key, status, " ".join(reason.split()).replace("|", "\\|")) for key, (status, reason) in result.retained.items())
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def _families(work: schema.Work) -> list[str]:
    """Return the key surnames' source: the bibliography's families, else the last word of each display name."""
    if (bibliography := work.metadata.bibliography) is not None:
        return [name.family for name in bibliography.names]
    return keys.display_families(work.metadata.authors)


def _classify(project: store.Project) -> tuple[dict[str, tuple[int, keys.CitationAuthors, str]], dict[str, tuple[str, str]]]:
    """Return the named works as year, key surnames and title, and the retained ones with status and reason, by key."""
    named: dict[str, tuple[int, keys.CitationAuthors, str]] = {}
    retained: dict[str, tuple[str, str]] = {}
    for key, work in project.works.items():
        if (year := work.metadata.year) is None:
            retained[key] = (UNRESOLVED, "the record has no year")
            continue
        try:
            named[key] = (year, keys.citation_authors(_families(work)), work.metadata.title)
        except ValueError as error:  # the message names the surname
            retained[key] = (UNRESOLVED, str(error))
    return named, retained


def _publish(partial: Path, target: Path) -> None:
    """Claim the target with `mkdir`, then rename the validated partial folder onto that empty folder; refuse a target that exists by now.

    Every file and folder of the partial folder is fsynced before the claim, the target's parent with every folder
    above it up to the mount after the rename (`common.files.sync_tree`, `common.files.sync_path`).
    """
    common.files.sync_tree(partial)
    try:
        target.mkdir()  # claims the name atomically; refuses any entry that appeared meanwhile, a dangling symlink or an empty folder included
    except FileExistsError as error:
        msg = f"{target} appeared during the re-keying; nothing was published"
        raise FileExistsError(msg) from error
    try:
        partial.rename(target)  # replaces only the empty folder claimed above
    except BaseException:
        with contextlib.suppress(OSError):
            target.rmdir()  # the claim, still empty: a failed rename publishes nothing
        raise
    common.files.sync_path(target.parent)


def _refuse_source(source: Path, project: store.Project) -> None:
    """Refuse checks beyond the four bibliographic ones of a work, and keys or PDF names that repeat without regard to case."""
    foreign = [f"work {key}" for key, work in project.works.items() if any(check.field not in schema.BIBLIOGRAPHIC_PATHS for check in work.checks)]
    foreign += [f"resource {key}" for key, record in project.resources.items() if record.checks]
    if foreign:
        msg = f"{source}: {', '.join(foreign)} hold checks beyond the four bibliographic ones; the re-key runs before any statement is checked"
        raise ValueError(msg)
    declared = [work.metadata.pdf.name for work in project.works.values() if work.metadata.pdf is not None]
    for kind, names in (("PDF names", declared), ("keys", list(project.works))):
        counts = Counter(name.casefold() for name in names)
        if repeated := sorted(name for name in names if counts[name.casefold()] > 1):
            msg = f"{source}: {kind} declared by more than one work, compared without regard to case: {', '.join(repeated)}"
            raise ValueError(msg)


def rekey_project(source: Path, target: Path) -> RekeyResult:
    """Write the one-time copy of a migrated project folder in which every work with a year and key surnames gets its final names.

    Parameters
    ----------
    source : Path
        Project folder on a local file system, the quiescent migration snapshot; it is only
        read, under its project lock.
    target : Path
        New project folder whose resolved parent lies outside every project, the source included; it is resolved first,
        only the resolved path is written, and its parent is created when missing.

    Returns
    -------
    RekeyResult
        Old key to new key of every work, the counts of changed keys and PDF names, and the retained works.

    Raises
    ------
    FileExistsError
        If the target exists (a dangling symlink or an empty folder included), before anything is written, or appears
        before the publication.
    common.locks.LockError
        If the resolved target's parent lies inside a project folder, the source included
        (`common.locks.require_outside`), the source's project lock is held or it lies on no local file system
        (`common.locks.hold_project`); before anything is written.
    ValueError
        If the source does not load or holds a re-key report, a record holds a check beyond the four bibliographic ones
        of a work, two works hold the same key or PDF name without regard to case, a retained work declares the bare PDF
        name of another retained work without PDF, a year gives no key, an entry of `pdfs/` is no PDF file a work
        declares, a PDF differs from its record's sha256, a carried PDF source row names no work with an empty PDF name
        or the one that work declares, or `load_project` refuses the copy.

    Notes
    -----
    On every failure the partial folder is removed again, so no partial copy remains, and a failed rename removes its
    claim again; only a crash between the claim and the rename leaves the target, as an empty folder.

    """
    resolved = target.resolve()  # every write below uses it, so `..` in the target never reaches into the source
    if target.exists(follow_symlinks=False) or resolved.exists(follow_symlinks=False):
        msg = (
            f"{target} exists; the re-keyed copy is written only to a new folder (an empty one is the claim of a re-key that died before its rename)"
        )
        raise FileExistsError(msg)
    common.locks.require_outside(resolved.parent)  # outside every project, the source included, whose locks are not held
    common.locks.require_local(source)
    with common.locks.hold_project(source, _HELD):  # from the load through the publication, so no writer changes the source meanwhile
        if done := [path for path in _REPORTS if (source / path).exists()]:
            msg = f"{source}: {done[0]} shows a re-keyed folder; the re-key runs once, on the migration snapshot"
            raise ValueError(msg)
        project = store.load_project(source)
        _refuse_source(source, project)
        entries, retained = _classify(project)
        # The works whose key fits their data come first, so no changed work takes it; the stable sort keeps both groups in key order.
        order = sorted(entries, key=lambda old: keys.work_key(*entries[old]) != old)
        reserved = {key: work.metadata.pdf.name if work.metadata.pdf else None for key, work in project.works.items() if key in retained}
        bare = {f"{key}.pdf".casefold() for key, name in reserved.items() if name is None}  # what `assign_names` keeps for each
        if taken := sorted(name for name in reserved.values() if name is not None and name.casefold() in bare):
            msg = f"{source}: retained works declare {', '.join(taken)}, the bare PDF name of another retained work without PDF"
            raise ValueError(msg)
        names = dict(zip(order, keys.assign_names([entries[old] for old in order], reserved), strict=True))
        work_keys = {old: names[old].key if old in names else old for old in project.works}  # sorted by old key
        works = list(project.works.values())
        ids = {
            implementation.legacy_id: work_keys[work.key] + match[1]
            for work in works
            for implementation in work.implementations
            if (match := re.fullmatch(rf"{re.escape(work.key)}(-i[0-9]+)", implementation.legacy_id))
        }
        pdf_names = {
            pdf.name: names[work.key].pdf_name if work.key in names else pdf.name for work in works if (pdf := work.metadata.pdf) is not None
        }
        renames = _Renames(MappingProxyType(work_keys), MappingProxyType(pdf_names), MappingProxyType(ids))
        pdfs = _pdf_files(source, renames.pdfs)
        changed = (sum(old != new for old, new in work_keys.items()), sum(old != new for old, new in pdf_names.items()))
        result = RekeyResult(renames.keys, *changed, MappingProxyType(retained))
        resolved.parent.mkdir(parents=True, exist_ok=True)
        partial = Path(tempfile.mkdtemp(prefix=f"{resolved.name}.partial-", dir=resolved.parent))
        try:
            _write(partial, project, renames, pdfs)
            _carry(source, partial, project, renames)
            common.files.write_new_text(partial / _REPORTS[1], _report(source, result))
            store.load_project(partial)  # refuses a copy that does not load
            _publish(partial, resolved)
        except BaseException:
            shutil.rmtree(partial, ignore_errors=True)
            raise
    return result
