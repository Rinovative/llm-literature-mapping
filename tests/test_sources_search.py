"""Tests of the OpenAlex search as a tool: query runs, snowballs of named or all works, known hits, bounds, refusals and the command.

Responsibilities:
  - Check a query run on a fixture API: query paging by cursor with ranks across pages, the candidate fields (the rebuilt
    abstract, None for a gap or for no position), a hit without title counted unusable, a work found by two queries
    reported once with both ways, a query stripped, and the cut at `pages_per_query` noted; a rerun on the cache and a
    second run id of the same queries (new, then seen), that no run record or plan file is written, and that the run's
    report holds the counts without the candidates, which the ranked report lists
  - Check that a hit a work holds (by OpenAlex id, by DOI), an excluded one and one whose DOI another candidate holds are
    reported as held, excluded and conflict, the first two recorded once in the ledger (the fetch reads a work's
    locations from its candidate), the conflicting one not; a hit without the DOI its recorded candidate keeps is
    held by that DOI's work
  - Check a snowball of named works (a work key and an OpenAlex id): the parents' references in batches and their
    citations by cursor, every hit recorded with route and parent, a citation row whose `referenced_works` is no list
    holding the parent counted, not recorded; and without names the parents are every work with an OpenAlex id, in tier
    order (core works first without tiers) with the ones left out noted per tier, a parent OpenAlex does not return is
    noted and a work it answers unasked is counted
  - Check the bounds: `parents_per_level`, `references_per_parent` (read in batches of 50) and `citation_pages_per_parent`,
    each cut noted
  - Check the refusals before any request (a name that names no parent, a query with URL syntax, a second line or more
    than 200 characters, search not allowed, a bad run id, a held project lock), that a failed page keeps the hits of the
    pages before it and a rerun goes on from the cache, that a list answer without a results list is no answer and not
    cached, and that a cache folder inside another project refuses the run client
  - Check the command: the arguments, the printed counts and report path, and the exit code 1 on a refusal; that it
    deletes the cache folder of a run that ended, so its id asks afresh, keeps that of a failed one for the rerun and
    never deletes a folder that holds anything but cached answers or is reached through a link

Design principles:
  - The API is a dictionary of answers keyed by `sources_http.request_url`; any other request fails the test, so the
    request list is checked exactly; the project is a small folder in a temporary directory

This module does NOT:
  - Test the HTTP client's cache, pacing or key handling (test_sources_openalex and test_sources_identify use it) or the
    candidate ledger's record rules (test_project_candidates owns them) or the ranking (test_sources_rank)
"""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from literature_evidence_map import cli, common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.sources import sources_http as http
from literature_evidence_map.sources import sources_search as search

HOST = "api.openalex.org"
TAXONOMY = ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "aspects", "keywords")
SETTINGS: dict[str, Any] = {
    "schema_version": 3,
    "name": "demo",
    "title": "Demo",
    "language": "en",
    "search_allowed": True,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
BOUNDS = {"pages_per_query": 2, "parents_per_level": 3, "references_per_parent": 60, "citation_pages_per_parent": 1}
KNOWN, OTHER = "2020_Known_Work", "2021_Other_Work"  # the works with OpenAlex ids W11 and W12; 2019_No_Id has none
LOCATION_A = {"pdf_url": None, "landing_page_url": "https://example.org/a", "is_oa": False, "version": None, "license": None}
LOCATION_B = {"pdf_url": "https://example.org/b.pdf", "landing_page_url": None, "is_oa": True, "version": "acceptedVersion", "license": "cc-by"}


class Api:
    """Answer each URL from a dictionary, fail one URL with a connection error, and fail the test on any other URL."""

    def __init__(self, answers: dict[str, tuple[int, Any]], fail: str | None = None) -> None:
        """Keep the answers by URL and the URL that fails."""
        self.answers = answers
        self.fail = fail
        self.calls: list[str] = []

    def __call__(self, url: str) -> tuple[int, bytes]:
        """Record the URL and answer it."""
        self.calls.append(url)
        if url == self.fail:
            msg = "connection reset"
            raise OSError(msg)
        if url not in self.answers:
            msg = f"unexpected request {url}"
            raise AssertionError(msg)
        status, payload = self.answers[url]
        return status, json.dumps(payload).encode()


def work(number: int, refs: Sequence[int] = (), **fields: Any) -> dict[str, Any]:  # noqa: ANN401 - OpenAlex field values of any type
    base = {
        "id": f"https://openalex.org/W{number}",
        "doi": None,
        "display_name": f"Work {number}",
        "authorships": [],
        "publication_year": 2020,
        "type": "article",
        "abstract_inverted_index": None,
        "referenced_works": [f"https://openalex.org/W{ref}" for ref in refs],
        "best_oa_location": None,
        "locations": [],
    }
    return base | fields


def page(works: list[dict[str, Any]], cursor: str | None = None) -> tuple[int, dict[str, Any]]:
    return 200, {"meta": {"next_cursor": cursor}, "results": works}


def query_url(query: str, cursor: str) -> str:
    return http.request_url(HOST, "/works", {"search": query, "per_page": "100", "select": search.SELECT, "cursor": cursor})


def references_url(ids: Sequence[int]) -> str:
    params = {"filter": "openalex:" + "|".join(f"W{number}" for number in ids), "per_page": "50", "select": search.SELECT}
    return http.request_url(HOST, "/works", params)


def citations_url(parent: str, cursor: str = "*") -> str:
    params = {"filter": f"cites:{parent}", "sort": "cited_by_count:desc", "per_page": "100", "select": search.SELECT, "cursor": cursor}
    return http.request_url(HOST, "/works", params)


def parents_url(ids: Sequence[int]) -> str:
    params = {"filter": "openalex:" + "|".join(f"W{number}" for number in ids), "per_page": "50", "select": search.PARENT_SELECT}
    return http.request_url(HOST, "/works", params)


def make_project(folder: Path, bounds: dict[str, Any], *, allowed: bool = True) -> Path:
    for name in ("taxonomy", "works", "resources"):
        (folder / "records" / name).mkdir(parents=True)
    store.write_record(
        folder / "records" / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS | {"search_allowed": allowed, "search": bounds})
    )
    store.write_record(folder / "records" / "exclusions.yaml", [])
    for name in TAXONOMY:
        (folder / "records" / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    for key, openalex_id, doi in ((KNOWN, "W11", "10.1000/known"), (OTHER, "W12", "10.1000/other"), ("2019_No_Id", None, None)):
        metadata = {"title": key, "citation_label": key, "doi": doi, "openalex_id": openalex_id}
        record = {"key": key, "legacy_id": key, "metadata": metadata, "classification": {"core": True}, "display": {"title": key}}
        store.write_record(folder / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(record))
    return folder


def client(cache: Path, api: Api) -> http.JsonClient:
    cache.mkdir(parents=True, exist_ok=True)
    return http.JsonClient(cache, transport=api, sleep=lambda _: None)


def report(project: Path, run: str) -> str:
    return (project / "records" / "reports" / f"search-{run}.md").read_text(encoding="utf-8")


def ledger_files(project: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in (project / "records" / "candidates").glob("*.yaml")}


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the project lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


# ---------------------------------------------------------------- query runs
W2 = work(
    2,
    doi="https://doi.org/10.1/ABC",
    display_name="A  <jats:italic>diffusion</jats:italic> model",
    authorships=[{"author": {"display_name": "Ada  Lovelace"}}, {"author": {}}],
    abstract_inverted_index={"mass": [2], "We": [0], "conserve": [1]},
    best_oa_location=LOCATION_B,
    locations=[LOCATION_A, LOCATION_B],
)


def query_answers() -> dict[str, tuple[int, Any]]:
    """Alpha over two pages with more after them, beta on one page with W3 again."""
    return {
        query_url("alpha", "*"): page([W2, work(3, abstract_inverted_index={"a": [0], "b": [2]})], "c2"),
        query_url("alpha", "c2"): page([work(4, abstract_inverted_index={"word": []}), work(5, display_name=" ")], "c3"),
        query_url("beta", "*"): page([work(6), work(3)]),
    }


def test_a_query_run_pages_queries_and_records_hits_with_route_query_and_rank(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    api = Api(query_answers())
    result = search.run_queries(project, "s1", ["alpha", " beta "], client(tmp_path / "cache" / "s1", api))
    assert api.calls == [query_url("alpha", "*"), query_url("alpha", "c2"), query_url("beta", "*")]  # a third alpha page is not read
    assert result.counts() == {"new": 4, "unusable": 1}
    assert [hit.candidate.id for hit in result.hits] == ["W2", "W3", "W4", "W6"]
    assert len(result.notes) == 1
    assert "alpha" in result.notes[0]
    ledger = candidates.load(project, ())
    assert sorted(ledger.candidates) == ["W2", "W3", "W4", "W6"]
    ways = {key: [(d.route, d.query, d.rank, d.parent) for d in candidate.discoveries] for key, candidate in ledger.candidates.items()}
    assert ways["W4"] == [("query", "alpha", 3, None)]
    assert ways["W3"] == [("query", "alpha", 2, None), ("query", "beta", 2, None)]  # the second query's way, not a second hit
    assert (ways["W6"], result.hits[1].how) == ([("query", "beta", 1, None)], ("query «alpha», rank 2", "query «beta», rank 2"))
    w2 = ledger.candidates["W2"]
    assert (w2.doi, w2.title, w2.authors, w2.abstract) == ("10.1/abc", "A diffusion model", ["Ada Lovelace"], "We conserve mass")
    assert [location.pdf_url for location in w2.locations] == ["https://example.org/b.pdf", None]
    assert [ledger.candidates[key].abstract for key in ("W3", "W4")] == [None, None]  # a gap, no position at all
    text = report(project, "s1")
    assert result.path == project / "records" / "reports" / "search-s1.md"
    assert "| new candidates | 4 |" in text
    assert "further pages" in text
    assert "W2" not in text  # the counts only: the candidates stand in the ranked report the run leaves too
    ranked = (project / "records" / "reports" / "candidates.md").read_text(encoding="utf-8")
    assert [line.split()[1] for line in ranked.splitlines() if line[:1].isdigit()] == ["W3", "W2", "W4", "W6"]  # both queries found W3
    assert not (project / "records" / "candidates" / "runs").exists()


def test_a_rerun_replays_the_cache_and_another_run_id_finds_the_same_candidates_as_seen(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    first = search.run_queries(project, "s1", ["alpha", "beta"], client(tmp_path / "cache" / "s1", Api(query_answers())))
    files = ledger_files(project)
    offline = Api({})  # the cache answers every request
    again = search.run_queries(project, "s1", ["alpha", "beta"], client(tmp_path / "cache" / "s1", offline))
    assert (offline.calls, ledger_files(project), again.counts()) == ([], files, first.counts())  # still new: its first discovery is this run's
    second = search.run_queries(project, "s2", ["alpha", "beta"], client(tmp_path / "cache" / "s2", Api(query_answers())))
    assert second.counts() == {"seen": 4, "unusable": 1}
    assert [d.run for d in candidates.load(project, ()).candidates["W6"].discoveries] == ["s1", "s2"]
    earlier_name = search.run_queries(project, "r9", ["alpha", "beta"], client(tmp_path / "cache" / "r9", Api(query_answers())))
    assert earlier_name.counts() == {"seen": 4, "unusable": 1}
    again = search.run_queries(project, "s1", ["alpha", "beta"], client(tmp_path / "cache" / "s1", offline))
    assert again.counts() == first.counts()  # still the run that found them, although the file of r9 sorts before it


def test_a_held_an_excluded_and_a_conflicting_hit_are_reported_and_the_first_two_recorded_once(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    earlier = schema.Candidate(id="W20", title="Work 20", year=2020, discoveries=[schema.Discovery(run="s0", route="query", query="old")])
    candidates.record(project, candidates.load(project, ()), earlier)
    store.write_record(project / "records" / "exclusions.yaml", [schema.Exclusion(id="W20", reason="Out of scope.")])
    answers = {
        query_url("alpha", "*"): page([work(11), work(22, doi="https://doi.org/10.1000/OTHER"), work(20), work(21, doi="10.1/new")]),
        query_url("beta", "*"): page([work(23, doi="10.1/new"), work(21, doi="10.1/new")]),
    }
    result = search.run_queries(project, "s1", ["alpha", "beta"], client(tmp_path / "cache" / "s1", Api(answers)))
    assert result.counts() == {"conflict": 1, "excluded": 1, "held": 2, "new": 1}
    assert {hit.candidate.id: hit.holder for hit in result.hits if hit.status == "held"} == {"W11": KNOWN, "W22": OTHER}
    ledger = candidates.load(project, ())
    assert sorted(ledger.candidates) == ["W11", "W20", "W21", "W22"]  # W23 holds W21's DOI and stays out
    assert [d.run for d in ledger.candidates["W20"].discoveries] == ["s0", "s1"]
    assert [hit.how for hit in result.hits if hit.candidate.id == "W21"] == [("query «alpha», rank 4", "query «beta», rank 2")]
    text = report(project, "s1")
    assert [line for line in text.splitlines() if line.startswith("- W")] == ["- W23 «Work 23» (2020): query «beta», rank 1"]  # in no ledger


def test_a_hit_without_the_doi_its_recorded_candidate_keeps_is_held_by_the_work_of_that_doi(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    earlier = schema.Candidate(id="W20", doi="10.1000/other", title="Work 20", discoveries=[schema.Discovery(run="s0", route="query", query="old")])
    candidates.record(project, candidates.load(project, ()), earlier)
    answers = {query_url("alpha", "*"): page([work(20)])}  # this answer omits the DOI
    result = search.run_queries(project, "s1", ["alpha"], client(tmp_path / "cache" / "s1", Api(answers)))
    assert [(hit.status, hit.holder) for hit in result.hits] == [("held", OTHER)]


# ---------------------------------------------------------------- snowballs
def test_a_snowball_of_named_works_records_references_and_confirmed_citations_with_their_parent(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    unconfirmed = [work(51, refs=[99]), {**work(52), "referenced_works": "W11"}]  # another list, a string
    answers = {
        parents_url([11, 30]): page([work(11, refs=[40, 12]), work(30)]),
        references_url([40, 12]): page([work(40), work(12)]),
        citations_url("W11"): page([work(50, refs=[11]), *unconfirmed]),
        citations_url("W30"): page([]),
    }
    api = Api(answers)
    result = search.run_snowball(project, "s1", [KNOWN, "W30"], client(tmp_path / "cache" / "s1", api))
    assert api.calls == [parents_url([11, 30]), references_url([40, 12]), citations_url("W11"), citations_url("W30")]  # W30 has no reference
    assert result.counts() == {"citation_unconfirmed": 2, "held": 1, "new": 2}
    ledger = candidates.load(project, ())
    assert sorted(ledger.candidates) == ["W12", "W40", "W50"]  # a reference a work holds is recorded and reported held
    found = {key: [(d.route, d.parent, d.query) for d in candidate.discoveries] for key, candidate in ledger.candidates.items()}
    assert found == {"W12": [("reference", "W11", None)], "W40": [("reference", "W11", None)], "W50": [("citation", "W11", None)]}
    assert {hit.candidate.id: hit.how for hit in result.hits} == {"W40": ("reference of W11",), "W12": ("reference of W11",), "W50": ("cites W11",)}


def test_a_snowball_without_names_takes_every_work_with_an_openalex_id_and_notes_what_openalex_leaves_out(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    answers = {
        parents_url([11, 12]): page([work(11), work(99)]),  # W12 is not returned, W99 was not asked for
        citations_url("W11"): page([]),
        citations_url("W12"): page([]),
    }
    api = Api(answers)
    result = search.run_snowball(project, "s1", [], client(tmp_path / "cache" / "s1", api))
    assert api.calls == [parents_url([11, 12]), citations_url("W11"), citations_url("W12")]
    assert (result.counts(), result.hits) == ({"unrequested": 1}, ())
    assert result.notes == ("W12: not delivered by OpenAlex, no references read",)
    assert not (project / "records" / "candidates").exists()


@pytest.mark.parametrize(
    ("tiers", "works", "read", "note"),
    [
        (["B", "A"], {"a": ("A", True), "b": (None, False), "c": ("B", True), "d": ("A", True)}, [3, 1], "2 (tier A: 1, not core: 1)"),
        ([], {"a": (None, False), "b": (None, True), "c": (None, False), "d": (None, True)}, [2, 4], "2 (not core: 2)"),
    ],
)
def test_a_snowball_without_names_reads_the_first_tiers_first_and_notes_what_it_left_out_per_tier(
    tmp_path: Path, tiers: list[str], works: dict[str, tuple[str | None, bool]], read: list[int], note: str
) -> None:
    project = make_project(tmp_path / "project", {})
    for path in (project / "records" / "works").iterdir():
        path.unlink()
    listed = [{"key": tier, "label": tier, "description": tier, "core": True} for tier in tiers]
    settings = SETTINGS | {"tiers": listed, "search": BOUNDS | {"parents_per_level": 2}}
    store.write_record(project / "records" / "project.yaml", schema.ProjectSettings.model_validate(settings))
    for number, (name, (tier, core)) in enumerate(works.items(), start=1):
        key = f"2020_{name}"
        metadata = {"title": key, "citation_label": key, "openalex_id": f"W{number}"}
        record = {"key": key, "legacy_id": key, "metadata": metadata, "classification": {"core": core, "tier": tier}, "display": {"title": key}}
        store.write_record(project / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(record))
    answers = {parents_url(read): page([work(number) for number in read]), **{citations_url(f"W{number}"): page([]) for number in read}}
    api = Api(answers)
    result = search.run_snowball(project, "s1", [], client(tmp_path / "cache" / "s1", api))
    assert api.calls == list(answers)
    assert result.notes == (f"parent works not read (beyond parents_per_level 2): {note}",)


def test_the_search_bounds_cut_parents_references_and_citation_pages_and_each_cut_is_noted(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", BOUNDS | {"parents_per_level": 1})
    answers = {
        parents_url([11]): page([work(11, refs=range(100, 170))]),
        references_url(range(100, 150)): page([work(100)]),  # the first 60 of 70 references, in batches of 50
        references_url(range(150, 160)): page([work(150)]),
        citations_url("W11"): page([work(200, refs=[11])], "c2"),  # one citation page of the bound, more after it
    }
    api = Api(answers)
    result = search.run_snowball(project, "s1", [KNOWN, OTHER], client(tmp_path / "cache" / "s1", api))
    assert api.calls == list(answers)
    assert result.counts() == {"new": 3}
    assert len(result.notes) == 3
    cuts = ("parent works not read (beyond parents_per_level 1): 1", "references not read (beyond references_per_parent 60): 10", "further pages")
    assert [cut in note for cut, note in zip(cuts, result.notes, strict=True)] == [True] * 3


def test_a_list_answer_without_a_results_list_is_no_answer_and_is_not_cached(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    cache = tmp_path / "cache" / "s1"
    with pytest.raises(http.SourceError, match="without a results list"):
        search.run_queries(project, "s1", ["alpha"], client(cache, Api({query_url("alpha", "*"): (200, {"meta": {}})})))
    result = search.run_queries(project, "s1", ["alpha"], client(cache, Api({query_url("alpha", "*"): page([work(1)])})))  # asked again
    assert result.counts() == {"new": 1}


def test_a_failed_page_keeps_the_hits_before_it_and_a_rerun_goes_on_from_the_cache(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    cache = tmp_path / "cache" / "s1"
    with pytest.raises(http.SourceError, match="connection reset"):
        search.run_queries(project, "s1", ["alpha"], client(cache, Api(query_answers(), fail=query_url("alpha", "c2"))))
    assert sorted(candidates.load(project, ()).candidates) == ["W2", "W3"]  # the first page's hits, and no report
    assert not (project / "records" / "reports").exists()
    result = search.run_queries(project, "s1", ["alpha"], client(cache, Api({query_url("alpha", "c2"): query_answers()[query_url("alpha", "c2")]})))
    assert result.counts() == {"new": 3, "unusable": 1}  # the first page again from the cache
    assert sorted(candidates.load(project, ()).candidates) == ["W2", "W3", "W4"]
    assert [d.rank for d in candidates.load(project, ()).candidates["W3"].discoveries] == [2]  # an equal discovery is not recorded twice


# ---------------------------------------------------------------- refusals
@pytest.mark.parametrize("query", ["mass & momentum", "a?b", " ", "first\nsecond", "x" * 201])
def test_a_query_with_url_syntax_a_second_line_or_a_bad_length_is_refused_before_any_request(tmp_path: Path, query: str) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    api = Api({})
    with pytest.raises(ValueError, match="a query holds 1 to 200 characters"):
        search.run_queries(project, "s1", ["alpha", query], client(tmp_path / "cache" / "s1", api))
    assert (api.calls, (project / "records" / "candidates").exists()) == ([], False)


def test_a_snowball_name_that_names_no_parent_is_refused_listing_every_name_before_any_request(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    api = Api({})
    with pytest.raises(ValueError, match="nope, 2019_No_Id"):  # an unknown name and a work without OpenAlex id
        search.run_snowball(project, "s1", ["nope", KNOWN, "2019_No_Id"], client(tmp_path / "cache" / "s1", api))
    assert (api.calls, (project / "records" / "candidates").exists()) == ([], False)


def test_a_project_that_does_not_allow_search_a_bad_run_id_and_a_held_lock_are_refused_before_any_request(tmp_path: Path) -> None:
    api = Api({})
    closed = make_project(tmp_path / "closed", BOUNDS, allowed=False)
    with pytest.raises(ValueError, match="does not allow search"):
        search.run_queries(closed, "s1", ["alpha"], client(tmp_path / "cache" / "s1", api))
    project = make_project(tmp_path / "project", BOUNDS)
    with pytest.raises(ValueError, match="does not match"):
        search.run_queries(project, "Bad_Run", ["alpha"], client(tmp_path / "cache" / "s2", api))
    with common.locks.hold(project / common.paths.LOCK, "test"), pytest.raises(common.locks.LockError, match="is held"):
        search.run_queries(project, "s1", ["alpha"], client(tmp_path / "cache" / "s3", api))
    assert (api.calls, (project / "records" / "candidates").exists(), (project / "records" / "reports").exists()) == ([], False, False)


def test_a_cache_folder_inside_another_project_refuses_the_run_client_also_when_its_run_folder_links_out_of_it(tmp_path: Path) -> None:
    other = make_project(tmp_path / "other", {})  # another project, whose lock the search does not hold
    (other / "cache").mkdir()
    (tmp_path / "outside").mkdir()
    (other / "cache" / "s1").symlink_to(tmp_path / "outside", target_is_directory=True)  # the run's cache folder resolves outside
    with pytest.raises(common.locks.LockError, match="inside the project folder"):
        search.run_client(other / "cache", "s1", {})
    assert list((tmp_path / "outside").iterdir()) == []


# ---------------------------------------------------------------- the command
def test_the_command_runs_queries_and_a_snowball_and_exits_1_on_a_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = make_project(tmp_path / "project", BOUNDS)
    api = Api({**query_answers(), parents_url([11, 12]): page([work(11), work(12)]), citations_url("W11"): page([]), citations_url("W12"): page([])})
    monkeypatch.setattr(search, "run_client", lambda cache, run, env: client(cache / run, api))  # noqa: ARG005 - the real client reaches the network
    base = ["search", "--project", str(project), "--cache", str(tmp_path / "cache")]
    assert cli.main([*base, "--run", "s1", "--query", "alpha", "--query", "beta"]) == 0
    out = capsys.readouterr().out
    assert "new: 4" in out
    assert f"report: {project / 'records' / 'reports' / 'search-s1.md'}" in out
    assert cli.main([*base, "--run", "s2", "--snowball"]) == 0  # every work with an OpenAlex id
    assert api.calls[-3:] == [parents_url([11, 12]), citations_url("W11"), citations_url("W12")]
    capsys.readouterr()
    with pytest.raises(SystemExit) as refused:
        cli.main([*base, "--run", "s3", "--snowball", "nope"])
    assert refused.value.code == 1
    assert "search failed" in capsys.readouterr().err


def test_the_command_deletes_the_run_cache_of_an_ended_run_and_keeps_that_of_a_failed_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project, cache = make_project(tmp_path / "project", BOUNDS), tmp_path / "cache"
    (cache / "s0").mkdir(parents=True)  # another run's folder
    api = Api(query_answers(), fail=query_url("alpha", "c2"))
    monkeypatch.setattr(search, "run_client", lambda cache, run, env: client(cache / run, api))  # noqa: ARG005 - the real client reaches the network
    command = ["search", "--project", str(project), "--cache", str(cache), "--run", "s1", "--query", "alpha"]
    with pytest.raises(SystemExit):
        cli.main(command)
    assert len(list((cache / "s1" / HOST).iterdir())) == 1  # the first page, for the rerun
    api.fail = None
    api.calls.clear()
    assert cli.main(command) == 0
    assert api.calls == [query_url("alpha", "c2")]
    assert [path.name for path in cache.iterdir()] == ["s0"]
    assert cli.main(command) == 0  # the same run id asks afresh
    assert api.calls[1:] == [query_url("alpha", "*"), query_url("alpha", "c2")]


@pytest.mark.parametrize("other", ["file", "folder", "host-file", "linked-host", "linked-run"])
def test_a_run_cache_that_holds_anything_but_cached_answers_stays_whole(tmp_path: Path, other: str) -> None:
    cache, elsewhere = tmp_path / "cache", tmp_path / "elsewhere"
    folder = elsewhere if other == "linked-run" else cache / "pages"
    host = elsewhere if other == "linked-host" else folder / HOST
    host.mkdir(parents=True)
    (host / f"{'a' * 64}.json").write_text("{}", encoding="utf-8")
    cache.mkdir(exist_ok=True)
    if other == "linked-run":
        (cache / "pages").symlink_to(folder, target_is_directory=True)
    elif other == "linked-host":
        folder.mkdir(parents=True)
        (folder / HOST).symlink_to(host, target_is_directory=True)
    elif other == "folder":
        (folder / "texts").mkdir()
    else:
        (folder / "notes.txt" if other == "file" else host / "notes.txt").write_text("mine", encoding="utf-8")
    before = sorted(tmp_path.rglob("*"))
    assert search.remove_run_cache(cache, "pages") is False
    assert sorted(tmp_path.rglob("*")) == before
    with pytest.raises(ValueError, match="does not match"):
        search.remove_run_cache(cache, ".")  # never the cache folder itself
