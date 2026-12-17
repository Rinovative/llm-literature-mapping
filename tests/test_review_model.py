"""Tests of the review's file models and candidate references.

Responsibilities:
  - Check that a candidate reference is the sha256 of the documented canonical JSON and differs for a keep and a correct
    with equal resulting content and for equal paths of two owners
  - Check that quotes refuse a page below 1 and a blank place or quote, that candidates refuse an unknown action or a
    malformed proposal id, and that a run plan refuses a repeated group name

Design principles:
  - Candidates built inline; the expected reference is computed from the documented payload, not by the module

This module does NOT:
  - Build manifests or judge candidates (test_review_manifest, test_review_gate)
"""

import hashlib
import json

import pytest
from pydantic import ValidationError

from src.review import review_model as model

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


def test_a_run_plan_refuses_a_repeated_group_name() -> None:
    groups = [{"name": "g001", "works": ["a"]}, {"name": "g001", "works": ["b"]}]  # indexed by name, one would be dropped
    models = {role: {"model": "claude-test", "effort": "high"} for role in ("worker", "checker", "arbiter")}
    with pytest.raises(ValidationError, match=r"groups repeat names: \['g001'\]"):
        model.RunPlan.model_validate({"project": "demo", "group_size": 1, "groups": groups, "models": models})
