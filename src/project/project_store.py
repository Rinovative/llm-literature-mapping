"""Loading, cross-file validation and writing of a literature project folder (docs/PLAN.md sections 4.2 and 4.4).

Responsibilities:
  - Read `project.yaml`, the seven taxonomy files, `works/` and `resources/` through a safe YAML loader and the schema models
  - Read any YAML file or text with that loader and refuse its repeated keys (`read_yaml`, `parse_yaml`, public for other YAML inputs)
  - Check the references between the files and refuse the folder with one error that lists every violation; the same
    checks on records in memory (`validate_records`), for a producer that validates a composed project before writing it
  - Dump a record as deterministic YAML and replace its file atomically
  - Own the PDF source list `reports/pdf_sources.tsv` (`PDF_SOURCES`), which the migration writes and the import of PDFs
    extends: its header and the line of a row (`pdf_sources_row`)
  - Own the one verified PDF copy (`copy_pdf`: copy into a new file, hash the copy, refuse a digest that differs from the
    record's sha256), which the migration and the re-key use

Design principles:
  - Fail closed: a stray file in `taxonomy/`, `works/` or `resources/`, a repeated YAML key, a YAML constructor error (a
    merge key `<<` included), a key that differs from its file name or repeats another record's key, or a dangling reference
    refuses the folder
  - One run lists every violation: a file error does not stop the scan, every repeated key is named with its line (also
    beside a constructor error of its file), and the reference checks run on every record that loaded; only a check whose
    target data did not load is skipped, and the error names it
  - A record file is tracked by its file name, never by the key it holds, so no file hides another: a file that did not load
    always counts as unloaded, and a record that claims another file's key is kept and checked
  - A dump shows every field of the model in model order, with `null` and `[]` written out, so a load of the dump equals the
    record; a string with a character `str.isprintable` rejects (line breaks included) is double-quoted, the one YAML style
    that restores every character
  - The loaded project is immutable; its mappings are sorted by key
  - A PDF copy never replaces a file: `copy_pdf` creates its target exclusively, so no later copy overwrites a verified one

This module does NOT:
  - Create or migrate project folders, assign keys, verify quotes or write any file but the one of `write_record` and the
    new copy of `copy_pdf`
"""

import hashlib
import shutil
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from types import MappingProxyType

import yaml
from pydantic import BaseModel, TypeAdapter, ValidationError
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from src import common

from . import project_schema as schema

PDF_SOURCES = Path("reports") / "pdf_sources.tsv"  # the file a project's PDFs were taken from, per work
PDF_SOURCES_HEADER: tuple[str, ...] = ("key", "pdf_name", "legacy_path", "sha256")
_NO_WRAP = 10**9  # a width no string reaches, so the dumper never folds a long string
# Data that references point into, by the name `_check_references` gives its source, and what the skipped checks are called.
_REFERENCE_TARGETS: Mapping[str, str] = MappingProxyType(
    {
        "project": "tiers and the matrix of project.yaml",
        "guiding_questions": "guiding question ids",
        "topic_clusters": "topic cluster keys",
        "building_blocks": "building block ids",
        "physics": "physics codes",
        "works": "implementation legacy ids",
    },
)


@dataclass(frozen=True, slots=True)
class Taxonomy:
    """The seven taxonomy files in file order."""

    guiding_questions: tuple[schema.GuidingQuestion, ...]
    topic_clusters: tuple[schema.TopicCluster, ...]
    method_groups: tuple[schema.MethodGroup, ...]
    building_blocks: tuple[schema.BuildingBlock, ...]
    method_families: tuple[schema.CodeLabel, ...]
    physics: tuple[schema.CodeLabel, ...]
    keywords: tuple[schema.KeywordGroup, ...]


@dataclass(frozen=True, slots=True)
class Project:
    """A validated literature project; `works` and `resources` are read-only mappings sorted by key."""

    settings: schema.ProjectSettings
    taxonomy: Taxonomy
    works: Mapping[str, schema.Work]
    resources: Mapping[str, schema.Resource]


@dataclass(frozen=True, slots=True)
class _Known:
    """The identifiers the references are checked against; None where their data did not load, which skips those checks."""

    works: frozenset[str]  # the keys of the works that loaded and the file names of those that did not: a valid key is its file name
    implementations: frozenset[str] | None
    questions: frozenset[str] | None
    blocks: frozenset[str] | None
    physics: frozenset[str] | None
    clusters: frozenset[str] | None
    tiers: frozenset[str] | None
    columns: frozenset[str] | None
    codes: frozenset[str] | None


class _Loader(yaml.SafeLoader):
    """Safe loader that places constructor errors at their node and merges no mappings."""

    def construct_object(self, node: Node, deep: bool = False) -> object:  # noqa: FBT001, FBT002 - signature of the overridden method
        """Construct the node; a constructor's ValueError (an invalid date such as 2020-02-30) becomes a YAML error at the node."""
        try:
            return super().construct_object(node, deep=deep)
        except ValueError as error:
            raise yaml.constructor.ConstructorError(None, None, str(error), node.start_mark) from error

    def flatten_mapping(self, node: MappingNode) -> None:
        """Merge nothing: a merge key (`<<`) stays a key of the merge tag, which has no constructor and so refuses the file.

        A key written after a merge would replace the merged value without notice, as a repeated key would.
        """


class _Dumper(yaml.SafeDumper):
    """Safe dumper without anchors, with indented list items and double quotes for strings other styles could alter."""

    def ignore_aliases(self, data: object) -> bool:  # noqa: ARG002 - signature of the overridden method
        """Never write an anchor, also for a container that appears twice."""
        return True

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:  # noqa: FBT001, FBT002, ARG002 - signature of the overridden method
        """Indent list items below their key."""
        super().increase_indent(flow, indentless=False)

    def represent_text(self, data: str) -> ScalarNode:
        """Represent a string, double-quoted when it holds a character that `str.isprintable` rejects.

        Plain and single-quoted scalars fold or drop some of these (U+0085, U+2028, U+2029, other line breaks, tabs,
        control characters, spaces other than U+0020); the escapes of the double-quoted style restore every character.
        """
        return self.represent_scalar("tag:yaml.org,2002:str", data, style=None if data.isprintable() else '"')


_Dumper.add_representer(str, _Dumper.represent_text)


# ---------------------------------------------------------------- reading
def _path(loc: Iterable[str | int]) -> str:
    return "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in loc).lstrip(".")


def _repeated_keys(root: Node | None) -> list[str]:
    """Return one message per repeated key in the mappings of a composed document, in line order.

    Two scalar keys repeat when tag and text are equal, as the safe constructor makes equal values of them; keys that reach
    an equal value from another text (`1`, `0x1`) are not strings, which no record accepts.
    """
    found: list[tuple[int, str]] = []
    pending: list[Node] = [] if root is None else [root]
    visited: set[Node] = set()  # an alias shares the node of its anchor, which may even contain the alias
    while pending:
        node = pending.pop()
        if node in visited:
            continue
        visited.add(node)
        if isinstance(node, SequenceNode):
            pending += node.value
        elif isinstance(node, MappingNode):
            keys: set[tuple[str, str]] = set()
            for key, value in node.value:
                pending += (key, value)
                if isinstance(key, ScalarNode):
                    line = key.start_mark.line + 1
                    if (key.tag, key.value) in keys:
                        found.append((line, f"duplicate key {key.value!r} at line {line}"))
                    keys.add((key.tag, key.value))
    return [message for _, message in sorted(found)]


def parse_yaml(text: str) -> object:
    """Return the content of a YAML text read with the store's safe loader, which merges no mappings.

    The repeated keys are found in the composed document before its construction, so a constructor error cannot hide one.

    Raises
    ------
    ValueError
        If a mapping repeats a key: one line per repeated key with its line, after the text's constructor error if it has one.
    yaml.YAMLError
        If the text is no YAML document or a value cannot be constructed (a merge key `<<` included) and no key repeats.

    """
    loader = _Loader(text)
    try:
        node = loader.get_single_node()
        repeated = _repeated_keys(node)
        try:
            data = None if node is None else loader.construct_document(node)
        except yaml.YAMLError as error:
            if repeated:
                raise ValueError("\n".join([" ".join(str(error).split()), *repeated])) from error
            raise
    finally:
        loader.dispose()
    if repeated:
        raise ValueError("\n".join(repeated))
    return data


def read_yaml(path: Path) -> object:
    """Return the content of a YAML file, its UTF-8 text read with `parse_yaml`.

    Raises
    ------
    ValueError, yaml.YAMLError
        As `parse_yaml`: a repeated key, no YAML document or a value that cannot be constructed.
    OSError, UnicodeDecodeError
        If the file cannot be read as UTF-8 text.

    """
    return parse_yaml(path.read_text(encoding="utf-8"))


def _read[T](path: Path, adapter: TypeAdapter[T], errors: list[str], folder: Path) -> T | None:
    """Return the validated content of the YAML file, or None after appending its violations to the errors."""
    label = path.relative_to(folder).as_posix()
    try:
        return adapter.validate_python(read_yaml(path))
    except FileNotFoundError:
        errors.append(f"{label}: file is missing")
    except ValidationError as error:
        for item in error.errors(include_url=False):
            field = _path(item["loc"])
            errors.append(f"{label}: {field + ': ' if field else ''}{item['msg']}")
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        errors.append(f"{label}: {' '.join(str(error).split())}")
    except ValueError as error:  # `read_yaml` refused repeated keys: one per line, after the file's constructor error if any
        errors.extend(f"{label}: {line}" for line in str(error).splitlines())
    return None


def _read_taxonomy(folder: Path, errors: list[str]) -> tuple[Taxonomy, set[str]]:
    """Read the seven taxonomy files and refuse any other entry; return them with the names of the files that did not load."""
    directory = folder / "taxonomy"
    files = {f"{field.name}.yaml" for field in fields(Taxonomy)}
    if directory.is_dir():
        errors.extend(
            f"taxonomy/{path.name}: not a taxonomy file; only the seven taxonomy files belong here"
            for path in sorted(directory.iterdir())
            if path.name not in files
        )
    unloaded: set[str] = set()

    def read[M: BaseModel](name: str, adapter: TypeAdapter[list[M]]) -> tuple[M, ...]:
        items = _read(directory / f"{name}.yaml", adapter, errors, folder)
        if items is None:
            unloaded.add(name)
        return tuple(items or ())

    taxonomy = Taxonomy(
        guiding_questions=read("guiding_questions", TypeAdapter(list[schema.GuidingQuestion])),
        topic_clusters=read("topic_clusters", TypeAdapter(list[schema.TopicCluster])),
        method_groups=read("method_groups", TypeAdapter(list[schema.MethodGroup])),
        building_blocks=read("building_blocks", TypeAdapter(list[schema.BuildingBlock])),
        method_families=read("method_families", TypeAdapter(list[schema.CodeLabel])),
        physics=read("physics", TypeAdapter(list[schema.CodeLabel])),
        keywords=read("keywords", TypeAdapter(list[schema.KeywordGroup])),
    )
    return taxonomy, unloaded


def _read_records[R: (schema.Work, schema.Resource)](folder: Path, name: str, model: type[R], errors: list[str]) -> dict[str, R | None]:
    """Read every `<key>.yaml` of a record folder; any other entry is refused.

    Returns every file by its name without `.yaml`, never by the key it holds: its record, or None when it did not load. A
    record whose key differs from its file name stays under the file name beside that violation.
    """
    directory = folder / name
    if not directory.is_dir():
        errors.append(f"{name}/: folder is missing")
        return {}
    adapter = TypeAdapter(model)
    records: dict[str, R | None] = {}
    for path in sorted(directory.iterdir()):
        if not (path.is_file() and path.suffix == ".yaml"):
            errors.append(f"{name}/{path.name}: not a record file; only <key>.yaml files belong here")
        elif (record := _read(path, adapter, errors, folder)) is None:
            records[path.stem] = None
        else:
            if record.key != path.stem:
                errors.append(f"{name}/{path.name}: key {record.key!r} differs from the file name")
            records[path.stem] = record
    return records


# ---------------------------------------------------------------- references
def _unique(errors: list[str], kind: str, entries: Iterable[tuple[str, str]]) -> None:
    first: dict[str, str] = {}
    for location, value in entries:
        if value in first:
            errors.append(f"{location}: duplicate {kind} {value!r} (first at {first[value]})")
        else:
            first[value] = location


def _need(errors: list[str], location: str, value: str, known: Collection[str] | None, what: str) -> None:
    if known is not None and value not in known:
        errors.append(f"{location}: {value!r} is not {what}")


def _need_all(errors: list[str], location: str, values: Iterable[str], known: Collection[str] | None, what: str) -> None:
    for index, value in enumerate(values):
        _need(errors, f"{location}[{index}]", value, known, what)


def _cycles(children: Mapping[str, Sequence[str]]) -> list[str]:
    """Return one description per back edge of the method-group children graph (depth first, with an explicit stack)."""
    state: dict[str, bool] = {}  # True while the group is on the current path, False once done
    found: list[str] = []
    for root in children:
        if root in state:
            continue
        state[root] = True
        path, pending = [root], [iter(children[root])]
        while pending:
            child = next(pending[-1], None)
            if child is None:
                state[path.pop()] = False
                pending.pop()
            elif state.get(child):
                found.append(" -> ".join([*path[path.index(child) :], child]))
            elif child not in state:
                state[child] = True
                path.append(child)
                pending.append(iter(children.get(child, ())))
    return found


def _check_taxonomy(errors: list[str], taxonomy: Taxonomy, known: _Known) -> None:
    groups = {group.id for group in taxonomy.method_groups}
    for group in taxonomy.method_groups:
        where = f"taxonomy/method_groups.yaml: {group.id}."
        _need_all(errors, where + "guides", group.guides, known.questions, "a guiding question id")
        _need_all(errors, where + "members", group.members, known.blocks, "a building block id")
        _need_all(errors, where + "children", group.children, groups, "a method group id")
    errors.extend(
        f"taxonomy/method_groups.yaml: children form a cycle: {cycle}"
        for cycle in _cycles({group.id: group.children for group in taxonomy.method_groups})
    )
    for block in taxonomy.building_blocks:
        where = f"taxonomy/building_blocks.yaml: {block.id}.hierarchy"
        for index, step in enumerate(block.hierarchy):
            _need(errors, f"{where}[{index}].child", step.child, known.blocks, "a building block id")
            _need_all(errors, f"{where}[{index}].evidence", step.evidence, known.implementations, "an implementation legacy id")


def _check_work(errors: list[str], where: str, work: schema.Work, known: _Known) -> None:
    for index, implementation in enumerate(work.implementations):
        field = f"{where}implementations[{index}]."
        for position, assignment in enumerate(implementation.assignments):
            _need(errors, f"{field}assignments[{position}].block", assignment.block, known.blocks, "a building block id")
        _need_all(errors, f"{field}physics", implementation.physics, known.physics, "a physics code")
        _need_all(errors, f"{field}transfer_physics", implementation.transfer_physics, known.physics, "a physics code")
    for index, relation in enumerate(work.relations):
        if relation.role == "uses_block":
            _need(errors, f"{where}relations[{index}].target", relation.target, known.blocks, "a building block id")
        else:
            _need(errors, f"{where}relations[{index}].target", relation.target, known.works, "a work key")
    classification = work.classification
    if classification.cluster is not None:
        _need(errors, f"{where}classification.cluster", classification.cluster, known.clusters, "a topic cluster key")
    _need_all(errors, f"{where}classification.also_clusters", classification.also_clusters, known.clusters, "a topic cluster key")
    if classification.tier is not None:
        _need(errors, f"{where}classification.tier", classification.tier, known.tiers, "a tier key")
    for column, cell in work.matrix.cells.items():
        _need(errors, f"{where}matrix.cells", column, known.columns, "a column of the project matrix")
        for code in () if cell is None else cell.split("+"):
            _need(errors, f"{where}matrix.cells.{column}", code, known.codes, "a code of the project matrix")
    for column in work.matrix.labels:
        _need(errors, f"{where}matrix.labels", column, known.columns, "a column of the project matrix")
    for column in work.matrix.locators:
        _need(errors, f"{where}matrix.locators", column, known.columns, "a column of the project matrix")


def _check_references(
    settings: schema.ProjectSettings | None,
    taxonomy: Taxonomy,
    unloaded: Collection[str],
    works: Mapping[str, schema.Work | None],
    resources: Mapping[str, schema.Resource | None],
) -> tuple[list[str], list[str]]:
    """Return the violations among the records that loaded and the names of the checks skipped because their data did not.

    `works` and `resources` hold every record file by its name, None for a file that did not load; `unloaded` names the
    taxonomy files that did not load, "project" for `project.yaml` and "works" when a work did not load.
    """
    errors: list[str] = []
    loaded_works = {name: work for name, work in works.items() if work is not None}
    loaded_resources = {name: resource for name, resource in resources.items() if resource is not None}
    implementations = [
        (f"works/{name}.yaml: implementations[{index}].legacy_id", implementation.legacy_id)
        for name, work in loaded_works.items()
        for index, implementation in enumerate(work.implementations)
    ]
    matrix = settings.matrix if settings is not None else None
    tiers = settings.tiers if settings is not None else []
    columns = [column.key for column in matrix.columns] if matrix else []
    codes = [entry.code for entry in matrix.codes] if matrix else []

    def ids(source: str, values: Iterable[str]) -> frozenset[str] | None:
        return None if source in unloaded else frozenset(values)

    known = _Known(
        works=frozenset(name if work is None else work.key for name, work in works.items()),
        implementations=ids("works", (implementation_id for _, implementation_id in implementations)),
        questions=ids("guiding_questions", (entry.id for entry in taxonomy.guiding_questions)),
        blocks=ids("building_blocks", (entry.id for entry in taxonomy.building_blocks)),
        physics=ids("physics", (entry.code for entry in taxonomy.physics)),
        clusters=ids("topic_clusters", (entry.key for entry in taxonomy.topic_clusters)),
        tiers=ids("project", (tier.key for tier in tiers)),
        columns=ids("project", columns),
        codes=ids("project", codes),
    )
    _unique(errors, "work key", ((f"works/{name}.yaml: key", work.key) for name, work in loaded_works.items()))
    _unique(errors, "resource key", ((f"resources/{name}.yaml: key", resource.key) for name, resource in loaded_resources.items()))
    _unique(errors, "work legacy id", ((f"works/{name}.yaml: legacy_id", work.legacy_id) for name, work in loaded_works.items()))
    _unique(errors, "implementation legacy id", implementations)
    _unique(
        errors,
        "resource legacy id",
        ((f"resources/{name}.yaml: legacy_id", resource.legacy_id) for name, resource in loaded_resources.items() if resource.legacy_id is not None),
    )
    for file, kind, values in (
        ("taxonomy/guiding_questions.yaml", "guiding question id", [entry.id for entry in taxonomy.guiding_questions]),
        ("taxonomy/topic_clusters.yaml", "topic cluster key", [entry.key for entry in taxonomy.topic_clusters]),
        ("taxonomy/method_groups.yaml", "method group id", [entry.id for entry in taxonomy.method_groups]),
        ("taxonomy/building_blocks.yaml", "building block id", [entry.id for entry in taxonomy.building_blocks]),
        ("taxonomy/method_families.yaml", "method family code", [entry.code for entry in taxonomy.method_families]),
        ("taxonomy/physics.yaml", "physics code", [entry.code for entry in taxonomy.physics]),
        ("project.yaml", "tier key", [tier.key for tier in tiers]),
        ("project.yaml", "matrix column key", columns),
        ("project.yaml", "matrix code", codes),
    ):
        _unique(errors, kind, ((file, value) for value in values))
    if settings is not None:
        _need_all(errors, "project.yaml: exclusions", settings.exclusions, known.works, "a work key")
    _check_taxonomy(errors, taxonomy, known)
    for name, work in loaded_works.items():
        _check_work(errors, f"works/{name}.yaml: ", work, known)
    for name, resource in loaded_resources.items():
        where = f"resources/{name}.yaml: "
        if resource.described_by is not None:
            _need(errors, f"{where}described_by.work", resource.described_by.work, known.works, "a work key")
        for index, link in enumerate(resource.work_links):
            _need(errors, f"{where}work_links[{index}].work", link.work, known.works, "a work key")
    return errors, [label for source, label in _REFERENCE_TARGETS.items() if source in unloaded]


def _invalid(folder: Path, errors: Sequence[str], skipped: Sequence[str]) -> ValueError:
    lines = [f"Invalid project folder {folder}:", *(f"- {error}" for error in errors)]
    if skipped:
        lines.append(f"Skipped because their data did not load: references to {', '.join(skipped)}")
    return ValueError("\n".join(lines))


def validate_records(
    settings: schema.ProjectSettings,
    taxonomy: Taxonomy,
    works: Mapping[str, schema.Work],
    resources: Mapping[str, schema.Resource],
) -> None:
    """Check the references between loaded records, the cross-file checks of `load_project`, without reading a file.

    Parameters
    ----------
    settings, taxonomy : schema.ProjectSettings, Taxonomy
        The project settings and taxonomy.
    works, resources : Mapping[str, schema.Work], Mapping[str, schema.Resource]
        The records by the name of their file (`<name>.yaml`), as a project folder would hold them.

    Raises
    ------
    ValueError
        If a key differs from its file name or repeats, an id repeats, or a reference does not resolve; the message lists
        every violation with file and field.

    """
    errors = [f"works/{name}.yaml: key {work.key!r} differs from the file name" for name, work in works.items() if work.key != name]
    errors += [f"resources/{name}.yaml: key {record.key!r} differs from the file name" for name, record in resources.items() if record.key != name]
    errors += _check_references(settings, taxonomy, (), works, resources)[0]
    if errors:
        lines = ["Invalid project records:", *(f"- {error}" for error in errors)]
        raise ValueError("\n".join(lines))


def load_project(folder: Path) -> Project:
    """Load and validate a project folder.

    Parameters
    ----------
    folder : Path
        Project folder with `project.yaml`, `taxonomy/`, `works/` and `resources/`.

    Returns
    -------
    Project
        Settings, taxonomy and the works and resources sorted by key.

    Raises
    ------
    ValueError
        If a file is invalid or refused, or a reference does not resolve; the message lists every violation with file and field.
        The reference checks run on every record that loaded; a check whose target data did not load is skipped, and the
        message names the skipped checks.

    """
    errors: list[str] = []
    settings = _read(folder / "project.yaml", TypeAdapter(schema.ProjectSettings), errors, folder)
    taxonomy, unloaded = _read_taxonomy(folder, errors)
    works = _read_records(folder, "works", schema.Work, errors)
    resources = _read_records(folder, "resources", schema.Resource, errors)
    if settings is None:
        unloaded.add("project")
    if None in works.values():
        unloaded.add("works")
    reference_errors, skipped = _check_references(settings, taxonomy, unloaded, works, resources)
    errors += reference_errors
    if errors or settings is None:
        raise _invalid(folder, errors, skipped)
    # Without a violation every file loaded and every key is its file name.
    return Project(
        settings,
        taxonomy,
        MappingProxyType({key: work for key, work in sorted(works.items()) if work is not None}),
        MappingProxyType({key: resource for key, resource in sorted(resources.items()) if resource is not None}),
    )


# ---------------------------------------------------------------- writing
def dump_record(record: BaseModel | Sequence[BaseModel]) -> str:
    """Return the deterministic YAML of a record, or of a list of records as a taxonomy file holds it.

    The fields follow the model order and every field is written, `None` as `null` and an empty list as `[]`; long strings
    are not wrapped, and a string with a non-printable character (a line break included) is one double-quoted line with
    escapes. A load of the dump equals the record.
    """
    data = [item.model_dump(mode="json") for item in record] if isinstance(record, Sequence) else record.model_dump(mode="json")
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, default_flow_style=False, width=_NO_WRAP)


def write_record(path: Path, record: BaseModel | Sequence[BaseModel]) -> None:
    """Replace the file with the dump of the record, atomically; a new file is created."""
    common.files.replace_text(path, dump_record(record))


def pdf_sources_row(values: Sequence[str]) -> str:
    """Return one line of the PDF source list: the values (`PDF_SOURCES_HEADER` order) joined by tabs, then a line break.

    Raises
    ------
    ValueError
        If a value holds a tab or a line break, which would split the row.

    """
    if any(char in value for value in values for char in "\t\r\n"):
        msg = f"a PDF source field holds a tab or line break: {values}"
        raise ValueError(msg)
    return "\t".join(values) + "\n"


def copy_pdf(source: Path, target: Path, sha256: str | None) -> None:
    """Copy a PDF into a new file and, when its record holds a sha256, verify the copy against it.

    Raises
    ------
    FileExistsError
        If `target` exists (a dangling symlink included); it stays as it is.
    ValueError
        If `sha256` is set and the copy's digest differs; the copy stays at `target`.

    """
    with source.open("rb") as reading, target.open("xb") as writing:  # "x" creates the target or refuses it, never replaces a file
        shutil.copyfileobj(reading, writing)
    with target.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    if sha256 is not None and digest != sha256:
        msg = f"{source}: sha256 {digest} differs from the record's {sha256}"
        raise ValueError(msg)
