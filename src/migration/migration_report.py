"""Contradiction report of a migrated legacy project (docs/PLAN.md section 4.8).

Responsibilities:
  - Count the migrated works, implementations, relations, resources, alternatives and issues
  - Render every alternative beside the canonical value it disagrees with, grouped by field kind, and every issue
    grouped by kind, as one Markdown document

Design principles:
  - Deterministic: kinds sorted by name, entries by record key and field (issues by subject and detail), no timestamps
  - A field kind is the field path with its list selectors replaced by `[]`, so `implementations[].how.text` is one kind
  - Every line stays one line: each interpolated text has its runs of whitespace collapsed to one space (no further
    Markdown escaping); values are compact JSON (a string as written), shortened to `MAX_VALUE_CHARS` characters
  - The canonical value is read with `project_schema.resolve_field`, the rule the schema checks alternative paths with

This module does NOT:
  - Decide which reading is right, write files or change records
"""

import json
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping

from pydantic import BaseModel

from src.project import project_schema as schema

from . import migration_records as records

MAX_VALUE_CHARS = 120
_SELECTOR = re.compile(r"\[[^\]]*\]")


def summarize(project: records.MigratedProject) -> dict[str, int]:
    """Return the counts of works, implementations, relations, resources, alternatives, issues and unmapped values."""
    works, resources = project.works.values(), project.resources.values()
    return {
        "works": len(project.works),
        "implementations": sum(len(work.implementations) for work in works),
        "relations": sum(len(work.relations) for work in works),
        "resources": len(project.resources),
        "alternatives": sum(len(work.alternatives) for work in works) + sum(len(resource.alternatives) for resource in resources),
        "issues": len(project.issues),
        "unmapped values": len(project.unmapped),
    }


def _line(text: str) -> str:
    """Return the text on one line, its runs of whitespace collapsed to one space."""
    return " ".join(text.split())


def _value(value: object) -> str:
    """Render a value as one line of at most `MAX_VALUE_CHARS` characters."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    elif isinstance(value, list):
        value = [item.model_dump(mode="json") if isinstance(item, BaseModel) else item for item in value]
    text = _line(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
    return text if len(text) <= MAX_VALUE_CHARS else text[: MAX_VALUE_CHARS - 1] + "…"


def _section(title: str, groups: Mapping[str, list[str]]) -> Iterable[str]:
    yield f"## {title}"
    yield ""
    if not groups:
        yield "None."
        yield ""
    for kind in sorted(groups):
        yield f"### {_line(kind)} ({len(groups[kind])})"
        yield ""
        yield from groups[kind]
        yield ""


def render_report(project: records.MigratedProject) -> str:
    """Return the contradiction report of a migrated project as Markdown.

    Parameters
    ----------
    project : MigratedProject
        The migrated records and issues.

    Returns
    -------
    str
        Title with the project name, summary counts, the alternatives grouped by field kind (record key, field, canonical
        value, alternative value, source, note) and the issues grouped by kind, each kind with its count.

    """
    holders: list[tuple[str, schema.Work | schema.Resource]] = [*project.works.items(), *project.resources.items()]
    found = [(key, alternative.field, record, alternative) for key, record in holders for alternative in record.alternatives]
    alternatives: defaultdict[str, list[str]] = defaultdict(list)
    for key, field, record, alternative in sorted(found, key=lambda entry: (entry[0], entry[1])):  # stable: source order on ties
        canonical, other = _value(schema.resolve_field(record, field)), _value(alternative.value)
        source = _line(f"{alternative.source.artifact} {alternative.source.ref}")
        note = f" · note: {_line(alternative.note)}" if alternative.note else ""
        entry = f"- {_line(key)} · {_line(field)} · canonical: {canonical} · alternative: {other} · source: {source}{note}"
        alternatives[_SELECTOR.sub("[]", field)].append(entry)
    issues: defaultdict[str, list[str]] = defaultdict(list)
    for issue in sorted(project.issues, key=lambda item: (item.subject, item.detail)):
        issues[issue.kind].append(f"- {_line(issue.subject)}: {_line(issue.detail)}")
    counts = summarize(project)
    lines = [f"# Migration report: {_line(project.settings.name)}", "", "## Summary", ""]
    lines += [f"- {name}: {count}" for name, count in counts.items()]
    lines.append("")
    lines += _section("Alternatives by field kind", alternatives)
    lines += _section("Issues by kind", issues)
    return "\n".join(lines).rstrip("\n") + "\n"
