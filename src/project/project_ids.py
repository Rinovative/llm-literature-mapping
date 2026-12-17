"""Stable ids of the list items a field path selects: relations, application evidence and resource-work links.

Responsibilities:
  - Name the id prefix of each list (`r`, `e`, `l`) and collect the ids a record has taken in a list
  - Allocate the next id of a list, the one allocator of every producer that adds such an item

Design principles:
  - An id is never reused: the ids a check or audit path selects stay taken after their item is gone
  - The next id is one more than the largest taken number of the list's prefix, so allocation is deterministic; only ids
    of the schema's form (at most nine digits) count, so a longer selector of a check or audit path is no id

This module does NOT:
  - Validate ids or their uniqueness (`project_schema` refuses a repeated id) or renumber existing items
"""

import re
from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Any

from . import project_schema as schema

PREFIXES: Mapping[str, str] = MappingProxyType({"relations": "r", "application_evidence": "e", "work_links": "l"})


def _prefix(list_name: str) -> str:
    if list_name not in PREFIXES:
        msg = f"{list_name!r} is not a list with ids; known lists: {', '.join(PREFIXES)}"
        raise ValueError(msg)
    return PREFIXES[list_name]


def taken_ids(record: Mapping[str, Any], list_name: str) -> set[str]:
    """Return the ids taken in a list of a record: its items' ids and every id a check or audit path selects in it.

    Parameters
    ----------
    record : Mapping[str, Any]
        JSON data of a work or resource.
    list_name : str
        A key of `PREFIXES`.

    Returns
    -------
    set[str]
        The ids of the list's items and the `x` of every `checks[].field` or `audit[].field` starting with `<list_name>[x]`.

    Raises
    ------
    ValueError
        If the list has no ids.

    """
    _prefix(list_name)
    selected = re.compile(rf"{re.escape(list_name)}\[([A-Za-z0-9_-]+)\]")
    taken = {item["id"] for item in record.get(list_name, [])}
    paths = [entry["field"] for name in ("checks", "audit") for entry in record.get(name, [])]
    return taken | {match[1] for path in paths if (match := selected.match(path))}


def next_id(list_name: str, taken: Iterable[str]) -> str:
    """Return the next id of a list: its prefix and one more than the largest taken number of that prefix (1 when none).

    Only taken ids of the schema's form count (`project_schema.ITEM_NUMBER_PATTERN`, at most nine digits); a longer
    selector in a check or audit path is no id.

    Raises
    ------
    ValueError
        If the list has no ids, or its largest taken number already has nine digits of nines.

    """
    prefix = _prefix(list_name)
    numbers = [int(match[1]) for item in taken if (match := re.fullmatch(rf"{prefix}({schema.ITEM_NUMBER_PATTERN})", item))]
    following = max(numbers, default=0) + 1
    if not re.fullmatch(schema.ITEM_NUMBER_PATTERN, str(following)):
        msg = f"the ids of {list_name} are exhausted: {prefix}{following - 1} is the largest the schema admits"
        raise ValueError(msg)
    return f"{prefix}{following}"
