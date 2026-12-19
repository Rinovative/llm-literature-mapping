"""Digest and quote rule of a checked item of a work or resource, binding its value and the PDF text it was checked against.

Responsibilities:
  - Build the evidence binding of a check from the page texts of the work's PDF (`binding`)
  - Compute the digest of an item at a field path together with its evidence binding (`item_digest`)
  - Decide whether an item is quote-required and name its primary locators (`quote_required`, `primary_locators`), the
    one rule of the review's quote destinations
  - Decide whether a locator cites a work's declared PDF (`cites_pdf`), the one rule by which a resource's
    `product.setup` belongs to a work, for the review's manifest and the outputs' checked rule
  - Decide whether the review checked an item against a given binding (`is_checked`), the one rule by which the outputs
    show a text unmarked (D2)
  - Name the one evidence all four bibliographic checks of a work are current on (`bibliography_basis`): the page
    texts (evidenced by code) or the page images (verified by agent), the one currentness rule of rekey, intake and the
    outputs, which name four current checks on both evidences by `MIXED_EVIDENCE`

Design principles:
  - One closed list of value treatments: a list of id-bearing items is the list of its ids (a completeness slot), a
    matrix cell is its code with label, locator and supporting quotes, a bibliographic field of a work
    (`project_schema.BIBLIOGRAPHIC_PATHS`) its value with the work's title-page bibliography, so a changed name part,
    locator or version withdraws all four checks, any other path its resolved value in JSON mode
  - The bibliography is digested without its locators' sources: the schema holds them to the declared PDF, whose bytes
    the binding holds, so the re-key's new PDF name keeps all four checks while the binding stays
  - The digest is the sha256 of canonical JSON (sorted keys, no spaces, UTF-8) of the field path, the value and the
    evidence binding, so it changes with the path, the value, a supporting quote, the PDF, its page texts or the
    extractor, and with nothing else
  - A malformed path or one that does not resolve is refused by `project_schema.resolve_field`, never digested as null
  - An item is checked only by a check whose binding equals the given one and whose digest recomputes with it, so a
    changed PDF, page text, extractor or value withdraws it without a write
  - A check bound to page images (`project_schema.ImageBinding`) is current while its PDF sha256 is the given binding's
    and its digest recomputes with its own binding, so new page texts (a text recovery), a renamed PDF or a removed run
    folder keep it; its locators stay `unverified` and need no verified quote, the image binding being the provenance;
    the schema admits such a check only at the four bibliographic fields of a work with a bibliography
  - The four bibliographic checks count only together and on one evidence: a mix of text and image checks is none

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
    `metadata.authors`: the bibliography's `byline`; `metadata.citation_label`: `byline` and, for a published version,
    `year`; `metadata.title` and `metadata.year`: `title` and `year` for a published version, and not quote-required for
    another version (title and year stay as identified); all four quote-required without any locator while the work has
    no bibliography, so they are never checked then

"""

import hashlib
import json
from collections.abc import Mapping
from types import MappingProxyType

from pydantic_core import to_jsonable_python

from llm_literature_mapping import evidence

from . import project_schema as schema

# The lists whose path is a completeness slot, with the field that identifies an item
_SLOTS: Mapping[str, str] = MappingProxyType({"implementations": "legacy_id", "relations": "id", "application_evidence": "id", "work_links": "id"})
_CELL_PREFIX = "matrix.cells."
_VERIFIED = frozenset({"verified", "verified_normalized"})  # primary locator statuses a quote-required item needs
NO_EVIDENCE_CODES = frozenset({"?", chr(0x2013)})  # "no reliable evidence" and "not applicable" (en dash): checked without a quote
MIXED_EVIDENCE = "its four bibliographic checks rest on mixed evidence"  # why current checks on text and on images count as none
_IDENTIFIED_PATHS = frozenset({"metadata.title", "metadata.year"})  # the bibliographic fields another version keeps as identified


def binding(texts: evidence.text.PageTexts) -> schema.EvidenceBinding:
    """Return the evidence binding of the page texts: the PDF's sha256, the sha256 of the page list and the extractor."""
    return schema.EvidenceBinding(pdf_sha256=texts.sha256, pages_sha256=texts.pages_sha256, extractor=texts.extractor)


def item_digest(record: schema.Work | schema.Resource, path: str, evidence: schema.EvidenceBinding | schema.ImageBinding) -> str:
    """Return the sha256 hex of the canonical JSON of the item at the path, the path and the evidence binding.

    Parameters
    ----------
    record : schema.Work | schema.Resource
        The record that holds the item.
    path : str
        Field path of the item (`project_schema.resolve_field`).
    evidence : schema.EvidenceBinding | schema.ImageBinding
        The PDF text, or the page images, the item was checked against.

    Returns
    -------
    str
        The digest of `{"path": path, "value": <value>, "evidence": <binding>}`. The value of `implementations`,
        `relations`, `application_evidence` or `work_links` is the list of the items' ids in order (`legacy_id` for
        implementations); of `matrix.cells.<column>` the cell's code, label, locator and supporting quotes; of a path in
        `project_schema.BIBLIOGRAPHIC_PATHS` on a work `{"value": <value>, "bibliography": <metadata.bibliography without
        the source of each locator, or null>}`; of any other path the resolved value in JSON mode.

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
    elif path in schema.BIBLIOGRAPHIC_PATHS and isinstance(record, schema.Work):
        bibliography = record.metadata.bibliography  # its locators' sources name the declared PDF (schema): a rename keeps the digest
        sources = {name: {"source"} for name in ("title", "byline", "year")}
        value = {"value": resolved, "bibliography": None if bibliography is None else bibliography.model_dump(mode="json", exclude=sources)}
    else:
        value = resolved
    payload = {"path": path, "value": to_jsonable_python(value), "evidence": evidence.model_dump(mode="json")}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _bibliographic(bibliography: schema.BibliographicEvidence | None, path: str) -> tuple[bool, list[schema.Locator]]:
    """Return whether the bibliographic field at the path is quote-required and its primary locators (module notes)."""
    if bibliography is None:
        return True, []  # quote-required without a locator: never checked
    published = bibliography.version == "published"
    title, year = ([locator] if published and locator else [] for locator in (bibliography.title, bibliography.year))
    byline = [bibliography.byline]
    primary = {"metadata.title": title, "metadata.authors": byline, "metadata.year": year, "metadata.citation_label": byline + year}
    return published or path not in _IDENTIFIED_PATHS, primary[path]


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
    if path in schema.BIBLIOGRAPHIC_PATHS and isinstance(owner, schema.Work):
        return _bibliographic(owner.metadata.bibliography, path)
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


def cites_pdf(locator: schema.Locator, work: schema.Work) -> bool:
    """Return whether the locator cites the work's declared PDF: source artifact `pdf` with the PDF's name as its ref."""
    pdf = work.metadata.pdf
    return pdf is not None and locator.source == schema.SourceRef(artifact="pdf", ref=pdf.name)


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
        every primary locator is `verified` or `verified_normalized`; or holds a check of the path bound to page images
        of the binding's PDF (`pdf_sha256`) whose digest recomputes with its own binding (module design principles).

    Raises
    ------
    LookupError
        If the path is no field path or names nothing on the record, also without a binding.

    """
    schema.resolve_field(owner, path)
    if binding is None:
        return False
    found = next((check for check in owner.checks if check.field == path), None)  # the schema holds one check per path
    if found is not None and isinstance(found.evidence, schema.ImageBinding):
        return found.evidence.pdf_sha256 == binding.pdf_sha256 and found.digest == item_digest(owner, path, found.evidence)
    digest = item_digest(owner, path, binding)
    if not any(check.field == path and check.evidence == binding and check.digest == digest for check in owner.checks):
        return False
    required, locators = _destinations(owner, path)
    return not required or (bool(locators) and all(locator.status in _VERIFIED for locator in locators))


def bibliography_basis(work: schema.Work, binding: schema.EvidenceBinding | None) -> schema.EvidenceBinding | schema.ImageBinding | None:
    """Return the one evidence all four bibliographic checks of the work are current on against the PDF's binding, else None.

    The page texts' binding is the bibliography evidenced by code, an `ImageBinding` the one verified by agent; checks
    on two evidences (some on the text, some on the images) give None, as does any missing or stale check.
    """
    paths = schema.BIBLIOGRAPHIC_PATHS
    evidences = [check.evidence for check in work.checks if check.field in paths]  # a list: an ImageBinding holds a list
    if not evidences or evidences.count(evidences[0]) != len(evidences) or not all(is_checked(work, path, binding) for path in paths):
        return None
    return evidences[0]
