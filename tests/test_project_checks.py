"""Tests of the check digest: the evidence binding and the value treatment of each kind of path.

Responsibilities:
  - Check the binding built from page texts, the digest of each completeness slot, a matrix cell and any other path
    against the canonical JSON contract, the refusal of a path that names nothing or is malformed, that a changed value,
    supporting quote or binding changes the digest and that an edit of an unrelated field keeps it
  - Check the quote rule per kind of item: the primary locators of statements, implementations with a transfer,
    relations, evidence, positive cells, resource items and a PDF-cited setup, and no quote for an empty claim, a `?`
    cell, a completeness slot, a catalogue setup or a path outside the review
  - Check the checked rule per branch: no binding, no check of the path, another binding, a digest that no longer
    recomputes, an unverified primary locator, a positive cell without locator, a `?` cell without locator and a fully
    checked implementation with a transfer, and the refusal of a path that names nothing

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


def _statement(quote: str, artifact: str = "pdf") -> dict[str, Any]:
    return {"text": "t", "locator": _locator(quote) | {"source": {"artifact": artifact, "ref": "x"}}}


def test_the_quote_rule_names_the_primary_locators_of_each_kind_of_item() -> None:
    implementation = {"legacy_id": "I2", "name": "N", "question": "Q", "task": "T", "how": _statement("how"), "transfer": _statement("premise")}
    matrix = {"cells": {"mass": "R", "energy": "?", "momentum": "R+B"}, "locators": {"mass": _locator("cell")}}
    evidence = {"id": "e3", "role": "experiment", "description": "d", "locators": [_locator("a"), _locator("b")]}
    work = _work(claims={"result": _statement("claim")}, matrix=matrix, implementations=[implementation], application_evidence=[evidence])
    quotes = {
        "claims.result": ["claim"],
        "implementations[I2]": ["how", "premise"],
        "relations[r1]": ["q"],
        "application_evidence[e3]": ["a", "b"],
        "matrix.cells.mass": ["cell"],
        "matrix.cells.momentum": [],  # a positive code whose locator is still absent
    }
    for path, expected in quotes.items():
        assert (checks.quote_required(work, path), [locator.quote for locator in checks.primary_locators(work, path)]) == (True, expected)
    for path in ("claims.limit", "matrix.cells.energy", "matrix.cells.absent", "implementations", "relations", "display.title"):
        assert (checks.quote_required(work, path), checks.primary_locators(work, path)) == (False, [])
    resource = _resource().model_copy(
        update={"described_by": schema.DescribedBy.model_validate({"work": "w", "reason": "r", "locator": _locator("d")})}
    )
    assert [locator.quote for locator in checks.primary_locators(resource, "described_by")] == ["d"]
    assert checks.quote_required(resource, "work_links[l1]")
    for artifact, required in (("pdf", True), ("catalogue", False)):  # a catalogue setup is no PDF item
        product = {"category": "c", "configuration": "c", "model": "m", "price": {"text": "1"}, "setup": _statement("setup", artifact)}
        rig = schema.Resource.model_validate(_resource().model_dump(mode="json") | {"kind": "industrial", "product": product})
        assert (checks.quote_required(rig, "product.setup"), len(checks.primary_locators(rig, "product.setup"))) == (required, 1)
    with pytest.raises(LookupError):
        checks.quote_required(work, "implementations[I9]")


def _checked(work: schema.Work, path: str, binding: schema.EvidenceBinding = BINDING) -> schema.Work:
    """Return the work with a check of the path whose digest is the one of its current value under the binding."""
    data = {"field": path, "outcome": "confirmed", "digest": checks.item_digest(work, path, binding), "evidence": binding.model_dump()}
    check = schema.Check.model_validate(data | {"worker": "w", "checker": "c", "run": "run1"})
    return work.model_copy(update={"checks": [*work.checks, check]})


def test_an_item_without_binding_or_check_of_its_path_is_not_checked() -> None:
    work = _checked(_work(), "relations[r1]")
    assert checks.is_checked(work, "relations[r1]", BINDING)
    assert not checks.is_checked(work, "relations[r1]", None)
    assert not checks.is_checked(work, "relations[r2]", BINDING)  # the check names another path


def test_a_check_with_another_binding_is_not_checked() -> None:
    work = _checked(_work(), "relations[r1]")
    assert not checks.is_checked(work, "relations[r1]", BINDING.model_copy(update={"pages_sha256": "e" * 64}))


def test_a_value_changed_after_the_check_is_not_checked() -> None:
    work = _checked(_work(), "relations[r1]")
    changed = [relation.model_copy(update={"detail": "other"}) if relation.id == "r1" else relation for relation in work.relations]
    assert not checks.is_checked(work.model_copy(update={"relations": changed}), "relations[r1]", BINDING)


@pytest.mark.parametrize("unverified", ["how", "transfer"])
def test_a_quote_required_item_needs_every_primary_locator_verified(unverified: str) -> None:
    statements = {"how": _statement("how"), "transfer": _statement("premise")}
    statements[unverified]["locator"]["status"] = "needs_review"
    implementation = {"legacy_id": "I1", "name": "N", "question": "Q", "task": "T", **statements}
    work = _checked(_work(implementations=[implementation]), "implementations[I1]")
    assert not checks.is_checked(work, "implementations[I1]", BINDING)


def test_a_positive_cell_without_locator_is_not_checked_and_a_question_mark_cell_is() -> None:
    work = _work(matrix={"cells": {"mass": "R+B", "energy": "?"}})
    work = _checked(_checked(work, "matrix.cells.mass"), "matrix.cells.energy")
    assert (checks.is_checked(work, "matrix.cells.mass", BINDING), checks.is_checked(work, "matrix.cells.energy", BINDING)) == (False, True)


def test_a_checked_implementation_with_a_transfer_is_checked() -> None:
    transfer = _statement("premise")
    transfer["locator"]["status"] = "verified_normalized"  # either verified status counts
    implementation = {"legacy_id": "I1", "name": "N", "question": "Q", "task": "T", "how": _statement("how"), "transfer": transfer}
    work = _checked(_work(implementations=[implementation]), "implementations[I1]")
    assert checks.is_checked(work, "implementations[I1]", BINDING)


@pytest.mark.parametrize("binding", [BINDING, None])
def test_a_path_that_names_nothing_is_refused_by_the_checked_rule(binding: schema.EvidenceBinding | None) -> None:
    with pytest.raises(LookupError, match="holds no item"):
        checks.is_checked(_work(), "implementations[I9]", binding)
