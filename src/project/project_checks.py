"""Digest and quote rule of a checked item of a work or resource, binding its value and the PDF text it was checked against.

Responsibilities:
  - Build the evidence binding of a check from the page texts of the work's PDF (`binding`)
  - Compute the digest of an item at a field path together with its evidence binding (`item_digest`)
  - Decide whether an item is quote-required and name its primary locators (`quote_required`, `primary_locators`), the
    one rule of the review's quote destinations
  - Decide whether the review checked an item against a given binding (`is_checked`), the one rule by which the outputs
    show a text unmarked (D2)

Design principles:
  - One closed list of value treatments: a list of id-bearing items is the list of its ids (a completeness slot), a
    matrix cell is its code with label, locator and supporting quotes, any other path its resolved value in JSON mode
  - The digest is the sha256 of canonical JSON (sorted keys, no spaces, UTF-8) of the field path, the value and the
    evidence binding, so it changes with the path, the value, a supporting quote, the PDF, its page texts or the
    extractor, and with nothing else
  - A malformed path or one that does not resolve is refused by `project_schema.resolve_field`, never digested as null
  - An item is checked only by a check whose binding equals the given one and whose digest recomputes with it, so a
    changed PDF, page text, extractor or value withdraws it without a write

This module does NOT:
  - Compute the current binding of a PDF (the caller reads the page texts), write checks or audit entries, or verify
    quotes against the PDF

Notes:
  Primary locators by item path (an item that holds no value, a `?` or en-dash cell and a completeness slot are not
  quote-required and have none):
    `claims.<name>`, `matrix.scope`: the statement's `locator`; `product.setup` too, quote-required only when that
    locator cites a PDF (a catalogue setup is not PDF-checkable)
    `matrix.cells.<column>` with a positive code: `matrix.locators.<column>`, none while it is absent
    `implementations[<id>]`: `how.locator` and, when a transfer exists, the transfer's locator (the paper premise)
    `relations[<id>]`: `citing`; `application_evidence[<id>]`: every locator; `described_by`, `work_links[<id>]`: `locator`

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
_VERIFIED = frozenset({"verified", "verified_normalized"})  # primary locator statuses a quote-required item needs
NO_EVIDENCE_CODES = frozenset({"?", chr(0x2013)})  # "no reliable evidence" and "not applicable" (en dash): checked without a quote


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


def _destinations(owner: schema.Work | schema.Resource, path: str) -> tuple[bool, list[schema.Locator]]:
    """Return whether the item at the path is quote-required and its primary locators (module notes)."""
    if path.startswith(_CELL_PREFIX) and isinstance(owner, schema.Work) and path.count(".") == _CELL_PREFIX.count("."):
        column = path.removeprefix(_CELL_PREFIX)
        code = owner.matrix.cells.get(column)
        if not code or set(code.split("+")) <= NO_EVIDENCE_CODES:
            return False, []
        return True, [owner.matrix.locators[column]] if column in owner.matrix.locators else []
    if path in _SLOTS:
        return False, []
    value = schema.resolve_field(owner, path)
    if isinstance(value, schema.Implementation):
        return True, [value.how.locator, *([value.transfer.locator] if value.transfer else [])]
    if isinstance(value, schema.Relation):
        return True, [value.citing]
    if isinstance(value, schema.ApplicationEvidence):
        return True, list(value.locators)
    if isinstance(value, schema.DescribedBy | schema.ResourceWorkLink):
        return True, [value.locator]
    if isinstance(value, schema.Statement):
        cites_pdf = path != "product.setup" or value.locator.source.artifact == "pdf"  # a catalogue setup is no PDF item
        return cites_pdf, [value.locator]
    return False, []


def quote_required(owner: schema.Work | schema.Resource, path: str) -> bool:
    """Return whether the item at the path needs a primary locator `verified` or `verified_normalized` to count as checked.

    Raises
    ------
    LookupError
        If the path is no field path or names nothing on the record (a matrix cell and a completeness slot always resolve).

    """
    return _destinations(owner, path)[0]


def primary_locators(owner: schema.Work | schema.Resource, path: str) -> list[schema.Locator]:
    """Return the primary locators of the item at the path, the destinations of its primary quotes (module notes).

    Raises
    ------
    LookupError
        If the path is no field path or names nothing on the record (a matrix cell and a completeness slot always resolve).

    """
    return _destinations(owner, path)[1]


def is_checked(owner: schema.Work | schema.Resource, path: str, binding: schema.EvidenceBinding | None) -> bool:
    """Return whether the review checked the item at the path against the PDF text of the binding.

    Parameters
    ----------
    owner : schema.Work | schema.Resource
        The record that holds the item and its checks.
    path : str
        Field path of the item (`project_schema.resolve_field`).
    binding : schema.EvidenceBinding | None
        The current binding of the PDF the item cites; None when it has none (no filed or readable PDF).

    Returns
    -------
    bool
        True exactly when the binding is given, `owner.checks` holds a check of the path with that binding whose digest
        equals `item_digest(owner, path, binding)`, and, for a quote-required item, the item has a primary locator and
        every primary locator is `verified` or `verified_normalized`.

    Raises
    ------
    LookupError
        If the path is no field path or names nothing on the record, also without a binding.

    """
    schema.resolve_field(owner, path)
    if binding is None:
        return False
    digest = item_digest(owner, path, binding)
    if not any(check.field == path and check.evidence == binding and check.digest == digest for check in owner.checks):
        return False
    required, locators = _destinations(owner, path)
    return not required or (bool(locators) and all(locator.status in _VERIFIED for locator in locators))
