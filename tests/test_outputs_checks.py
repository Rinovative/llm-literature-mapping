"""Tests of the rule by which the outputs mark what the code could not confirm.

Responsibilities:
  - Check each branch of the item status: `verified` with every primary quote confirmed (either verified status),
    `missing` without a primary quote, `unverified` with a primary locator of any other status, and `verified` for an
    item that needs no quote
  - Check the bibliography rule: found when the identification names OpenAlex or Crossref, not found when it names
    another source or none

Design principles:
  - Records are built in memory from dictionaries

This module does NOT:
  - Test the quote rule per kind of item (test_project_checks owns it) or render an output
"""

from typing import Any

import pytest

from literature_evidence_map.outputs import outputs_checks as rule
from literature_evidence_map.project import project_schema as schema


def _locator(status: str = "verified", quote: str | None = "q") -> dict[str, Any]:
    return {"page": 1, "place": "Sec. 1", "quote": quote, "status": status, "source": {"artifact": "pdf", "ref": "x.pdf"}}


def _work(**fields: object) -> schema.Work:
    metadata = {"title": "T", "citation_label": "T"}
    data = {"key": "2020_Alpha_Network", "legacy_id": "P1", "metadata": metadata, "classification": {"core": True}, "display": {"title": "T"}}
    return schema.Work.model_validate(data | fields)


def _implementation(how: dict[str, Any], transfer: dict[str, Any]) -> dict[str, Any]:
    statements = {"how": {"text": "h", "locator": how}, "transfer": {"text": "t", "locator": transfer}}
    return {"legacy_id": "I1", "name": "N", "question": "Q", "task": "T"} | statements


@pytest.mark.parametrize(
    ("how", "transfer", "expected"),
    [
        (_locator(), _locator("verified_normalized"), "verified"),
        (_locator(), _locator("needs_review"), "unverified"),
        (_locator("unverified", None), _locator("unverified", None), "missing"),
    ],
)
def test_a_quote_required_item_takes_the_status_of_its_primary_locators(how: dict[str, Any], transfer: dict[str, Any], expected: str) -> None:
    work = _work(implementations=[_implementation(how, transfer)])
    assert rule.item_status(work, "implementations[I1]") == expected


def test_an_item_that_needs_no_quote_is_verified() -> None:
    assert rule.item_status(_work(matrix={"cells": {"mass": "?"}}), "matrix.cells.mass") == "verified"


@pytest.mark.parametrize(("artifact", "found"), [("openalex", True), ("crossref", True), ("pdf", False), (None, False)])
def test_a_bibliography_is_found_only_through_openalex_or_crossref(artifact: str | None, *, found: bool) -> None:
    source = None if artifact is None else {"artifact": artifact, "ref": "r"}
    work = _work(metadata={"title": "T", "citation_label": "T", "identified_from": source})
    assert rule.bibliography_found(work) is found
