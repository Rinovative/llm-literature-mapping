"""Projection of a loaded project onto the graph and details model of the literature-network page (docs/PLAN.md sections 4.6, 4.7).

Responsibilities:
  - Give every work a node keyed by its permanent key with its `legacy_id`, and every resource, guiding question, method
    group and building block a namespaced, reversibly encoded node id (`node_id`, `split_node_id`)
  - Project the typed work relations, implementation assignments, taxonomy hierarchy and resource links as relation
    records in their stored direction (owner to named record), each addressable by owner and item, with the edge type of
    the schema's weight mappings and the evidence items that support it
  - Derive the layout edges: one per typed relation or resource link, one per identical structural membership
    (assignment or hierarchy) with all its supporting relations; a self-reference and an invalid target keep their
    relation record, get no edge and are named in the diagnostics
  - Place every work in its recorded primary cluster (the reserved Unassigned region without one), and every other node
    once by the weighted incidence of works through its declared links, with the taxonomy's cluster order as tie order
  - Give every shown item its evidence status (current, stale, unchecked or missing) with its primary locators, every
    work its bibliography status with the verifier and its classification status, and order the works chronologically
  - Serialise the projection as canonical JSON (`to_json`)

Design principles:
  - Pure: the project and the bindings stay unchanged; loading, the bindings (read-only,
    `outputs_checks.current_bindings` with `extract=False`) and publication belong to the caller
  - Only `current` is checked (`outputs_checks.checked`, D2); a stale digest or an unavailable binding never counts as
    checked, whatever the stored locator status says: `stale` is a check of the item that is not current against the
    available binding of the PDF it cites, `unchecked` an item without such a check or without that binding, `missing`
    a quote-required item whose primary locators hold no quote
  - The classification is one bundle, checked at the path `classification` through the same rule; its values are shown
    whatever its status, and the bibliography status is independent of it
  - The bibliography is one status as well (`outputs_checks.bibliography_state`): current when verified by code or by
    agent (`WorkFacts.verified_by`), else missing without a bibliography record, else stale or unchecked by the checks
    of its four paths; its four evidence items carry that status, whatever their locators say
  - The Unassigned region has the cluster key None, which no authored cluster key (a string) can take
  - A node's support in a cluster is the exact sum (`math.fsum`) of its incident weights from that cluster, so how the
    incidences group never decides a tie
  - Canonical order by stable ids (nodes, relations, evidence, edges); clusters keep the taxonomy's authored order with
    the Unassigned region last, so the same project gives byte-identical JSON

This module does NOT:
  - Load a project, read PDFs or the page-text cache, compute geometry or render a page
  - Read a work's `contribution` (not yet in the schema) or summarise a large project

Notes:
  Item paths of the evidence items: `metadata.title`, `metadata.authors`, `metadata.year`, `metadata.citation_label`
  (the bibliography), `claims.<name>`, `matrix.scope`, `matrix.cells.<column>` (a cell with a code),
  `implementations[<id>]`, `relations[<id>]`, `application_evidence[<id>]` of a work; `described_by`,
  `work_links[<id>]`, `product.setup` of a resource. An evidence item's id is `<owner node id>/<path>`.
  Relation items: `relations[<id>]` and `implementations[<id>].assignments[<block>]` of a work; `described_by` and
  `work_links[<id>]` of a resource; `guides[<question>]`, `members[<block>]`, `children[<group>]` of a method group and
  `hierarchy[<child>]` of a building block. A key that repeats in its list numbers its rows `#<n>` from 1
  (`hierarchy[K2]#1`) in the order of their content (an assignment's task, a hierarchy row's detail and evidence), so
  each row keeps its own id whatever the input order. The support of a taxonomy node is that of every node it reaches
  downwards (question to group, group to block and subgroup, block to child block), each counted once.

"""

import dataclasses
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, get_args
from urllib.parse import quote, unquote

from llm_literature_mapping.project import project_checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import outputs_checks as checks

Status = Literal["current", "stale", "unchecked", "missing"]
NodeKind = Literal["work", "resource", "question", "group", "block"]
RelationKind = Literal["relation", "assignment", "hierarchy", "resource_link"]
CLASSIFICATION = "classification"  # the check path of the whole classification bundle
_SEPARATOR = ":"  # between the kind and the encoded key of a node id; a work key never holds it
_STRUCTURAL = frozenset({"assignment", "hierarchy"})  # relation kinds whose identical memberships share one edge


@dataclass(frozen=True, slots=True)
class Labels:
    """The words of the project language for the reserved region and an unchecked classification."""

    unassigned: str
    classification_unchecked: str


_LABELS: Mapping[schema.Language, Labels] = {
    "de": Labels(unassigned="Nicht zugeordnet", classification_unchecked="Einordnung ungeprüft"),
    "en": Labels(unassigned="Unassigned", classification_unchecked="Classification unchecked"),
}


@dataclass(frozen=True, slots=True)
class LocatorView:
    """Page, place, quote and stored status of a primary locator."""

    page: int | None
    place: str | None
    quote: str | None
    status: str


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    """A shown item with its evidence status and primary locators; `id` is `<owner>/<path>`."""

    id: str
    owner: str
    path: str
    status: Status
    text: str
    locators: tuple[LocatorView, ...]


@dataclass(frozen=True, slots=True)
class WorkFacts:
    """Bibliography, classification facets and the two statuses of a work node."""

    title: str
    citation_label: str
    authors: tuple[str, ...]
    year: int | None
    date: str | None
    doi: str | None
    url: str | None
    pdf: str | None
    bibliography: Status
    verified_by: Literal["agent", "code"] | None
    classification: Status
    tier: str | None
    core: bool
    area: str | None
    method: str | None
    method_short: str | None
    method_tags: tuple[str, ...]
    also_clusters: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GraphNode:
    """A node: id, kind, record key, label, description, cluster (None: the Unassigned region) and whether it belongs to the method hierarchy."""

    id: str
    kind: NodeKind
    key: str
    legacy_id: str | None
    label: str
    description: str
    cluster: str | None
    hierarchy: bool
    resource_kind: str | None = None
    work: WorkFacts | None = None


@dataclass(frozen=True, slots=True)
class GraphRelation:
    """A relation record in its stored direction; `id` is `<owner>/<item>`, `evidence` the ids of its evidence items."""

    id: str
    owner: str
    item: str
    kind: RelationKind
    role: str
    source: str
    target: str
    type: schema.WeightKey
    text: str
    evidence: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GraphEdge:
    """A layout edge with its weight and the ids of the relation records it draws."""

    source: str
    target: str
    type: schema.WeightKey
    weight: float
    relations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Cluster:
    """A topic cluster, or the reserved Unassigned region (key None), with its node count (0: in the catalogue without geometry)."""

    key: str | None
    label: str
    short: str
    size: int


@dataclass(frozen=True, slots=True)
class Diagnostics:
    """Relation ids of self-references (no edge) and the invalid references the projection skipped."""

    self_references: tuple[str, ...]
    invalid_references: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GraphData:
    """The projection of one project: vocabulary, clusters, nodes, edges, relation and evidence details, chronology."""

    title: str
    language: schema.Language
    labels: Labels
    edge_type_weights: tuple[tuple[str, float], ...]
    clusters: tuple[Cluster, ...]
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]
    relations: tuple[GraphRelation, ...]
    evidence: tuple[EvidenceItem, ...]
    chronology: tuple[str, ...]
    diagnostics: Diagnostics


def node_id(kind: NodeKind, key: str) -> str:
    """Return the node id of a record: a work's key, else `<kind>:<key>` with the key percent-encoded."""
    return key if kind == "work" else f"{kind}{_SEPARATOR}{quote(key, safe='')}"


def split_node_id(value: str) -> tuple[NodeKind, str]:
    """Return the kind and record key of a node id (`node_id` reversed).

    Raises
    ------
    ValueError
        If the prefix names no node kind.

    """
    if _SEPARATOR not in value:
        return "work", value
    prefix, _, encoded = value.partition(_SEPARATOR)
    kind = next((known for known in get_args(NodeKind) if known == prefix and known != "work"), None)
    if kind is None:
        msg = f"node id {value!r} has no known kind prefix"
        raise ValueError(msg)
    return kind, unquote(encoded)


def _filled(text: str | None) -> bool:
    return bool(text and text.strip())


def _not_current(owner: schema.Work | schema.Resource, paths: frozenset[str], *, bound: bool) -> Status:
    """Return `stale` when the cited PDF is bound and the owner holds a check of the paths, else `unchecked`."""
    return "stale" if bound and any(check.field in paths for check in owner.checks) else "unchecked"


def _bibliography(bindings: Mapping[str, schema.EvidenceBinding], work: schema.Work) -> tuple[Status, Literal["agent", "code"] | None]:
    """Return the status of the work's whole bibliography and how it is verified (module design principles)."""
    verified_by = checks.bibliography_state(bindings, work)
    if verified_by is not None:
        return "current", verified_by
    if work.metadata.bibliography is None:
        return "missing", None
    return _not_current(work, schema.BIBLIOGRAPHIC_PATHS, bound=work.key in bindings), None


def _status(
    bindings: Mapping[str, schema.EvidenceBinding], works: Mapping[str, schema.Work], owner: schema.Work | schema.Resource, path: str
) -> Status:
    """Return the evidence status of the item at the path (module design principles)."""
    if isinstance(owner, schema.Work) and path in schema.BIBLIOGRAPHIC_PATHS:
        return _bibliography(bindings, owner)[0]
    if checks.checked(bindings, owner, path, works=works):
        return "current"
    locators = project_checks.primary_locators(owner, path)
    if project_checks.quote_required(owner, path) and not (locators and all(_filled(locator.quote) for locator in locators)):
        return "missing"
    return _not_current(owner, frozenset({path}), bound=checks.cited_work(owner, path, works) in bindings)


def _evidence(
    bindings: Mapping[str, schema.EvidenceBinding],
    works: Mapping[str, schema.Work],
    owner: schema.Work | schema.Resource,
    entries: Iterator[tuple[str, str]],
) -> Iterator[EvidenceItem]:
    """Yield the evidence item of every path and text of the owner."""
    owner_id = owner.key if isinstance(owner, schema.Work) else node_id("resource", owner.key)
    for path, text in entries:
        views = tuple(LocatorView(item.page, item.place, item.quote, item.status) for item in project_checks.primary_locators(owner, path))
        yield EvidenceItem(f"{owner_id}/{path}", owner_id, path, _status(bindings, works, owner, path), text, views)


def _work_items(work: schema.Work) -> Iterator[tuple[str, str]]:
    """Yield path and text of every shown item of the work (module notes)."""
    metadata = work.metadata
    yield "metadata.title", metadata.title
    yield "metadata.authors", "; ".join(metadata.authors)
    yield "metadata.year", "" if metadata.year is None else str(metadata.year)
    yield "metadata.citation_label", metadata.citation_label
    for name in type(work.claims).model_fields:
        if (statement := getattr(work.claims, name)) is not None:
            yield f"claims.{name}", statement.text
    if work.matrix.scope is not None:
        yield "matrix.scope", work.matrix.scope.text
    yield from ((f"matrix.cells.{column}", code) for column, code in work.matrix.cells.items() if code is not None)
    yield from ((f"implementations[{item.legacy_id}]", item.how.text) for item in work.implementations)
    yield from ((f"relations[{item.id}]", item.detail) for item in work.relations)
    yield from ((f"application_evidence[{item.id}]", item.description) for item in work.application_evidence)


def _resource_items(resource: schema.Resource) -> Iterator[tuple[str, str]]:
    """Yield path and text of every shown item of the resource (module notes)."""
    if resource.described_by is not None:
        yield "described_by", resource.described_by.reason
    yield from ((f"work_links[{link.id}]", link.reason) for link in resource.work_links)
    if resource.product is not None and resource.product.setup is not None:
        yield "product.setup", resource.product.setup.text


def _work_node(bindings: Mapping[str, schema.EvidenceBinding], work: schema.Work) -> GraphNode:
    """Return the node of a work in its recorded primary cluster, with its facts and statuses."""
    metadata, classification, bound = work.metadata, work.classification, work.key in bindings
    bibliography, verified_by = _bibliography(bindings, work)
    classified = "current" if checks.checked(bindings, work, CLASSIFICATION) else _not_current(work, frozenset({CLASSIFICATION}), bound=bound)
    facts = WorkFacts(
        title=metadata.title,
        citation_label=metadata.citation_label,
        authors=tuple(metadata.authors),
        year=metadata.year,
        date=metadata.publication_date,
        doi=metadata.doi,
        url=metadata.url,
        pdf=metadata.pdf.name if metadata.pdf is not None else None,
        bibliography=bibliography,
        verified_by=verified_by,
        classification=classified,
        tier=classification.tier,
        core=classification.core,
        area=classification.area,
        method=classification.method,
        method_short=classification.method_short,
        method_tags=tuple(classification.method_tags),
        also_clusters=tuple(classification.also_clusters),
    )
    display = work.display
    return GraphNode(
        work.key, "work", work.key, work.legacy_id, display.title, display.description or "", classification.cluster, hierarchy=False, work=facts
    )


def _nodes(project: store.Project, bindings: Mapping[str, schema.EvidenceBinding]) -> dict[str, GraphNode]:
    """Return every node by id; nodes other than works stay Unassigned until `_place`."""
    nodes = [_work_node(bindings, work) for work in project.works.values()]
    nodes += [
        GraphNode(
            node_id("resource", item.key),
            "resource",
            item.key,
            item.legacy_id,
            item.name,
            item.description,
            None,
            hierarchy=False,
            resource_kind=item.kind,
        )
        for item in project.resources.values()
    ]
    taxonomy = project.taxonomy
    entries: tuple[tuple[NodeKind, tuple[schema.GuidingQuestion | schema.MethodGroup | schema.BuildingBlock, ...]], ...] = (
        ("question", taxonomy.guiding_questions),
        ("group", taxonomy.method_groups),
        ("block", taxonomy.building_blocks),
    )
    nodes += [
        GraphNode(node_id(kind, item.id), kind, item.id, None, item.name, item.description, None, hierarchy=True)
        for kind, items in entries
        for item in items
    ]
    return {node.id: node for node in nodes}


def _items(field: str, keys: Sequence[str]) -> list[str]:
    """Return the item of each key in order, `<field>[<key>]`, numbered `#<n>` from 1 where the key repeats in the list."""
    counts: Counter[str] = Counter(keys)
    seen: Counter[str] = Counter()
    items: list[str] = []
    for key in keys:
        seen[key] += 1
        items.append(f"{field}[{key}]#{seen[key]}" if counts[key] > 1 else f"{field}[{key}]")
    return items


def _relations(project: store.Project) -> tuple[list[GraphRelation], list[str]]:
    """Return every relation record and the invalid evidence references of the block hierarchy.

    A typed relation or resource link is its own evidence item (the same `<owner>/<item>` id), an assignment the
    evidence item of its implementation, a block hierarchy step those of the implementations it names. Repeated rows
    of a key are numbered in the order of their content (module notes).
    """
    found: list[GraphRelation] = []

    def add(  # noqa: PLR0913 - the fields of one record
        kind: RelationKind,
        owner: str,
        item: str,
        role: str,
        target: str,
        weight: schema.WeightKey,
        text: str,
        evidence: tuple[str, ...] | None = None,
    ) -> None:
        identifier = f"{owner}/{item}"
        found.append(GraphRelation(identifier, owner, item, kind, role, owner, target, weight, text, (identifier,) if evidence is None else evidence))

    for work in project.works.values():
        for relation in work.relations:
            target = node_id("block", relation.target) if relation.role == "uses_block" else relation.target
            add("relation", work.key, f"relations[{relation.id}]", relation.role, target, schema.RELATION_WEIGHT_KEY[relation.role], relation.detail)
        for implementation in work.implementations:
            path = f"implementations[{implementation.legacy_id}]"
            steps = sorted(implementation.assignments, key=lambda assignment: (assignment.block, assignment.task))
            for step, item in zip(steps, _items(f"{path}.assignments", [assignment.block for assignment in steps]), strict=True):
                add("assignment", work.key, item, "assignment", node_id("block", step.block), "block", step.task, (f"{work.key}/{path}",))
    for resource in project.resources.values():
        owner = node_id("resource", resource.key)
        if (described := resource.described_by) is not None:
            add("resource_link", owner, "described_by", "describes", described.work, "describes", described.reason)
        for link in resource.work_links:
            add("resource_link", owner, f"work_links[{link.id}]", link.role, link.work, schema.RESOURCE_LINK_WEIGHT_KEY[link.role], link.reason)
    for group in project.taxonomy.method_groups:
        owner = node_id("group", group.id)
        named: tuple[tuple[str, NodeKind, list[str]], ...] = (
            ("guides", "question", group.guides),
            ("members", "block", group.members),
            ("children", "group", group.children),
        )
        for role, kind, targets in named:
            for target, item in zip(targets, _items(role, targets), strict=True):
                add("hierarchy", owner, item, role, node_id(kind, target), "hierarchy", "", ())
    implementations = {item.legacy_id: work.key for work in project.works.values() for item in work.implementations}
    invalid: list[str] = []
    for entry in project.taxonomy.building_blocks:
        owner = node_id("block", entry.id)
        rows = sorted(entry.hierarchy, key=lambda row: (row.child, row.detail, row.evidence))
        for child, item in zip(rows, _items("hierarchy", [row.child for row in rows]), strict=True):
            invalid += [f"{owner}/{item}: evidence {name!r} is no implementation" for name in child.evidence if name not in implementations]
            supporting = tuple(f"{implementations[name]}/implementations[{name}]" for name in child.evidence if name in implementations)
            add("hierarchy", owner, item, "hierarchy", node_id("block", child.child), "hierarchy", child.detail, supporting)
    return found, invalid


def _edges(relations: list[GraphRelation], nodes: Mapping[str, GraphNode], weights: Mapping[str, float]) -> tuple[list[GraphEdge], Diagnostics]:
    """Return the layout edges of the relations (one per identical structural membership) and the diagnostics."""
    routes: defaultdict[tuple[str, str, schema.WeightKey, str], list[str]] = defaultdict(list)
    loops: list[str] = []
    invalid: list[str] = []
    for relation in relations:
        if relation.target not in nodes:
            invalid.append(f"{relation.id}: target {relation.target!r} is no node")
        elif relation.source == relation.target:
            loops.append(relation.id)
        else:
            route = "" if relation.kind in _STRUCTURAL else relation.id
            routes[relation.source, relation.target, relation.type, route].append(relation.id)
    edges = [GraphEdge(source, target, kind, weights[kind], tuple(ids)) for (source, target, kind, _), ids in sorted(routes.items())]
    return edges, Diagnostics(tuple(loops), tuple(invalid))


def _reach(start: str, children: Mapping[str, set[str]]) -> list[str]:
    """Return the start and every node it reaches downwards in the hierarchy, each once, sorted."""
    seen, pending = {start}, [start]
    while pending:
        for child in children.get(pending.pop(), ()):
            if child not in seen:
                seen.add(child)
                pending.append(child)
    return sorted(seen)


def _place(nodes: dict[str, GraphNode], edges: list[GraphEdge], relations: list[GraphRelation], order: Mapping[str, int]) -> None:
    """Place every node other than a work once by the weighted incidence of works through its links (module notes)."""
    direct: defaultdict[str, list[tuple[str, float]]] = defaultdict(list)
    for edge in edges:
        for work, other in ((nodes[edge.source], nodes[edge.target]), (nodes[edge.target], nodes[edge.source])):
            if work.kind == "work" and other.kind != "work" and work.cluster is not None:
                direct[other.id].append((work.cluster, edge.weight))
    children: defaultdict[str, set[str]] = defaultdict(set)
    for relation in relations:
        if relation.kind == "hierarchy" and relation.target in nodes and relation.source != relation.target:
            parent, child = (relation.target, relation.source) if relation.role == "guides" else (relation.source, relation.target)
            children[parent].add(child)
    for identifier, node in nodes.items():
        if node.kind == "work":
            continue
        incident: defaultdict[str, list[float]] = defaultdict(list)
        for reached in _reach(identifier, children) if node.hierarchy else [identifier]:
            for cluster, weight in direct[reached]:
                incident[cluster].append(weight)
        support = {cluster: math.fsum(weights) for cluster, weights in incident.items()}  # exact: no grouping decides a tie
        if support:
            best = min(support, key=lambda cluster: (-support[cluster], order.get(cluster, len(order)), cluster))
            nodes[identifier] = dataclasses.replace(node, cluster=best)


def _chronology(work: schema.Work) -> tuple[bool, str, str]:
    """Return the chronological sort key: publication date, else year, then key; undated last."""
    metadata = work.metadata
    date = metadata.publication_date or (f"{metadata.year:04d}" if metadata.year is not None else None)
    return date is None, date or "", work.key


def project_graph(project: store.Project, bindings: Mapping[str, schema.EvidenceBinding]) -> GraphData:
    """Project a loaded project onto its graph and details model.

    Parameters
    ----------
    project : store.Project
        The validated project (`project_store.load_project`).
    bindings : Mapping[str, schema.EvidenceBinding]
        The current binding of each work's PDF by work key; a work without one has no current item
        (`outputs_checks.current_bindings`, read-only with `extract=False`).

    Returns
    -------
    GraphData
        Nodes, layout edges, relation records, evidence items and clusters in canonical order (module notes).

    """
    order = {cluster.key: index for index, cluster in enumerate(project.taxonomy.topic_clusters)}
    settings, works = project.settings, project.works
    weights: dict[str, float] = settings.edge_type_weights.model_dump()
    nodes = _nodes(project, bindings)
    relations, invalid = _relations(project)
    relations.sort(key=lambda relation: relation.id)
    edges, diagnostics = _edges(relations, nodes, weights)
    _place(nodes, edges, relations, order)
    evidence = [item for work in works.values() for item in _evidence(bindings, works, work, _work_items(work))]
    evidence += [item for resource in project.resources.values() for item in _evidence(bindings, works, resource, _resource_items(resource))]
    sizes: defaultdict[str | None, int] = defaultdict(int)
    for node in nodes.values():
        sizes[node.cluster] += 1
    labels = _LABELS[settings.language]
    clusters = [Cluster(item.key, item.label, item.short, sizes[item.key]) for item in project.taxonomy.topic_clusters]
    clusters.append(Cluster(None, labels.unassigned, labels.unassigned, sizes[None]))
    return GraphData(
        title=settings.title,
        language=settings.language,
        labels=labels,
        edge_type_weights=tuple(sorted(weights.items())),
        clusters=tuple(clusters),
        nodes=tuple(nodes[key] for key in sorted(nodes)),
        edges=tuple(edges),
        relations=tuple(relations),
        evidence=tuple(sorted(evidence, key=lambda item: item.id)),
        chronology=tuple(work.key for work in sorted(works.values(), key=_chronology)),
        diagnostics=Diagnostics(diagnostics.self_references, tuple(sorted([*invalid, *diagnostics.invalid_references]))),
    )


def to_json(graph: GraphData) -> str:
    """Return the projection as canonical JSON: sorted keys, no spaces, UTF-8 text, the weights as an object."""
    document = dataclasses.asdict(graph) | {"edge_type_weights": dict(graph.edge_type_weights)}
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
