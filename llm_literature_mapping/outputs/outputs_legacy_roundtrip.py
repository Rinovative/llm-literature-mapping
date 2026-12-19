"""Round-trip comparison of a template page's own payloads with the payloads the bridge projected from the records.

Responsibilities:
  - Decide whether the round trip applies (`applies`): it is the migration's acceptance on the migration snapshot, so
    a project with a check or an audit entry of another run than the migration carries review changes and is not
    compared
  - Compare two `PagePayloads` value by value: list tables by stable row identity, everything else by key, and the row
    order of the tables the renderer walks in array order
  - Explain every difference by one named rule resolved against the record behind the field, count the explained ones
    per rule and payload key and list the rest
  - List a paper title that both sides hold alike but without exactly the marker and label its state needs (notes),
    as equal values give no difference a rule could judge
  - Render the result as Markdown

Design principles:
  - A difference is a leaf: objects are walked key by key, any other value (lists included) is compared whole, so the
    order inside a value always counts; relation tables are keyed by position, which is their legacy index, and so are
    the `connections` of a resource row (each its work link) where both sides hold a list
  - Every comparison, in the walk and in each rule, is type-exact: `true` is not `1`
  - Unexplained before any rule: a dataset table that is a list on one side only, and a changed order of the rows both
    sides share in a table of `ORDERED_TABLES`
  - The rules (notes) are the bridge's deliberate changes and the migration rules' decisions and nothing else, each
    resolved against the record behind the field; anything else is unexplained and fails the round trip

This module does NOT:
  - Read or write pages or project records, or judge whether a canonical value is right
  - Explain what a review changed (corrected or removed values, added relations, evidences or works): the bridge cannot
    place a new work, and P3 replaces it

Notes:
  The template value behind a difference is its reference value, behind an access entry (`publicationAccess/<id>`,
  `paperWebAccess/<id>`) the union by URL of both template tables, as the migration reads `links.access`. A record
  value counts as the projection writes it (`canonical`): a shown text marked unless its item is checked, a paper
  title with the marker of its bibliography's state (`outputs_legacy_dataset.title_marker`), an empty value as the
  field's default, a link list (`links.code`, `.weights`, `.access`) as `link_row` rows.
  The rules, in the order they are tried:
    - normalisation: '' and null, or absent and [], at a leaf; no other values are equal
    - empty_anchor: `edges[].sourceAnchor` without page and label in the template, absent in the projection, of a
      relation without cited locator
    - null_work: `resources[].work` null in the template, absent in the projection, of a resource without describing work
    - null_page: `resources[].connections[].pg` null in the template, absent in the projection, of a work link whose
      locator has no page
    - d2_marker: the item behind a shown text is not checked against the current PDF (`outputs_checks.checked`, the
      projection's rule), the template holds the record text and the projection it with the marker of the project
      language; the shown texts are the statements, relation texts, resource texts (`resources[].workReason`,
      `resources[].connections[].reason`), the description of a work's only application evidence the projection
      marks (a note joined from several evidences is not explained) and a paper title, marked by its bibliography's
      state (`title_marker`: the D2 marker while unverified, the agent's marker when verified by agent, then the
      classification label while the classification is unchecked); `canonical_merge` and `migration_rule` compare a
      title with that marker too. A paper title both sides hold alike is unexplained where it is the record's title
      bare or followed by a marker of `MARKERS` or `outputs_checks.AGENT_MARKERS`, with or without a label of
      `outputs_checks.CLASSIFICATION_LABELS`, other than the marker and label its state needs, also where it needs
      none; any other equal title, one that merely starts with the record's title included, is not compared
    - pdf_target: `papers[].pdf` is `pdf_base` plus the filed PDF's name; an idea's target is exactly the derived PDF
      target and the template's is a PDF target or absent
    - access_union: the projection's access entry holds its template value, the union of both template tables
    - canonical_merge: the projection holds the record value at that exact field (a matrix cell through
      `graph_columns`; a work's link lists, `availability/<id>/code` and `/weights` and the access entries, its URL and
      tier among the fields) and a graph alternative of that field holds the template value
    - migration_rule: the projection holds the current record value at the field behind the difference (the fields of
      `canonical_merge` and `d2_marker`, and the role of a work's only application evidence), and an audit entry of run
      `migration` and action `alternative_resolved` at exactly that field holds the template value as its `previous`
      (the value before the rule, which `migration_rules` always writes; '' and null equal) or as a reading of that
      field from the graph page (`migration_rules` moves such readings there); a field without record value, a reading
      of another source or field and an entry of another run explain nothing
    - legend_rebuild: the legend entry is the one `derive_legend` gives, or the template's empty-cell entry

"""

import json
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from llm_literature_mapping.migration import migration_rules
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

from . import outputs_checks as checks
from .outputs_legacy_dataset import (
    CLAIMS,
    EMPTY_CELL,
    MARKERS,
    ORDERED_TABLES,
    PDF_LABEL,
    RELATION_TABLES,
    PagePayloads,
    derive_legend,
    legacy_relations,
    link_row,
    row_key,
    title_marker,
)


class _Absent:
    """Marker of a key one side does not have."""

    def __repr__(self) -> str:
        return "(absent)"


_ABSENT = _Absent()
_EMPTY: tuple[tuple[object, object], ...] = (("", None), (None, ""))  # equal empty values: at a leaf and as an entry's `previous`
_EQUAL: tuple[tuple[object, object], ...] = (*_EMPTY, (_ABSENT, []), ([], _ABSENT))  # equal leaf pairs
_ACCESS = ("publicationAccess", "paperWebAccess")  # the access tables: the template's are joined, the projection writes both
_LINK_LISTS = ("links.code", "links.weights", "links.access")  # the record fields the page holds as `link_row` rows
_EMPTY_ANCHOR = {"pg": None, "label": ""}  # the template's source anchor of an edge without cited locator
_SHOWN_RELATION_TEXT = {"edges": "d", "additionalPaperRoles": "d", "inheritance": "detail", "componentUses": "how"}
# (payload key, row field) -> (path of the item whose check decides, path of the statement) behind a shown text, `{row}` the row's id;
# a paper title is marked by its bibliography's state (`title_marker`) and resolved through `_MERGED`
_STATEMENTS: Mapping[tuple[str, ...], tuple[str, str]] = {
    ("papers", "title"): ("metadata.title", "metadata.title"),
    ("ideas", "how"): ("implementations[{row}]", "implementations[{row}].how"),
    ("ideas", "transfer"): ("implementations[{row}]", "implementations[{row}].transfer"),
    ("conservationScope",): ("matrix.scope", "matrix.scope"),
    **{("paperLabels", name): (f"claims.{field}", f"claims.{field}") for field, name in CLAIMS.items()},
}
_MERGED: Mapping[tuple[str, ...], tuple[str, object]] = {  # (payload key, row field) -> record field path, default of an empty value
    ("ideas", "physics"): ("implementations[{row}].physics", None),
    ("ideas", "how"): ("implementations[{row}].how.text", ""),
    ("ideas", "transfer"): ("implementations[{row}].transfer.text", ""),
    ("ideas", "name"): ("implementations[{row}].name", None),
    ("ideas", "paperPage"): ("implementations[{row}].how.locator.page", None),
    ("ideas", "paperSpot"): ("implementations[{row}].how.locator.place", ""),
    ("papers", "title"): ("metadata.title", None),
    ("papers", "web"): ("metadata.url", ""),
    ("paperTiers",): ("classification.tier", ""),
    ("availability", "code"): ("links.code", None),
    ("availability", "weights"): ("links.weights", None),
    **{(table,): ("links.access", None) for table in _ACCESS},
}
_CELL = "matrix.cells."  # the field path prefix of a matrix cell
type _Owner = schema.Work | schema.Resource
type _Found = tuple[_Owner, str, object, str | None]  # record, field path, default of an empty value, item whose check decides


@dataclass(frozen=True, slots=True)
class Difference:
    """One differing leaf: its path (payload key first) and both values; `(absent)` for a missing key."""

    path: tuple[str, ...]
    reference: Any
    projected: Any


@dataclass(frozen=True, slots=True)
class RoundTripReport:
    """Explained differences counted by (rule, payload key) and the unexplained ones."""

    counts: Mapping[tuple[str, str], int]
    unexplained: tuple[Difference, ...]

    @property
    def ok(self) -> bool:
        """Whether every difference is explained."""
        return not self.unexplained


def _rows(table: str, rows: list[Any]) -> Any:  # noqa: ANN401 - any JSON value
    """Return an ordered table keyed by row identity, a relation table keyed by position; any other list unchanged."""
    if table not in ORDERED_TABLES and table not in RELATION_TABLES.values():
        return rows
    keyed = {row_key(table, row) if table in ORDERED_TABLES else str(index): row for index, row in enumerate(rows)}
    if len(keyed) != len(rows):
        msg = f"{table}: rows repeat an identity"
        raise ValueError(msg)
    return keyed


def _same(first: object, second: object) -> bool:
    """Whether two values are equal with their JSON types (true is not 1); `(absent)` equals only itself."""
    if first is _ABSENT or second is _ABSENT:
        return first is second
    return json.dumps(first, sort_keys=True, default=repr) == json.dumps(second, sort_keys=True, default=repr)


def _paired(first: object, second: object, pairs: tuple[tuple[object, object], ...]) -> bool:
    """Whether two values are equal or form one of the pairs, each compared with its JSON type."""
    return _same(first, second) or any(_same(first, one) and _same(second, other) for one, other in pairs)


def _page(field: str, value: object) -> object:
    """Return a record value as the page holds it: a link list of `_LINK_LISTS` as `link_row` rows, any other value unchanged."""
    if field not in _LINK_LISTS or not isinstance(value, list):
        return value
    try:
        return [link_row(schema.Link.model_validate(item)) for item in value]
    except ValueError:  # an item that is no link: the value is compared as it is
        return value


def _field(path: tuple[str, ...]) -> tuple[str, ...]:
    """Return the (payload key, row field) of a path to a field of a row, (payload key,) of a path to an entry, else ()."""
    return path[0::2] if 2 <= len(path) <= 3 else ()  # noqa: PLR2004 - payload key, row and field


def _access(path: tuple[str, ...]) -> bool:
    """Whether a path names an entry of an access table, `publicationAccess/<id>` or `paperWebAccess/<id>`."""
    return len(path) == 2 and path[0] in _ACCESS  # noqa: PLR2004 - payload key and work


def _walk(path: tuple[str, ...], reference: Any, projected: Any, found: list[Difference]) -> None:  # noqa: ANN401 - JSON values
    if _same(reference, projected):
        return
    if _field(path) == ("resources", "connections") and isinstance(reference, list) and isinstance(projected, list):
        reference, projected = dict(enumerate(reference)), dict(enumerate(projected))  # by position, its work link
    if isinstance(reference, dict) and isinstance(projected, dict):
        for key in [*reference, *(key for key in projected if key not in reference)]:
            _walk((*path, str(key)), reference.get(key, _ABSENT), projected.get(key, _ABSENT), found)
    else:
        found.append(Difference(path, reference, projected))


class _Rules:
    """The named rules of the bridge, bound to the reference, the projection, the project and the projection's inputs."""

    def __init__(  # noqa: PLR0913 - the two payloads, the project and the projection's three inputs
        self,
        reference: PagePayloads,
        projected: PagePayloads,
        project: store.Project,
        graph_columns: Mapping[str, str],
        pdf_base: str,
        bindings: Mapping[str, schema.EvidenceBinding],
    ) -> None:
        self.reference, self.pdf_base, self.bindings, self.language = reference, pdf_base, bindings, project.settings.language
        self.marker = MARKERS[self.language]
        self.columns = dict(graph_columns)  # page conservation key -> matrix column
        self.works = {work.legacy_id: work for work in project.works.values()}
        self.resources = {resource.legacy_id or resource.key: resource for resource in project.resources.values()}
        self.relations = {RELATION_TABLES[kind]: rows for kind, rows in legacy_relations(project).items()}
        tables = (reference.dataset.get("ideas"), projected.dataset.get("ideas"))
        self.ideas = [{row.get("id"): row for row in rows} if isinstance(rows, list) else {} for rows in tables]
        papers = (reference.dataset.get("papers"), projected.dataset.get("papers"))
        self.titles = [{row_key("papers", row): row.get("title", _ABSENT) for row in rows} if isinstance(rows, list) else {} for rows in papers]
        self.legend: dict[str, object] = dict(derive_legend(project))
        self.legend[EMPTY_CELL] = reference.legend.get(EMPTY_CELL, _ABSENT)
        self.rules: tuple[tuple[str, Callable[[Difference], bool]], ...] = (
            ("normalisation", self.normalisation),
            ("empty_anchor", self.empty_anchor),
            ("null_work", self.null_work),
            ("null_page", self.null_page),
            ("d2_marker", self.d2_marker),
            ("pdf_target", self.pdf_target),
            ("access_union", self.access_union),
            ("canonical_merge", self.canonical_merge),
            ("migration_rule", self.migration_rule),
            ("legend_rebuild", self.legend_rebuild),
        )

    def work(self, path: tuple[str, ...]) -> schema.Work | None:
        """Return the work of the row a path names: a paper, a work-keyed entry or the owner of an idea."""
        if len(path) < 2:  # noqa: PLR2004 - payload key and row
            return None
        legacy: Any = path[1]
        if path[0] == "ideas":
            row = self.ideas[0].get(legacy) or self.ideas[1].get(legacy) or {}
            legacy = row.get("paperId")
        return self.works.get(legacy) if isinstance(legacy, str) else None

    def relation(self, path: tuple[str, ...]) -> tuple[schema.Work, schema.Relation] | None:
        """Return the relation behind the row a path names in a relation table, with its work."""
        rows = self.relations.get(path[0], [])
        return rows[int(path[1])] if len(path) > 1 and path[1].isdigit() and int(path[1]) < len(rows) else None

    def link(self, path: tuple[str, ...]) -> tuple[schema.Resource, schema.ResourceWorkLink] | None:
        """Return the work link behind a path into a connection, `resources/<id>/connections/<index>/<field>`, with its resource."""
        if len(path) != 5 or path[0::2][:2] != ("resources", "connections") or not path[3].isdigit():  # noqa: PLR2004
            return None
        resource = self.resources.get(path[1])
        links = resource.work_links if resource is not None else []
        return (resource, links[int(path[3])]) if resource is not None and int(path[3]) < len(links) else None

    def marked(self, owner: _Owner, item: str, text: str) -> str:
        """Return a shown text as the projection marks it: a paper title by its bibliography's state (`title_marker`), another unless checked."""
        if item == "metadata.title" and isinstance(owner, schema.Work):
            return text + title_marker(self.bindings, owner, self.language)
        return text if checks.checked(self.bindings, owner, item) else text + self.marker

    def canonical(self, owner: _Owner, field: str, default: object, item: str | None) -> object:
        """Return what the projection writes for the record value at a field path.

        A shown text (`item` names the item whose check decides) is marked as the projection marks it (`marked`); an
        empty or absent value becomes the field's default where it has one; a link list holds `link_row` rows.
        """
        value = _resolve(owner, field)
        if item is not None and isinstance(value, str):
            return self.marked(owner, item, value)
        return default if default is not None and (value is _ABSENT or not value) else _page(field, value)

    def template(self, difference: Difference) -> object:
        """Return the template value behind a difference: the union by URL of both template tables for an access entry, else the reference."""
        path = difference.path
        if not _access(path):
            return difference.reference
        union: dict[str, Any] = {}
        for row in [*self.reference.dataset.get("publicationAccess", {}).get(path[1], []), *self.reference.web_access.get(path[1], [])]:
            union.setdefault(row["url"], row)
        return list(union.values())

    def record_field(self, path: tuple[str, ...]) -> _Found | None:
        """Return the record, field path, default and deciding item behind a projected value, None for a value no rule maps.

        The mapped values are the fields of `canonical_merge`, the shown texts (statements, relation and resource texts,
        the description of a work's only application evidence, with the item whose check decides) and that evidence's
        role; a note joined from several evidences maps to nothing.
        """
        field, found, linked = _field(path), self.relation(path), self.link(path)
        if found is not None:
            item = f"relations[{found[1].id}]"
            return (found[0], f"{item}.detail", None, item) if path[2:] == (_SHOWN_RELATION_TEXT[path[0]],) else None
        if linked is not None:
            item = f"work_links[{linked[1].id}]"
            return (linked[0], f"{item}.reason", None, item) if path[4] == "reason" else None
        if field == ("resources", "workReason") and (resource := self.resources.get(path[1])) is not None:
            return resource, "described_by.reason", None, "described_by"
        work = self.work(path)
        if work is None:
            return None
        if len(path) == 4 and path[0::2] == ("papers", "conservation") and path[3] in self.columns:  # noqa: PLR2004 - a matrix cell
            return work, f"{_CELL}{self.columns[path[3]]}", EMPTY_CELL, None
        if field in (("drumEvidence", "description"), ("drumEvidence", "role")) and len(work.application_evidence) == 1:
            evidence = f"application_evidence[{work.application_evidence[0].id}]"
            return work, f"{evidence}.{field[1]}", None, evidence if field[1] == "description" else None
        statement = _STATEMENTS.get(field)
        decides = statement[0].format(row=path[1]) if statement is not None else None
        if field in _MERGED:
            return work, _MERGED[field][0].format(row=path[1]), _MERGED[field][1], decides
        return (work, statement[1].format(row=path[1]) + ".text", None, decides) if statement is not None else None

    def normalisation(self, difference: Difference) -> bool:
        return _paired(difference.reference, difference.projected, _EQUAL)

    def empty_anchor(self, difference: Difference) -> bool:
        path, found = difference.path, self.relation(difference.path)
        anchor = path[0] == "edges" and path[2:] == ("sourceAnchor",) and _same(difference.reference, _EMPTY_ANCHOR)
        return anchor and difference.projected is _ABSENT and found is not None and found[1].cited is None

    def null_work(self, difference: Difference) -> bool:
        resource = self.resources.get(difference.path[1]) if _field(difference.path) == ("resources", "work") else None
        return resource is not None and resource.described_by is None and difference.reference is None and difference.projected is _ABSENT

    def null_page(self, difference: Difference) -> bool:
        linked = self.link(difference.path)
        page = linked is not None and difference.path[4] == "pg" and linked[1].locator.page is None
        return page and difference.reference is None and difference.projected is _ABSENT

    def d2_marker(self, difference: Difference) -> bool:
        found = self.record_field(difference.path)
        if found is None:
            return False
        owner, field, _, item = found
        text = _resolve(owner, field)
        if item is None or not isinstance(text, str) or (marked := self.marked(owner, item, text)) == text:
            return False
        return _same(difference.reference, text) and _same(difference.projected, marked)

    def pdf_target(self, difference: Difference) -> bool:
        path, work = difference.path, self.work(difference.path)
        pdf = work.metadata.pdf if work else None
        if pdf is None or len(path) < 3:  # noqa: PLR2004 - payload key, row and field
            return False
        if path[0] == "papers" and path[2:] == ("pdf",):
            return _same(difference.projected, self.pdf_base + pdf.name)
        if path[0] != "ideas" or path[2] != "target":
            return False
        before, after = (side.get(path[1], {}).get("target", _ABSENT) for side in self.ideas)
        derived = {"url": self.pdf_base + pdf.name, "kind": "pdf", "label": PDF_LABEL}
        return _same(after, derived) and (before is _ABSENT or (isinstance(before, dict) and _same(before.get("kind"), "pdf")))

    def access_union(self, difference: Difference) -> bool:
        return _access(difference.path) and _same(difference.projected, self.template(difference))

    def canonical_merge(self, difference: Difference) -> bool:
        path, work, template = difference.path, self.work(difference.path), self.template(difference)
        cell = len(path) == 4 and path[0::2] == ("papers", "conservation") and path[3] in self.columns  # noqa: PLR2004 - a matrix cell
        merged: tuple[str, object] | None = (f"{_CELL}{self.columns[path[3]]}", EMPTY_CELL) if cell else _MERGED.get(_field(path))
        if work is None or merged is None:
            return False
        field = merged[0].format(row=path[1])
        graph = (item.source.artifact == "graph" and item.field == field and _same(item.value, template) for item in work.alternatives)
        statement = _STATEMENTS.get(_field(path))  # a cell path has no (payload key, row field), so no statement
        item = statement[0].format(row=path[1]) if statement is not None else None
        return any(graph) and _same(difference.projected, self.canonical(work, field, merged[1], item))

    def migration_rule(self, difference: Difference) -> bool:
        found = self.record_field(difference.path)
        if found is None:
            return False
        owner, field, default, item = found
        template = self.template(difference)
        resolved = [entry for entry in owner.audit if (entry.run, entry.action, entry.field) == (migration_rules.RUN, "alternative_resolved", field)]
        readings = [reading for entry in resolved for reading in entry.readings]
        graph = (reading.source.artifact == "graph" and reading.field == field and _same(reading.value, template) for reading in readings)
        held = any(_paired(template, _page(field, entry.previous), _EMPTY) for entry in resolved) or any(graph)
        current = self.canonical(owner, field, default, item)
        return held and current is not _ABSENT and _same(difference.projected, current)

    def legend_rebuild(self, difference: Difference) -> bool:
        path = difference.path
        return path[0] == "evidenceNames" and len(path) == 2 and _same(difference.projected, self.legend.get(path[1], _ABSENT))  # noqa: PLR2004

    def explain(self, difference: Difference) -> str | None:
        return next((name for name, rule in self.rules if rule(difference)), None)

    def unmarked_titles(self) -> list[Difference]:
        """Return each paper title both sides hold alike that is its work's title bare or with another marker than its state needs (module notes)."""
        found: list[Difference] = []
        for legacy, title in self.titles[1].items():
            work = self.works.get(legacy)
            if work is None or not isinstance(title, str) or not _same(self.titles[0].get(legacy, _ABSENT), title):
                continue  # no work, or the walk found the titles differ and the rules judge them
            bare, needed = work.metadata.title, title_marker(self.bindings, work, self.language)
            states = ("", *MARKERS.values(), *checks.AGENT_MARKERS.values())
            labels = ("", *(f" [{label}]" for label in checks.CLASSIFICATION_LABELS.values()))
            wrong = {bare + state + label for state in states for label in labels} - {bare + needed}  # missing, another or obsolete
            if title in wrong:
                found.append(Difference(("papers", legacy, "title"), title, title))
        return found


def _resolve(owner: _Owner, field: str) -> object:
    """Return the record value at a field path, `(absent)` when the path names nothing."""
    try:
        return schema.resolve_field(owner, field)
    except LookupError:
        return _ABSENT


def applies(project: store.Project) -> bool:
    """Return whether the round trip applies: no work or resource carries a check or an audit entry of another run than the migration.

    The round trip is the migration's acceptance on the migration snapshot; checks come only from the review, and an
    entry of another run marks a review's changes, which no rule explains (module notes).
    """
    owners: list[_Owner] = [*project.works.values(), *project.resources.values()]
    return not any(owner.checks for owner in owners) and all(entry.run == migration_rules.RUN for owner in owners for entry in owner.audit)


def compare(  # noqa: PLR0913 - the two payloads, the project and the projection's three inputs
    reference: PagePayloads,
    projected: PagePayloads,
    project: store.Project,
    *,
    graph_columns: Mapping[str, str],
    pdf_base: str,
    bindings: Mapping[str, schema.EvidenceBinding],
) -> RoundTripReport:
    """Compare a template's payloads with the projected ones and explain each difference by a named rule.

    The round trip is the migration's acceptance: its callers compare a project only where `applies` holds, since a
    review's changes stay unexplained.

    Parameters
    ----------
    reference : PagePayloads
        The template page's own payloads (`outputs_legacy_page.read_payloads`).
    projected : PagePayloads
        The payloads as written (`outputs_legacy_page.write_page`).
    project : store.Project
        The project the payloads were projected from.
    graph_columns : Mapping[str, str]
        The projection's map of page conservation key to matrix column.
    pdf_base : str
        The projection's prefix of a filed PDF's name.
    bindings : Mapping[str, schema.EvidenceBinding]
        The projection's current binding of each work's PDF by work key, so the D2 rule judges as the projection marked.

    Returns
    -------
    RoundTripReport
        Counts per rule and payload key, and the unexplained differences.

    Raises
    ------
    ValueError
        If rows of a list table repeat an identity.

    """
    found: list[Difference] = []
    fixed: list[Difference] = []  # unexplained before any rule: a table type change or a changed row order
    for table in [*reference.dataset, *(table for table in projected.dataset if table not in reference.dataset)]:
        before, after = reference.dataset.get(table, _ABSENT), projected.dataset.get(table, _ABSENT)
        if isinstance(before, list) != isinstance(after, list):
            fixed.append(Difference((table,), before, after))
            continue
        if isinstance(before, list) and isinstance(after, list):
            if table in ORDERED_TABLES:
                order = [[row_key(table, row) for row in rows] for rows in (before, after)]
                shared = set(order[0]) & set(order[1])
                if [key for key in order[0] if key in shared] != [key for key in order[1] if key in shared]:
                    fixed.append(Difference((table, "(row order)"), order[0], order[1]))
            before, after = _rows(table, before), _rows(table, after)
        _walk((table,), before, after, found)
    for name, old, new in (
        ("clusterAtlas", reference.cluster_atlas, projected.cluster_atlas),
        ("paperWebAccess", reference.web_access, projected.web_access),
        ("evidenceNames", reference.legend, projected.legend),
    ):
        _walk((name,), dict(old), dict(new), found)
    rules = _Rules(reference, projected, project, graph_columns, pdf_base, bindings)
    counts, unexplained = Counter[tuple[str, str]](), [*fixed, *rules.unmarked_titles()]
    for difference in found:
        if (rule := rules.explain(difference)) is None:
            unexplained.append(difference)
        else:
            counts[rule, difference.path[0]] += 1
    return RoundTripReport(dict(sorted(counts.items())), tuple(unexplained))


def _value(value: Any) -> str:  # noqa: ANN401 - any JSON value
    text = repr(value) if value is _ABSENT else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 160 else text[:157] + "..."  # noqa: PLR2004 - a readable line


def render_markdown(report: RoundTripReport) -> str:
    """Return the report as Markdown: a count table per rule and payload key, then every unexplained difference."""
    lines = ["# Round trip of the legacy graph page", "", f"Unexplained differences: {len(report.unexplained)}", ""]
    lines += ["| Rule | Payload key | Count |", "|---|---|---:|"]
    lines += [f"| {rule} | {key} | {count} |" for (rule, key), count in report.counts.items()]
    if report.unexplained:
        lines += ["", "## Unexplained", ""]
        lines += [f"- `{'/'.join(item.path)}`: {_value(item.reference)} -> {_value(item.projected)}" for item in report.unexplained]
    return "\n".join(lines) + "\n"
