"""Round-trip comparison of a template page's own payloads with the payloads the bridge projected from the records.

Responsibilities:
  - Compare two `PagePayloads` value by value: list tables by stable row identity, everything else by key, and the row
    order of the tables the renderer walks in array order
  - Explain every difference by one named rule resolved against the record behind the field, count the explained ones
    per rule and payload key and list the rest
  - Render the result as Markdown

Design principles:
  - A difference is a leaf: objects are walked key by key, any other value (lists included) is compared whole, so the
    order inside a value always counts; relation tables are keyed by position, which is their legacy index, and so are
    the `connections` of a resource row (each its work link) where both sides hold a list
  - Unexplained before any rule: a dataset table that is a list on one side only, and a changed order of the rows both
    sides share in a table of `ORDERED_TABLES`
  - The rules (notes) are the bridge's deliberate changes and nothing else, each resolved against the record behind the
    field and type-preserving; anything else is unexplained and fails the round trip

This module does NOT:
  - Read or write pages or project records, or judge whether a canonical value is right

Notes:
  The rules, in the order they are tried:
    - normalisation: '' and null, or absent and [], at a leaf; no other values are equal
    - empty_anchor: `edges[].sourceAnchor` without page and label in the template, absent in the projection, of a
      relation without cited locator
    - null_work: `resources[].work` null in the template, absent in the projection, of a resource without describing work
    - null_page: `resources[].connections[].pg` null in the template, absent in the projection, of a work link whose
      locator has no page
    - d2_marker: the record text behind a shown text is not verified, the template holds it and the projection it with
      the marker of the project language; the shown texts are the statements, relation texts and resource texts
      (`resources[].workReason`, `resources[].connections[].reason`) the projection marks
    - pdf_target: `papers[].pdf` is `pdf_base` plus the filed PDF's name; an idea's target is exactly the derived PDF
      target and the template's is a PDF target or absent
    - access_union: an access entry is the union by URL of both template tables
    - canonical_merge: the projection holds what the projection gives for the record value at that exact field (a matrix
      cell through `graph_columns`) and a graph alternative of that field holds the template value
    - legend_rebuild: the legend entry is the one `derive_legend` gives, or the template's empty-cell entry

"""

import json
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from src.project import project_schema as schema
from src.project import project_store as store

from .outputs_legacy_dataset import (
    CLAIMS,
    EMPTY_CELL,
    MARKERS,
    ORDERED_TABLES,
    PDF_LABEL,
    RELATION_TABLES,
    VERIFIED,
    PagePayloads,
    derive_legend,
    legacy_relations,
    row_key,
)


class _Absent:
    """Marker of a key one side does not have."""

    def __repr__(self) -> str:
        return "(absent)"


_ABSENT = _Absent()
_EQUAL: tuple[tuple[object, object], ...] = (("", None), (None, ""), (_ABSENT, []), ([], _ABSENT))  # equal leaf pairs
_EMPTY_ANCHOR = {"pg": None, "label": ""}  # the template's source anchor of an edge without cited locator
_SHOWN_RELATION_TEXT = {"edges": "d", "additionalPaperRoles": "d", "inheritance": "detail", "componentUses": "how"}
_STATEMENTS: Mapping[tuple[str, ...], str] = {  # (payload key, row field) -> record path of the statement behind a shown text, `{row}` the row's id
    ("ideas", "how"): "implementations[{row}].how",
    ("ideas", "transfer"): "implementations[{row}].transfer",
    ("conservationScope",): "matrix.scope",
    **{("paperLabels", name): f"claims.{field}" for field, name in CLAIMS.items()},
}
_MERGED: Mapping[tuple[str, ...], tuple[str, object]] = {  # (payload key, row field) -> record field path, default of an empty value
    ("ideas", "physics"): ("implementations[{row}].physics", None),
    ("ideas", "how"): ("implementations[{row}].how.text", ""),
    ("ideas", "transfer"): ("implementations[{row}].transfer.text", ""),
    ("ideas", "name"): ("implementations[{row}].name", None),
    ("ideas", "paperPage"): ("implementations[{row}].how.locator.page", None),
    ("ideas", "paperSpot"): ("implementations[{row}].how.locator.place", ""),
    ("papers", "title"): ("metadata.title", None),
    ("paperTiers",): ("classification.tier", ""),
}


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


def _field(path: tuple[str, ...]) -> tuple[str, ...]:
    """Return the (payload key, row field) of a path to a field of a row, (payload key,) of a path to an entry, else ()."""
    return path[0::2] if 2 <= len(path) <= 3 else ()  # noqa: PLR2004 - payload key, row and field


def _walk(path: tuple[str, ...], reference: Any, projected: Any, found: list[Difference]) -> None:  # noqa: ANN401 - JSON values
    if reference == projected:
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

    def __init__(
        self, reference: PagePayloads, projected: PagePayloads, project: store.Project, graph_columns: Mapping[str, str], pdf_base: str
    ) -> None:
        self.reference, self.marker, self.pdf_base = reference, MARKERS[project.settings.language], pdf_base
        self.columns = dict(graph_columns)  # page conservation key -> matrix column
        self.works = {work.legacy_id: work for work in project.works.values()}
        self.resources = {resource.legacy_id or resource.key: resource for resource in project.resources.values()}
        self.relations = {RELATION_TABLES[kind]: [relation for _, relation in rows] for kind, rows in legacy_relations(project).items()}
        tables = (reference.dataset.get("ideas"), projected.dataset.get("ideas"))
        self.ideas = [{row.get("id"): row for row in rows} if isinstance(rows, list) else {} for rows in tables]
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

    def relation(self, path: tuple[str, ...]) -> schema.Relation | None:
        """Return the relation behind the row a path names in a relation table."""
        rows = self.relations.get(path[0], [])
        return rows[int(path[1])] if len(path) > 1 and path[1].isdigit() and int(path[1]) < len(rows) else None

    def link(self, path: tuple[str, ...]) -> schema.ResourceWorkLink | None:
        """Return the work link behind a path into a connection, `resources/<id>/connections/<index>/<field>`."""
        if len(path) != 5 or path[0::2][:2] != ("resources", "connections") or not path[3].isdigit():  # noqa: PLR2004
            return None
        links = self.resources[path[1]].work_links if path[1] in self.resources else []
        return links[int(path[3])] if int(path[3]) < len(links) else None

    def statement(self, path: tuple[str, ...]) -> tuple[str, bool] | None:
        """Return the record text behind a shown text (statement, relation or resource link) and whether it is verified."""
        if (relation := self.relation(path)) is not None:
            return (relation.detail, relation.citing.status in VERIFIED) if path[2:] == (_SHOWN_RELATION_TEXT[path[0]],) else None
        if (link := self.link(path)) is not None:
            return (link.reason, link.locator.status in VERIFIED) if path[4] == "reason" else None
        resource = self.resources.get(path[1]) if _field(path) == ("resources", "workReason") else None
        if resource is not None and (described := resource.described_by) is not None:
            return described.reason, described.locator.status in VERIFIED
        work, field = self.work(path), _field(path)
        if work is None:
            return None
        if field == ("drumEvidence", "description") and work.application_evidence:
            item = work.application_evidence[0]
            return item.description, bool(item.locators) and all(locator.status in VERIFIED for locator in item.locators)
        value = _resolve(work, _STATEMENTS[field].format(row=path[1])) if field in _STATEMENTS else None
        return (value.text, value.locator.status in VERIFIED) if isinstance(value, schema.Statement) else None

    def canonical(self, work: schema.Work, field: str, default: object) -> object:
        """Return what the projection writes for the record value at a field path.

        A statement's text is marked unless verified; an empty value becomes the field's default where it has one.
        """
        statement = _resolve(work, field.removesuffix(".text")) if field.endswith(".text") else None
        if isinstance(statement, schema.Statement):
            return statement.text if statement.locator.status in VERIFIED else statement.text + self.marker
        value = _resolve(work, field)
        return default if default is not None and not value else value

    def normalisation(self, difference: Difference) -> bool:
        return (difference.reference, difference.projected) in _EQUAL

    def empty_anchor(self, difference: Difference) -> bool:
        path, relation = difference.path, self.relation(difference.path)
        anchor = path[0] == "edges" and path[2:] == ("sourceAnchor",) and difference.reference == _EMPTY_ANCHOR
        return anchor and difference.projected is _ABSENT and relation is not None and relation.cited is None

    def null_work(self, difference: Difference) -> bool:
        resource = self.resources.get(difference.path[1]) if _field(difference.path) == ("resources", "work") else None
        return resource is not None and resource.described_by is None and difference.reference is None and difference.projected is _ABSENT

    def null_page(self, difference: Difference) -> bool:
        link = self.link(difference.path)
        page = link is not None and difference.path[4] == "pg" and link.locator.page is None
        return page and difference.reference is None and difference.projected is _ABSENT

    def d2_marker(self, difference: Difference) -> bool:
        found = self.statement(difference.path)
        if found is None or found[1]:
            return False
        return difference.reference == found[0] and difference.projected == found[0] + self.marker

    def pdf_target(self, difference: Difference) -> bool:
        path, work = difference.path, self.work(difference.path)
        pdf = work.metadata.pdf if work else None
        if pdf is None or len(path) < 3:  # noqa: PLR2004 - payload key, row and field
            return False
        if path[0] == "papers" and path[2:] == ("pdf",):
            return difference.projected == self.pdf_base + pdf.name
        if path[0] != "ideas" or path[2] != "target":
            return False
        before, after = (side.get(path[1], {}).get("target", _ABSENT) for side in self.ideas)
        derived = {"url": self.pdf_base + pdf.name, "kind": "pdf", "label": PDF_LABEL}
        return after == derived and (before is _ABSENT or (isinstance(before, dict) and before.get("kind") == "pdf"))

    def access_union(self, difference: Difference) -> bool:
        path = difference.path
        if len(path) != 2 or path[0] not in ("publicationAccess", "paperWebAccess"):  # noqa: PLR2004
            return False
        union: dict[str, Any] = {}
        for row in [*self.reference.dataset.get("publicationAccess", {}).get(path[1], []), *self.reference.web_access.get(path[1], [])]:
            union.setdefault(row["url"], row)
        return difference.projected == list(union.values())

    def canonical_merge(self, difference: Difference) -> bool:
        path, work = difference.path, self.work(difference.path)
        cell = len(path) == 4 and path[0::2] == ("papers", "conservation") and path[3] in self.columns  # noqa: PLR2004 - a matrix cell
        merged: tuple[str, object] | None = (f"matrix.cells.{self.columns[path[3]]}", EMPTY_CELL) if cell else _MERGED.get(_field(path))
        if work is None or merged is None:
            return False
        field = merged[0].format(row=path[1])
        graph = (item.source.artifact == "graph" and item.field == field and item.value == difference.reference for item in work.alternatives)
        return any(graph) and difference.projected == self.canonical(work, field, merged[1])

    def legend_rebuild(self, difference: Difference) -> bool:
        path = difference.path
        return path[0] == "evidenceNames" and len(path) == 2 and difference.projected == self.legend.get(path[1], _ABSENT)  # noqa: PLR2004

    def explain(self, difference: Difference) -> str | None:
        return next((name for name, rule in self.rules if rule(difference)), None)


def _resolve(work: schema.Work, field: str) -> object:
    """Return the record value at a field path, `(absent)` when the path names nothing."""
    try:
        return schema.resolve_field(work, field)
    except LookupError:
        return _ABSENT


def compare(
    reference: PagePayloads, projected: PagePayloads, project: store.Project, *, graph_columns: Mapping[str, str], pdf_base: str
) -> RoundTripReport:
    """Compare a template's payloads with the projected ones and explain each difference by a named rule.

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

    Returns
    -------
    RoundTripReport
        Counts per rule and payload key, and the unexplained differences.

    Raises
    ------
    ValueError
        If rows of a list table repeat an identity or a relation of the project has no legacy kind and index.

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
    rules, counts, unexplained = _Rules(reference, projected, project, graph_columns, pdf_base), Counter[tuple[str, str]](), list(fixed)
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
