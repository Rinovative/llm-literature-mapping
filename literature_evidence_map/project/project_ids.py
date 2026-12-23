"""Stable ids of the list items a field path selects (implementations, relations, application evidence, resource-work links) and resource keys.

Responsibilities:
  - Name the id prefix of each list (`r`, `e`, `l`; `<work key>-i` for implementations) and collect the ids a record has
    taken in a list
  - Allocate the next id of a list, the one allocator of every producer that adds such an item, and the ids of several
    items at once, a given id kept (`assign_ids`)
  - Derive the key of a new resource from its name (`resource_key`)

Design principles:
  - An id is never reused: the ids a check or audit path selects stay taken after their item is gone
  - The next id is one more than the largest taken number of the list's prefix, so allocation is deterministic; only ids
    of the schema's form (at most nine digits) count, so a longer selector of a check or audit path is no id
  - An implementation id carries its work's key (`<work key>-i<n>`), so the ids of different works never collide; the
    `legacy_id` of an implementation of an earlier project is of another form and is not counted

This module does NOT:
  - Validate ids or their uniqueness (`project_schema` refuses a repeated id), renumber existing items or check whether a
    resource key is taken (its caller does)
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import Any

from . import project_keys as keys
from . import project_schema as schema

PREFIXES: Mapping[str, str] = MappingProxyType({"relations": "r", "application_evidence": "e", "work_links": "l"})
IMPLEMENTATIONS = "implementations"  # its ids are `<work key>-i<n>`, selected by `legacy_id`


def _prefix(list_name: str, owner: str | None) -> str:
    if list_name == IMPLEMENTATIONS:
        if owner is None:
            msg = "an implementation id needs the key of its work"
            raise ValueError(msg)
        return f"{owner}-i"
    if list_name not in PREFIXES:
        msg = f"{list_name!r} is not a list with ids; known lists: {', '.join([*PREFIXES, IMPLEMENTATIONS])}"
        raise ValueError(msg)
    return PREFIXES[list_name]


def id_field(list_name: str) -> str:
    """Return the field that holds the id of a list's items: `legacy_id` of an implementation, else `id`."""
    return "legacy_id" if list_name == IMPLEMENTATIONS else "id"


def taken_ids(record: Mapping[str, Any], list_name: str) -> set[str]:
    """Return the ids taken in a list of a record: its items' ids and every id a check or audit path selects in it.

    Parameters
    ----------
    record : Mapping[str, Any]
        JSON data of a work or resource.
    list_name : str
        A key of `PREFIXES`, or `implementations` (the items' `legacy_id`).

    Returns
    -------
    set[str]
        The ids of the list's items and the `x` of every `checks[].field` or `audit[].field` starting with `<list_name>[x]`.

    Raises
    ------
    ValueError
        If the list has no ids.

    """
    if list_name != IMPLEMENTATIONS:
        _prefix(list_name, None)
    selected = re.compile(rf"{re.escape(list_name)}\[([A-Za-z0-9_-]+)\]")
    taken = {item[id_field(list_name)] for item in record.get(list_name, [])}
    paths = [entry["field"] for name in ("checks", "audit") for entry in record.get(name, [])]
    return taken | {match[1] for path in paths if (match := selected.match(path))}


def next_id(list_name: str, taken: Iterable[str], *, owner: str | None = None) -> str:
    """Return the next id of a list: its prefix and one more than the largest taken number of that prefix (1 when none).

    Only taken ids of the schema's form count (`project_schema.ITEM_NUMBER_PATTERN`, at most nine digits); a longer
    selector in a check or audit path is no id. The prefix of `implementations` is `<owner>-i`, the work's key.

    Raises
    ------
    ValueError
        If the list has no ids, an implementation id lacks its owner, or the largest taken number already has nine digits
        of nines.

    """
    prefix = _prefix(list_name, owner)
    numbers = [int(match[1]) for item in taken if (match := re.fullmatch(rf"{re.escape(prefix)}({schema.ITEM_NUMBER_PATTERN})", item))]
    following = max(numbers, default=0) + 1
    if not re.fullmatch(schema.ITEM_NUMBER_PATTERN, str(following)):
        msg = f"the ids of {list_name} are exhausted: {prefix}{following - 1} is the largest the schema admits"
        raise ValueError(msg)
    return f"{prefix}{following}"


def assign_ids(record: Mapping[str, Any], list_name: str, given: Sequence[str | None], *, owner: str | None = None) -> list[str]:
    """Return an id per item for a list of a record: the given one, else the next that neither the record nor another item takes (`next_id`)."""
    taken = taken_ids(record, list_name) | {item for item in given if item}
    assigned: list[str] = []
    for item in given:
        assigned.append(item or next_id(list_name, taken, owner=owner))
        taken.add(assigned[-1])
    return assigned


def resource_key(name: str) -> str:
    """Return the key of a new resource: the ASCII words of its name (`project_keys.folder_name`) in lower case, joined by `-`.

    A key longer than `project_schema.MAX_RESOURCE_KEY_CHARS` is cut at a word boundary.

    Raises
    ------
    ValueError
        If the name leaves no ASCII letter or digit.

    """
    try:
        return keys.folder_name(name, limit=schema.MAX_RESOURCE_KEY_CHARS).lower().replace("_", "-")
    except ValueError as error:
        msg = f"the name {name!r} has no ASCII letter or digit for a resource key"
        raise ValueError(msg) from error
