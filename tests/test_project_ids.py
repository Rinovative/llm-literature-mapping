"""Tests of the list-item id allocator: taken ids and the next id.

Responsibilities:
  - Check that the ids a check or audit path selects stay taken and that the next id follows the largest taken number
    among the ids of the schema's form (at most nine digits); an implementation id carries its work key

Design principles:
  - JSON data of a record reduced to the lists the allocator reads

This module does NOT:
  - Check the id patterns or uniqueness of the records (test_project_schema owns that)
"""

import pytest

from llm_literature_mapping.project import project_ids as ids


def test_taken_ids_keep_the_ids_of_removed_items_that_a_check_or_audit_path_selects() -> None:
    record = {
        "relations": [{"id": "r1"}, {"id": "r2"}],
        "checks": [{"field": "relations[r5].detail"}, {"field": "relations"}, {"field": "implementations[r9]"}],
        "audit": [{"field": "relations[r7]"}],
    }
    assert ids.taken_ids(record, "relations") == {"r1", "r2", "r5", "r7"}
    assert ids.taken_ids({}, "work_links") == set()


def test_next_id_is_one_more_than_the_largest_taken_number_of_the_prefix() -> None:
    assert ids.next_id("relations", ["r2", "r10", "e40", "l99", f"r1{'0' * 9}"]) == "r11"  # ten digits are no id of the schema
    assert ids.next_id("application_evidence", []) == "e1"
    assert (
        ids.next_id("work_links", ids.taken_ids({"work_links": [{"id": "l1"}], "audit": [{"field": "work_links[l3].reason"}]}, "work_links")) == "l4"
    )


def test_an_implementation_id_carries_the_work_key_and_never_reuses_an_audited_id() -> None:
    record = {
        "implementations": [{"legacy_id": "B2"}, {"legacy_id": "2021_Beta-i1"}],
        "audit": [{"field": "implementations[2021_Beta-i4].how"}],
        "checks": [{"field": "implementations[2021_Beta-i9x]"}],  # no id of the form
    }
    taken = ids.taken_ids(record, "implementations")
    assert taken == {"B2", "2021_Beta-i1", "2021_Beta-i4", "2021_Beta-i9x"}
    assert ids.next_id("implementations", taken, owner="2021_Beta") == "2021_Beta-i5"
    assert ids.next_id("implementations", ["2020_Alpha-i7"], owner="2021_Beta") == "2021_Beta-i1"


def test_a_list_without_ids_and_an_implementation_id_without_its_work_are_refused() -> None:
    with pytest.raises(ValueError, match="not a list with ids"):
        ids.next_id("claims", [])
    with pytest.raises(ValueError, match="needs the key of its work"):
        ids.next_id("implementations", [])


def test_an_exhausted_list_is_refused() -> None:
    with pytest.raises(ValueError, match="ids of relations are exhausted: r999999999"):
        ids.next_id("relations", ["r999999999"])
