"""Tests of the check digest: the evidence binding and the value treatment of each kind of path.

Responsibilities:
  - Check the binding built from page texts, the digest of each completeness slot, a matrix cell and any other path
    against the canonical JSON contract, the refusal of a path that names nothing or is malformed, that a changed value,
    supporting quote or binding changes the digest and that an edit of an unrelated field keeps it

Design principles:
  - A small work and resource built from dictionaries; the expected digest is computed from the documented payload, not
    by the module

This module does NOT:
  - Read PDFs (the page texts are built by hand) or validate checks on records (test_project_schema owns that)
"""

import hashlib
import json
from typing import Any

import pytest

from src.evidence import evidence_text as text
from src.project import project_checks as checks
from src.project import project_schema as schema

BINDING = schema.EvidenceBinding(pdf_sha256="a" * 64, pages_sha256="b" * 64, extractor="text-range/1 pypdfium2/1")


def _locator(quote: str = "q") -> dict[str, Any]:
    return {"page": 2, "place": "Table 1", "quote": quote, "status": "verified", "source": {"artifact": "pdf", "ref": "x.pdf"}}


def _work(**changes: Any) -> schema.Work:  # noqa: ANN401 - any record field
    relation = {"id": "r2", "role": "cites", "target": "2021_Beta_Method", "detail": "d", "citing": _locator()}
    implementation = {"legacy_id": "I1", "name": "N", "question": "Q", "task": "T", "how": {"text": "h", "locator": _locator()}}
    application = {"id": "e2", "role": "experiment", "description": "d"}
    matrix = {
        "cells": {"mass": "R", "energy": None},
        "labels": {"mass": "Masse"},
        "locators": {"mass": _locator()},
        "supporting": {"mass": [_locator("s")]},
    }
    data = {
        "key": "2020_Alpha_Network",
        "legacy_id": "W1",
        "metadata": {"title": "T", "citation_label": "Alpha (2020)"},
        "classification": {"core": True},
        "display": {"title": "T"},
        "matrix": matrix,
        "implementations": [implementation],
        "relations": [relation, relation | {"id": "r1"}],
        "application_evidence": [application, application | {"id": "e1"}],
    }
    return schema.Work.model_validate(data | changes)


def _resource() -> schema.Resource:
    link = {"id": "l2", "work": "2020_Alpha_Network", "role": "uses", "reason": "r", "locator": _locator()}
    data = {"key": "demo-data", "kind": "dataset", "name": "Demo", "description": "d", "work_links": [link, link | {"id": "l1"}]}
    return schema.Resource.model_validate(data)


def _expected(path: str, value: object, binding: schema.EvidenceBinding = BINDING) -> str:
    payload = {"path": path, "value": value, "evidence": binding.model_dump(mode="json")}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def test_binding_names_the_pdf_its_page_list_and_the_extractor() -> None:
    texts = text.PageTexts(sha256="c" * 64, pages=("p",), extractor="text-range/1 pypdfium2/1", pages_sha256="d" * 64)
    assert checks.binding(texts) == schema.EvidenceBinding(pdf_sha256="c" * 64, pages_sha256="d" * 64, extractor="text-range/1 pypdfium2/1")


def test_a_list_of_items_is_digested_as_its_ids_in_order() -> None:
    work = _work()
    assert checks.item_digest(work, "relations", BINDING) == _expected("relations", ["r2", "r1"])
    assert checks.item_digest(work, "implementations", BINDING) == _expected("implementations", ["I1"])
    assert checks.item_digest(work, "application_evidence", BINDING) == _expected("application_evidence", ["e2", "e1"])
    assert checks.item_digest(_resource(), "work_links", BINDING) == _expected("work_links", ["l2", "l1"])


def test_a_matrix_cell_is_digested_with_its_label_locator_and_supporting_quotes() -> None:
    work = _work()
    cell = {"code": "R", "label": "Masse", "locator": _locator(), "supporting": [_locator("s")]}
    assert checks.item_digest(work, "matrix.cells.mass", BINDING) == _expected("matrix.cells.mass", cell)
    empty = {"code": None, "label": None, "locator": None, "supporting": []}
    assert checks.item_digest(work, "matrix.cells.energy", BINDING) == _expected("matrix.cells.energy", empty)


def test_any_other_path_is_digested_as_its_value_in_json_mode() -> None:
    work = _work()
    relation = work.relations[0].model_dump(mode="json")
    assert checks.item_digest(work, "relations[r2]", BINDING) == _expected("relations[r2]", relation)
    assert checks.item_digest(work, "metadata.title", BINDING) == _expected("metadata.title", "T")


@pytest.mark.parametrize(("path", "message"), [("relations[r9]", "holds no item"), ("matrix.cells.mass]", "is no field path")])
def test_a_path_that_names_nothing_or_is_malformed_is_refused(path: str, message: str) -> None:
    with pytest.raises(LookupError, match=message):
        checks.item_digest(_work(), path, BINDING)


def test_a_changed_value_supporting_quote_or_binding_changes_the_digest() -> None:
    work = _work()
    cell = checks.item_digest(work, "matrix.cells.mass", BINDING)
    changed_value = _work(matrix=work.matrix.model_dump(mode="json") | {"cells": {"mass": "B", "energy": None}})
    changed_quote = _work(matrix=work.matrix.model_dump(mode="json") | {"supporting": {"mass": [_locator("other")]}})
    other_binding = BINDING.model_copy(update={"pages_sha256": "e" * 64})
    digests = {
        cell,
        checks.item_digest(changed_value, "matrix.cells.mass", BINDING),
        checks.item_digest(changed_quote, "matrix.cells.mass", BINDING),
        checks.item_digest(work, "matrix.cells.mass", other_binding),
    }
    assert len(digests) == 4


def test_an_edit_of_an_unrelated_field_keeps_the_digest() -> None:
    work = _work()
    other_cell = work.matrix.model_dump(mode="json") | {"cells": {"mass": "R", "energy": "B"}, "labels": {"mass": "Masse", "energy": "E"}}
    edited = _work(display={"title": "Other"}, matrix=other_cell)
    assert checks.item_digest(edited, "matrix.cells.mass", BINDING) == checks.item_digest(work, "matrix.cells.mass", BINDING)
