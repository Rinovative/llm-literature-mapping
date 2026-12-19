"""Mapping of a legacy graph page into the records of the project data model (docs/PLAN.md section 4.8).

Responsibilities:
  - Build the taxonomy, the works and the resources of one literature project from a parsed legacy page, with work
    keys and PDF names by `project_keys` and the building-block registry as the page builds it
  - Hash each legacy PDF a work names under the PDF root and list works without PDF and missing, shared and unnamed PDFs
  - Keep every legacy reading the model cannot hold as a canonical value as an `Alternative` or a `MigrationIssue`, and
    every legacy value it has no field for verbatim in `unmapped`
  - Return the settings with their claim slots extended by every slot a legacy work fills, so the review sees each claim

Design principles:
  - Every legacy value outside the exclusions below lands in a record field, an alternative, an issue or `unmapped` (a
    reading equal to the kept one adds nothing); a row that yields no record (an implementation of an unknown work, an
    entry of a table keyed by a work or implementation id that names no recorded one, a relation, hierarchy or
    connection row with an unknown or conflicting reference) goes whole into `unmapped`, and its issue names the key
  - Every statement enters `unverified` without quote; every locator and alternative names its legacy field path
  - Relations, application evidence and resource-work links get their ids from `project_ids` in legacy order per work
    or resource; legacy presentation values with a structured field (the component labels of an inheritance row, the
    origin URL of a resource description or connection outside its links or the work's URL) go there, not into alternatives
  - Records are the validated schema models; data that cannot be mapped at all (a repeated paper, idea or resource id, a
    block name two blocks share, an unparsable citation label, a conservation key without matrix column, an unknown
    connection type or resource kind, a PDF path outside the root) raises ValueError, every other gap becomes an issue
  - Works and resources keep the legacy dataset order; empty optional strings become None

This module does NOT:
  - Read the page, merge workbook, deck or catalogue readings, write files or verify quotes against PDFs
  - Validate `graph_columns` against the settings (the migration config owns that)
  - Keep the page's layout (`clusterAtlas.positions`, the geometry and colour of `clusterAtlas.groups`), `clusterAtlas.basis`
    or the PDF `target` of an idea (the outputs regenerate it from the work's PDF)

Notes:
  Meanings found in the page code (both pages build the same structures):
    `edges` and `additionalPaperRoles`: `to` is the citing work, `f` the cited one (`rawEdges` sets a=to, b=f)
    `inheritance`: citing = `citing` or the work of `toIdea`, cited = `cited` or the work of `fromIdea`
    `componentHierarchy`: rendered symmetrically; the texts show `b` as the general block and `a` as its specific form
    resource connections: `uses`, `describes`, `implements`, `methodReference` (the page draws the last two from the
    resource to the work); the direct `work`/`workReason`/`pg` of a resource is its describing work
    block names: looked up exactly, as the page's `lookup` map does; they must be unique after whitespace collapse, the
    lookup of the merge step
  An `unmapped` key is the legacy path of its value: object keys joined by `.`, a list row with an id as `[id]` and one
  without as `[position]` (`methodPaths`, `guides[T1].groups`, `clusterAtlas.of.A001`, `comparisons.B7`, `edges[12]`)

"""

import hashlib
import re
import unicodedata
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any
from urllib.parse import unquote, urlsplit

from pydantic import JsonValue

from llm_literature_mapping.project import project_ids as ids
from llm_literature_mapping.project import project_keys as keys
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from .migration_page import LegacyPage

PDF_PAGE = re.compile(r"PDF-S\.\s*([0-9]+)", re.IGNORECASE)  # first PDF page a legacy place text names (paperSpot, sheet)
_DOI_HOSTS = frozenset({"doi.org", "dx.doi.org", "www.doi.org"})
_CLAIMS: Mapping[str, str] = MappingProxyType(  # paperLabels field -> Claims field
    {name: name for name in ("result", "limit", "use", "setup", "hardware", "release", "role", "takeaway")} | {"deckUse": "deck_use"},
)
_CONNECTION_ROLES: Mapping[str, schema.ResourceLinkRole] = MappingProxyType(
    {"uses": "uses", "describes": "describes", "implements": "implements", "methodReference": "method_reference"},
)
_RESOURCE_KINDS: Mapping[str, schema.ResourceKind] = MappingProxyType(
    {"dataset": "dataset", "software": "software", "benchmark": "benchmark", "industry": "industrial", "industrial": "industrial"},
)
_KEYED_TABLES: Mapping[str, tuple[str, ...]] = MappingProxyType(  # the tables keyed by a legacy id, by the record kind the id must name
    {
        "work": ("paperLabels", "publicationAccess", "paperWebAccess", "availability", "drumEvidence", "paperTiers", "conservationScope"),
        "implementation": ("comparisons",),
        "taxonomy": ("methodDescriptions",),  # guide, method group or building block
    },
)


@dataclass(frozen=True, slots=True)
class MigrationIssue:
    """A gap or conflict of the legacy data for the contradiction report.

    Attributes
    ----------
    kind : str
        Short slug such as `work-without-pdf`, `pdf-missing`, `pdf-shared`, `pdf-without-work`, `unknown-reference`,
        `relation-endpoint-conflict`, `description-missing`, `description-differs` or `page-differs`.
    subject : str
        Work key, resource key, taxonomy id or path the issue is about.
    detail : str
        One line for the report.

    """

    kind: str
    subject: str
    detail: str


@dataclass(frozen=True, slots=True)
class MigratedProject:
    """The records of one migrated legacy page.

    Attributes
    ----------
    settings : schema.ProjectSettings
        The project settings the page was mapped with.
    taxonomy : store.Taxonomy
        The seven taxonomy lists.
    works : Mapping[str, schema.Work]
        Works by key, in legacy dataset order.
    resources : Mapping[str, schema.Resource]
        Resources by key, in legacy dataset order.
    pdf_sources : Mapping[str, Path]
        Work key to the legacy PDF file that exists on disk.
    issues : tuple[MigrationIssue, ...]
        Gaps and conflicts found while mapping.
    unmapped : Mapping[str, JsonValue]
        Legacy values no record field holds, verbatim by their legacy path, each kind in dataset order; read-only, empty
        by default.

    """

    settings: schema.ProjectSettings
    taxonomy: store.Taxonomy
    works: Mapping[str, schema.Work]
    resources: Mapping[str, schema.Resource]
    pdf_sources: Mapping[str, Path]
    issues: tuple[MigrationIssue, ...]
    unmapped: Mapping[str, JsonValue] = field(default_factory=lambda: MappingProxyType({}))


def _text(value: str | None) -> str | None:
    """Return the string, None for an empty one."""
    return value or None


def _source(ref: str) -> schema.SourceRef:
    return schema.SourceRef(artifact="graph", ref=ref)


def _locator(ref: str, page: int | None = None, place: str | None = None) -> schema.Locator:
    return schema.Locator(page=page, place=_text(place), status="unverified", source=_source(ref))


def _statement(text: str | None, ref: str, page: int | None = None, place: str | None = None) -> schema.Statement | None:
    """Return an unverified statement, None for an empty text."""
    return schema.Statement(text=text, locator=_locator(ref, page, place)) if text else None


def _link(row: Mapping[str, Any]) -> schema.Link:
    return schema.Link(label=row["label"], url=row["url"], kind=_text(row.get("kind")))


def _alternative(field: str, value: Any, ref: str, note: str | None = None) -> schema.Alternative:  # noqa: ANN401 - any JSON value
    return schema.Alternative(field=field, value=value, source=_source(ref), note=note)


def _doi(url: str | None) -> str | None:
    """Return the DOI of a doi.org URL as written (percent escapes decoded), None for any other URL."""
    parts = urlsplit(url or "")
    return _text(unquote(parts.path.lstrip("/"))) if parts.hostname in _DOI_HOSTS else None


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _refuse_repeats(what: str, entries: Iterable[tuple[str, str]]) -> None:
    """Raise ValueError when two entries share a value, naming the value and the places of both."""
    first: dict[str, str] = {}
    for place, value in entries:
        if value in first:
            msg = f"{what} {value!r} repeats: {first[value]} and {place}"
            raise ValueError(msg)
        first[value] = place


def _block_sort_key(name: str) -> tuple[str, str]:
    """Sort key that reproduces the page's German `localeCompare` order of the block names."""
    base = unicodedata.normalize("NFD", name.casefold().replace("ß", "ss"))
    return "".join(char for char in base if not unicodedata.combining(char)), name


def _block_registry(dataset: Mapping[str, Any], ideas: Collection[str]) -> list[tuple[str, str, bool]]:
    """Return id, name and appended flag of each building block in registry order, as the page builds them.

    The A-style registry reads only the comparisons of the given implementations, so an entry of no recorded one adds no block.
    """
    appended = list(dataset.get("appendedApproaches", []))
    if "approaches" in dataset:
        return [(row["id"], row["name"], row["name"] in appended) for row in dataset["approaches"]]
    names = {row["approach"] for idea, rows in dataset.get("comparisons", {}).items() if idea in ideas for row in rows} - set(appended)
    ordered = [(name, False) for name in sorted(names, key=_block_sort_key)] + [(name, True) for name in appended]
    return [(f"A{index:03d}", name, flag) for index, (name, flag) in enumerate(ordered, 1)]


def _slug_within(words: list[str], limit: int) -> str:
    """Join the words with `-` up to the limit, cutting at a word boundary (a too long first word is cut)."""
    slug = ""
    for word in words:
        candidate = f"{slug}-{word}" if slug else word
        if len(candidate) > limit:
            break
        slug = candidate
    return slug or (words[0][:limit] if words else "resource")


def resource_key(name: str, taken: Collection[str]) -> str:
    """Return the resource key of a name: its ASCII slug, unique against the taken keys.

    The slug is the NFKD form without non-ASCII characters, lower-cased, its letter and digit runs joined by `-`, at
    most `MAX_RESOURCE_KEY_CHARS` characters cut at a word boundary; a taken slug gets `-2`, `-3`, ... within that length.
    """
    words = re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower())
    key = _slug_within(words, schema.MAX_RESOURCE_KEY_CHARS)
    number = 1
    while key in taken:
        number += 1
        suffix = f"-{number}"
        key = _slug_within(words, schema.MAX_RESOURCE_KEY_CHARS - len(suffix)) + suffix
    return key


class _Mapper:
    """State of one mapping run: the dataset, the assigned names, the block registry, the issues and the unmapped values."""

    def __init__(self, page: LegacyPage, columns: Mapping[str, str], pdf_root: Path) -> None:
        self.data = page.dataset
        self.atlas = page.cluster_atlas
        self.web_access: Mapping[str, Any] = page.web_access or {}
        self.columns = columns
        self.pdf_root = pdf_root
        self.issues: list[MigrationIssue] = []
        self.unmapped: dict[str, JsonValue] = {}
        self.pdf_sources: dict[str, Path] = {}
        self.pdf_owners: dict[Path, str] = {}  # resolved PDF path -> key of the first work that names it
        for name in ("papers", "ideas", "resources"):
            _refuse_repeats("legacy id", ((f"{name}/{index}", row["id"]) for index, row in enumerate(self.data.get(name, []))))
        papers = self.data["papers"]
        entries = [(paper["year"], keys.parse_citation_label(paper["cite"]), paper["title"]) for paper in papers]
        assigned = keys.assign_names(entries, {})
        self.names = {paper["id"]: names for paper, names in zip(papers, assigned, strict=True)}
        self.web: dict[str, str | None] = {paper["id"]: paper.get("web") for paper in papers}
        self.ideas: dict[str, Mapping[str, Any]] = {}  # the recorded implementations: ideas of a known work
        self.ideas_of: defaultdict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for idea in self.data["ideas"]:
            if idea["paperId"] in self.names:
                self.ideas[idea["id"]] = idea
                self.ideas_of[idea["paperId"]].append(idea)
            else:
                detail = f"names unknown work {idea['paperId']}; implementation not recorded"
                self.drop("unknown-reference", f"ideas/{idea['id']}", detail, {f"ideas[{idea['id']}]": idea})
        self.blocks = _block_registry(self.data, self.ideas)
        _refuse_repeats("building block name", ((block, " ".join(name.split())) for block, name, _ in self.blocks))
        self.block_of = {name: block for block, name, _ in self.blocks}
        groups = {row["id"] for name in ("guides", "methodGroups") for row in self.data.get(name, [])}
        known: Mapping[str, Collection[str]] = {"work": self.names, "implementation": self.ideas, "taxonomy": groups | set(self.block_of.values())}
        tables = {**self.data, "paperWebAccess": self.web_access}  # the page constant is keyed like the dataset tables
        for kind, table in ((kind, table) for kind, group in _KEYED_TABLES.items() for table in group):
            for legacy, value in tables.get(table, {}).items():
                if legacy not in known[kind]:
                    self.drop("unknown-reference", f"{table}/{legacy}", f"names unknown {kind} {legacy}; not recorded", {f"{table}.{legacy}": value})
        self.relations: defaultdict[str, list[schema.Relation]] = defaultdict(list)

    def issue(self, kind: str, subject: str, detail: str) -> None:
        self.issues.append(MigrationIssue(kind, subject, detail))

    def drop(self, kind: str, subject: str, detail: str, kept: Mapping[str, Any]) -> None:
        """Note an issue about legacy values no record holds and keep them verbatim in `unmapped`; the issue names their keys."""
        self.issue(kind, subject, f"{detail}; kept in unmapped as {', '.join(kept)}")
        self.unmapped.update(kept)

    def resolves(self, ref: str, kept: Mapping[str, Any], *papers: str | None) -> bool:
        """Return whether every legacy work id is known; otherwise drop the kept values with an unknown-reference issue."""
        unknown = [str(paper) for paper in papers if paper not in self.names]
        if unknown:
            self.drop("unknown-reference", ref, f"names unknown work {', '.join(unknown)}; not recorded", kept)
        return not unknown

    # ------------------------------------------------------------ taxonomy
    def keep_unmodelled(self) -> None:
        """Keep the date keys (month precision), method paths and branches, guide block groups and non-work clusters."""
        self.unmapped.update({f"papers[{row['id']}].dateKey": row["dateKey"] for row in self.data["papers"] if "dateKey" in row})
        self.unmapped.update({name: self.data[name] for name in ("methodPaths", "methodBranches") if name in self.data})
        self.unmapped.update({f"guides[{row['id']}].groups": row["groups"] for row in self.data.get("guides", []) if "groups" in row})
        for part in ("of", "also"):
            self.unmapped.update({f"clusterAtlas.{part}.{node}": value for node, value in self.atlas.get(part, {}).items() if node not in self.names})

    def description(self, item: str, what: str) -> str:
        text = self.data.get("methodDescriptions", {}).get(item)
        if not text:
            self.issue("description-missing", item, f"{what} has no methodDescriptions entry")
        return text or ""

    def method_group(self, row: Mapping[str, Any]) -> schema.MethodGroup:
        """Map a method group; its inline description is canonical, another methodDescriptions text goes into `unmapped`."""
        inline, other = row.get("description") or "", self.data.get("methodDescriptions", {}).get(row["id"])
        kind, detail = ("description-differs", "methodDescriptions differs from the inline description, which is canonical")
        if not inline:
            kind, detail = "description-missing", "method group has no inline description"
        if other is not None and other != inline:
            self.drop(kind, row["id"], detail, {f"methodDescriptions.{row['id']}": other})
        elif not inline:
            self.issue(kind, row["id"], detail)
        lists = {field: list(row.get(field, [])) for field in ("guides", "members", "children")}
        return schema.MethodGroup(id=row["id"], name=row["name"], description=inline, **lists)

    def hierarchy(self) -> dict[str, list[schema.HierarchyChild]]:
        """Return the children of each parent block: `b` is the parent, `a` the child of a componentHierarchy row."""
        known = {block for block, _, _ in self.blocks}
        children: defaultdict[str, list[schema.HierarchyChild]] = defaultdict(list)
        for index, row in enumerate(self.data.get("componentHierarchy", [])):
            unknown = [item for item in (row["a"], row["b"]) if item not in known] + [i for i in row.get("evidence", []) if i not in self.ideas]
            if unknown:
                detail = f"names unknown {', '.join(unknown)}; row not recorded"
                self.drop("unknown-reference", f"componentHierarchy/{index}", detail, {f"componentHierarchy[{index}]": row})
                continue
            children[row["b"]].append(schema.HierarchyChild(child=row["a"], detail=row["d"], evidence=list(row.get("evidence", []))))
        return children

    def taxonomy(self) -> store.Taxonomy:
        data = self.data
        self.keep_unmodelled()
        children = self.hierarchy()
        return store.Taxonomy(
            guiding_questions=tuple(
                schema.GuidingQuestion(id=row["id"], name=row["name"], task=row["task"], description=self.description(row["id"], "guiding question"))
                for row in data.get("guides", [])
            ),
            topic_clusters=tuple(
                schema.TopicCluster(key=row["key"], label=row["label"], short=row["short"]) for row in self.atlas["groups"].values()
            ),
            method_groups=tuple(self.method_group(row) for row in data.get("methodGroups", [])),
            building_blocks=tuple(
                schema.BuildingBlock(
                    id=block, name=name, description=self.description(block, "building block"), appended=appended, hierarchy=children.get(block, [])
                )
                for block, name, appended in self.blocks
            ),
            method_families=tuple(schema.CodeLabel(code=code, label=label) for code, label in data.get("methodNames", {}).items()),
            physics=tuple(schema.CodeLabel(code=code, label=label) for code, label in data.get("physics", {}).items()),
            keywords=tuple(schema.KeywordGroup(group=group, terms=list(terms)) for group, terms in data.get("keywordGroups", {}).items()),
        )

    # ------------------------------------------------------------ relations
    def relation_id(self, paper: str) -> str:
        """Return the next relation id of the work with the legacy id."""
        return ids.next_id("relations", (relation.id for relation in self.relations[paper]))

    def paper_relation(self, edge: Mapping[str, Any], kind: schema.LegacyEdgeKind, name: str, position: int) -> None:
        """Record an edge or additional role on its citing work (`to`), targeting the cited work (`f`).

        The page conflict is checked before the endpoints, so a row that does not resolve still reports it.
        """
        ref, anchor, source = f"{name}/{position}", edge.get("citingAnchor") or {}, edge.get("sourceAnchor") or {}
        if "pg" in edge and edge["pg"] != anchor.get("pg"):
            self.issue("page-differs", ref, f"edge pg {edge['pg']} differs from citingAnchor pg {anchor.get('pg')}, the canonical page")
        if not self.resolves(ref, {f"{name}[{position}]": edge}, edge["to"], edge["f"]):
            return
        cited = _locator(ref, source.get("pg"), source.get("label")) if source.get("pg") or source.get("label") else None
        relation = schema.Relation(
            id=self.relation_id(edge["to"]),
            role=edge["t"],
            target=self.names[edge["f"]].key,
            detail=edge["d"],
            citing=_locator(ref, anchor.get("pg"), anchor.get("label")),
            cited=cited,
            legacy=schema.RelationLegacy(kind=kind, index=edge.get("idx", position)),
        )
        self.relations[edge["to"]].append(relation)

    def inheritance(self, row: Mapping[str, Any], index: int) -> None:
        """Record an adoption on the citing work: the work of `toIdea` adopts from the work of `fromIdea`.

        An explicit `citing` or `cited` must be the work of that implementation; a row that differs or names an unknown
        implementation or work goes into `unmapped` instead.
        """
        ref, kept = f"inheritance/{index}", {f"inheritance[{index}]": row}
        ends = {"citing": row.get("toIdea"), "cited": row.get("fromIdea")}  # the implementation of each endpoint
        unknown = [idea for idea in ends.values() if idea is not None and idea not in self.ideas]
        if unknown:
            self.drop("unknown-reference", ref, f"names unknown implementation {', '.join(unknown)}; no relation recorded", kept)
            return
        owners = {end: self.ideas[idea]["paperId"] for end, idea in ends.items() if idea is not None}
        conflicts = [
            f"{end} {row[end]} is not {owners[end]}, the work of {ends[end]}" for end in owners if row.get(end) not in (None, "", owners[end])
        ]
        if conflicts:
            self.drop("relation-endpoint-conflict", ref, f"{'; '.join(conflicts)}; no relation recorded", kept)
            return
        citing, cited = row.get("citing") or owners.get("citing"), row.get("cited") or owners.get("cited")
        if not self.resolves(ref, kept, citing, cited) or citing is None or cited is None:  # resolves() already noted a None
            return
        labelled = bool(row.get("fromLabel") or row.get("toLabel"))  # the component labels are kept only where the row names one
        legacy = schema.RelationLegacy(
            kind="inheritance",
            index=index,
            from_implementation=ends["cited"],
            to_implementation=ends["citing"],
            from_label=row.get("fromLabel") if labelled else None,
            to_label=row.get("toLabel") if labelled else None,
        )
        relation = schema.Relation(
            id=self.relation_id(citing),
            role="adopts",
            target=self.names[cited].key,
            detail=row["detail"],
            citing=_locator(ref, row.get("page"), row.get("citingLabel")),
            cited=_locator(ref, row.get("sourcePage"), row.get("sourceLabel")),
            legacy=legacy,
        )
        self.relations[citing].append(relation)

    def component_use(self, use: Mapping[str, Any], index: int) -> None:
        ref, kept = f"componentUses/{index}", {f"componentUses[{index}]": use}
        block = self.block_of.get(use["group"])
        if block is None:
            self.drop("unknown-reference", ref, f"names unknown building block {use['group']!r}; no relation recorded", kept)
            return
        if not self.resolves(ref, kept, use["paper"]):
            return
        relation = schema.Relation(
            id=self.relation_id(use["paper"]),
            role="uses_block",
            target=block,
            detail=use["how"],
            citing=_locator(ref, use.get("pg"), use.get("label")),
            legacy=schema.RelationLegacy(kind="component_use", index=index),
        )
        self.relations[use["paper"]].append(relation)

    def collect_relations(self) -> None:
        for index, edge in enumerate(self.data.get("edges", [])):
            self.paper_relation(edge, "edge", "edges", index)
        for index, edge in enumerate(self.data.get("additionalPaperRoles", [])):
            self.paper_relation(edge, "additional_role", "additionalPaperRoles", index)
        for index, row in enumerate(self.data.get("inheritance", [])):
            self.inheritance(row, index)
        for index, use in enumerate(self.data.get("componentUses", [])):
            self.component_use(use, index)

    # ------------------------------------------------------------ works
    def pdf(self, paper: Mapping[str, Any], names: keys.WorkNames) -> schema.PdfFile | None:
        """Return the PDF record of a work and note its file; issues for no PDF, a missing file and a file another work names."""
        named = paper.get("pdf")
        if not named:
            self.issue("work-without-pdf", names.key, "the page names no PDF")
            return None
        path = self.pdf_root / unquote(named)
        if not path.resolve().is_relative_to(self.pdf_root.resolve()):
            msg = f"work {paper['id']}: PDF path {named!r} leaves the PDF root"
            raise ValueError(msg)
        if (owner := self.pdf_owners.setdefault(path.resolve(), names.key)) != names.key:
            self.issue("pdf-shared", names.key, f"{named} is also the PDF of {owner}; both works keep it")
        if not path.is_file():
            self.issue("pdf-missing", names.key, f"{named} does not exist under the PDF root")
            return schema.PdfFile(name=names.pdf_name)
        self.pdf_sources[names.key] = path
        return schema.PdfFile(name=names.pdf_name, sha256=_sha256(path))

    def implementation(self, idea: Mapping[str, Any], alternatives: list[schema.Alternative]) -> schema.Implementation:
        """Map an idea; a `PDF-S. N` in paperSpot that differs from paperPage becomes an alternative page."""
        legacy, ref = idea["id"], f"ideas/{idea['id']}"
        page, spot = idea.get("paperPage"), idea.get("paperSpot")
        if (match := PDF_PAGE.search(spot or "")) and int(match[1]) != page:
            alternatives.append(_alternative(f"implementations[{legacy}].how.locator.page", int(match[1]), ref, "PDF-S. page named in paperSpot"))
        assignments = []
        for position, row in enumerate(self.data.get("comparisons", {}).get(legacy, [])):
            if (block := self.block_of.get(row["approach"])) is None:
                detail = f"names unknown building block {row['approach']!r}; not assigned"
                self.drop("unknown-reference", f"comparisons/{legacy}", detail, {f"comparisons.{legacy}[{position}]": row})
            else:
                assignments.append(schema.Assignment(block=block, task=row["task"]))
        target = idea.get("target") or {}
        return schema.Implementation(
            legacy_id=legacy,
            name=idea["name"],
            kind=_text(idea.get("kind")),
            family=_text(idea.get("family")),
            subfamily=_text(idea.get("subfamily")),
            model_family=_text(idea.get("modelFamily")),
            variant=_text(idea.get("variant")),
            additional_families=list(idea.get("additionalFamilies", [])),
            question=idea["question"],
            specific_question=_text(idea.get("specificQuestion")),
            task=idea["task"],
            how=schema.Statement(text=idea["how"], locator=_locator(ref, page, spot)),
            transfer=_statement(idea.get("transfer"), ref),
            physics=list(idea.get("physics", [])),
            transfer_physics=list(idea.get("transferPhysics", [])),
            assignments=assignments,
            target=_link(target) if target and target.get("kind") != "pdf" else None,
        )

    def access(self, paper: str, alternatives: list[schema.Alternative]) -> list[schema.Link]:
        """Return the union by URL of the dataset's publicationAccess and the paperWebAccess constant, in that order.

        The first reading of a URL is kept; every later one with another label or kind becomes an alternative with its source.
        """
        merged: dict[str, schema.Link] = {}
        dataset = self.data.get("publicationAccess", {}).get(paper, [])
        for source, rows in (("publicationAccess", dataset), ("paperWebAccess", self.web_access.get(paper, []))):
            for row in rows:
                link = _link(row)
                if merged.setdefault(row["url"], link) != link:
                    alternatives.append(_alternative("links.access", link.model_dump(mode="json"), f"{source}/{paper}"))
        return list(merged.values())

    def links(self, paper: Mapping[str, Any], alternatives: list[schema.Alternative]) -> schema.WorkLinks:
        availability = self.data.get("availability", {}).get(paper["id"], {})
        return schema.WorkLinks(
            code=[_link(row) for row in availability.get("code", [])],
            weights=[_link(row) for row in availability.get("weights", [])],
            access=self.access(paper["id"], alternatives),
            code_status=_text(paper.get("code")),
            weights_status=_text(paper.get("weights")),
            note=_text(availability.get("note")),
        )

    def matrix(self, paper: Mapping[str, Any]) -> schema.WorkMatrix:
        cells: dict[str, str | None] = {}
        for name, value in paper.get("conservation", {}).items():
            if name not in self.columns:
                msg = f"work {paper['id']}: conservation key {name!r} has no matrix column in graph_columns"
                raise ValueError(msg)
            cells[self.columns[name]] = _text(value)
        scope = self.data.get("conservationScope", {}).get(paper["id"])
        return schema.WorkMatrix(scope=_statement(scope, f"conservationScope/{paper['id']}"), cells=cells)

    def display(self, paper: Mapping[str, Any], labels: Mapping[str, Any], alternatives: list[schema.Alternative]) -> schema.Display:
        slides = labels.get("slides")
        if slides is not None and slides != [paper.get("tableSlide")]:
            alternatives.append(_alternative("display.deck_slide", slides, f"paperLabels/{paper['id']}/slides", "slide list of the page labels"))
        return schema.Display(
            title=labels["title"],
            description=_text(labels.get("description")),
            keywords=list(labels.get("keywords", [])),
            specific_terms=list(labels.get("specificTerms", [])),
            display_keywords=list(labels.get("displayKeywords", [])),
            date_rank=paper.get("dateRank"),
            deck_slide=paper.get("tableSlide"),
            detail_slide=labels.get("detailSlide"),
        )

    def work(self, paper: Mapping[str, Any]) -> schema.Work:
        legacy, names = paper["id"], self.names[paper["id"]]
        labels = self.data.get("paperLabels", {}).get(legacy)
        if labels is None:
            msg = f"work {legacy} has no paperLabels entry"
            raise ValueError(msg)
        alternatives: list[schema.Alternative] = []
        metadata = schema.Metadata(
            title=paper["title"],
            citation_label=paper["cite"],
            year=paper.get("year"),
            publication_date=_text(paper.get("publicationDate")),
            doi=_doi(paper.get("web")),
            url=_text(paper.get("web")),
            pdf=self.pdf(paper, names),
        )
        classification = schema.Classification(
            tier=_text(self.data.get("paperTiers", {}).get(legacy)),
            core=paper["core"],
            area=_text(paper.get("area")),
            method=_text(paper.get("method")),
            method_short=_text(paper.get("shortMethod")),
            method_tags=list(paper.get("tags", [])),
            cluster=_text(self.atlas.get("of", {}).get(legacy)),
            also_clusters=list(self.atlas.get("also", {}).get(legacy, [])),
        )
        claims = {field: _statement(labels.get(name), f"paperLabels/{legacy}/{name}") for name, field in _CLAIMS.items()}
        drum = self.data.get("drumEvidence", {}).get(legacy)
        evidence = [  # the page holds at most one entry per work
            schema.ApplicationEvidence(
                id=ids.next_id("application_evidence", ()),
                role=drum["role"],
                description=drum["description"],
                locators=[_locator(f"drumEvidence/{legacy}", page) for page in drum.get("pages", [])],
            )
            for drum in ([drum] if drum else [])
        ]
        implementations = [self.implementation(idea, alternatives) for idea in self.ideas_of[legacy]]
        return schema.Work(
            key=names.key,
            legacy_id=legacy,
            metadata=metadata,
            classification=classification,
            display=self.display(paper, labels, alternatives),
            claims=schema.Claims(**claims),
            links=self.links(paper, alternatives),
            matrix=self.matrix(paper),
            implementations=implementations,
            relations=self.relations[legacy],
            application_evidence=evidence,
            alternatives=alternatives,
        )

    def stray_pdfs(self) -> None:
        """Note every PDF under the root that no work names."""
        for path in sorted(self.pdf_root.rglob("*")):
            if path.suffix.lower() == ".pdf" and path.is_file() and path.resolve() not in self.pdf_owners:
                self.issue("pdf-without-work", path.relative_to(self.pdf_root).as_posix(), "no work names this PDF")

    # ------------------------------------------------------------ resources
    def work_links(self, row: Mapping[str, Any], ref: str) -> list[schema.ResourceWorkLink]:
        """Map the connections; a source equal to the work's URL goes into `unmapped`, any other source into `origin_url`."""
        links: list[schema.ResourceWorkLink] = []
        for index, connection in enumerate(row.get("connections", [])):
            cref, path = f"{ref}/connections/{index}", f"resources[{row['id']}].connections[{index}]"
            role = _CONNECTION_ROLES.get(connection["type"])
            if role is None:
                msg = f"{cref}: unknown connection type {connection['type']!r}"
                raise ValueError(msg)
            if not self.resolves(cref, {path: connection}, connection["work"]):
                continue
            origin = _text(connection.get("source"))
            if origin is not None and origin == self.web[connection["work"]]:
                self.unmapped[f"{path}.source"] = origin
                origin = None
            link = schema.ResourceWorkLink(
                id=ids.next_id("work_links", (link.id for link in links)),
                work=self.names[connection["work"]].key,
                role=role,
                reason=connection.get("reason") or "",
                locator=_locator(cref, connection.get("pg")),
                origin_url=origin,
            )
            links.append(link)
        return links

    def resource(self, row: Mapping[str, Any], key: str) -> schema.Resource:
        ref, path = f"resources/{row['id']}", f"resources[{row['id']}]"
        kind = _RESOURCE_KINDS.get(row["kind"])
        if kind is None:
            msg = f"{ref}: unknown resource kind {row['kind']!r}"
            raise ValueError(msg)
        links = [_link(link) for link in row.get("links", [])]
        among_links = row.get("source") in {link.url for link in links}  # the designated link of the description
        if among_links:
            self.unmapped[f"{path}.source"] = row["source"]
        described_by = None
        describing = {f"{path}.{name}": row[name] for name in ("work", "workReason", "pg") if name in row}
        if row.get("work") and self.resolves(ref, describing, row["work"]):
            locator = _locator(ref, row.get("pg"))
            described_by = schema.DescribedBy(work=self.names[row["work"]].key, reason=row.get("workReason") or "", locator=locator)
        work_links = self.work_links(row, ref)
        return schema.Resource(
            key=key,
            legacy_id=row["id"],
            kind=kind,
            name=row["resource"],
            description=row["description"],
            provider=_text(row.get("provider")),
            publisher=_text(row.get("publisher")),
            year=row.get("year"),
            citation=_text(row.get("cite")),
            tags=list(row.get("tags", [])),
            links=links,
            origin_url=None if among_links else _text(row.get("source")),
            access_note=_text(row.get("accessNote")),
            described_by=described_by,
            work_links=work_links,
        )

    def resources(self) -> dict[str, schema.Resource]:
        resources: dict[str, schema.Resource] = {}
        for row in self.data.get("resources", []):
            key = resource_key(row["resource"], resources)
            resources[key] = self.resource(row, key)
        return resources


def build_project(page: LegacyPage, settings: schema.ProjectSettings, *, graph_columns: Mapping[str, str], pdf_root: Path) -> MigratedProject:
    """Map the dataset of a legacy graph page into the records of a project.

    Parameters
    ----------
    page : LegacyPage
        Parsed legacy page.
    settings : schema.ProjectSettings
        Settings of the project, returned with the records; its `claims` gain every further claim slot a legacy work fills,
        in `Claims` field order after the given ones, so every filled claim is a review item.
    graph_columns : Mapping[str, str]
        Each key of `papers[].conservation` to a matrix column key of the settings. The keys must map onto distinct
        columns of the settings matrix, as the migration config validates; this function does not check that again.
    pdf_root : Path
        Folder the `papers[].pdf` paths are relative to.

    Returns
    -------
    MigratedProject
        Taxonomy, works and resources in legacy order, the existing PDF files, the issues found and the unmapped values.

    Raises
    ------
    ValueError
        If a paper, idea or resource id repeats, two building blocks share a name after whitespace collapse, a citation
        label does not parse, a year is invalid, a conservation key has no column, a work has no labels, a PDF path leaves
        the root or a connection type or resource kind is unknown.

    """
    mapper = _Mapper(page, graph_columns, pdf_root)
    taxonomy = mapper.taxonomy()
    mapper.collect_relations()
    works = {(work := mapper.work(paper)).key: work for paper in mapper.data["papers"]}
    mapper.stray_pdfs()
    resources = mapper.resources()
    held = {name for work in works.values() for name in schema.Claims.model_fields if getattr(work.claims, name) is not None}
    filled = [name for name in schema.Claims.model_fields if name in held and name not in settings.claims]
    return MigratedProject(
        settings=schema.ProjectSettings.model_validate(settings.model_dump(mode="json") | {"claims": [*settings.claims, *filled]}),
        taxonomy=taxonomy,
        works=MappingProxyType(works),
        resources=MappingProxyType(resources),
        pdf_sources=MappingProxyType(dict(mapper.pdf_sources)),
        issues=tuple(mapper.issues),
        unmapped=MappingProxyType(dict(mapper.unmapped)),
    )
