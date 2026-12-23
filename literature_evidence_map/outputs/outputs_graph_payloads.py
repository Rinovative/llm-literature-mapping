"""Adapter from the projection and the overview geometry onto the payloads the literature-network renderer reads (REFERENCE.md section 6).

Responsibilities:
  - Map a projection (`outputs_graph_data`) and its overview geometry (`outputs_graph_layout`) onto the renderer's
    `dataset`, `clusterAtlas`, `paperWebAccess` and matrices with their legends (`page_payloads`)
  - Add what the renderer needs beyond those tables: the build-time positions, regions, captions and routes of the
    geometry, the evidence status of every shown item with its locators, the contribution of a work, the
    colouring the page starts with (`ui.paperColors`, year or tier) and the project's labels in its language
  - Add the project's architecture extension as `architecture` when it has one (module notes)

Design principles:
  - Pure and deterministic: the inputs stay unchanged, every mapping is ordered, the same inputs give the same payloads
  - The adapter adds no data of its own: every value is a projection or geometry value, a fixed word of the project
    language, or derived from them by the rules in the notes
  - Page ids are the projection's node ids, so the geometry, the atlas and the rows join without a translation table
  - Only fields the renderer reads are written

This module does NOT:
  - Load a project, compute statuses or geometry, or render or write the page (`outputs_graph_page`)

Notes:
  Rules of the payloads:
    1. Ids: every row, key and reference uses the projection's node id (work key, `resource:`, `question:`,
      `group:`, `block:` plus the encoded key), not the record's `legacy_id`; assignment (`comparisons`) and component-use
      rows carry their block's node id in `block`, its name only for display. `blocks` lists every block of the
      projection (id and name), also one that no row names, so each node of the geometry has a page kind.
    2. Texts and titles are bare, without a status marker (` [unverified]`, the bibliography label); the status fields
      of `outputs_checks` carry the state: `bibliographyFound` and `contribution` on a
      paper, `item` (the evidence item id) on every relation, idea, use and resource connection row (`workItem` for a
      resource's describing work), and `evidence` (owner -> items with path, label, text, status, locators and further passages `supporting`, each
      passage with its stored status); a place equal to the store's fallback `page <page>` is sent empty; a derived
      idea target's label is the word of the project language.
    3. Matrices: a paper's `matrix` holds the cells of every matrix by column key, which only one matrix has; the empty
      cell keeps `EMPTY_CELL` with a label of the project language; `ui.matrices` lists the matrices in the order of the
      settings, each with its `label`, `columns`, `legend` (its own codes and combined cells) and `codeColours`, which
      maps each code that has a colour to its `light` and `dark` value. The label of a cell's evidence item names the
      matrix of its column, that of the scope the matrix only when the project has just one.
    4. Derived values: `dateKey` from the publication date (YYYYMMDD, YYYYMM00, else year * 10000,
      else 0), `dateRank` from the projection's chronology (newest first), `methodPaths` from the hierarchy relations
      (question <- guiding group that is no child of another of its groups, then child groups down to the member
      blocks that hold an assignment of the question's task, sorted), the atlas entries of non-work nodes
      from the projection's placement; `basis`, guide `groups` and `methodBranches` are not written.
    5. Relation tables: per (work, target) pair the relation with the smallest id is the `edges` row, later ones are
      `additionalPaperRoles` rows; role `adopts` is an `inheritance` row (without implementation endpoints
      and component labels), role `uses_block` a `componentUses` row; rows, also a resource's connections, are in
      relation-id order and assignment rows of an implementation in (block, task) order; a relation the projection
      diagnoses as a self-reference has no row, so the page draws no edge for it.
    6. Resource sources: a row's `source` is the resource's `origin_url`, a connection's its link's origin.
    7. A PDF link is `pdf_base` plus the PDF's path below `pdfs/` (`pdf_paths`), percent-encoded with `/` kept; without
      `pdf_base`, or for a PDF record without a file in `pdf_paths`, no PDF link is written.
    8. Fields the renderer does not read are not written (`methodBranches`, task and transfer fields,
      `tableSlide`, code and weight states, further claims, slide fields, method group guides, members and children,
      `publicationAccess`).
    9. The resource kind is the record's (`industrial`); the renderer keys its shapes by it.
  Atlas: `groups` holds one entry per region of the geometry (page key: the cluster key, the Unassigned region under
  `outputs_graph_layout.unassigned_key`) with its centre (`x`, `y`, where the page moves its camera), its `outline`
  (list of [x, y]), its caption (lines and box; the page paints it at a fixed screen size) and the colour of its index
  in the taxonomy order; `subregions` holds one entry per sub-theme region of the geometry by sub-theme key (label, the
  page key and colour of its cluster, the `outline`, the caption `anchor` [x, y] and its caption lines, which the page
  paints only when zoomed in, the last line just above the anchor); `of` maps every node to its page key, `also` every
  work to its further clusters, `sub` every node of a sub-theme to that sub-theme's label (`<label> · <second label>`
  with a second sub-theme), `positions` every node to its centre, `labels` every labelled node to its label lines,
  their roles and its box (`labelMetrics`: the font size, line height and halo of every role); `paths` are the
  geometry's routes by `<source>|<target>`.
  Architecture: the document of `project_architecture` with its aliases, without unset (null) optional values, its figure
  paths and `manual_figures`; module, variant and basis work links keep only the works the projection shows, so the
  exclusions apply; `figures` maps each stage and manual-only module to its SVG text and `lanes.svg` holds the lane
  diagram, both inline, so they take the page's palette offline. The geometry never sees the extension.

"""

import copy
import re
from collections import defaultdict
from collections.abc import Collection, Mapping
from typing import Any
from urllib.parse import quote

from literature_evidence_map.project import project_architecture as architecture_module
from literature_evidence_map.project import project_schema as schema

from . import outputs_checks as checks
from . import outputs_graph_data as graph_data
from . import outputs_graph_layout as graph_layout

EMPTY_CELL = "keine Angabe"  # the renderer's key of a matrix cell without code
CLUSTER_COLOURS = 8  # cluster palette of the CSS asset (`--graph-cluster-<i>`), repeated beyond
TIER_COLOURS = 5  # tier palette of the CSS asset (`--graph-tier-<i>-*`), the last colour repeated beyond
_IMPLEMENTATION = re.compile(r"implementations\[([^\]]+)\]")
_CONNECTION_TYPES: Mapping[str, str] = {"uses": "uses", "describes": "describes", "implements": "implements", "method_reference": "methodReference"}
_PAGE_WEIGHTS: Mapping[str, schema.WeightKey] = {  # renderer edge type -> weight key
    "task": "hierarchy",
    "belongs": "block",
    "cites": "cites",
    "compares": "compares",
    "extends": "extends",
    "resourceDoc": "describes",
    "resourceLink": "refers",
}
# Words of the project language: the status display and the item labels of the status panel.
_WORDS: Mapping[str, Mapping[str, Any]] = {
    "de": {
        "check": {
            "title": "Prüfstand",
            "all": "alle",
            **checks.STATUS_LABELS["de"],
            "status": dict(checks.STATUS_LABELS["de"]),
            "hint": {
                "verified": "Jedes Hauptzitat steht wörtlich im PDF-Text.",
                "unverified": "Mindestens ein Hauptzitat ist nicht wörtlich im PDF-Text bestätigt.",
                "missing": "Mindestens einem Beleg fehlt das Zitat.",
            },
            "meaning": "«Geprüft» heisst: Das Zitat steht wörtlich im PDF-Text. Ob die Aussage daraus folgt, ist damit nicht geprüft.",
            "classification": "Einordnung",
            "bibliography": "Bibliografie",
            "notFound": checks.BIBLIOGRAPHY_LABELS["de"],
            "page": "Seite",
            "noQuote": "Zitat fehlt",
            "furtherOne": "+1 weitere Stelle",  # the summary of an item's further passages; `{n}` is their count
            "furtherMany": "+{n} weitere Stellen",
            "area": "Bereich",
            "contribution": "Beitragsart",
            "method": "Methode",
        },
        "empty": ("Ohne Bewertung", "o. B."),
        "target": {"pdf": "PDF", "web": "Publikationsseite"},  # the label of a derived idea target
        "paths": {"scope": "Geltung", "setup": "Aufbau"},
        "claims": {
            "result": "Ergebnis",
            "limit": "Geltungsbereich",
            "use": "Verwendung",
            "setup": "Aufbau",
            "hardware": "Hardware",
            "release": "Veröffentlichung",
            "role": "Rolle",
            "takeaway": "Fazit",
            "deck_use": "Folienverwendung",
        },
        "relation": {
            "cites": "verweist auf",
            "compares": "vergleicht mit",
            "uses": "verwendet",
            "extends": "erweitert",
            "adopts": "übernimmt aus",
            "uses_block": "verwendet Baustein",
        },
        "resource_link": {"describes": "beschrieben in", "uses": "genutzt in", "implements": "implementiert", "method_reference": "Methodenbezug zu"},
    },
    "en": {
        "check": {
            "title": "Check status",
            "all": "all",
            **checks.STATUS_LABELS["en"],
            "status": dict(checks.STATUS_LABELS["en"]),
            "hint": {
                "verified": "Every primary quote stands verbatim in the PDF text.",
                "unverified": "At least one primary quote is not confirmed verbatim in the PDF text.",
                "missing": "At least one item lacks its quote.",
            },
            "meaning": "“Verified” means that the quote stands verbatim in the PDF text. Whether the statement follows from it is not checked.",
            "classification": "Classification",
            "bibliography": "Bibliography",
            "notFound": checks.BIBLIOGRAPHY_LABELS["en"],
            "page": "page",
            "noQuote": "quote missing",
            "furtherOne": "+1 further passage",
            "furtherMany": "+{n} further passages",
            "area": "Area",
            "contribution": "Contribution",
            "method": "Method",
        },
        "empty": ("Not rated", "n. r."),
        "target": {"pdf": "PDF", "web": "Publication page"},
        "paths": {"scope": "Scope", "setup": "Setup"},
        "claims": {
            "result": "Result",
            "limit": "Limit",
            "use": "Use",
            "setup": "Setup",
            "hardware": "Hardware",
            "release": "Release",
            "role": "Role",
            "takeaway": "Takeaway",
            "deck_use": "Deck use",
        },
        "relation": {
            "cites": "cites",
            "compares": "compares with",
            "uses": "uses",
            "extends": "extends",
            "adopts": "adopts from",
            "uses_block": "uses block",
        },
        "resource_link": {"describes": "described in", "uses": "used in", "implements": "implements", "method_reference": "method reference to"},
    },
}


def _link(link: graph_data.LinkView) -> dict[str, Any]:
    return {"label": link.label, "url": link.url} | ({"kind": link.kind} if link.kind is not None else {})


def _place(view: graph_data.LocatorView) -> str | None:
    """Return the place of an evidence locator, empty when it is the store's fallback `page <page>`, so the page shows the page once."""
    return "" if view.page is not None and view.place == f"page {view.page}" else view.place


def _date_key(work: graph_data.WorkFacts) -> int:
    """Return the renderer's date key (module notes, difference 4)."""
    parts = (work.date or "").split("-")
    if len(parts) >= 2 and all(part.isdigit() for part in parts[:3]):  # noqa: PLR2004 - year and month at least
        day = int(parts[2]) if len(parts) > 2 else 0  # noqa: PLR2004 - the day is the third part
        return int(parts[0]) * 10000 + int(parts[1]) * 100 + day
    return (work.year or 0) * 10000


class _Adapter:
    """State of one mapping: the projection by id, its evidence and relations by owner, and the words of its language."""

    def __init__(self, graph: graph_data.GraphData, pdf_base: str | None, pdf_paths: Mapping[str, str]) -> None:
        self.graph, self.pdf_base, self.pdf_paths, self.words = graph, pdf_base, pdf_paths, _WORDS[graph.language]
        self.nodes = {node.id: node for node in graph.nodes}
        self.works = {node.id: node.work for node in graph.nodes if node.work is not None}
        self.evidence = {item.id: item for item in graph.evidence}
        self.relations = {relation.id: relation for relation in graph.relations}
        self.loops = frozenset(graph.diagnostics.self_references)
        self.columns = {key: f"{matrix.label} · {label}" for matrix in graph.vocabulary.matrices for key, label in matrix.columns}

    def spot(self, view: graph_data.LocatorView | None) -> str:
        """Return the place beside a page link that shows a fixed text for an empty place: the store's fallback in the page's language."""
        if view is None:
            return ""
        fallback = view.page is not None and view.place == f"page {view.page}"
        return f"{self.words['check']['page']} {view.page}" if fallback else view.place or ""

    def first(self, identifier: str) -> graph_data.LocatorView | None:
        item = self.evidence.get(identifier)
        return item.locators[0] if item is not None and item.locators else None

    def text(self, owner: str, path: str) -> str | None:
        item = self.evidence.get(f"{owner}/{path}")
        return item.text if item is not None else None

    def pdf(self, work: graph_data.WorkFacts) -> str:
        path = self.pdf_paths.get(work.pdf) if work.pdf is not None else None
        return self.pdf_base + quote(path) if path is not None and self.pdf_base is not None else ""

    def label(self, item: graph_data.EvidenceItem) -> str:
        """Return the panel label of an evidence item: its record name, else the word of its path."""
        if item.label is not None:
            return item.label
        words, path = self.words, item.path
        name = path.rsplit(".", 1)[-1]
        if path.startswith("claims."):
            return words["claims"][name]
        if path == "matrix.scope":
            matrices, scope = self.graph.vocabulary.matrices, words["paths"]["scope"]
            return f"{matrices[0].label} · {scope}" if len(matrices) == 1 else scope  # one scope for all matrices
        if path.startswith("matrix.cells."):
            return self.columns[name]
        if path == "product.setup":
            return words["paths"]["setup"]
        relation = self.relations.get(item.id)
        if relation is None:
            return path
        target = self.nodes.get(relation.target)
        return f"{words[relation.kind][relation.role]} {target.label if target is not None else relation.target}"

    def paper(self, node: graph_data.GraphNode, work: graph_data.WorkFacts, rank: int) -> dict[str, Any]:
        cells = {column: self.text(node.id, f"matrix.cells.{column}") or EMPTY_CELL for column in self.columns}
        contribution = schema.CONTRIBUTION_LABELS[self.graph.language][work.contribution] if work.contribution else ""
        return {
            "id": node.id,
            "cite": work.citation_label,
            "title": work.title,
            "year": work.year,
            "method": work.method,
            "area": work.area or "",
            "contribution": contribution,
            "web": work.url or "",
            "pdf": self.pdf(work),
            "core": work.core,
            "matrix": cells,
            "shortMethod": work.method_short or "",
            "tags": list(work.method_tags),
            "publicationDate": work.date or "",
            "dateKey": _date_key(work),
            "dateRank": rank,
            "bibliographyFound": work.bibliography_found,
            "authors": list(work.authors),
        }

    def idea(self, item: graph_data.ImplementationFacts) -> dict[str, Any]:
        identifier = f"{item.work}/implementations[{item.id}]"
        how, locator = self.evidence[identifier], self.first(identifier)
        work = self.works[item.work]
        if item.target is not None:
            target = _link(item.target)
        elif pdf := self.pdf(work):
            target = {"url": pdf, "kind": "pdf", "label": self.words["target"]["pdf"]}
        else:
            web = work.url or (f"https://doi.org/{work.doi}" if work.doi else "")
            target = {"url": web, "kind": "web", "label": self.words["target"]["web"]}
        return {
            "id": item.id,
            "paperId": item.work,
            "name": how.label or "",
            "question": item.question,
            "how": how.text,
            "paperPage": locator.page if locator else None,
            "paperSpot": (_place(locator) or "") if locator else "",  # shown beside a PDF link to its page
            "target": target,
            "item": identifier,
        }

    def relation_tables(self) -> dict[str, Any]:
        """Return the four relation tables, the assignments and the block hierarchy (module notes, difference 5)."""
        tables: dict[str, Any] = {"edges": [], "additionalPaperRoles": [], "inheritance": [], "componentUses": [], "componentHierarchy": []}
        comparisons: dict[str, list[dict[str, str]]] = {item.id: [] for item in self.graph.implementations}
        seen: set[tuple[str, str]] = set()
        for relation in self.graph.relations:
            if relation.id in self.loops:  # a diagnosed self-reference gets no row (module notes, difference 5)
                continue
            citing = self.first(relation.id)
            page, place = (citing.page, self.spot(citing)) if citing else (None, "")
            target = self.nodes.get(relation.target)
            if relation.kind == "assignment":
                found = _IMPLEMENTATION.match(relation.item)
                if found is None or target is None:
                    msg = f"assignment {relation.id} names no implementation or no block node"
                    raise ValueError(msg)
                comparisons[found.group(1)].append({"task": relation.text, "approach": target.label, "block": target.id})
            elif relation.kind == "hierarchy" and relation.role == "hierarchy":
                evidence = [found.group(1) for name in relation.evidence if (found := _IMPLEMENTATION.search(name))]
                tables["componentHierarchy"].append({"a": relation.target, "b": relation.source, "d": relation.text, "evidence": evidence})
            elif relation.kind == "relation" and relation.role == "uses_block" and target is not None:
                label = (_place(citing) or "") if citing else ""  # shown beside a PDF link to its page
                row: dict[str, Any] = {"paper": relation.source, "group": target.label, "block": target.id, "pg": page, "label": label}
                tables["componentUses"].append(row | {"how": relation.text, "item": relation.id})
            elif relation.kind == "relation" and relation.role == "adopts":
                cited = relation.cited
                row = {"citing": relation.source, "cited": relation.target, "page": page, "detail": relation.text, "citingLabel": place}
                row |= {"sourcePage": cited.page if cited else None, "sourceLabel": self.spot(cited)}
                tables["inheritance"].append(row | {"item": relation.id})
            elif relation.kind == "relation":
                row = {"f": relation.target, "to": relation.source, "t": relation.role, "pg": page, "d": relation.text}
                row |= {"citingAnchor": {"pg": page, "label": place}}
                if relation.cited is not None:
                    row["sourceAnchor"] = {"pg": relation.cited.page, "label": self.spot(relation.cited)}
                pair = (relation.source, relation.target)
                tables["edges" if pair not in seen else "additionalPaperRoles"].append(row | {"item": relation.id})
                seen.add(pair)
        return tables | {"comparisons": comparisons}

    def resource(self, node: graph_data.GraphNode, facts: graph_data.ResourceFacts) -> dict[str, Any]:
        row: dict[str, Any] = {"id": node.id, "resource": node.label, "kind": node.resource_kind, "description": node.description}
        row |= {"links": [_link(link) for link in facts.links], "provider": facts.provider or ""}
        optional = {"publisher": facts.publisher, "year": facts.year, "cite": facts.citation, "accessNote": facts.access_note}
        row |= {name: value for name, value in optional.items() if value is not None} | ({"tags": list(facts.tags)} if facts.tags else {})
        if facts.origin_url:
            row["source"] = facts.origin_url
        connections = []
        for relation in self.graph.relations:
            if relation.source != node.id or relation.kind != "resource_link":
                continue
            locator = self.first(relation.id)
            page = locator.page if locator else None
            if relation.item == "described_by":
                row |= {"work": relation.target, "workReason": relation.text, "pg": page, "workItem": relation.id}
                continue
            connection: dict[str, Any] = {"work": relation.target, "type": _CONNECTION_TYPES[relation.role], "reason": relation.text}
            connection |= ({"pg": page} if page is not None else {}) | ({"source": relation.origin} if relation.origin else {})
            connections.append(connection | {"item": relation.id})
        return row | {"connections": connections}

    def method_paths(self) -> dict[str, list[list[str]]]:
        """Return every question's paths to the blocks that hold an assignment of its task, sorted (module notes, difference 4)."""
        links: dict[str, defaultdict[str, list[str]]] = {role: defaultdict(list) for role in ("guides", "children", "members")}
        held: set[tuple[str, str]] = set()  # (task, block) of every assignment
        for relation in self.graph.relations:
            if relation.kind == "hierarchy" and relation.role in links and relation.target in self.nodes:
                links[relation.role][relation.source].append(relation.target)
            elif relation.kind == "assignment":
                held.add((relation.text, relation.target))
        children, members = links["children"], links["members"]
        questions: defaultdict[str, list[str]] = defaultdict(list)
        for group, targets in links["guides"].items():
            for question in targets:
                questions[question].append(group)

        def walk(group: str, trail: tuple[str, ...]) -> list[list[str]]:
            if group in trail:  # a cycle of child groups ends the trail
                return []
            here = (*trail, group)
            found = [[*here, block] for block in members[group]]
            return found + [path for child in children[group] for path in walk(child, here)]

        paths = {}
        for question in sorted(node.id for node in self.graph.nodes if node.kind == "question"):  # every question, also without paths
            groups = questions[question]
            nested = {step for group in groups for path in walk(group, ()) for step in path[1:-1]}  # reached through a parent group
            task = self.nodes[question].task
            found = [path for group in groups if group not in nested for path in walk(group, ()) if (task, path[-1]) in held]
            paths[question] = sorted(found)
        return paths

    def dataset(self) -> dict[str, Any]:
        graph, vocabulary = self.graph, self.graph.vocabulary
        works = [(node, node.work) for node in graph.nodes if node.work is not None]
        ranks = {key: rank for rank, key in enumerate(reversed(graph.chronology))}
        kinds: defaultdict[str, list[graph_data.GraphNode]] = defaultdict(list)
        for node in graph.nodes:
            kinds[node.kind].append(node)
        evidence: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in graph.evidence:
            locators = [{"page": view.page, "place": _place(view), "quote": view.quote} for view in item.locators]
            supporting = [{"page": view.page, "place": _place(view), "quote": view.quote, "status": view.status} for view in item.supporting]
            entry = {"path": item.path, "label": self.label(item), "text": item.text, "status": item.status, "locators": locators}
            evidence[item.owner].append(entry | {"supporting": supporting})
        labels: dict[str, Any] = {}
        for node, work in works:
            row = {"title": node.label, "keywords": list(work.keywords), "specificTerms": list(work.specific_terms)}
            row |= {"displayKeywords": list(work.display_keywords), "description": node.description}
            labels[node.id] = row | {name: text for name in ("result", "limit") if (text := self.text(node.id, f"claims.{name}")) is not None}
        descriptions = {node.id: node.description for node in kinds["question"] + kinds["block"] if node.description}
        return {
            "papers": [self.paper(node, work, ranks[node.id]) for node, work in works],
            "ideas": [self.idea(item) for item in graph.implementations],
            "methodNames": dict(vocabulary.method_families),
            "resources": [self.resource(node, node.resource) for node in kinds["resource"] if node.resource is not None],
            "paperLabels": labels,
            "guides": [{"id": node.id, "name": node.label, "task": node.task or ""} for node in kinds["question"]],
            "matrixScope": {node.id: text for node, _ in works if (text := self.text(node.id, "matrix.scope")) is not None},
            "methodDescriptions": descriptions,
            "keywordGroups": {group: list(terms) for group, terms in vocabulary.keyword_groups},
            "keywordMenus": [[group, list(terms)] for group, terms in vocabulary.keyword_menus],  # a list: a JS object reorders numeric names
            "methodGroups": [{"id": node.id, "name": node.label, "description": node.description} for node in kinds["group"]],
            "blocks": [{"id": node.id, "name": node.label} for node in kinds["block"]],
            "methodPaths": self.method_paths(),
            "availability": {
                node.id: {name: [_link(link) for link in getattr(work, name)] for name in ("code", "weights")} | {"note": work.links_note or ""}
                for node, work in works
            },
            "paperTiers": {node.id: work.tier or "" for node, work in works},
            "evidence": dict(evidence),
            **self.relation_tables(),
        }

    def matrix(self, matrix: graph_data.Matrix) -> dict[str, Any]:
        """Return a matrix with its legend: its codes with the first part of their meaning, the combined codes of its cells, the empty cell."""
        single = {code: meaning.split(":", 1)[0].strip() for code, meaning in matrix.codes}
        paths = {f"matrix.cells.{column}" for column, _ in matrix.columns}
        cells = {item.text for item in self.graph.evidence if item.path in paths and "+" in item.text}
        combined = {cell: " + ".join(single.get(part, part) for part in cell.split("+")) for cell in sorted(cells)}
        return {
            "label": matrix.label,
            "columns": [list(pair) for pair in matrix.columns],
            "legend": [[code, label] for code, label in (single | combined).items()] + [[EMPTY_CELL, self.words["empty"][0]]],
            "codeColours": {code: colour.model_dump() for code, colour in matrix.colours},
        }

    def atlas(self, geometry: graph_layout.OverviewGeometry) -> dict[str, Any]:
        graph, unassigned = self.graph, graph_layout.unassigned_key(self.graph)
        page_key = {cluster.key: unassigned if cluster.key is None else cluster.key for cluster in graph.clusters}
        clusters = {cluster.key: (index, cluster) for index, cluster in enumerate(graph.clusters)}
        groups = {}
        for region in sorted(geometry.regions, key=lambda item: clusters[item.cluster][0]):  # the taxonomy order of the cluster strip
            index, cluster = clusters[region.cluster]
            key = page_key[region.cluster]
            colour = "var(--graph-cluster-other)" if region.cluster is None else f"var(--graph-cluster-{index % CLUSTER_COLOURS})"
            caption = {"lines": list(region.lines), "box": list(region.box) if region.box is not None else None}
            groups[key] = {"key": key, "label": cluster.label, "short": cluster.short, "size": cluster.size, "color": colour}
            groups[key] |= {"x": region.x, "y": region.y, "outline": [list(point) for point in region.outline], "caption": caption}
        subregions = {
            item.key: {"key": item.key, "label": item.label, "cluster": page_key[item.cluster], "color": groups[page_key[item.cluster]]["color"]}
            | {"outline": [list(point) for point in item.outline], "anchor": list(item.anchor), "caption": list(item.lines)}
            for item in geometry.subregions
        }
        return {
            "groups": groups,
            "subregions": subregions,
            "of": {node.id: page_key[node.cluster] for node in graph.nodes},
            "also": {node.id: list(node.work.also_clusters) for node in graph.nodes if node.work is not None},
            "sub": {
                node.id: node.subtheme if node.also_subtheme is None else f"{node.subtheme} · {node.also_subtheme}"
                for node in graph.nodes
                if node.subtheme is not None
            },
            "positions": {key: [value.x, value.y] for key, value in sorted(geometry.nodes.items())},
            "labels": {
                key: {"lines": list(value.lines), "roles": list(value.roles), "box": list(value.box)}
                for key, value in sorted(geometry.nodes.items())
                if value.box is not None
            },
            "labelMetrics": {
                role: {"font_size": metrics.font_size, "line_height": metrics.line_height, "halo": metrics.halo}
                for role, metrics in geometry.label_metrics.items()
            },
        }

    def ui(self) -> dict[str, Any]:
        graph, words, vocabulary = self.graph, self.words, self.graph.vocabulary
        weights = dict(graph.edge_type_weights)
        return {
            "tiers": [{"code": code, "label": label, "core": core} for code, label, core in vocabulary.tiers],
            "tierColors": TIER_COLOURS,
            "paperColors": vocabulary.graph_colours,
            "unassigned": graph.labels.unassigned,
            "unassignedKey": graph_layout.unassigned_key(graph),
            "matrices": [self.matrix(matrix) for matrix in vocabulary.matrices],
            "emptyCell": EMPTY_CELL,
            "emptyShort": words["empty"][1],
            "weights": {kind: weights[key] for kind, key in _PAGE_WEIGHTS.items()},
            "check": copy.deepcopy(words["check"]),  # the build's own words: a caller may change them
        }


def _architecture(extension: architecture_module.Extension, shown: Collection[str]) -> dict[str, Any]:
    """Return the architecture document with only the shown works linked, the figures and the lane diagram inline (module notes)."""
    data = extension.document.model_dump(mode="json", by_alias=True, exclude_none=True)
    for module in data["modules"].values():
        module["works"] = [key for key in module["works"] if key in shown]
    data["variants"] = {
        key: [[short, detail, [work for work in works if work in shown]] for short, detail, works in entries]
        for key, entries in data["variants"].items()
    }
    data["basis"] = {scope: {key: reason for key, reason in reasons.items() if key in shown} for scope, reasons in data["basis"].items()}
    for stage in data["stages"]:
        del stage["figure"]
    del data["manual_figures"]
    return data | {"figures": dict(extension.figures), "lanes": data["lanes"] | {"svg": extension.lanes}}


def page_payloads(
    graph: graph_data.GraphData,
    geometry: graph_layout.OverviewGeometry,
    *,
    pdf_base: str | None,
    pdf_paths: Mapping[str, str],
    architecture: architecture_module.Extension | None = None,
) -> dict[str, Any]:
    """Map a projection and its overview geometry onto the renderer's payloads.

    Parameters
    ----------
    graph : GraphData
        The projection of a project (`outputs_graph_data.project_graph`).
    geometry : OverviewGeometry
        Its overview geometry (`outputs_graph_layout.compute_overview`), holding exactly the projection's nodes.
    pdf_base : str | None
        Prefix of a filed PDF's percent-encoded path, relative to the page; None writes no PDF links.
    pdf_paths : Mapping[str, str]
        Each filed PDF's path below `pdfs/` by its name (`project_pdfs.pdf_files`); a PDF without one gets no link.
    architecture : project_architecture.Extension | None
        The project's architecture extension; None writes no `architecture` member.

    Returns
    -------
    dict[str, Any]
        `dataset`, `atlas`, `paths`, `webAccess`, `ui`, `base` (the extent of the overview) and, with an extension,
        `architecture`, in the shapes of the module notes.

    """
    adapter = _Adapter(graph, pdf_base, pdf_paths)
    bounds = geometry.bounds or (0.0, 0.0, 0.0, 0.0)
    web_access = {node.id: [_link(link) for link in node.work.access] for node in graph.nodes if node.work is not None and node.work.access}
    payloads = {
        "dataset": adapter.dataset(),
        "atlas": adapter.atlas(geometry),
        "paths": {key: {"points": [list(point) for point in points]} for key, points in sorted(geometry.paths.items())},
        "webAccess": web_access,
        "ui": adapter.ui(),
        "base": {"width": bounds[2], "height": bounds[3]},
    }
    if architecture is not None:
        payloads["architecture"] = _architecture(architecture, set(adapter.works))
    return payloads
