"""Tests of the candidate ledger: search settings, discovery routes, recording, merging, loading and the index of the holders.

Responsibilities:
  - Check that settings without `search` load with its defaults, a bound refuses, and a folder without `records/candidates/` is
    an empty ledger
  - Check one valid discovery per route, the refusal of a field another route uses and of a run that names no file
  - Check every outcome of `record`: new (also a candidate a work holds), seen with a new discovery (other fields as
    first recorded), seen again without a write, and a DOI conflict; a seen hit fills a DOI the candidate lacks (with or
    without a new discovery), once, and the filled DOI refuses another candidate; the lines it writes, and that it
    reads no ledger and returns the ledger `load` reads after it
  - Check that the full record and the later hits merge whichever run's file is read first, the first run staying first
  - Check that a last line without line end is ignored and removed by the next append, and that any other invalid line
    refuses the ledger with its file and line number
  - Check that one load error names a stray file, a later hit without full record, a second full record, two DOIs of
    one candidate, a DOI two candidates share and an exclusion of no candidate
  - Check that a `records/candidates/` that is a symbolic link, dangling or to a whole ledger, is refused and never read as an
    unused ledger, as is an unused ledger beside a `records/works/` that is one
  - Check `holders`: the first work by OpenAlex id or by DOI (also a work DOI in another spelling), None for none

Design principles:
  - Candidates, works and settings are small dictionaries validated by the schema; the ledger lives in a temporary folder

This module does NOT:
  - Test the exclusion list itself (test_project_store, test_project_update) or the search that records (test_sources_search)
"""

import json
from pathlib import Path
from typing import Any, NoReturn

import pytest
from pydantic import ValidationError

from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema

SETTINGS: dict[str, Any] = {
    "schema_version": 3,
    "name": "demo",
    "title": "Demo project",
    "language": "en",
    "search_allowed": True,
    "inclusion_criteria": ["Diffusion models", "Open data"],
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
QUERY = {"run": "s1", "route": "query", "query": "diffusion model mass", "rank": 3}
REFERENCE = {"run": "s1", "route": "reference", "parent": "W9"}
CITATION = {"run": "s2", "route": "citation", "parent": "W9"}
SEED = {"run": "s1", "route": "seed"}  # the route of a work the fetch looked up
LOCATION = {"pdf_url": "https://example.org/a.pdf", "is_oa": True, "version": "publishedVersion", "license": "cc-by"}


def record_data(candidate_id: str, doi: str | None, discovery: dict[str, Any] = QUERY, abstract: str = "We conserve mass.") -> dict[str, Any]:
    data = {"id": candidate_id, "title": "A diffusion model", "authors": ["Ada Lovelace"], "year": 2021, "type": "article"}
    return data | {"abstract": abstract, "locations": [LOCATION], "discoveries": [discovery]} | ({"doi": doi} if doi else {})


def candidate(candidate_id: str, doi: str | None, discovery: dict[str, Any] = QUERY, abstract: str = "We conserve mass.") -> schema.Candidate:
    return schema.Candidate.model_validate(record_data(candidate_id, doi, discovery, abstract))


def works(doi: str, openalex_id: str, key: str = "2020_Alpha_Network") -> dict[str, schema.Work]:
    metadata = {"title": "Alpha", "citation_label": "Alpha (2020)", "doi": doi, "openalex_id": openalex_id}
    work = {"key": key, "legacy_id": "A", "metadata": metadata, "classification": {"core": True}, "display": {"title": "Alpha"}}
    return {key: schema.Work.model_validate(work)}


def load(project: Path) -> candidates.Ledger:
    return candidates.load(project, ())


def write(project: Path, run: str, *lines: dict[str, Any]) -> Path:
    """Write the lines as the file of the run and return its path."""
    path = project / "records" / "candidates" / f"{run}.jsonl"
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


def violations(project: Path, *excluded: str) -> list[str]:
    with pytest.raises(ValueError, match="Invalid candidate ledger") as caught:
        candidates.load(project, [schema.Exclusion(id=name, reason="off topic") for name in excluded])
    return str(caught.value).splitlines()[1:]


def loaded(ledger: candidates.Ledger, project: Path) -> bool:
    again = load(project)
    return ledger == again and list(ledger.candidates) == list(again.candidates)


@pytest.fixture(autouse=True)
def _records(tmp_path: Path) -> None:
    """Give the folder every test uses as its project the `records/` folder, where the ledger lies."""
    (tmp_path / "records").mkdir()


def test_settings_without_search_and_a_folder_without_candidates_load_unchanged(tmp_path: Path) -> None:
    settings = schema.ProjectSettings.model_validate(SETTINGS)
    assert settings.search == schema.SearchSettings()
    assert (settings.search.pages_per_query, settings.search.parents_per_level) == (2, 40)
    assert load(tmp_path) == candidates.Ledger({})
    with pytest.raises(ValidationError, match="pages_per_query"):
        schema.ProjectSettings.model_validate(SETTINGS | {"search": {"pages_per_query": 11}})


@pytest.mark.parametrize("discovery", [QUERY, REFERENCE, CITATION, SEED])
def test_a_discovery_of_each_route_validates(discovery: dict[str, Any]) -> None:
    assert schema.Discovery.model_validate(discovery).route == discovery["route"]


def test_a_discovery_refuses_a_field_of_another_route_and_a_run_that_names_no_file() -> None:
    with pytest.raises(ValidationError, match="route seed does not use parent"):
        schema.Discovery.model_validate(SEED | {"parent": "W9"})
    with pytest.raises(ValidationError, match="run"):
        schema.Discovery.model_validate(SEED | {"run": "../s1"})


def test_record_writes_new_appends_seen_and_skips_conflicts(tmp_path: Path) -> None:
    folder = tmp_path / "records" / "candidates"
    outcome, ledger = candidates.record(tmp_path, load(tmp_path), candidate("W1", "10.1/a"))
    assert outcome == "new"
    assert loaded(ledger, tmp_path)
    outcome, ledger = candidates.record(tmp_path, ledger, candidate("W1", "10.1/a", CITATION, abstract="Another abstract."))
    assert outcome == "seen"
    assert loaded(ledger, tmp_path)
    recorded = ledger.candidates["W1"]
    assert recorded.abstract == "We conserve mass."
    assert recorded.discoveries == [schema.Discovery.model_validate(QUERY), schema.Discovery.model_validate(CITATION)]
    written = {path.name: path.read_text(encoding="utf-8") for path in folder.iterdir()}
    assert {name: [json.loads(line) for line in text.splitlines()] for name, text in written.items()} == {
        "s1.jsonl": [record_data("W1", "10.1/a")],  # whole, without the fields at their default
        "s2.jsonl": [{"id": "W1", "discoveries": [CITATION]}],
    }
    for found, expected in [(candidate("W1", "10.1/a", CITATION), "seen"), (candidate("W3", "10.1/a"), "conflict")]:
        outcome, after = candidates.record(tmp_path, ledger, found)
        assert outcome == expected
        assert after is ledger
    assert {path.name: path.read_text(encoding="utf-8") for path in folder.iterdir()} == written


def test_record_writes_a_candidate_a_work_holds_and_the_index_names_the_first_such_work(tmp_path: Path) -> None:
    key, later = "2020_Alpha_Network", "2021_Alpha_Again"
    outcome, ledger = candidates.record(tmp_path, load(tmp_path), candidate("W100", None))  # the fetch reads its locations from here
    assert (outcome, list(ledger.candidates)) == ("new", ["W100"])
    holders = candidates.holders(works("https://doi.org/10.1000/ALPHA", "W100") | works("10.1/b", "W200", later))
    assert holders.of(candidate("W100", None)) == key  # by OpenAlex id
    assert holders.of(candidate("W2", "10.1000/alpha")) == key  # by DOI, which the work spells differently
    assert holders.of(candidate("W200", "10.1000/alpha")) == key  # two works: the first, though the other has the id
    assert holders.of(candidate("W200", None)) == later
    assert holders.of(candidate("W3", "10.1/a")) is None
    assert candidates.holders({}).of(candidate("W3", None)) is None


@pytest.mark.parametrize(("discovery", "discoveries"), [(CITATION, [QUERY, CITATION]), (QUERY, [QUERY])], ids=["new-discovery", "same-discovery"])
def test_record_fills_a_missing_doi_and_refuses_it_to_another_candidate(
    tmp_path: Path, discovery: dict[str, Any], discoveries: list[dict[str, Any]]
) -> None:
    _, ledger = candidates.record(tmp_path, load(tmp_path), candidate("W1", None))
    found = candidate("W1", "10.1000/a", discovery, abstract="Another abstract.")
    outcome, ledger = candidates.record(tmp_path, ledger, found)
    assert outcome == "seen"
    assert loaded(ledger, tmp_path)
    recorded = ledger.candidates["W1"]
    assert (recorded.doi, recorded.abstract) == ("10.1000/a", "We conserve mass.")
    assert recorded.discoveries == [schema.Discovery.model_validate(item) for item in discoveries]
    for hit, expected in ((found, "seen"), (candidate("W2", "10.1000/a"), "conflict")):
        outcome, after = candidates.record(tmp_path, ledger, hit)
        assert outcome == expected
        assert after is ledger
    assert loaded(ledger, tmp_path)


@pytest.mark.parametrize(("first", "later"), [("a-run", "b-run"), ("b-run", "a-run")], ids=["full-record-read-first", "full-record-read-last"])
def test_the_lines_of_a_candidate_merge_in_whatever_order_their_files_are_read(tmp_path: Path, first: str, later: str) -> None:
    ledger = load(tmp_path)
    for found in (
        candidate("W1", None, QUERY | {"run": first}),
        candidate("W1", "10.1/a", CITATION | {"run": later}),
        candidate("W1", "10.1/a", QUERY | {"run": later}),
        candidate("W1", None, REFERENCE | {"run": first}),
    ):
        _, ledger = candidates.record(tmp_path, ledger, found)
    assert loaded(ledger, tmp_path)
    merged = load(tmp_path).candidates["W1"]
    assert (merged.doi, merged.title) == ("10.1/a", "A diffusion model")
    others = [(first, "reference"), (later, "citation"), (later, "query")]
    assert [(item.run, item.route) for item in merged.discoveries] == [(first, "query"), *sorted(others, key=lambda item: item[0])]


@pytest.mark.parametrize("query", ["title", 'the "title": field'])
def test_a_later_hit_of_a_query_that_names_a_record_field_stays_a_later_hit(tmp_path: Path, query: str) -> None:
    _, ledger = candidates.record(tmp_path, load(tmp_path), candidate("W1", None))
    candidates.record(tmp_path, ledger, candidate("W1", None, {"run": "s2", "route": "query", "query": query, "rank": 1}))
    assert [found.query for found in load(tmp_path).candidates["W1"].discoveries] == [QUERY["query"], query]


@pytest.mark.parametrize("torn", ['{"id":"W2","ti', json.dumps(record_data("W2", None))], ids=["cut", "whole-without-line-end"])
def test_a_last_line_without_line_end_is_ignored_and_removed_by_the_next_append(tmp_path: Path, torn: str) -> None:
    path = write(tmp_path, "s1", record_data("W1", None))
    whole = path.read_text(encoding="utf-8")
    path.write_text(whole + torn, encoding="utf-8")
    ledger = load(tmp_path)
    assert list(ledger.candidates) == ["W1"]
    assert path.read_text(encoding="utf-8") == whole + torn  # a load writes nothing
    outcome, ledger = candidates.record(tmp_path, ledger, candidate("W2", None))
    assert outcome == "new"
    assert loaded(ledger, tmp_path)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert (lines[0] + "\n", json.loads(lines[1]), len(lines)) == (whole, record_data("W2", None), 2)


def test_an_interrupted_first_append_leaves_an_empty_ledger_the_run_goes_on_with(tmp_path: Path) -> None:
    path = write(tmp_path, "s1")
    path.write_text('{"id":"W1"', encoding="utf-8")
    ledger = load(tmp_path)
    assert not ledger.candidates
    _, ledger = candidates.record(tmp_path, ledger, candidate("W1", None))
    assert loaded(ledger, tmp_path)


@pytest.mark.parametrize("broken", ['{"id":"W2","ti', "", '{"id":"W2","discoveries":[]}', json.dumps({"id": "W1", "discoveries": [CITATION]})])
def test_an_invalid_line_that_is_not_the_torn_last_one_refuses_the_ledger_with_its_file_and_line(tmp_path: Path, broken: str) -> None:
    path = write(tmp_path, "s1", record_data("W1", None))
    path.write_text(path.read_text(encoding="utf-8") + broken + "\n" + json.dumps(record_data("W3", None)) + "\n", encoding="utf-8")
    lines = violations(tmp_path)
    assert lines
    assert all(line.startswith("- records/candidates/s1.jsonl:2: ") for line in lines)


def test_load_names_every_violation_in_one_error(tmp_path: Path) -> None:
    later = {"id": "W1", "discoveries": [CITATION]}
    write(tmp_path, "s1", record_data("W1", "10.1/a"), record_data("W2", "10.1/a"), record_data("W1", "10.1/a"))
    write(tmp_path, "s2", later | {"doi": "10.1/other"}, later | {"id": "W7"})
    folder = tmp_path / "records" / "candidates"
    (folder / "W1.yaml").write_text("id: W1\n", encoding="utf-8")
    assert sorted(violations(tmp_path)) == [
        "- records/candidates/: doi '10.1/a' of candidate W2 is also the doi of W1",
        "- records/candidates/W1.yaml: not a ledger entry; only <run>.jsonl files belong here",
        "- records/candidates/s1.jsonl:3: a second full record of candidate W1",
        "- records/candidates/s2.jsonl:1: doi '10.1/other' differs from the candidate's '10.1/a'",
        "- records/candidates/s2.jsonl:2: candidate W7 has no full record",
    ]


def test_an_excluded_openalex_id_must_be_a_candidate_and_any_other_id_is_not_the_ledgers(tmp_path: Path) -> None:
    write(tmp_path, "s1", record_data("W1", None))
    assert violations(tmp_path, "W1", "W9", "2020_Alpha_Network") == ["- records/exclusions.yaml: 'W9' is no candidate"]


@pytest.mark.parametrize("dangling", [True, False], ids=["dangling", "to-a-ledger"])
def test_a_ledger_folder_that_is_a_symbolic_link_is_refused_and_never_read_as_an_unused_ledger(tmp_path: Path, *, dangling: bool) -> None:
    backing = tmp_path / "elsewhere"
    if not dangling:  # a whole ledger, but behind a link
        write(tmp_path, "s1", record_data("W1", None)).parent.rename(backing)
    (tmp_path / "records" / "candidates").symlink_to(backing, target_is_directory=True)
    lines = violations(tmp_path)
    assert len(lines) == 1
    assert lines[0].startswith("- records/candidates/: a symbolic link")


@pytest.mark.parametrize("link", ["records/works", "records"])
def test_an_unused_ledger_beside_a_write_folder_or_records_that_is_a_symbolic_link_is_refused(tmp_path: Path, link: str) -> None:
    (tmp_path / "elsewhere").mkdir()
    if link == "records":
        (tmp_path / "records").rmdir()
    (tmp_path / link).symlink_to(tmp_path / "elsewhere", target_is_directory=True)  # no `candidates` entry: an unused ledger
    lines = violations(tmp_path)
    assert len(lines) == 1
    assert lines[0].startswith(f"- {link}/: a symbolic link")


def test_record_takes_the_ledger_and_loads_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = load(tmp_path)

    def refuse(*_: object) -> NoReturn:
        pytest.fail("record read the ledger")

    monkeypatch.setattr(candidates, "load", refuse)
    monkeypatch.setattr(candidates, "_read", refuse)
    first, ledger = candidates.record(tmp_path, ledger, candidate("W2", None))
    second, ledger = candidates.record(tmp_path, ledger, candidate("W10", None))
    monkeypatch.undo()
    assert (first, second) == ("new", "new")
    assert list(ledger.candidates) == ["W10", "W2"]
    assert loaded(ledger, tmp_path)
