"""Digest of a checked item of a work or resource, binding its value and the PDF text it was checked against.

Responsibilities:
  - Build the evidence binding of a check from the page texts of the work's PDF (`binding`)
  - Compute the digest of an item at a field path together with its evidence binding (`item_digest`)

Design principles:
  - One closed list of value treatments: a list of id-bearing items is the list of its ids (a completeness slot), a
    matrix cell is its code with label, locator and supporting quotes, any other path its resolved value in JSON mode
  - The digest is the sha256 of canonical JSON (sorted keys, no spaces, UTF-8) of the field path, the value and the
    evidence binding, so it changes with the path, the value, a supporting quote, the PDF, its page texts or the
    extractor, and with nothing else
  - A malformed path or one that does not resolve is refused by `project_schema.resolve_field`, never digested as null

This module does NOT:
  - Decide whether a check is still valid, write checks or audit entries, or verify quotes against the PDF
"""

import hashlib
import json
from collections.abc import Mapping
from types import MappingProxyType

from pydantic_core import to_jsonable_python

from src import evidence

from . import project_schema as schema

# The lists whose path is a completeness slot, with the field that identifies an item
_SLOTS: Mapping[str, str] = MappingProxyType({"implementations": "legacy_id", "relations": "id", "application_evidence": "id", "work_links": "id"})
_CELL_PREFIX = "matrix.cells."


def binding(texts: evidence.text.PageTexts) -> schema.EvidenceBinding:
    """Return the evidence binding of the page texts: the PDF's sha256, the sha256 of the page list and the extractor."""
    return schema.EvidenceBinding(pdf_sha256=texts.sha256, pages_sha256=texts.pages_sha256, extractor=texts.extractor)


def item_digest(record: schema.Work | schema.Resource, path: str, evidence: schema.EvidenceBinding) -> str:
    """Return the sha256 hex of the canonical JSON of the item at the path, the path and the evidence binding.

    Parameters
    ----------
    record : schema.Work | schema.Resource
        The record that holds the item.
    path : str
        Field path of the item (`project_schema.resolve_field`).
    evidence : schema.EvidenceBinding
        The PDF text the item was checked against.

    Returns
    -------
    str
        The digest of `{"path": path, "value": <value>, "evidence": <binding>}`. The value of `implementations`,
        `relations`, `application_evidence` or `work_links` is the list of the items' ids in order (`legacy_id` for
        implementations); of `matrix.cells.<column>` the cell's code, label, locator and supporting quotes; of any other
        path the resolved value in JSON mode.

    Raises
    ------
    LookupError
        If the path is no field path (`project_schema.FIELD_PATH_PATTERN`) or names nothing on the record.

    """
    resolved = schema.resolve_field(record, path)
    value: object
    if path in _SLOTS and isinstance(resolved, list):
        value = [getattr(item, _SLOTS[path]) for item in resolved]
    elif path.startswith(_CELL_PREFIX) and isinstance(record, schema.Work) and path.count(".") == _CELL_PREFIX.count("."):
        column, matrix = path.removeprefix(_CELL_PREFIX), record.matrix
        value = {
            "code": resolved,
            "label": matrix.labels.get(column),
            "locator": matrix.locators.get(column),
            "supporting": matrix.supporting.get(column, []),
        }
    else:
        value = resolved
    payload = {"path": path, "value": to_jsonable_python(value), "evidence": evidence.model_dump(mode="json")}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
