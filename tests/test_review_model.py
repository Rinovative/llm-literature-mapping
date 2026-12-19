"""Tests of the review's file models and candidate references.

Responsibilities:
  - Check that a candidate reference is the sha256 of the documented canonical JSON and differs for a keep and a correct
    with equal resulting content and for equal paths of two owners
  - Check that quotes refuse a page below 1 and a blank place or quote, that candidates refuse an unknown action or a
    malformed proposal id, and that a run plan refuses a repeated group name; that only a screening plan pins a
    selection, whose manifests are exactly its planned candidates, and another plan's file names none
  - Check the fields an image reading must and must not give per status and version

Design principles:
  - Candidates built inline; the expected reference is computed from the documented payload, not by the module

This module does NOT:
  - Build manifests or judge candidates (test_review_manifest, test_review_gate)
"""

import hashlib
import json

import pytest
from pydantic import ValidationError

from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.review import review_model as model

QUOTE = {"page": 1, "place": "Abstract", "quote": "The model conserves the total mass of all particles exactly."}


def test_the_reference_is_the_sha256_of_the_canonical_candidate_payload() -> None:
    candidate = model.Candidate(item="claims.result", action="keep", quotes=[model.Quote.model_validate(QUOTE)])
    payload = {"run": "r1", "group": "g1", "owner": "2020_Alpha_Network", "item": "claims.result", "candidate": candidate.model_dump(mode="json")}
    expected = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
    assert model.candidate_ref("r1", "g1", "2020_Alpha_Network", "claims.result", candidate) == expected


def test_references_differ_by_action_and_by_owner() -> None:
    quotes = [model.Quote.model_validate(QUOTE)]
    keep = model.Candidate(item="claims.result", action="keep", quotes=quotes)
    correct = model.Candidate(item="claims.result", action="correct", value={"text": "Same text"}, quotes=quotes)
    refs = {
        model.candidate_ref("r1", "g1", "2020_Alpha_Network", "claims.result", keep),
        model.candidate_ref("r1", "g1", "2020_Alpha_Network", "claims.result", correct),
        model.candidate_ref("r1", "g1", "2021_Beta_Network", "claims.result", keep),
    }
    assert len(refs) == 3


@pytest.mark.parametrize(("field", "value"), [("page", 0), ("place", " "), ("quote", "\n")])
def test_a_quote_refuses_a_page_below_one_and_blank_texts(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        model.Quote.model_validate(QUOTE | {field: value})


@pytest.mark.parametrize(("field", "value"), [("action", "approve"), ("proposal", "a1"), ("readings", ["1"])])
def test_a_candidate_refuses_an_unknown_action_a_malformed_proposal_and_coerced_readings(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        model.Candidate.model_validate({"item": "relations", "action": "add"} | {field: value})


MODELS = {role: {"model": "claude-test", "effort": "high"} for role in ("worker", "checker", "arbiter")}
PINNED = {"policy": "default", "criteria_sha256": "c" * 64, "awaiting": {"W3": "Awaiting"}, "skipped": {}, "manifests": {"W1": "1" * 64}}


def test_a_run_plan_refuses_a_repeated_group_name() -> None:
    groups = [{"name": "g001", "works": ["a"]}, {"name": "g001", "works": ["b"]}]  # indexed by name, one would be dropped
    with pytest.raises(ValidationError, match=r"groups repeat names: \['g001'\]"):
        model.RunPlan.model_validate({"project": "demo", "group_size": 1, "groups": groups, "models": MODELS})


def test_only_a_screening_plan_pins_a_selection_and_another_plan_writes_none() -> None:
    plain = {"project": "demo", "group_size": 1, "groups": [{"name": "g001", "works": ["W1"]}], "models": MODELS}
    assert "screening" not in store.dump_record(model.RunPlan.model_validate(plain))  # the stored format of the other passes
    screening = model.RunPlan.model_validate(plain | {"items": "screening", "screening": PINNED})
    assert model.RunPlan.model_validate(store.parse_yaml(store.dump_record(screening))) == screening
    refused = [
        (plain | {"items": "screening"}, "pins a selection"),
        (plain | {"screening": PINNED}, "pins a selection"),
        (plain | {"items": "screening", "screening": PINNED | {"manifests": {"W2": "1" * 64}}}, "pinned manifests"),
    ]
    for data, message in refused:
        with pytest.raises(ValidationError, match=message):
            model.RunPlan.model_validate(data)


REGIONS = {"title": "centre", "byline": "under the title", "version": "journal header"}
READ = {"work": "W1", "images": "a" * 64, "status": "read", "page": 1, "version": "published", "title": "T", "names": [{"family": "F"}]}
READ |= {"printed_byline": "F*", "year": 2004, "year_kind": "publication", "regions": REGIONS | {"year": "journal header"}}
OTHER = READ | {"version": "other", "year": None, "year_kind": None, "regions": REGIONS, "byline": "compatible"}
INSUFFICIENT = {"work": "W1", "images": "a" * 64, "status": "insufficient_evidence", "reason": "blank"}


@pytest.mark.parametrize(
    ("reading", "broken"),
    [
        (READ, None),
        (OTHER, None),
        (OTHER | {"byline": "wrong", "discrepancy": "an author missing"}, None),
        (INSUFFICIENT, None),
        (READ | {"names": []}, "read gives page, version, title, names, printed_byline and regions"),
        (READ | {"printed_byline": None}, "read gives page, version, title, names, printed_byline and regions"),
        (READ | {"status": "insufficient_evidence", "reason": "blank"}, "insufficient_evidence only its reason"),
        (INSUFFICIENT | {"printed_byline": "F*"}, "insufficient_evidence only its reason"),
        (READ | {"reason": "r"}, "a reason exactly with insufficient_evidence"),
        (READ | {"year_kind": None}, "year and year_kind together"),
        (READ | {"regions": REGIONS}, "with the year's region"),
        (READ | {"byline": "compatible"}, "byline exactly for another version"),
        (OTHER | {"byline": None}, "byline exactly for another version"),
        (OTHER | {"discrepancy": "d"}, "discrepancy exactly with wrong"),
        (READ | {"page": 0}, "greater than or equal to 1"),
    ],
)
def test_an_image_reading_gives_exactly_the_fields_of_its_status_and_version(reading: dict[str, object], broken: str | None) -> None:
    if broken is None:
        model.ImageReading.model_validate(reading)
        return
    with pytest.raises(ValidationError, match=broken):
        model.ImageReading.model_validate(reading)
