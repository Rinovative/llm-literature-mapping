"""Projection of a loaded project onto the graph and details model of the literature-network page (REFERENCE.md section 6).

Responsibilities:
  - Project the shown works and resources only (`outputs_checks.shown_project`): an excluded one has no node, relation or edge
  - Give every work a node keyed by its permanent key with its `legacy_id`, and every resource, guiding question, method
    group and building block a namespaced, reversibly encoded node id (`node_id`, `split_node_id`)
  - Project the typed work relations, implementation assignments, taxonomy hierarchy and resource links as relation
    records in their stored direction (owner to named record), each addressable by owner and item, with the edge type of
    the schema's weight mappings and the evidence items that support it
  - Derive the layout edges: one per typed relation or resource link, one per identical structural membership
    (assignment or hierarchy) with all its supporting relations; a self-reference and an invalid target keep their
    relation record, get no edge and are named in the diagnostics
  - Place every work in its recorded primary cluster, a sub-theme's in its cluster (the reserved Unassigned region
    without one), and every other node once by the weighted incidence of works through its declared links, with the
    taxonomy's order of the topic clusters as tie order; the clusters are the topic clusters without parent, a work's
    further clusters their roots without its own, and a work of a sub-theme carries that sub-theme's label and key
    (`subtheme`, `subtheme_key`); every other node in a cluster takes by the same rule, among the works of that cluster
    that carry a sub-theme, the sub-theme with the largest support (none without such a work); a second sub-theme of
    the same cluster (`also_subtheme`, `also_subtheme_key`) is, for a work, the first sibling sub-theme among its further
    clusters and, for every other node, the runner-up by the same ranking when its support is at least `SECOND_SHARE`
    of the first one's
  - Give every shown item its evidence status (`outputs_checks.item_status`: verified, unverified or missing) with its
    primary locators and its further passages (`project_checks.supporting_locators`), every work whether its
    bibliography was found (`outputs_checks.bibliography_found`), and order the works chronologically
  - Carry the record values the page shows beside them: a work's contribution, keywords, links and method tags (its own and
    the family of its method, `schema.MethodEntry`, each once), a resource's
    provenance and links, an implementation's question and target, a guiding question's task, a relation's cited
    locator and origin, and the project's vocabulary (method families, keyword groups, tiers, the matrices with columns and codes)
    with the colouring the page starts with (`presentation.graph_colours`)
  - Serialise the projection as canonical JSON (`to_json`)

Design principles:
  - Pure: the project stays unchanged; loading and publication belong to the caller
  - The statuses follow the one rule of `outputs_checks`; the bibliography is no evidence item and the
    classification has no status, its values are shown as recorded
  - The Unassigned region has the cluster key None, which no authored cluster key (a string) can take
  - A node's support in a cluster, and in a sub-theme of its cluster, is the exact sum (`math.fsum`) of its incident
    weights from that cluster or sub-theme, so how the incidences group never decides a tie
  - Canonical order by stable ids (nodes, relations, evidence, edges); clusters keep the taxonomy's authored order with
    the Unassigned region last, so the same project gives byte-identical JSON

This module does NOT:
  - Load a project, read PDFs or the page-text cache, compute geometry or render a page
  - Summarise a large project

Notes:
  Item paths of the evidence items: `claims.<name>`, `matrix.scope`, `matrix.cells.<column>` (a cell with a code),
  `implementations[<id>]`, `relations[<id>]`, `application_evidence[<id>]` of a work; `described_by`,
  `work_links[<id>]`, `product.setup` of a resource. An evidence item's id is `<owner node id>/<path>`.
  Relation items: `relations[<id>]` and `implementations[<id>].assignments[<block>]` of a work; `described_by` and
  `work_links[<id>]` of a resource; `guides[<question>]`, `members[<block>]`, `children[<group>]` of a method group and
  `hierarchy[<child>]` of a building block. A key that repeats in its list numbers its rows `#<n>` from 1
  (`hierarchy[K2]#1`) in the order of their content (an assignment's task, a hierarchy row's detail and evidence), so
  each row keeps its own id whatever the input order. The support of a taxonomy node is that of every node it reaches
  downwards (question to group, group to block and subgroup, block to child block), each counted once.
  An evidence item's `label` is the record's own name of the item: an implementation's name, an application
  evidence's role; other items have none.

"""

import dataclasses
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, get_args
from urllib.parse import quote, unquote

from literature_evidence_map.project import project_checks
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

from . import outputs_checks as checks

Status = checks.Status  # verified, unverified or missing (`outputs_checks.item_status`)
NodeKind = Literal["work", "resource", "question", "group", "block"]
RelationKind = Literal["relation", "assignment", "hierarchy", "resource_link"]
SECOND_SHARE = 2 / 3  # smallest support of a second sub-theme relative to the first one's, boundary included (nodes other than works)
_SEPARATOR = ":"  # between the kind and the encoded key of a node id; a work key never holds it
_STRUCTURAL = frozenset({"assignment", "hierarchy"})  # relation kinds whose identical memberships share one edge


@dataclass(frozen=True, slots=True)
class Labels:
    """The words of the project language for the reserved region."""

    unassigned: str


_LABELS: Mapping[schema.Language, Labels] = {"de": Labels(unassigned="Nicht zugeordnet"), "en": Labels(unassigned="Unassigned")}


@dataclass(frozen=True, slots=True)
class LocatorView:
    """Page, place, quote and stored status of a primary locator or a further passage."""

    page: int | None
    place: str | None
    quote: str | None
    status: str


@dataclass(frozen=True, slots=True)
class EvidenceItem:
    """A shown item with its status, primary locators and further passages; `id` is `<owner>/<path>`, `label` its own name (module notes)."""

    id: str
    owner: str
    path: str
    status: Status
    text: str
    locators: tuple[LocatorView, ...]
    label: str | None = None
    supporting: tuple[LocatorView, ...] = ()  # never part of the status (`project_checks.supporting_locators`)


@dataclass(frozen=True, slots=True)
class LinkView:
    """A labelled URL of a record, with its kind where it has one."""

    label: str
    url: str
    kind: str | None


@dataclass(frozen=True, slots=True)
class WorkFacts:
    """Bibliography, whether it was found in OpenAlex or Crossref, classification facets, display terms and links of a work node."""

    title: str
    citation_label: str
    authors: tuple[str, ...]
    year: int | None
    date: str | None
    doi: str | None
    url: str | None
    pdf: str | None
    bibliography_found: bool
    tier: str | None
    core: bool
    area: str | None
    contribution: schema.Contribution | None
    method: str | None
    method_short: str | None
    method_tags: tuple[str, ...]
    also_clusters: tuple[str, ...]
    keywords: tuple[str, ...]
    specific_terms: tuple[str, ...]
    display_keywords: tuple[str, ...]
    code: tuple[LinkView, ...]
    weights: tuple[LinkView, ...]
    access: tuple[LinkView, ...]
    links_note: str | None


@dataclass(frozen=True, slots=True)
class ResourceFacts:
    """Provenance, tags and links of a resource node; `origin_url` is the origin of its description outside its links."""

    provider: str | None
    publisher: str | None
    year: int | None
    citation: str | None
    access_note: str | None
    tags: tuple[str, ...]
    links: tuple[LinkView, ...]
    origin_url: str | None


@dataclass(frozen=True, slots=True)
class GraphNode:
    """A node: id, kind, record key, label, description, cluster (None: the Unassigned region) and whether it belongs to the method hierarchy.

    `task` is the task of a guiding question; `work` and `resource` hold the facts of a work and of a resource;
    `subtheme` and `subtheme_key` the label and key of its sub-theme within the cluster (None: none), `also_subtheme`
    and `also_subtheme_key` those of a second sub-theme of the same cluster (set only beside a sub-theme, never equal
    to it).
    """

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
    resource: ResourceFacts | None = None
    task: str | None = None
    subtheme: str | None = None
    subtheme_key: str | None = None
    also_subtheme: str | None = None
    also_subtheme_key: str | None = None


@dataclass(frozen=True, slots=True)
class ImplementationFacts:
    """An implementation of a work: its id (`legacy_id`, the selector of its item path), question and own target link."""

    id: str
    work: str
    question: str
    target: LinkView | None


@dataclass(frozen=True, slots=True)
class GraphRelation:
    """A relation record in its stored direction; `id` is `<owner>/<item>`, `evidence` the ids of its evidence items.

    `cited` is the locator in the cited work of a typed relation, `origin` the origin URL of a resource's work link.
    """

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
    cited: LocatorView | None = None
    origin: str | None = None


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
class Matrix:
    """A matrix of the project: `columns` and `codes` are (key, label) and (code, meaning) pairs in authored order.

    `colours` pairs each code that has a colour with it.
    """

    label: str
    columns: tuple[tuple[str, str], ...]
    codes: tuple[tuple[str, str], ...]
    colours: tuple[tuple[str, schema.Colour], ...]


@dataclass(frozen=True, slots=True)
class Vocabulary:
    """The project's code lists the page shows: method families and keyword groups (taxonomy), tiers and the matrices (settings).

    `tiers` are (key, label, core); `matrices` stand in the order of the settings.
    `keyword_menus` holds the groups the page shows as a menu of their own (`schema.KeywordGroup.menu`), `keyword_groups` the others.
    `graph_colours` is the colouring of the works the page starts with (`presentation.graph_colours` of the settings).
    """

    method_families: tuple[tuple[str, str], ...] = ()
    keyword_groups: tuple[tuple[str, tuple[str, ...]], ...] = ()
    keyword_menus: tuple[tuple[str, tuple[str, ...]], ...] = ()
    tiers: tuple[tuple[str, str, bool], ...] = ()
    matrices: tuple[Matrix, ...] = ()
    graph_colours: Literal["year", "tier"] = "year"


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
    implementations: tuple[ImplementationFacts, ...] = ()
    vocabulary: Vocabulary = Vocabulary()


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


def _evidence(owner: schema.Work | schema.Resource, entries: Iterator[tuple[str, str, str | None]]) -> Iterator[EvidenceItem]:
    """Yield the evidence item of every path, text and label of the owner."""
    owner_id = owner.key if isinstance(owner, schema.Work) else node_id("resource", owner.key)
    for path, text, label in entries:
        views = tuple(LocatorView(item.page, item.place, item.quote, item.status) for item in project_checks.primary_locators(owner, path))
        further = tuple(LocatorView(item.page, item.place, item.quote, item.status) for item in project_checks.supporting_locators(owner, path))
        yield EvidenceItem(f"{owner_id}/{path}", owner_id, path, checks.item_status(owner, path), text, views, label, further)


def _work_items(work: schema.Work) -> Iterator[tuple[str, str, str | None]]:
    """Yield path, text and label of every shown item of the work (module notes)."""
    for name in type(work.claims).model_fields:
        if (statement := getattr(work.claims, name)) is not None:
            yield f"claims.{name}", statement.text, None
    if work.matrix.scope is not None:
        yield "matrix.scope", work.matrix.scope.text, None
    yield from ((f"matrix.cells.{column}", code, None) for column, code in work.matrix.cells.items() if code is not None)
    yield from ((f"implementations[{item.legacy_id}]", item.how.text, item.name) for item in work.implementations)
    yield from ((f"relations[{item.id}]", item.detail, None) for item in work.relations)
    yield from ((f"application_evidence[{item.id}]", item.description, item.role) for item in work.application_evidence)


def _resource_items(resource: schema.Resource) -> Iterator[tuple[str, str, str | None]]:
    """Yield path, text and label of every shown item of the resource (module notes)."""
    if resource.described_by is not None:
        yield "described_by", resource.described_by.reason, None
    yield from ((f"work_links[{link.id}]", link.reason, None) for link in resource.work_links)
    if resource.product is not None and resource.product.setup is not None:
        yield "product.setup", resource.product.setup.text, None


def _links(links: Sequence[schema.Link]) -> tuple[LinkView, ...]:
    return tuple(LinkView(link.label, link.url, link.kind) for link in links)


def _work_node(work: schema.Work, clusters: Mapping[str, schema.TopicCluster], families: Mapping[str, str]) -> GraphNode:
    """Return the node of a work in the cluster of its recorded primary cluster or sub-theme, with its facts; `families` by method name."""
    metadata, classification, display, links = work.metadata, work.classification, work.display, work.links
    primary = clusters[classification.cluster] if classification.cluster is not None else None
    cluster = None if primary is None else primary.parent or primary.key
    also = (clusters[key].parent or key for key in classification.also_clusters)
    family = families.get(classification.method or "")
    facts = WorkFacts(
        title=metadata.title,
        citation_label=metadata.citation_label,
        authors=tuple(metadata.authors),
        year=metadata.year,
        date=metadata.publication_date,
        doi=metadata.doi,
        url=metadata.url,
        pdf=metadata.pdf.name if metadata.pdf is not None else None,
        bibliography_found=checks.bibliography_found(work),
        tier=classification.tier,
        core=classification.core,
        area=classification.area,
        contribution=classification.contribution,
        method=classification.method,
        method_short=classification.method_short,
        method_tags=tuple(dict.fromkeys([*classification.method_tags, *([family] if family else [])])),
        also_clusters=tuple(key for key in dict.fromkeys(also) if key != cluster),
        keywords=tuple(display.keywords),
        specific_terms=tuple(display.specific_terms),
        display_keywords=tuple(display.display_keywords),
        code=_links(links.code),
        weights=_links(links.weights),
        access=_links(links.access),
        links_note=links.note,
    )
    sub = primary if primary is not None and primary.parent is not None else None
    # a further sub-theme of the same cluster, in authored order (sub.parent is set, so a match is a sub-theme)
    siblings = [] if sub is None else [clusters[key] for key in classification.also_clusters if key != sub.key and clusters[key].parent == sub.parent]
    second = siblings[0] if siblings else None
    return GraphNode(
        work.key,
        "work",
        work.key,
        work.legacy_id,
        display.title,
        display.description or "",
        cluster,
        hierarchy=False,
        work=facts,
        subtheme=sub.label if sub is not None else None,
        subtheme_key=sub.key if sub is not None else None,
        also_subtheme=second.label if second is not None else None,
        also_subtheme_key=second.key if second is not None else None,
    )


def _resource_node(item: schema.Resource) -> GraphNode:
    """Return the node of a resource with its facts; it stays Unassigned until `_place`."""
    facts = ResourceFacts(
        item.provider, item.publisher, item.year, item.citation, item.access_note, tuple(item.tags), _links(item.links), item.origin_url
    )
    identifier = node_id("resource", item.key)
    return GraphNode(
        identifier, "resource", item.key, item.legacy_id, item.name, item.description, None, hierarchy=False, resource_kind=item.kind, resource=facts
    )


def _nodes(project: store.Project) -> dict[str, GraphNode]:
    """Return every node by id; nodes other than works stay Unassigned until `_place`."""
    clusters = {cluster.key: cluster for cluster in project.taxonomy.topic_clusters}
    families = {method.name: method.family for method in project.taxonomy.methods if method.family is not None}
    nodes = [_work_node(work, clusters, families) for work in project.works.values()]
    nodes += [_resource_node(item) for item in project.resources.values()]
    taxonomy = project.taxonomy
    entries: tuple[tuple[NodeKind, tuple[schema.GuidingQuestion | schema.MethodGroup | schema.BuildingBlock, ...]], ...] = (
        ("question", taxonomy.guiding_questions),
        ("group", taxonomy.method_groups),
        ("block", taxonomy.building_blocks),
    )
    nodes += [
        GraphNode(
            node_id(kind, item.id),
            kind,
            item.id,
            None,
            item.name,
            item.description,
            None,
            hierarchy=True,
            task=item.task if isinstance(item, schema.GuidingQuestion) else None,
        )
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
    evidence item of its implementation and, as its text, the task of its guiding question, a block hierarchy step those
    of the implementations it names. Repeated rows of a key are numbered in the order of their content (module notes).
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
        *,
        cited: schema.Locator | None = None,
        origin: str | None = None,
    ) -> None:
        identifier = f"{owner}/{item}"
        view = None if cited is None else LocatorView(cited.page, cited.place, cited.quote, cited.status)
        supporting = (identifier,) if evidence is None else evidence
        found.append(GraphRelation(identifier, owner, item, kind, role, owner, target, weight, text, supporting, view, origin))

    tasks = {question.id: question.task for question in project.taxonomy.guiding_questions}
    for work in project.works.values():
        for relation in work.relations:
            target = node_id("block", relation.target) if relation.role == "uses_block" else relation.target
            weight = schema.RELATION_WEIGHT_KEY[relation.role]
            add("relation", work.key, f"relations[{relation.id}]", relation.role, target, weight, relation.detail, cited=relation.cited)
        for implementation in work.implementations:
            path = f"implementations[{implementation.legacy_id}]"
            steps = sorted((assignment.block, tasks[assignment.question]) for assignment in implementation.assignments)
            for (block, task), item in zip(steps, _items(f"{path}.assignments", [block for block, _ in steps]), strict=True):
                add("assignment", work.key, item, "assignment", node_id("block", block), "block", task, (f"{work.key}/{path}",))
    for resource in project.resources.values():
        owner = node_id("resource", resource.key)
        if (described := resource.described_by) is not None:
            add("resource_link", owner, "described_by", "describes", described.work, "describes", described.reason)
        for link in resource.work_links:
            weight = schema.RESOURCE_LINK_WEIGHT_KEY[link.role]
            add("resource_link", owner, f"work_links[{link.id}]", link.role, link.work, weight, link.reason, origin=link.origin_url)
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
    """Place every node other than a work once, in a cluster and its sub-themes, by the weighted incidence of works (module notes)."""
    labels = {node.subtheme_key: node.subtheme for node in nodes.values() if node.subtheme_key is not None and node.subtheme is not None}
    direct: defaultdict[str, list[tuple[str, str | None, float]]] = defaultdict(list)
    for edge in edges:
        for work, other in ((nodes[edge.source], nodes[edge.target]), (nodes[edge.target], nodes[edge.source])):
            if work.kind == "work" and other.kind != "work" and work.cluster is not None:
                direct[other.id].append((work.cluster, work.subtheme_key, edge.weight))
    children: defaultdict[str, set[str]] = defaultdict(set)
    for relation in relations:
        if relation.kind == "hierarchy" and relation.target in nodes and relation.source != relation.target:
            parent, child = (relation.target, relation.source) if relation.role == "guides" else (relation.source, relation.target)
            children[parent].add(child)
    for identifier, node in nodes.items():
        if node.kind == "work":
            continue
        links = [link for reached in (_reach(identifier, children) if node.hierarchy else [identifier]) for link in direct[reached]]
        incident: defaultdict[str, list[float]] = defaultdict(list)
        for cluster, _, weight in links:
            incident[cluster].append(weight)
        support = {cluster: math.fsum(weights) for cluster, weights in incident.items()}  # exact: no grouping decides a tie
        if support:
            best = min(support, key=lambda cluster: (-support[cluster], order.get(cluster, len(order)), cluster))
            inner: defaultdict[str, list[float]] = defaultdict(list)  # the same rule one level deeper, among the works of `best`
            for cluster, sub, weight in links:
                if cluster == best and sub is not None:
                    inner[sub].append(weight)
            sub_support = {sub: math.fsum(weights) for sub, weights in inner.items()}
            ranked = sorted(sub_support, key=lambda key: (-sub_support[key], order.get(key, len(order)), key))
            chosen = ranked[0] if ranked else None
            second = ranked[1] if len(ranked) > 1 else None
            if chosen and second:
                least = SECOND_SHARE * sub_support[chosen]
                if sub_support[second] < least and not math.isclose(sub_support[second], least):  # decimal weights: exactly the share counts
                    second = None
            nodes[identifier] = dataclasses.replace(
                node,
                cluster=best,
                subtheme=labels[chosen] if chosen else None,
                subtheme_key=chosen,
                also_subtheme=labels[second] if second else None,
                also_subtheme_key=second,
            )


def _vocabulary(project: store.Project) -> Vocabulary:
    """Return the code lists of the taxonomy and the settings in authored order."""
    taxonomy, settings = project.taxonomy, project.settings
    matrices = (
        Matrix(
            label=matrix.label,
            columns=tuple((column.key, column.label) for column in matrix.columns),
            codes=tuple((code.code, code.meaning) for code in matrix.codes),
            colours=tuple((code.code, code.colour) for code in matrix.codes if code.colour is not None),
        )
        for matrix in settings.matrices
    )
    return Vocabulary(
        method_families=tuple((item.code, item.label) for item in taxonomy.method_families),
        keyword_groups=tuple((item.group, tuple(item.terms)) for item in taxonomy.keywords if not item.menu),
        keyword_menus=tuple((item.group, tuple(item.terms)) for item in taxonomy.keywords if item.menu),
        tiers=tuple((tier.key, tier.label, tier.core) for tier in settings.tiers),
        matrices=tuple(matrices),
        graph_colours=settings.presentation.graph_colours,
    )


def _implementation(work: schema.Work, item: schema.Implementation) -> ImplementationFacts:
    target = None if item.target is None else LinkView(item.target.label, item.target.url, item.target.kind)
    return ImplementationFacts(item.legacy_id, work.key, item.question, target)


def _chronology(work: schema.Work) -> tuple[bool, str, str]:
    """Return the chronological sort key: publication date, else year, then key; undated last."""
    metadata = work.metadata
    date = metadata.publication_date or (f"{metadata.year:04d}" if metadata.year is not None else None)
    return date is None, date or "", work.key


def project_graph(project: store.Project) -> GraphData:
    """Project a loaded project onto its graph and details model.

    Parameters
    ----------
    project : store.Project
        The validated project (`project_store.load_project`).

    Returns
    -------
    GraphData
        Nodes, layout edges, relation records, evidence items and clusters in canonical order (module notes).

    """
    project = checks.shown_project(project)
    roots = [cluster for cluster in project.taxonomy.topic_clusters if cluster.parent is None]  # sub-themes join their cluster
    order = {cluster.key: index for index, cluster in enumerate(project.taxonomy.topic_clusters)}  # tie order of clusters and sub-themes
    settings, works = project.settings, project.works
    weights: dict[str, float] = settings.edge_type_weights.model_dump()
    nodes = _nodes(project)
    relations, invalid = _relations(project)
    relations.sort(key=lambda relation: relation.id)
    edges, diagnostics = _edges(relations, nodes, weights)
    _place(nodes, edges, relations, order)
    evidence = [item for work in works.values() for item in _evidence(work, _work_items(work))]
    evidence += [item for resource in project.resources.values() for item in _evidence(resource, _resource_items(resource))]
    sizes: defaultdict[str | None, int] = defaultdict(int)
    for node in nodes.values():
        sizes[node.cluster] += 1
    labels = _LABELS[settings.language]
    clusters = [Cluster(item.key, item.label, item.short, sizes[item.key]) for item in roots]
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
        implementations=tuple(
            sorted((_implementation(work, item) for work in works.values() for item in work.implementations), key=lambda item: item.id)
        ),
        vocabulary=_vocabulary(project),
    )


def to_json(graph: GraphData) -> str:
    """Return the projection as canonical JSON: sorted keys, no spaces, UTF-8 text, the weights as an object."""
    document = dataclasses.asdict(graph) | {"edge_type_weights": dict(graph.edge_type_weights)}
    record = schema.Colour.model_dump  # a matrix colour is the one record of the schema a projection holds
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False, default=record)
