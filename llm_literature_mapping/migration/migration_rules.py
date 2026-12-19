"""Fixed migration rules for the readings no PDF review decides (docs/PLAN.md section 4.8).

Responsibilities:
  - Resolve on every work and resource of a migrated project the alternatives that a rule of the closed list (module
    notes) decides, and set the field's value where the rule names a new one
  - Record each resolution as one `AuditEntry` per field and rule: run `migration`, action `alternative_resolved`, the
    canonical value before the rule, the removed readings in their order, the rule's fixed reason and `decided_by`
    `migration rule <name>`

Design principles:
  - Pure: the input project is not changed; every edited record is validated again by its schema model
  - Rules are tried in order and each decides only readings of its own fields; every other alternative stays unchanged
    for the review, so what remains lies under an item path of the review manifest
  - No rule invents a value: a new value is a source's reading (a text that extends the statement, a link, a URL or tier)
  - Texts compare with whitespace collapsed (`migration_merge.collapse`), link targets as the workbook merge compares
    them (`migration_merge.link_key`)

This module does NOT:
  - Decide readings a review item covers (implementation names and contents, matrix cells and labels, proposals), with
    two exceptions on those paths: a text that extends an implementation's statement (`statement_extension`) and an
    empty reading (`empty_reading`)
  - Read or write files or check quotes

Notes:
  Rules in order:
    `empty_reading` (any field): a null, an empty string, list or object, or a statement whose text is blank and whose
    locator names no page or place; value kept. A blank statement with a page or place stays for the review, whose
    item shows its locator.
    `statement_extension` (`implementations[<id>].how.text`, `.transfer.text`): a text that, whitespace collapsed,
    starts with the value and is longer becomes the value (each reading compared with the value reached so far).
    `link_target` (`links.code`, `links.weights`, `links.access`): a link whose target compares to none of the list is
    appended, one to a listed target resolved with the listed entry kept.
    `publication_url` (`metadata.url`) and `tier` (`classification.tier`): the value kept when set, else the first reading.
    `bibliographic_title` (`metadata.title`) and `deck_slide` (`display.deck_slide`): the value kept.

"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any

from pydantic import JsonValue, ValidationError
from pydantic_core import to_jsonable_python

from llm_literature_mapping.project import project_schema as schema

from . import migration_merge as merge
from . import migration_records as records

RUN = "migration"  # the `run` of every audit entry a rule writes
DECIDED_BY = "migration rule "  # `decided_by` is this prefix and the rule's name

type _Decision = tuple[list[int], object]  # positions of the field's readings the rule resolves, and the field's value after it


@dataclass(frozen=True, slots=True)
class _Rule:
    """A rule: its name, the field paths it applies to, its reason and its decision on a field's value and readings."""

    name: str
    fields: re.Pattern[str]
    reason: str
    decide: Callable[[object, Sequence[JsonValue]], _Decision]


def _blank(text: JsonValue) -> bool:
    """Whether a text reading is absent or holds only whitespace."""
    return not (isinstance(text, str) and text.strip())


def _empty(value: JsonValue) -> bool:
    """Whether a reading carries nothing: null, an empty string, list or object, or a blank statement whose locator names no page or place."""
    if isinstance(value, dict) and {"text", "locator"} <= value.keys():
        locator = value["locator"]
        located = isinstance(locator, dict) and (locator.get("page") is not None or not _blank(locator.get("place")))
        return _blank(value["text"]) and not located
    return value is None or value in ("", [], {})


def _empty_readings(current: object, readings: Sequence[JsonValue]) -> _Decision:
    return [index for index, reading in enumerate(readings) if _empty(reading)], current


def _extensions(current: object, readings: Sequence[JsonValue]) -> _Decision:
    resolved, text = [], current
    for index, reading in enumerate(readings):
        if isinstance(reading, str) and isinstance(text, str):
            longer, base = merge.collapse(reading), merge.collapse(text)
            if len(longer) > len(base) and longer.startswith(base):
                resolved.append(index)
                text = reading
    return resolved, text


def _link_targets(current: object, readings: Sequence[JsonValue]) -> _Decision:
    listed = list(current) if isinstance(current, list) else []
    targets = {merge.link_key(link.url) for link in listed}
    resolved = []
    for index, reading in enumerate(readings):
        try:
            link = schema.Link.model_validate(reading)
        except ValidationError:  # no link: the reading stays
            continue
        resolved.append(index)
        if (key := merge.link_key(link.url)) not in targets:
            targets.add(key)
            listed.append(link)
    return resolved, listed


def _kept_or_first(current: object, readings: Sequence[JsonValue]) -> _Decision:
    return list(range(len(readings))), current or readings[0]


def _kept(current: object, readings: Sequence[JsonValue]) -> _Decision:
    return list(range(len(readings))), current


_RULES = (
    _Rule("empty_reading", re.compile(r".+"), "The reading says only that its source had no value; the value is kept.", _empty_readings),
    _Rule(
        "statement_extension",
        re.compile(r"implementations\[[^\]]+\]\.(?:how|transfer)\.text"),
        "The reading extends the statement's text, so it becomes the statement before the review.",
        _extensions,
    ),
    _Rule(
        "link_target",
        re.compile(r"links\.(?:code|weights|access)"),
        "A link to a target the list lacks is another target of the same work and is appended; one to a listed target keeps the listed entry.",
        _link_targets,
    ),
    _Rule(
        "publication_url", re.compile(r"metadata\.url"), "The publication URL is kept when set, else the first reading becomes it.", _kept_or_first
    ),
    _Rule("bibliographic_title", re.compile(r"metadata\.title"), "The identification sets the bibliographic title; the value is kept.", _kept),
    _Rule("tier", re.compile(r"classification\.tier"), "The tier is kept when set, else the first reading becomes it.", _kept_or_first),
    _Rule("deck_slide", re.compile(r"display\.deck_slide"), "The deck slide is the table slide; the slide list stays in the audit.", _kept),
)


def _set(data: dict[str, Any], path: str, value: JsonValue) -> None:
    """Set the value at a field path of dumped record data; a `[x]` selector names the item whose `legacy_id` or `id` is x."""
    *parents, last = path.split(".")
    node: Any = data
    for segment in parents:
        name, _, selector = segment.removesuffix("]").partition("[")
        node = node[name]
        if selector:
            node = next(item for item in node if selector in (item.get("legacy_id"), item.get("id")))
    node[last] = value


def _apply[Owner: (schema.Work, schema.Resource)](owner: Owner, rule: _Rule) -> Owner:
    """Return the owner with the readings the rule resolves removed, its values set and one audit entry per field."""
    data = owner.model_dump()
    removed: set[int] = set()
    for field in dict.fromkeys(alternative.field for alternative in owner.alternatives):
        if not rule.fields.fullmatch(field):
            continue
        positions = [index for index, alternative in enumerate(owner.alternatives) if alternative.field == field]
        current = schema.resolve_field(owner, field)
        resolved, value = rule.decide(current, [owner.alternatives[index].value for index in positions])
        if not resolved:
            continue
        removed.update(positions[index] for index in resolved)
        if value is not current:
            _set(data, field, to_jsonable_python(value))
        entry = schema.AuditEntry(
            run=RUN,
            field=field,
            action="alternative_resolved",
            previous=to_jsonable_python(current),
            readings=[owner.alternatives[positions[index]] for index in resolved],
            reason=rule.reason,
            decided_by=f"{DECIDED_BY}{rule.name}",
        )
        data["audit"].append(entry.model_dump())
    if not removed:
        return owner
    data["alternatives"] = [alternative for index, alternative in enumerate(data["alternatives"]) if index not in removed]
    return type(owner).model_validate(data)


def _resolved[Owner: (schema.Work, schema.Resource)](owner: Owner) -> Owner:
    for rule in _RULES:
        owner = _apply(owner, rule)
    return owner


def resolve(project: records.MigratedProject) -> records.MigratedProject:
    """Return the project with the alternatives the migration rules decide resolved into audit entries.

    Parameters
    ----------
    project : MigratedProject
        The migrated project after every merge; it is not changed.

    Returns
    -------
    MigratedProject
        The project whose works and resources hold, in place of each resolved reading, the value the rule chose and one
        audit entry per field and rule (module notes); every other alternative is unchanged.

    """
    works = {key: _resolved(work) for key, work in project.works.items()}
    resources = {key: _resolved(resource) for key, resource in project.resources.items()}
    return replace(project, works=MappingProxyType(works), resources=MappingProxyType(resources))
