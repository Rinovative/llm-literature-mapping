"""Loading, cross-file validation and writing of a literature project folder (REFERENCE.md sections 2 and 4).

Responsibilities:
  - Read `project.yaml`, the seven taxonomy files, the two optional classification vocabularies (`areas.yaml`,
    `methods.yaml`), `exclusions.yaml`, `works/` and `resources/` (all in the project's `records/`, `common_paths`) through a safe YAML loader
    and the schema models, once `common_paths.require_records` passed the folder (no 0.1.0 layout, a real `records/`
    holding `project.yaml`)
  - Judge a classification bundle against the project's admitted domain (`classification_problems`), the one validator
    of the review's gate and apply
  - Read any YAML file or text with that loader and refuse its repeated keys (`read_yaml`, `parse_yaml`, public for other YAML inputs)
  - Load the optional architecture extension (`project_architecture.load`) against the stored work keys and report its
    violations with the others
  - Check the references between the files and refuse the folder with one error that lists every violation (the display
    keywords from the terms of `keywords.yaml`, which the network page filters and links by, none of them in two
    groups with a menu of their own, a sub-theme's parent, a
    topic cluster without parent, and an excluded work or resource included); the same checks but the exclusions' on
    records in memory (`validate_records`), for a producer that validates a composed project before writing it
  - Dump a record as deterministic YAML and replace its file atomically

Design principles:
  - Fail closed: a stray file in `taxonomy/`, `works/` or `resources/` (a temporary file a killed write left there
    included; live writes stage at the project's slot `common.paths.SLOT`, which a load leaves alone), `records/` or a folder
    writers write into that is a symbolic link or holds `records/project.yaml`, another project's (`common.paths.WRITE_FOLDERS`,
    `linked_folders`, which the candidate ledger's load uses too), a repeated YAML key, a YAML constructor error
    (a merge key `<<` included), a key that differs from its file name or repeats another record's key, or a dangling
    reference refuses the folder
  - One run lists every violation: a file error does not stop the scan, every repeated key is named with its line (also
    beside a constructor error of its file), and the reference checks run on every record that loaded; only a check whose
    target data did not load is skipped, and the error names it
  - A record file is tracked by its file name, never by the key it holds, so no file hides another: a file that did not load
    always counts as unloaded, and a record that claims another file's key is kept and checked
  - A dump holds the fields in model order without those at their default, so a file shows only what is set and a load of
    the dump still equals the record; a string with a character `str.isprintable` rejects (line breaks included) is double-quoted, the one YAML style
    that restores every character
  - The loaded project is immutable; its mappings are sorted by key
  - A stored classification is not judged on load: legacy and imported values stay readable as unchecked input, and
    only the review's decision must lie in the admitted domain; a retired vocabulary entry is no new choice but stays
    valid for the work that stores it, and a list of retired entries alone requires and admits no new value
  - An exclusion of an OpenAlex id names a candidate, which only the ledger can check (`project_candidates.load`); every
    other one is checked here

This module does NOT:
  - Create project folders, assign keys, verify quotes or write any file but the one of `write_record`
"""

import os
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from types import MappingProxyType

import yaml
from pydantic import BaseModel, TypeAdapter, ValidationError
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from literature_evidence_map import common

from . import project_architecture as architecture_module
from . import project_schema as schema

VOCABULARIES = ("areas", "methods")  # the optional taxonomy files of the classification fields of the same name; a missing one is empty
_NO_WRAP = 10**9  # a width no string reaches, so the dumper never folds a long string
# Data that references point into, by the name `_check_references` gives its source, and what the skipped checks are called.
_REFERENCE_TARGETS: Mapping[str, str] = MappingProxyType(
    {
        "project": f"tiers and the matrices of {common.paths.PROJECT_FILE}",
        "guiding_questions": "guiding question ids",
        "topic_clusters": "topic cluster keys",
        "building_blocks": "building block ids",
        "method_families": "method family codes",
        "aspects": "aspect codes",
        "keywords": "work display keywords",
        "works": "implementation legacy ids",
    },
)


@dataclass(frozen=True, slots=True)
class Taxonomy:
    """The seven taxonomy files in file order, then the two optional classification vocabularies (`VOCABULARIES`)."""

    guiding_questions: tuple[schema.GuidingQuestion, ...]
    topic_clusters: tuple[schema.TopicCluster, ...]
    method_groups: tuple[schema.MethodGroup, ...]
    building_blocks: tuple[schema.BuildingBlock, ...]
    method_families: tuple[schema.CodeLabel, ...]
    aspects: tuple[schema.CodeLabel, ...]
    keywords: tuple[schema.KeywordGroup, ...]
    areas: tuple[schema.VocabularyEntry, ...] = ()
    methods: tuple[schema.MethodEntry, ...] = ()


@dataclass(frozen=True, slots=True)
class Project:
    """A validated literature project; `works` and `resources` are read-only mappings sorted by key.

    `architecture` is the optional extension of `architecture.json` (`project_architecture`), None without it;
    `exclusions` are the entries of `exclusions.yaml` in file order, the works and resources they name still among the
    records.
    """

    settings: schema.ProjectSettings
    taxonomy: Taxonomy
    works: Mapping[str, schema.Work]
    resources: Mapping[str, schema.Resource]
    architecture: architecture_module.Extension | None = None
    exclusions: tuple[schema.Exclusion, ...] = ()


@dataclass(frozen=True, slots=True)
class _Known:
    """The identifiers the references are checked against; None where their data did not load, which skips those checks."""

    works: frozenset[str]  # the keys of the works that loaded and the file names of those that did not: a valid key is its file name
    implementations: frozenset[str] | None
    questions: frozenset[str] | None
    blocks: frozenset[str] | None
    families: frozenset[str] | None
    aspects: frozenset[str] | None
    keywords: frozenset[str] | None
    clusters: frozenset[str] | None
    tiers: frozenset[str] | None
    columns: Mapping[str, frozenset[str]] | None  # every matrix column with the codes of its matrix


class _Loader(yaml.CSafeLoader):
    """Safe loader on libyaml's parser, for the speed on large projects, that places constructor errors at their node and merges no mappings."""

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
    """Read the taxonomy files, a missing vocabulary as empty, and refuse any other entry; return them and the files that did not load."""
    directory = folder / common.paths.TAXONOMY
    files = {f"{field.name}.yaml" for field in fields(Taxonomy)}
    if directory.is_dir():
        errors.extend(
            f"{common.paths.TAXONOMY}/{path.name}: not a taxonomy file; only the seven taxonomy files and the vocabularies belong here"
            for path in sorted(directory.iterdir())
            if path.name not in files
        )
    unloaded: set[str] = set()

    def read[M: BaseModel](name: str, adapter: TypeAdapter[list[M]]) -> tuple[M, ...]:
        if name in VOCABULARIES and not ((path := directory / f"{name}.yaml").exists() or path.is_symlink()):  # a dangling link refuses
            return ()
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
        aspects=read("aspects", TypeAdapter(list[schema.CodeLabel])),
        keywords=read("keywords", TypeAdapter(list[schema.KeywordGroup])),
        areas=read("areas", TypeAdapter(list[schema.VocabularyEntry])),
        methods=read("methods", TypeAdapter(list[schema.MethodEntry])),
    )
    return taxonomy, unloaded


def _read_records[R: (schema.Work, schema.Resource)](folder: Path, name: Path, model: type[R], errors: list[str]) -> dict[str, R | None]:
    """Read every `<key>.yaml` of a record folder (`name`, relative to the project folder); any other entry is refused.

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
        where = f"{common.paths.TAXONOMY}/method_groups.yaml: {group.id}."
        _need_all(errors, where + "guides", group.guides, known.questions, "a guiding question id")
        _need_all(errors, where + "members", group.members, known.blocks, "a building block id")
        _need_all(errors, where + "children", group.children, groups, "a method group id")
    errors.extend(
        f"{common.paths.TAXONOMY}/method_groups.yaml: children form a cycle: {cycle}"
        for cycle in _cycles({group.id: group.children for group in taxonomy.method_groups})
    )
    roots = {cluster.key for cluster in taxonomy.topic_clusters if cluster.parent is None}  # two levels: a parent has none
    for cluster in taxonomy.topic_clusters:
        if cluster.parent is not None:
            where = f"{common.paths.TAXONOMY}/topic_clusters.yaml: {cluster.key}.parent"
            _need(errors, where, cluster.parent, roots, "the key of a topic cluster without parent")
    for block in taxonomy.building_blocks:
        where = f"{common.paths.TAXONOMY}/building_blocks.yaml: {block.id}.hierarchy"
        for index, step in enumerate(block.hierarchy):
            _need(errors, f"{where}[{index}].child", step.child, known.blocks, "a building block id")
            _need_all(errors, f"{where}[{index}].evidence", step.evidence, known.implementations, "an implementation legacy id")
    for method in taxonomy.methods:
        if method.family is not None:
            where = f"{common.paths.TAXONOMY}/methods.yaml: {method.name}.family"
            _need(errors, where, method.family, known.families, "a method family code")
    menus: dict[str, int] = {}  # by term the first group with a menu of its own: a work carries the term alone, so two would leave its menu open
    errors.extend(
        f"{common.paths.TAXONOMY}/keywords.yaml: {term!r} stands in the menus [{first}] and [{index}]: give it one name per menu"
        for index, entry in enumerate(taxonomy.keywords)
        if entry.menu
        for term in entry.terms
        if (first := menus.setdefault(term, index)) != index
    )


def _check_work(errors: list[str], where: str, work: schema.Work, known: _Known) -> None:
    for index, implementation in enumerate(work.implementations):
        field = f"{where}implementations[{index}]."
        for position, assignment in enumerate(implementation.assignments):
            _need(errors, f"{field}assignments[{position}].block", assignment.block, known.blocks, "a building block id")
            _need(errors, f"{field}assignments[{position}].question", assignment.question, known.questions, "a guiding question id")
        _need_all(errors, f"{field}aspects", implementation.aspects, known.aspects, "an aspect code")
        _need_all(errors, f"{field}transfer_aspects", implementation.transfer_aspects, known.aspects, "an aspect code")
    for index, relation in enumerate(work.relations):
        if relation.role == "uses_block":
            _need(errors, f"{where}relations[{index}].target", relation.target, known.blocks, "a building block id")
        else:
            _need(errors, f"{where}relations[{index}].target", relation.target, known.works, "a work key")
    keyword_file = f"{common.paths.TAXONOMY}/keywords.yaml"
    _need_all(errors, f"{where}display.keywords", work.display.keywords, known.keywords, f"a term of a group in {keyword_file}")
    classification = work.classification
    if classification.cluster is not None:
        _need(errors, f"{where}classification.cluster", classification.cluster, known.clusters, "a topic cluster key")
    _need_all(errors, f"{where}classification.also_clusters", classification.also_clusters, known.clusters, "a topic cluster key")
    if classification.tier is not None:
        _need(errors, f"{where}classification.tier", classification.tier, known.tiers, "a tier key")
    for column, cell in work.matrix.cells.items():
        _need(errors, f"{where}matrix.cells", column, known.columns, "a column of a project matrix")
        codes = (known.columns or {}).get(column)  # none of an unknown column, which is named itself
        for code in () if cell is None else cell.split("+"):
            _need(errors, f"{where}matrix.cells.{column}", code, codes, "a code of the column's matrix")
    for column in work.matrix.labels:
        _need(errors, f"{where}matrix.labels", column, known.columns, "a column of a project matrix")
    for column in work.matrix.locators:
        _need(errors, f"{where}matrix.locators", column, known.columns, "a column of a project matrix")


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
    works_at, resources_at, taxonomy_at = common.paths.WORKS, common.paths.RESOURCES, common.paths.TAXONOMY
    settings_file = common.paths.PROJECT_FILE.as_posix()
    implementations = [
        (f"{works_at}/{name}.yaml: implementations[{index}].legacy_id", implementation.legacy_id)
        for name, work in loaded_works.items()
        for index, implementation in enumerate(work.implementations)
    ]
    tiers = settings.tiers if settings is not None else []
    matrices = settings.matrices if settings is not None else []

    def ids(source: str, values: Iterable[str]) -> frozenset[str] | None:
        return None if source in unloaded else frozenset(values)

    known = _Known(
        works=frozenset(name if work is None else work.key for name, work in works.items()),
        implementations=ids("works", (implementation_id for _, implementation_id in implementations)),
        questions=ids("guiding_questions", (entry.id for entry in taxonomy.guiding_questions)),
        blocks=ids("building_blocks", (entry.id for entry in taxonomy.building_blocks)),
        families=ids("method_families", (entry.code for entry in taxonomy.method_families)),
        aspects=ids("aspects", (entry.code for entry in taxonomy.aspects)),
        keywords=ids("keywords", (term for group in taxonomy.keywords for term in group.terms)),
        clusters=ids("topic_clusters", (entry.key for entry in taxonomy.topic_clusters)),
        tiers=ids("project", (tier.key for tier in tiers)),
        columns=None if settings is None else {c.key: frozenset(entry.code for entry in matrix.codes) for matrix in matrices for c in matrix.columns},
    )
    _unique(errors, "work key", ((f"{works_at}/{name}.yaml: key", work.key) for name, work in loaded_works.items()))
    _unique(errors, "resource key", ((f"{resources_at}/{name}.yaml: key", resource.key) for name, resource in loaded_resources.items()))
    _unique(errors, "work legacy id", ((f"{works_at}/{name}.yaml: legacy_id", work.legacy_id) for name, work in loaded_works.items()))
    _unique(errors, "implementation legacy id", implementations)
    _unique(
        errors,
        "resource legacy id",
        (
            (f"{resources_at}/{name}.yaml: legacy_id", resource.legacy_id)
            for name, resource in loaded_resources.items()
            if resource.legacy_id is not None
        ),
    )
    for file, kind, values in (
        (f"{taxonomy_at}/guiding_questions.yaml", "guiding question id", [entry.id for entry in taxonomy.guiding_questions]),
        (f"{taxonomy_at}/topic_clusters.yaml", "topic cluster key", [entry.key for entry in taxonomy.topic_clusters]),
        (f"{taxonomy_at}/method_groups.yaml", "method group id", [entry.id for entry in taxonomy.method_groups]),
        (f"{taxonomy_at}/building_blocks.yaml", "building block id", [entry.id for entry in taxonomy.building_blocks]),
        (f"{taxonomy_at}/method_families.yaml", "method family code", [entry.code for entry in taxonomy.method_families]),
        (f"{taxonomy_at}/aspects.yaml", "aspect code", [entry.code for entry in taxonomy.aspects]),
        (f"{taxonomy_at}/areas.yaml", "area", [entry.name for entry in taxonomy.areas]),
        (f"{taxonomy_at}/methods.yaml", "method", [entry.name for entry in taxonomy.methods]),
        (settings_file, "tier key", [tier.key for tier in tiers]),
    ):
        _unique(errors, kind, ((file, value) for value in values))
    placed = [(f"{settings_file}: matrices[{index}]", matrix) for index, matrix in enumerate(matrices)]
    _unique(errors, "matrix key", ((f"{at}.key", matrix.key) for at, matrix in placed))
    columns = ((f"{at}.columns[{index}].key", column.key) for at, matrix in placed for index, column in enumerate(matrix.columns))
    _unique(errors, "matrix column key", columns)
    for at, matrix in placed:  # another matrix may give the same code another meaning
        _unique(errors, "matrix code", ((f"{at}.codes[{index}].code", entry.code) for index, entry in enumerate(matrix.codes)))
    _check_taxonomy(errors, taxonomy, known)
    for name, work in loaded_works.items():
        _check_work(errors, f"{works_at}/{name}.yaml: ", work, known)
    for name, resource in loaded_resources.items():
        where = f"{resources_at}/{name}.yaml: "
        if resource.described_by is not None:
            _need(errors, f"{where}described_by.work", resource.described_by.work, known.works, "a work key")
        for index, link in enumerate(resource.work_links):
            _need(errors, f"{where}work_links[{index}].work", link.work, known.works, "a work key")
    return errors, [label for source, label in _REFERENCE_TARGETS.items() if source in unloaded]


def _check_exclusions(errors: list[str], exclusions: Sequence[schema.Exclusion], records: Collection[str]) -> None:
    """Append a violation for every repeated id and every one that is no record's key; an OpenAlex id is the ledger's to check."""
    file = common.paths.EXCLUSIONS_FILE.as_posix()
    _unique(errors, "excluded id", ((f"{file}: [{index}].id", item.id) for index, item in enumerate(exclusions)))
    for index, item in enumerate(exclusions):
        if not re.fullmatch(schema.OPENALEX_ID_PATTERN, item.id):
            _need(errors, f"{file}: [{index}].id", item.id, records, "a work key, resource key or candidate id")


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
    """Check the references between loaded records, the cross-file checks of `load_project` but the exclusions', without reading a file.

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
    errors = [f"{common.paths.WORKS}/{name}.yaml: key {work.key!r} differs from the file name" for name, work in works.items() if work.key != name]
    errors += [
        f"{common.paths.RESOURCES}/{name}.yaml: key {record.key!r} differs from the file name"
        for name, record in resources.items()
        if record.key != name
    ]
    errors += _check_references(settings, taxonomy, (), works, resources)[0]
    if errors:
        lines = ["Invalid project records:", *(f"- {error}" for error in errors)]
        raise ValueError("\n".join(lines))


def classification_problems(
    value: schema.Classification,
    settings: schema.ProjectSettings,
    taxonomy: Taxonomy,
    *,
    stored: schema.Classification | None = None,
    new: Mapping[str, str] = MappingProxyType({}),
) -> list[str]:
    """Return a reason per way a classification bundle leaves the project's admitted domain, none when it is admitted.

    The one validator of a classification the review decides (module notes). A list's current entries decide whether
    its field is required (`area`) or must be null, so a list of retired entries alone counts as none; `stored` is the
    work's current bundle, whose retired `area` or `method` stays admitted for that field; `new` maps the fields
    (`area`, `method`) whose value is proposed as a new entry of a list with current entries to its description, so
    the value must stand outside that list and form a `schema.VocabularyEntry` with it.
    """
    problems: list[str] = []
    tiers = {tier.key: tier.core for tier in settings.tiers}

    def scalar(name: str, given: str | None, known: Collection[str]) -> None:
        if known and given not in known:
            problems.append(f"{name} {given!r} is no {name} of the project" if given is not None else f"{name} is required: the project has {name}s")
        elif not known and given is not None:
            problems.append(f"{name} must be null: the project has no {name}")

    def listed(name: str, given: Sequence[str], known: Collection[str]) -> None:
        if unknown := [entry for entry in given if entry not in known]:
            problems.append(f"{name} {unknown} are no entries of the project")
        if len(set(given)) != len(given):
            problems.append(f"{name} repeat entries")

    def chosen(name: str, given: str | None, entries: Sequence[schema.VocabularyEntry], *, required: bool) -> None:
        active, retired = {entry.name for entry in entries if not entry.retired}, {entry.name for entry in entries if entry.retired}
        kept = name not in new and given in retired and stored is not None and getattr(stored, name) == given  # the retired value it holds
        if given is None:
            if name in new or (required and active):
                problems.append(f"{name} is required: the project lists {name}s" if name not in new else f"{name} is marked new without a value")
        elif not active and not kept:
            problems.append(f"{name} must be null: the project lists no current {name}")
        elif name in new and given in active | retired:
            problems.append(f"{name} {given!r} is marked new but stands in the project's list")
        elif name in new:
            try:
                schema.VocabularyEntry(name=given, description=new[name])
            except ValidationError as error:
                problems.append(f"{name} {given!r} is no vocabulary entry: {'; '.join(entry['msg'] for entry in error.errors(include_url=False))}")
        elif given not in active and not kept:
            problems.append(f"{name} {given!r} is no current entry of the project's list; a new value is marked new")

    scalar("tier", value.tier, tiers)
    scalar("cluster", value.cluster, {cluster.key for cluster in taxonomy.topic_clusters})
    if value.cluster is not None and (subthemes := [cluster.key for cluster in taxonomy.topic_clusters if cluster.parent == value.cluster]):
        problems.append(f"cluster {value.cluster!r} has sub-themes: name one of {subthemes}")
    listed("also_clusters", value.also_clusters, {cluster.key for cluster in taxonomy.topic_clusters})
    if (value.cluster is None and value.also_clusters) or value.cluster in value.also_clusters:
        problems.append("also_clusters hold neither the primary cluster nor any cluster without a primary")
    listed("method_tags", value.method_tags, {entry.code for entry in taxonomy.method_families})
    chosen("area", value.area, taxonomy.areas, required=True)
    chosen("method", value.method, taxonomy.methods, required=False)
    if value.contribution is None:
        problems.append("contribution is required")
    if value.method_short is not None and not value.method_short.strip():
        problems.append("method_short is blank: null when the paper names no method")
    if value.tier in tiers and value.core != tiers[value.tier]:
        problems.append(f"core must be {tiers[value.tier]}, the core of tier {value.tier}")
    return problems


def linked_folders(folder: Path) -> list[str]:
    """Return a violation for `RECORDS` and each folder of `common.paths.WRITE_FOLDERS` that is a symbolic link or holds `records/project.yaml`.

    The one check of `load_project` and `project_candidates.load`: a writer that loaded the folder under its lock writes
    only into the project it locks, never through a link into another one or into another project rooted in one of
    these folders (an entry `records/project.yaml` there, of any kind; nothing deeper is searched).
    """
    paths = [folder / name for name in (common.paths.RECORDS, *common.paths.WRITE_FOLDERS)]
    nested = f"holds {common.paths.PROJECT_FILE}, so it is another project's folder; a writer writes only into its own project"
    return [
        f"{path.relative_to(folder).as_posix()}/: {'a symbolic link; a writer writes only into real folders' if path.is_symlink() else nested}"
        for path in paths
        if path.is_symlink() or os.path.lexists(path / common.paths.PROJECT_FILE)
    ]


def _refuse_older_format(folder: Path) -> None:
    """Refuse a project of an earlier format with one message, before its files each fail for it; every other fault is the load's to list."""
    try:
        data = read_yaml(folder / common.paths.PROJECT_FILE)
    except (ValueError, OSError, yaml.YAMLError):
        return
    version = data.get("schema_version") if isinstance(data, dict) else None
    if type(version) is int and 1 <= version < schema.SCHEMA_VERSION:
        msg = f"{folder}: schema_version {version} is an older project format, no longer read by this version, which reads {schema.SCHEMA_VERSION}"
        raise ValueError(msg)


def load_project(folder: Path) -> Project:
    """Load and validate a project folder.

    Parameters
    ----------
    folder : Path
        Project folder with `records/` holding `project.yaml`, `exclusions.yaml`, `taxonomy/`, `works/` and `resources/`.

    Returns
    -------
    Project
        Settings, taxonomy, the works and resources sorted by key, the architecture extension if the folder has one and
        the exclusions.

    Raises
    ------
    ValueError
        If the folder has the layout of version 0.1.0, its `records/` is a symbolic link (`common.paths.require_records`) or
        its `schema_version` is that of an older format (each the only line of the message), a file is invalid or refused
        (`architecture.json` and its files included), `records/` or a folder writers write into holds `records/project.yaml`
        or such a folder is a symbolic link (`linked_folders`), or a reference does not resolve; the message lists every
        violation with file and field. The reference checks run on every record that loaded; a check whose target data did
        not load is skipped, and the message names the skipped checks.
    FileNotFoundError
        If `records/project.yaml` is no file, so the folder is no project folder (`common.paths.require_records`); before
        anything is read.

    """
    common.paths.require_records(folder)
    _refuse_older_format(folder)
    errors = linked_folders(folder)
    settings = _read(folder / common.paths.PROJECT_FILE, TypeAdapter(schema.ProjectSettings), errors, folder)
    taxonomy, unloaded = _read_taxonomy(folder, errors)
    works = _read_records(folder, common.paths.WORKS, schema.Work, errors)
    resources = _read_records(folder, common.paths.RESOURCES, schema.Resource, errors)
    exclusions = _read(folder / common.paths.EXCLUSIONS_FILE, TypeAdapter(list[schema.Exclusion]), errors, folder) or []  # missing: refused
    if settings is None:
        unloaded.add("project")
    if None in works.values():
        unloaded.add("works")
    reference_errors, skipped = _check_references(settings, taxonomy, unloaded, works, resources)
    errors += reference_errors
    _check_exclusions(errors, exclusions, {*works, *resources})  # a valid key is its file name
    architecture = architecture_module.load(folder, works.keys(), errors)  # a valid work key is its file name
    if errors or settings is None:
        raise _invalid(folder, errors, skipped)
    # Without a violation every file loaded and every key is its file name.
    return Project(
        settings,
        taxonomy,
        MappingProxyType({key: work for key, work in sorted(works.items()) if work is not None}),
        MappingProxyType({key: resource for key, resource in sorted(resources.items()) if resource is not None}),
        architecture,
        tuple(exclusions),
    )


# ---------------------------------------------------------------- writing
def dump_record(record: BaseModel | Sequence[BaseModel]) -> str:
    """Return the deterministic YAML of a record, or of a list of records as a taxonomy file holds it.

    The fields follow the model order, those at their default left out at every depth (one without default is always
    written, also as `null`); long strings are not wrapped, and a string with a non-printable character (a line break
    included) is one double-quoted line with escapes. A load of the dump equals the record.
    """
    records = record if isinstance(record, Sequence) else [record]
    dumped = [item.model_dump(mode="json", exclude_defaults=True) for item in records]
    data = dumped if isinstance(record, Sequence) else dumped[0]
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, default_flow_style=False, width=_NO_WRAP)


def write_record(path: Path, record: BaseModel | Sequence[BaseModel], *, temporary: Path | None = None) -> None:
    """Replace the file with the dump of the record, atomically; a new file is created.

    A live project's writer holds its lock and passes the project's slot (`common.paths.SLOT`) as `temporary`; a writer
    of a private staging tree passes None (a random temporary name). The lock is the caller's and is not checked here.
    """
    common.files.replace_text(path, dump_record(record), temporary=temporary)
