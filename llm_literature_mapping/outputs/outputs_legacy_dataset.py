"""Projection of a migrated project onto the data payloads of its revised legacy graph page (docs/PLAN.md section 4.6).

Responsibilities:
  - Build the page's `dataset` object, the semantic parts of `clusterAtlas` (`of`, `also`, group `key`, `label`, `short`,
    `size`), the `paperWebAccess` constant and the matrix legend from the records of a project
  - Map matrix cells back to the page's conservation keys through the inverted `graph_columns` of the migration config
  - Mark every shown statement, relation and resource text whose item the review has not checked against the current PDF
    (`outputs_checks.checked`), and the paper title of every work whose bibliography is not checked, with the marker of
    the project language (D2); a title verified by agent on its page images carries the agent's marker instead, one
    evidenced by code none (`title_marker`, the one title rule of the projection and the round trip)
  - Derive the matrix legend (`derive_legend`) and the relations of each relation table in legacy order
    (`legacy_relations`), name the tables the renderer walks in array order with their row identity (`row_key`) and
    write a link as the page does (`link_row`)

Design principles:
  - The records are the source; the legacy sidecar (`reports/legacy_unmapped.json`) supplies only what no record holds:
    date keys, guide groups, method branches and paths, the non-work entries of `clusterAtlas.of` and `.also` and the
    resource and connection sources; a sidecar entry the projection does not consume is refused
  - A reviewed project keeps every legacy row in place: a relation without legacy position, or whose legacy kind no
    longer fits its role, follows the legacy rows of its table, and several application evidences of a work join into
    the page's one note; a work without sidecar date key is refused, as the bridge cannot place a new work (new works
    reach the graph with P3)
  - The component labels of an inheritance row come from `relation.legacy`, a resource or connection source outside
    the sidecar from the record's `origin_url`; alternatives are never read
  - PDF targets point to the filed PDF under `pdf_base`, a path relative to the output page; an implementation without
    own target or filed PDF points to its work's web page (`metadata.url`, else the DOI link), one without any is
    refused; both access tables hold the union `links.access`; a missing record text becomes the page's empty string,
    a cell without code `EMPTY_CELL`
  - Pure: the inputs stay unchanged and the same inputs give the same payloads

This module does NOT:
  - Read or write a page, keep the page layout (group geometry and colour, `basis`, `positions`) or compare payloads
  - Serve projects that were not migrated from a legacy page: the sidecar and the legacy ids are required

Notes:
  The D2 marker by the item path whose check decides (`outputs_checks.checked`): implementation `how` and `transfer` by
  `implementations[<legacy_id>]`, the claims in `paperLabels` by `claims.<name>`, `conservationScope` by `matrix.scope`,
  the description in `drumEvidence` by `application_evidence[<id>]`. Relation texts the renderer shows by
  `relations[<id>]`: `edges[].d`, `additionalPaperRoles[].d` (evidence of a paper pair), `inheritance[].detail` (a
  transfer record) and `componentUses[].how` (evidence and work views). Resource texts by the resource's item,
  `resources[].workReason` by `described_by` and `resources[].connections[].reason` by `work_links[<id>]` of its link.
  `papers[].title` by the whole bibliography (all four bibliographic fields, `outputs_checks.bibliography_state`): bare
  when evidenced by code, `outputs_checks.AGENT_MARKERS` when verified by agent, the D2 marker when unverified
  (`title_marker`), then ` [<label>]` of `outputs_checks.CLASSIFICATION_LABELS` while the work's classification is
  not checked, the one visible per-work label of an unchecked or stale classification, outside the method, area, core,
  tag and cluster values the page filters and lays out by; `papers[].id`, `cite`, `year` and the ordering fields stay data.
  `componentHierarchy[].d` stays unmarked: a taxonomy description without locator, not a statement about a paper.
  Relation rows keep the legacy order by `legacy.index`; only `edges` rows write it back as `idx`. A relation keeps
  its legacy kind and position only where the kind fits its role: `component_use` for role `uses_block` (a block
  target), any other kind for another role (a work target). A fitting `legacy` without `index` keeps its kind; a
  relation without `legacy` or whose kind no longer fits is a `component_use` for role `uses_block` and an `edge`
  otherwise. Rows without legacy position follow the legacy rows of their table by relation id number (project work
  order on a tie), an `edges` row without `idx`.
  Several application evidences give one note: their distinct roles joined by ` / `, their descriptions (each marked by
  its own check) joined by ` | `, their pages in entry order without repeats; one evidence gives its own values.
  Combined codes (`B+M`) get their own legend entry, because the page's renderer is not changed: the page makes one
  filter checkbox per legend entry and matches a cell exactly, so the checkbox of `B` does not match a `B+M` cell.
  This limitation stays until P3's HTML generator replaces this bridge.

"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import outputs_checks as checks

EMPTY_CELL = "keine Angabe"  # the page's reading of a matrix cell without code; the legend keeps the template's label
PDF_LABEL = "Original-PDF"  # label of a PDF target, as the page writes it
WEB_LABEL = "Publikationsseite"  # label of a web target, as the page writes it
MARKERS: Mapping[str, str] = MappingProxyType({"de": " [ungeprüft]", "en": " [unverified]"})  # D2 marker by project language
ORDERED_TABLES = ("papers", "ideas", "resources", "guides", "methodGroups", "componentHierarchy")  # walked in array order
CLAIMS: Mapping[str, str] = MappingProxyType(  # Claims field -> paperLabels field
    {name: name for name in ("result", "limit", "use", "setup", "hardware", "release", "role", "takeaway")} | {"deck_use": "deckUse"},
)
_CONNECTION_TYPES: Mapping[str, str] = MappingProxyType(
    {"uses": "uses", "describes": "describes", "implements": "implements", "method_reference": "methodReference"},
)
_RESOURCE_KINDS: Mapping[str, str] = MappingProxyType({"industrial": "industry"})  # record kind -> the page's kind where they differ
_DATASET_KEYS = (  # the dataset's keys in the order the legacy page writes them
    *("papers", "ideas", "physics", "edges", "comparisons", "inheritance", "methodNames", "componentUses", "resources", "paperLabels"),
    *("guides", "conservationScope", "additionalPaperRoles", "methodBranches", "methodDescriptions", "componentHierarchy", "drumEvidence"),
    *("keywordGroups", "methodGroups", "methodPaths", "appendedApproaches", "availability", "publicationAccess", "paperTiers"),
)
RELATION_TABLES: Mapping[str, str] = MappingProxyType(  # legacy relation kind -> its table
    {"edge": "edges", "additional_role": "additionalPaperRoles", "inheritance": "inheritance", "component_use": "componentUses"},
)


@dataclass(frozen=True, slots=True)
class PagePayloads:
    """The data payloads of a legacy graph page.

    Attributes
    ----------
    dataset : Mapping[str, Any]
        Object of the `<script id="dataset">` element.
    cluster_atlas : Mapping[str, Any]
        Object of `clusterAtlas`; a projection holds only `groups` (key, label, short, size), `of` and `also`.
    web_access : Mapping[str, Any]
        Object of `paperWebAccess`.
    legend : Mapping[str, str]
        Object of `evidenceNames`, matrix code to label; a projection lacks the entry of `EMPTY_CELL`.

    """

    dataset: Mapping[str, Any]
    cluster_atlas: Mapping[str, Any]
    web_access: Mapping[str, Any]
    legend: Mapping[str, str]


def _anchor(locator: schema.Locator) -> dict[str, Any]:
    return {"pg": locator.page, "label": locator.place or ""}


def _position(relation: schema.Relation) -> tuple[schema.LegacyEdgeKind, int | None]:
    """Return the legacy kind and index of a relation's row (module notes): its legacy ones where the kind fits its role, else its role's kind."""
    kind: schema.LegacyEdgeKind = "component_use" if relation.role == "uses_block" else "edge"
    legacy = relation.legacy
    if legacy is not None and (legacy.kind == "component_use") == (kind == "component_use"):
        return legacy.kind, legacy.index
    return kind, None


class _Sidecar:
    """The legacy sidecar; every entry must be consumed once the projection is done."""

    def __init__(self, entries: Mapping[str, Any]) -> None:
        self.entries, self.used = dict(entries), set[str]()

    def get(self, key: str) -> Any:  # noqa: ANN401 - any JSON value
        if key in self.entries:
            self.used.add(key)
        return self.entries.get(key)

    def need(self, key: str) -> Any:  # noqa: ANN401 - any JSON value
        if key not in self.entries:
            msg = f"legacy sidecar lacks {key}"
            raise ValueError(msg)
        return self.get(key)

    def nodes(self, prefix: str) -> dict[str, Any]:
        """Return the entries under the prefix by the rest of their key."""
        return {key.removeprefix(prefix): self.get(key) for key in list(self.entries) if key.startswith(prefix)}

    def check_consumed(self) -> None:
        if unused := sorted(set(self.entries) - self.used):
            msg = f"legacy sidecar holds {len(unused)} entries the bridge cannot place, e.g. {unused[:5]}"
            raise ValueError(msg)


class _Projector:
    """State of one projection: the project, the sidecar, the inverted columns, the legacy ids and the current bindings."""

    def __init__(
        self,
        project: store.Project,
        sidecar: Mapping[str, Any],
        graph_columns: Mapping[str, str],
        pdf_base: str,
        bindings: Mapping[str, schema.EvidenceBinding],
    ) -> None:
        self.project, self.sidecar, self.pdf_base, self.bindings = project, _Sidecar(sidecar), pdf_base, bindings
        self.marker = MARKERS[project.settings.language]
        self.columns = {column: name for name, column in graph_columns.items()}  # matrix column -> page conservation key
        self.legacy = {key: work.legacy_id for key, work in project.works.items()}
        self.blocks = {block.id: block.name for block in project.taxonomy.building_blocks}

    def mark(self, text: str, owner: schema.Work | schema.Resource, path: str) -> str:
        """Return the text with the D2 marker unless the item at the path is checked against the current PDF."""
        return text if checks.checked(self.bindings, owner, path) else text + self.marker

    def text(self, statement: schema.Statement | None, owner: schema.Work, path: str) -> str:
        """Return the statement text, marked unless its item is checked; an absent statement is empty."""
        return "" if statement is None else self.mark(statement.text, owner, path)

    def pdf(self, work: schema.Work) -> str:
        return self.pdf_base + work.metadata.pdf.name if work.metadata.pdf else ""

    def paper(self, work: schema.Work) -> dict[str, Any]:
        metadata, classification, display, links = work.metadata, work.classification, work.display, work.links
        if unknown := sorted(set(work.matrix.cells) - set(self.columns)):
            msg = f"work {work.key}: matrix columns {unknown} have no conservation key in graph_columns"
            raise ValueError(msg)
        if (date := f"papers[{work.legacy_id}].dateKey") not in self.sidecar.entries:
            msg = f"work {work.key}: the legacy sidecar holds no {date}, so the bridge cannot place it; new works reach the graph with P3"
            raise ValueError(msg)
        return {
            "id": work.legacy_id,
            "cite": metadata.citation_label,
            "title": metadata.title + title_marker(self.bindings, work, self.project.settings.language),  # id, cite and year stay data
            "year": metadata.year,
            "method": classification.method,
            "area": classification.area or "",
            "web": metadata.url or "",
            "pdf": self.pdf(work),
            "tableSlide": display.deck_slide,
            "core": classification.core,
            "code": links.code_status or "",
            "weights": links.weights_status or "",
            "conservation": {name: work.matrix.cells.get(column) or EMPTY_CELL for column, name in self.columns.items()},
            "shortMethod": classification.method_short or "",
            "tags": list(classification.method_tags),
            "publicationDate": metadata.publication_date or "",
            "dateKey": self.sidecar.get(date),
            "dateRank": display.date_rank,
        }

    def idea(self, work: schema.Work, item: schema.Implementation) -> dict[str, Any]:
        row = {
            "id": item.legacy_id,
            "paperId": work.legacy_id,
            "name": item.name,
            **{name: getattr(item, field) or "" for name, field in (("kind", "kind"), ("family", "family"), ("subfamily", "subfamily"))},
            **{name: getattr(item, field) or "" for name, field in (("modelFamily", "model_family"), ("variant", "variant"))},
            "additionalFamilies": list(item.additional_families),
            "question": item.question,
            "specificQuestion": item.specific_question or "",
            "how": self.text(item.how, work, f"implementations[{item.legacy_id}]"),
            "transfer": self.text(item.transfer, work, f"implementations[{item.legacy_id}]"),
            "task": item.task,
            "physics": list(item.physics),
            "transferPhysics": list(item.transfer_physics),
            "paperPage": item.how.locator.page,
            "paperSpot": item.how.locator.place or "",
        }
        return row | {"target": self.target(work, item)}

    def target(self, work: schema.Work, item: schema.Implementation) -> dict[str, Any]:
        """Return the target of an implementation: its own, else the filed PDF, else the work's web page; none is refused."""
        metadata = work.metadata
        if item.target is not None:
            return link_row(item.target)
        if metadata.pdf is not None:
            return {"url": self.pdf(work), "kind": "pdf", "label": PDF_LABEL}
        if web := metadata.url or (f"https://doi.org/{metadata.doi}" if metadata.doi else None):
            return {"url": web, "kind": "web", "label": WEB_LABEL}
        msg = f"work {work.key}: implementation {item.legacy_id} has no target, no filed PDF and no web link (url or doi)"
        raise ValueError(msg)

    def edge(self, work: schema.Work, relation: schema.Relation) -> dict[str, Any]:
        row: dict[str, Any] = {"f": self.legacy[relation.target], "to": work.legacy_id, "t": relation.role, "pg": relation.citing.page}
        row |= {"d": self.mark(relation.detail, work, f"relations[{relation.id}]"), "citingAnchor": _anchor(relation.citing)}
        if relation.cited is not None:
            row["sourceAnchor"] = _anchor(relation.cited)
        if (position := _position(relation))[0] == "edge" and position[1] is not None:
            row["idx"] = position[1]
        return row

    def inheritance(self, work: schema.Work, relation: schema.Relation) -> dict[str, Any]:
        """Return an inheritance row; an endpoint is its implementation where the record names one, otherwise its work."""
        legacy, cited = relation.legacy or schema.RelationLegacy(kind="inheritance"), relation.cited
        row: dict[str, Any] = {"toIdea": legacy.to_implementation} if legacy.to_implementation else {"citing": work.legacy_id}
        row |= {"fromIdea": legacy.from_implementation} if legacy.from_implementation else {"cited": self.legacy[relation.target]}
        detail = self.mark(relation.detail, work, f"relations[{relation.id}]")
        row |= {"page": relation.citing.page, "detail": detail, "citingLabel": relation.citing.place or ""}
        row |= {"sourcePage": cited.page if cited else None, "sourceLabel": (cited.place if cited else None) or ""}
        if legacy.from_label is not None or legacy.to_label is not None:
            row |= {"fromLabel": legacy.from_label, "toLabel": legacy.to_label}
        return row

    def relation(self, work: schema.Work, relation: schema.Relation, kind: str) -> dict[str, Any]:
        if kind == "inheritance":
            return self.inheritance(work, relation)
        if kind == "component_use":
            citing, block, how = relation.citing, self.blocks[relation.target], self.mark(relation.detail, work, f"relations[{relation.id}]")
            return {"paper": work.legacy_id, "group": block, "pg": citing.page, "label": citing.place or "", "how": how}
        return self.edge(work, relation)

    def relations(self) -> dict[str, list[dict[str, Any]]]:
        """Return the four relation tables in legacy order."""
        found = legacy_relations(self.project)
        return {RELATION_TABLES[kind]: [self.relation(work, relation, kind) for work, relation in rows] for kind, rows in found.items()}

    def resource(self, resource: schema.Resource) -> dict[str, Any]:
        legacy = resource.legacy_id or resource.key
        path = f"resources[{legacy}]"
        kind = _RESOURCE_KINDS.get(resource.kind, resource.kind)
        row: dict[str, Any] = {"id": legacy, "resource": resource.name, "kind": kind, "description": resource.description}
        row |= {"links": [link_row(link) for link in resource.links], "provider": resource.provider or ""}
        optional = {"publisher": resource.publisher, "year": resource.year, "cite": resource.citation, "accessNote": resource.access_note}
        row |= {name: value for name, value in optional.items() if value is not None} | ({"tags": list(resource.tags)} if resource.tags else {})
        if (described := resource.described_by) is not None:
            reason = self.mark(described.reason, resource, "described_by")
            row |= {"work": self.legacy[described.work], "workReason": reason, "pg": described.locator.page}
        if source := self.sidecar.get(f"{path}.source") or resource.origin_url:
            row["source"] = source
        connections = []
        for index, link in enumerate(resource.work_links):
            connection: dict[str, Any] = {"work": self.legacy[link.work], "type": _CONNECTION_TYPES[link.role]}
            connection["reason"] = self.mark(link.reason, resource, f"work_links[{link.id}]")
            connection |= {"pg": link.locator.page} if link.locator.page is not None else {}
            if source := self.sidecar.get(f"{path}.connections[{index}].source") or link.origin_url:
                connection["source"] = source
            connections.append(connection)
        return row | {"connections": connections}

    def taxonomy(self) -> dict[str, Any]:
        taxonomy = self.project.taxonomy
        descriptions = {item.id: item.description for item in taxonomy.guiding_questions if item.description}
        descriptions |= {item.id: item.description for item in taxonomy.building_blocks if item.description}
        return {
            "physics": {item.code: item.label for item in taxonomy.physics},
            "methodNames": {item.code: item.label for item in taxonomy.method_families},
            "guides": [
                {"id": item.id, "name": item.name, "task": item.task, "groups": self.sidecar.need(f"guides[{item.id}].groups")}
                for item in taxonomy.guiding_questions
            ],
            "methodBranches": self.sidecar.need("methodBranches"),
            "methodDescriptions": descriptions,
            "componentHierarchy": [
                {"a": child.child, "b": block.id, "d": child.detail, "evidence": list(child.evidence)}
                for block in taxonomy.building_blocks
                for child in block.hierarchy
            ],
            "keywordGroups": {item.group: list(item.terms) for item in taxonomy.keywords},
            "methodGroups": [item.model_dump(mode="json") for item in taxonomy.method_groups],
            "methodPaths": self.sidecar.need("methodPaths"),
            "appendedApproaches": [block.name for block in taxonomy.building_blocks if block.appended],
        }

    def labels(self, work: schema.Work) -> dict[str, Any]:
        display = work.display
        row = {"title": display.title, "keywords": list(display.keywords), "specificTerms": list(display.specific_terms)}
        row |= {"displayKeywords": list(display.display_keywords), "description": display.description or ""}
        claims = {name: (getattr(work.claims, field), f"claims.{field}") for field, name in CLAIMS.items()}
        row |= {name: self.text(statement, work, path) for name, (statement, path) in claims.items() if statement is not None}
        return row | ({"detailSlide": display.detail_slide} if display.detail_slide is not None else {})

    def evidence(self, work: schema.Work) -> dict[str, Any] | None:
        """Return the drumEvidence note of a work (module notes), each description marked by its own check; None without evidence."""
        items = work.application_evidence
        if not items:
            return None
        pages = [locator.page for item in items for locator in item.locators]
        roles = " / ".join(dict.fromkeys(item.role for item in items))
        descriptions = " | ".join(self.mark(item.description, work, f"application_evidence[{item.id}]") for item in items)
        return {"pages": pages if len(items) == 1 else list(dict.fromkeys(pages)), "role": roles, "description": descriptions}

    def works(self) -> dict[str, Any]:
        works = list(self.project.works.values())
        access = {work.legacy_id: [link_row(link) for link in work.links.access] for work in works if work.links.access}
        evidence = {work.legacy_id: entry for work in works if (entry := self.evidence(work)) is not None}
        return {
            "papers": [self.paper(work) for work in works],
            "ideas": [self.idea(work, item) for work in works for item in work.implementations],
            "comparisons": {
                item.legacy_id: [{"task": row.task, "approach": self.blocks[row.block]} for row in item.assignments]
                for work in works
                for item in work.implementations
            },
            "resources": [self.resource(resource) for resource in self.project.resources.values()],
            "paperLabels": {work.legacy_id: self.labels(work) for work in works},
            "conservationScope": {
                work.legacy_id: self.text(work.matrix.scope, work, "matrix.scope") for work in works if work.matrix.scope is not None
            },
            "drumEvidence": evidence,
            "availability": {
                work.legacy_id: {name: [link_row(link) for link in getattr(work.links, name)] for name in ("code", "weights")}
                | {"note": work.links.note or ""}
                for work in works
            },
            "publicationAccess": access,
            "paperTiers": {work.legacy_id: work.classification.tier or "" for work in works},
        }

    def atlas(self) -> dict[str, Any]:
        works = self.project.works.values()
        cluster_of = {work.legacy_id: work.classification.cluster for work in works if work.classification.cluster is not None}
        cluster_of |= self.sidecar.nodes("clusterAtlas.of.")
        also = {work.legacy_id: list(work.classification.also_clusters) for work in works} | self.sidecar.nodes("clusterAtlas.also.")
        sizes = Counter(cluster_of.values())
        clusters = self.project.taxonomy.topic_clusters
        groups = {item.key: {"key": item.key, "label": item.label, "short": item.short, "size": sizes[item.key]} for item in clusters}
        return {"groups": groups, "of": cluster_of, "also": also}


def title_marker(bindings: Mapping[str, schema.EvidenceBinding], work: schema.Work, language: str) -> str:
    """Return the marker after a paper title (module notes): by its bibliography's state, then the label of an unchecked classification."""
    state = checks.bibliography_state(bindings, work)
    marker = "" if state == "code" else (checks.AGENT_MARKERS if state else MARKERS)[language]
    return marker + ("" if checks.checked(bindings, work, "classification") else f" [{checks.CLASSIFICATION_LABELS[language]}]")


def link_row(link: schema.Link) -> dict[str, Any]:
    """Return a link as the page writes it: label and url, and its kind where it has one."""
    return {"label": link.label, "url": link.url} | ({"kind": link.kind} if link.kind is not None else {})


def row_key(table: str, row: Mapping[str, Any]) -> str:
    """Return the identity of a row of an ordered table: its `id`, in `componentHierarchy` `<parent>><child>`."""
    return f"{row.get('b')}>{row.get('a')}" if table == "componentHierarchy" else str(row.get("id"))


def legacy_relations(project: store.Project) -> dict[str, list[tuple[schema.Work, schema.Relation]]]:
    """Return the relations of each legacy relation kind with their works, in table order (module notes).

    The rows with a legacy position come first by `legacy.index`, then the rows without one by relation id number
    (project work order on a tie).
    """
    found: dict[str, list[tuple[tuple[int, int, int], schema.Work, schema.Relation]]] = {kind: [] for kind in RELATION_TABLES}
    for position, work in enumerate(project.works.values()):
        for relation in work.relations:
            kind, index = _position(relation)
            order = (0, index, 0) if index is not None else (1, int(relation.id[1:]), position)
            found[kind].append((order, work, relation))
    return {kind: [(work, relation) for _, work, relation in sorted(rows, key=lambda row: row[0])] for kind, rows in found.items()}


def derive_legend(project: store.Project) -> dict[str, str]:
    """Return the matrix legend of a project, without the empty-cell entry.

    Each code is labelled with its meaning up to the first `:`, in code-list order; then every combined code that occurs
    in a cell follows, sorted, labelled with the labels of its parts joined by ` + `.
    """
    matrix = project.settings.matrix
    single = {code.code: code.meaning.split(":", 1)[0].strip() for code in (matrix.codes if matrix else [])}
    cells = {cell for work in project.works.values() for cell in work.matrix.cells.values() if cell and "+" in cell}
    return single | {cell: " + ".join(single[part] for part in cell.split("+")) for cell in sorted(cells)}


def project_payloads(
    project: store.Project,
    sidecar: Mapping[str, Any],
    *,
    graph_columns: Mapping[str, str],
    pdf_base: str,
    bindings: Mapping[str, schema.EvidenceBinding],
) -> PagePayloads:
    """Project the records of a migrated project onto the payloads of its revised legacy graph page.

    Parameters
    ----------
    project : store.Project
        The loaded project.
    sidecar : Mapping[str, Any]
        The project's `reports/legacy_unmapped.json`: legacy values by legacy path.
    graph_columns : Mapping[str, str]
        The migration config's map of page conservation key to matrix column, inverted here.
    pdf_base : str
        Prefix of a filed PDF's name in a PDF target, relative to the output page (`../pdfs/`).
    bindings : Mapping[str, schema.EvidenceBinding]
        Current binding of each work's PDF by work key (`outputs_checks.current_bindings`); a text is unmarked only
        when its item is checked against the binding of the work it cites.

    Returns
    -------
    PagePayloads
        Dataset, the semantic parts of the atlas, the web access and the legend without the empty-cell entry.

    Raises
    ------
    ValueError
        If the sidecar lacks a required entry or holds one the projection does not place, a work has no sidecar date key
        (a new work reaches the graph with P3), a record cell has no conservation key, or an implementation has no target,
        no filed PDF and no web link.

    """
    projector = _Projector(project, sidecar, graph_columns, pdf_base, bindings)
    works, taxonomy, relations = projector.works(), projector.taxonomy(), projector.relations()
    parts = works | taxonomy | relations
    dataset = {name: parts[name] for name in _DATASET_KEYS}
    atlas = projector.atlas()
    projector.sidecar.check_consumed()
    legend = derive_legend(project)
    return PagePayloads(dataset, atlas, dict(works["publicationAccess"]), legend)
