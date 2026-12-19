"""Tests of the OpenAlex search in rounds: plan checks, query runs, snowball rounds, run record, replay, refusals and the parameter allowlist.

Responsibilities:
  - Check `load_plan`: a valid plan, one error that lists an uncovered question, a third query of a question, an unknown
    question and a repeated query, a file that is no YAML refused with its name, and the model's refusal of URL syntax in
    a query and of more than ten seeds
  - Check a query run on a fixture API: query paging by cursor with ranks across pages, a seed by id and an unresolved
    seed by DOI, everything at level 0 with no snowball request, the rebuilt abstract (None for a gap or for no
    position), the candidate fields and a hit without title counted unusable; a seed answered by another work (another
    id, another DOI) counted `unrequested`, listed unresolved and not recorded, one answered with its DOI in another
    spelling recorded, and the run complete
  - Check a snowball round: parents are the current includes without owner exclusions, held candidates and non-includes,
    in OpenAlex id order by number with the cap and the overflow, the parent lookup mapped by id and read only for the
    parents of its own batch (51 parents, the second lookup answering a parent of the first), every hit recorded at
    level 1 with route and parent also when seen twice, a citation row whose `referenced_works` is no list holding the
    parent (another list, none, a string) counted, not recorded, and the pins; a parent's references read in batches of
    50 up to `references_per_parent` and its citation pages by cursor up to `citation_pages_per_parent`, each cut listed;
    a second round leaves earlier parents out at level 2, a screening used before and a third round beyond the depth are
    refused, and an empty parent set completes with no request and refuses a further round; a round follows the search
    run its screening scoped also beside another complete unfollowed query run, and a screening without search run,
    scoped to an unknown run or to a run a round follows already refuses a new round before any request, as does one of
    another result of its run (an empty run captured again under its id with a hit), before anything is written
  - Check pinning and replay: a repeat after a later decision change reproduces the round offline; a changed criteria
    digest, an unfinished round, missing or incomplete screening evidence, a candidate file restored to its copy before
    the screening's apply and a predecessor whose result the ledger no longer gives (a candidate file lost) refuse a new
    round before any request; a new round and a resume of a level-2 round whose query run's folder was lost (the walk
    down the chain) are refused before anything is written; a resume with another screening folder of the same name,
    without the predecessor's record or after the ledger lost a pinned include's decision, a round's record in the
    folder of another run, and a repeat whose predecessor record was replaced by an empty run's of another run id or
    level (the same digest) are refused before any request; a damaged cache entry refuses a repeat with the record kept;
    a round killed right after a page's first discovery write already holds that page's request with its answer digest,
    so a resume with another answer to it is refused and completes nothing; a list answer without a results list is
    neither pinned nor kept in the cache, so the round resumes and completes once upstream answers; a work a reference
    lookup answers unasked is counted, not recorded
  - Check that a repeat of a complete query run replays from its cache without a request, writes nothing (also when a
    hit a work held would now be new) and keeps its record, whose result digest covers the ledger's discoveries of the
    run only; that a rerun of a run whose folder and cache were lost is refused before any request or write while the
    ledger holds discoveries of its id; that a resume checks every recorded request before it writes to the ledger; and
    that a changed answer is refused before its hits are recorded, the record kept
  - Check that a query run and a round sync the entry of each folder of the run path into its parent before their first
    write, also when the folders exist after a kill between `mkdir` and that sync
  - Check that a failed page keeps the hits of the pages before it, and that a run stopped by a failed request records
    the reason, re-raises, keeps its record while a resume fails inside its requests and then completes from the cache
    plus the remaining answers
  - Check the refusals (search not allowed, a bad run id, a changed plan, also of a stopped run whose `plan.yaml` is
    missing, a complete or interrupted run whose `plan.yaml` is missing, with the ledger and the run folder unchanged,
    changed search settings, a `candidates/runs/` that is a symbolic link into another project, before anything is
    written there, and a cache folder inside another project whose run-named child links out of it, refused by
    `run_client` before anything is created) and the client's refusal of a seventh parameter

Design principles:
  - The API is a dictionary of answers keyed by `sources_http.request_url`; any other request fails the test, so the
    request list is checked exactly; a kill, at a request or injected right after a ledger write, raises what no handler
    of the search takes, as a SIGKILL ends the process there; the project is a small folder in a temporary directory
  - A screening run is a folder of the three files the round reads (`run.yaml`, scoped to a search run with the result
    digest its record holds then, `apply.journal.json`, `apply_report.md`) with only the fields it reads, and the staged
    payloads its journal names; decisions are written by `project_candidates.decide`

This module does NOT:
  - Test the HTTP client's cache, pacing or key handling (test_sources_openalex and test_sources_identify use it) or the
    candidate ledger's record rules (test_project_candidates owns them)
"""

import hashlib
import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from llm_literature_mapping import common
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.sources import sources_http as http
from llm_literature_mapping.sources import sources_search as search

HOST = "api.openalex.org"
TAXONOMY = ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "physics", "keywords")
SETTINGS: dict[str, Any] = {
    "schema_version": 2,
    "name": "demo",
    "title": "Demo",
    "language": "en",
    "search_allowed": True,
    "inclusion_criteria": ["The work trains a neural operator."],
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
KNOWN = "W11"  # the OpenAlex id of the project's one work
LOCATION_A = {"pdf_url": None, "landing_page_url": "https://example.org/a", "is_oa": False, "version": None, "license": None}
LOCATION_B = {"pdf_url": "https://example.org/b.pdf", "landing_page_url": None, "is_oa": True, "version": "acceptedVersion", "license": "cc-by"}


class Killed(Exception):  # noqa: N818 - the event, not an error the search could handle
    """The process ends at a request, as by SIGKILL: nothing of the search handles it, so no record is written then."""


class Api:
    """Answer each URL from a dictionary, fail one URL with a connection error, end the process at another, and fail the test on any other URL."""

    def __init__(self, answers: dict[str, tuple[int, Any]], fail: str | None = None, kill: str | None = None) -> None:
        """Keep the answers by URL, the URL that fails and the URL at which the process ends."""
        self.answers = answers
        self.fail = fail
        self.kill = kill
        self.calls: list[str] = []

    def __call__(self, url: str) -> tuple[int, bytes]:
        """Record the URL and answer it."""
        self.calls.append(url)
        if url == self.kill:
            raise Killed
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


def plan(queries: Sequence[tuple[str, str]], seeds: Sequence[str] = ()) -> schema.SearchPlan:
    rows = [{"question": question, "query": query, "rationale": "Core term."} for question, query in queries]
    return schema.SearchPlan.model_validate({"queries": rows, "seeds": list(seeds)})


def make_project(folder: Path, search_settings: dict[str, Any], *, allowed: bool = True) -> Path:
    for name in ("taxonomy", "works", "resources"):
        (folder / name).mkdir(parents=True)
    settings = SETTINGS | {"search_allowed": allowed, "search": search_settings}
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(settings))
    for name in TAXONOMY:
        (folder / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    questions = [schema.GuidingQuestion(id=qid, name=qid, task="t", description="d") for qid in ("Q1", "Q2")]
    store.write_record(folder / "taxonomy" / "guiding_questions.yaml", questions)
    key = "2020_Known_Work"
    metadata = {"title": "Known Work", "citation_label": key, "doi": "10.1000/known", "openalex_id": KNOWN}
    record = {"key": key, "legacy_id": key, "metadata": metadata, "classification": {"core": True}, "display": {"title": "Known Work"}}
    store.write_record(folder / "works" / f"{key}.yaml", schema.Work.model_validate(record))
    return folder


def client(cache: Path, api: Api) -> http.JsonClient:
    cache.mkdir(parents=True, exist_ok=True)
    return http.JsonClient(cache, transport=api, sleep=lambda _: None)


def run_file(project: Path, run: str) -> Path:
    return project / "candidates" / "runs" / run / search.RUN_FILE


def run_record(project: Path, run: str) -> schema.SearchRun:
    return schema.SearchRun.model_validate(store.read_yaml(run_file(project, run)))


def ledger_files(project: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in (project / "candidates").glob("*.yaml")}


def candidate_tree(project: Path) -> dict[Path, bytes | None]:
    """Return every path under `candidates/` (the ledger and the run folders) with its bytes, None for a folder."""
    return {path: path.read_bytes() if path.is_file() else None for path in (project / "candidates").rglob("*")}


def rewrite(cache: Path, url: str, answer: tuple[int, Any]) -> None:
    """Replace the cached answer of a URL with another valid one."""
    entry = cache / HOST / f"{hashlib.sha256(url.encode()).hexdigest()}.json"
    entry.write_text(json.dumps({"url": url, "status": answer[0], "body": answer[1]}), encoding="utf-8")


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the project lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


# ---------------------------------------------------------------- the query-run scenario
DEPTH_1 = {"depth": 1, "pages_per_query": 2, "parents_per_level": 3, "references_per_parent": 60, "citation_pages_per_parent": 1}
PLAN_1 = plan([("Q1", "alpha"), ("Q2", "beta")], seeds=["W1", "10.9/missing"])
W2 = work(
    2,
    doi="https://doi.org/10.1/ABC",
    display_name="A  <i>neural</i> operator",
    authorships=[{"author": {"display_name": "Ada  Lovelace"}}, {"author": {}}],
    abstract_inverted_index={"mass": [2], "We": [0], "conserve": [1]},
    best_oa_location=LOCATION_B,
    locations=[LOCATION_A, LOCATION_B],
)


def answers_1() -> dict[str, tuple[int, Any]]:
    """Seeds W1 (70 references, never expanded) and a missing DOI; alpha over two pages with more after them; beta one page with W1 again."""
    return {
        http.request_url(HOST, "/works/W1"): (200, work(1, refs=range(100, 170))),
        http.request_url(HOST, "/works/doi:10.9/missing"): (404, "not found"),
        query_url("alpha", "*"): page([W2, work(3, abstract_inverted_index={"a": [0], "b": [2]})], "c2"),
        query_url("alpha", "c2"): page([work(4, abstract_inverted_index={"word": []}), work(5, display_name=" ")], "c3"),
        query_url("beta", "*"): page([work(6), work(1)]),
    }


REQUESTS_1 = [
    ("seed", http.request_url(HOST, "/works/W1")),
    ("seed", http.request_url(HOST, "/works/doi:10.9/missing")),
    ("query", query_url("alpha", "*")),
    ("query", query_url("alpha", "c2")),
    ("query", query_url("beta", "*")),
]


def test_load_plan_accepts_a_plan_that_covers_every_question(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", {})
    rows = [{"question": question, "query": query, "rationale": "Core term."} for question, query in (("Q1", "neural operator"), ("Q2", "mass"))]
    (tmp_path / "plan.yaml").write_text(yaml.safe_dump({"queries": rows, "seeds": ["W7", "10.1/x"]}), encoding="utf-8")
    assert search.load_plan(project, tmp_path / "plan.yaml") == plan([("Q1", "neural operator"), ("Q2", "mass")], ["W7", "10.1/x"])


def test_load_plan_lists_every_coverage_violation_in_one_error(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", {})
    queries = ["Neural  Operator", "b", "c", "neural operator"]
    rows = [{"question": "Q2", "query": query, "rationale": "r"} for query in queries] + [{"question": "Q9", "query": "d", "rationale": "r"}]
    (tmp_path / "plan.yaml").write_text(yaml.safe_dump({"queries": rows}), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid search plan") as caught:
        search.load_plan(project, tmp_path / "plan.yaml")
    lines = str(caught.value).splitlines()[1:]
    assert len(lines) == 4
    assert "'Q1' has no query" in lines[0]
    assert "'Q2' has 4 queries" in lines[1]
    assert "queries[3]" in lines[2]
    assert "repeats queries[0]" in lines[2]
    assert "queries[4]: 'Q9' is no guiding question" in lines[3]


def test_load_plan_refuses_a_plan_file_that_is_no_yaml_naming_the_file(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", {})
    (tmp_path / "plan.yaml").write_text("queries: [\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid search plan") as caught:
        search.load_plan(project, tmp_path / "plan.yaml")
    assert str(tmp_path / "plan.yaml") in str(caught.value)
    assert isinstance(caught.value.__cause__, yaml.YAMLError)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"queries": [{"question": "Q1", "query": "mass & momentum", "rationale": "r"}]}, "none of"),
        ({"queries": [{"question": "Q1", "query": "mass", "rationale": "r"}], "seeds": [f"W{n}" for n in range(11)]}, "at most 10"),
    ],
)
def test_the_plan_model_refuses_url_syntax_and_more_than_ten_seeds(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        schema.SearchPlan.model_validate(data)


def test_a_query_run_pages_queries_and_resolves_seeds_at_level_0_without_snowball_requests(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    record = search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache" / "s1", Api(answers_1())))
    assert record == run_record(project, "s1")
    assert (record.status, record.snowball, record.plan_sha256 is not None) == ("complete", None, True)
    assert [(request.kind, request.url) for request in record.requests] == REQUESTS_1
    assert record.requests[1].sha256 is None
    assert record.seeds_unresolved == ["10.9/missing"]
    assert len(record.truncated) == 1
    assert "alpha" in record.truncated[0]
    assert record.counts == {"seed level 0": 1, "query level 0": 6, "unusable": 1, "new": 5, "seen": 1}
    ledger = candidates.load(project)
    assert sorted(ledger.candidates) == sorted(["W1", "W2", "W3", "W4", "W6"])
    assert {discovery.level for candidate in ledger.candidates.values() for discovery in candidate.discoveries} == {0}
    w4 = ledger.candidates["W4"].discoveries[0]
    assert (w4.route, w4.question, w4.query, w4.rank) == ("query", "Q1", "alpha", 3)
    assert [(d.route, d.query, d.rank) for d in ledger.candidates["W1"].discoveries] == [("seed", None, None), ("query", "beta", 2)]
    w2 = ledger.candidates["W2"]
    assert (w2.doi, w2.title, w2.authors, w2.abstract) == ("10.1/abc", "A neural operator", ["Ada Lovelace"], "We conserve mass")
    assert [location.pdf_url for location in w2.locations] == ["https://example.org/b.pdf", None]
    assert w2.locations[1].landing_url == "https://example.org/a"
    assert [ledger.candidates[key].abstract for key in ("W3", "W4")] == [None, None]  # a gap, no position at all


def test_a_seed_answered_by_another_work_is_counted_listed_unresolved_and_not_recorded(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    answers = {
        http.request_url(HOST, "/works/W1"): (200, work(8)),  # a merged id answered under its canonical one
        http.request_url(HOST, "/works/doi:10.1/abc"): (200, work(9, doi="https://doi.org/10.1/other")),
        http.request_url(HOST, "/works/doi:10.1/ok"): (200, work(10, doi="https://doi.org/10.1/OK")),  # the seed's DOI in another spelling
        query_url("alpha", "*"): page([work(3)]),
        query_url("beta", "*"): page([]),
    }
    seeds = ["W1", "10.1/abc", "10.1/ok"]
    record = search.run_search(project, "s1", plan([("Q1", "alpha"), ("Q2", "beta")], seeds), client(tmp_path / "cache" / "s1", Api(answers)))
    assert (record.status, record.seeds_unresolved) == ("complete", ["W1", "10.1/abc"])
    assert record.counts == {"unrequested": 2, "seed level 0": 1, "query level 0": 1, "new": 2}
    assert sorted(candidates.load(project).candidates) == ["W10", "W3"]


# ---------------------------------------------------------------- snowball rounds
ROUNDS = {"depth": 2, "pages_per_query": 1, "parents_per_level": 2, "references_per_parent": 50, "citation_pages_per_parent": 1}
ROUND_1 = {  # parents W10 and W20 (answered in another order); W60 found as a reference of W10 and a citation of W20
    parents_url([10, 20]): page([work(20), work(10, refs=[60, 61])]),
    references_url([60, 61]): page([work(60), work(61)]),
    citations_url("W10"): page([work(62, refs=[10])]),
    citations_url("W20"): page([work(60, refs=[20])]),
}
ROUND_1_REQUESTS = [parents_url([10, 20]), references_url([60, 61]), citations_url("W10"), citations_url("W20")]


def criteria(project: Path) -> str:
    return candidates.criteria_sha256(store.load_project(project).settings)


def decide(project: Path, keys: Sequence[str], screening: str, outcome: str = "include") -> None:
    ledger = candidates.load(project)
    reason = schema.Reason(criterion=0, text="Fits the criterion.", quote="We conserve mass")
    for key in keys:
        decision = schema.Decision.model_validate(
            {"outcome": outcome, "criteria_sha256": criteria(project), "reasons": [reason], "run": screening, "worker": "w", "checker": "c"}
        )
        ledger = candidates.decide(project, ledger, key, decision)


def screened(tmp_path: Path, project: Path, name: str, search_run: str | None = "q1", **changes: Any) -> Path:  # noqa: ANN401 - field values of any type
    """Write a screening run folder whose apply completed, scoped to the search run (None: unscoped): plan, journal, report, changed fields.

    The scope pins the result digest the run's record holds now, none without a record.
    """
    folder = tmp_path / "screenings" / name
    folder.mkdir(parents=True)
    report = "# Apply of review run\n"
    scope: dict[str, Any] = {"criteria_sha256": criteria(project)}
    if search_run is not None:
        result = run_record(project, search_run).result_sha256 if run_file(project, search_run).is_file() else None
        scope |= {"search_run": search_run, "search_result_sha256": result}
    plan_data = {"project": project.name, "items": "screening", "screening": scope}
    report_sha256 = hashlib.sha256(report.encode()).hexdigest()
    journal = {"project": str(project.resolve()), "run": name, "screening": True, "files": [], "report": {"sha256": report_sha256}}
    (folder / "run.yaml").write_text(yaml.safe_dump(plan_data | changes.get("plan", {})), encoding="utf-8")
    (folder / "apply.journal.json").write_text(json.dumps(journal | changes.get("journal", {})), encoding="utf-8")
    (folder / "apply_report.md").write_text(changes.get("report", report), encoding="utf-8")
    return folder


def rounds_project(tmp_path: Path) -> Path:
    """Run query run q1 and decide: includes W10, W20, W30 (owner-excluded later), W50 (held by the known work's DOI), W100; W9 excluded."""
    project = make_project(tmp_path / "project", ROUNDS)
    api = Api({query_url("alpha", "*"): page([work(100), work(10), work(30), work(20), work(9)])})
    search.run_search(project, "q1", plan([("Q1", "alpha")]), client(tmp_path / "cache" / "q1", api))
    # W50 is a hit of a run outside the chain, so the ledger's discoveries of q1 still give its result digest
    held = {"id": "W50", "doi": "10.1000/known", "title": "Known again", "discoveries": [{"run": "x1", "route": "seed", "level": 0}]}
    store.write_record(project / "candidates" / "W50.yaml", schema.Candidate.model_validate(held))
    decide(project, ["W100", "W10", "W30", "W20", "W50"], "rq1")
    decide(project, ["W9"], "rq1", outcome="exclude")
    candidates.exclude(project, candidates.load(project), "W30", "Out of scope.")
    return project


def test_a_round_expands_the_screened_includes_in_id_order_up_to_the_cap(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    api = Api(ROUND_1)
    record = search.run_round(project, "s1", screened(tmp_path, project, "rq1"), client(tmp_path / "cache" / "s1", api))
    assert record == run_record(project, "s1")
    assert (record.status, record.plan_sha256, [request.url for request in record.requests]) == ("complete", None, ROUND_1_REQUESTS)
    assert record.requests[0].kind == "parents"
    pin = record.snowball
    assert pin is not None
    assert (pin.level, pin.predecessor, pin.predecessor_sha256) == (1, "q1", run_record(project, "q1").result_sha256)
    assert (pin.screening, pin.criteria_sha256) == ("rq1", criteria(project))
    assert sorted(pin.includes) == ["W10", "W100", "W20", "W30", "W50"]
    assert (pin.parents, pin.overflow) == (["W10", "W20"], ["W100"])  # by number; excluded W30, held W50 and decided-out W9 left out
    assert record.counts == {"citation level 1": 2, "new": 3, "reference level 1": 2, "seen": 1}
    found = candidates.load(project).candidates["W60"].discoveries
    assert [(d.route, d.parent, d.level, d.run) for d in found] == [("reference", "W10", 1, "s1"), ("citation", "W20", 1, "s1")]


def test_a_round_reads_the_references_in_batches_and_the_citation_pages_by_cursor_up_to_their_caps(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", ROUNDS | {"references_per_parent": 60, "citation_pages_per_parent": 2})
    search.run_search(project, "q1", plan([("Q1", "alpha")]), client(tmp_path / "cache" / "q1", Api({query_url("alpha", "*"): page([work(10)])})))
    decide(project, ["W10"], "rq1")
    first, second = range(1000, 1050), range(1050, 1060)  # the first 60 of the parent's 70 references, in batches of 50
    answers = {
        parents_url([10]): page([work(10, refs=range(1000, 1070))]),
        references_url(first): page([work(number) for number in first]),
        references_url(second): page([work(number) for number in second]),
        citations_url("W10"): page([work(2000, refs=[10])], "c2"),
        citations_url("W10", "c2"): page([work(2001, refs=[10])], "c3"),  # the cursor goes on beyond the cap
    }
    record = search.run_round(project, "s1", screened(tmp_path, project, "rq1"), client(tmp_path / "cache" / "s1", Api(answers)))
    assert [request.url for request in record.requests] == list(answers)
    cuts = ["level 1 parent W10: 10 references beyond references_per_parent 60", "level 1 parent W10 citations: more than 2 pages"]
    assert record.truncated == cuts
    ledger = candidates.load(project).candidates
    found = {key: [(d.route, d.parent, d.level) for d in ledger[key].discoveries if d.run == "s1"] for key in ledger}
    expected = {f"W{number}": [("reference", "W10", 1)] for number in range(1000, 1060)}
    assert {key: hits for key, hits in found.items() if hits} == expected | {"W2000": [("citation", "W10", 1)], "W2001": [("citation", "W10", 1)]}


def test_a_second_round_leaves_earlier_parents_out_and_a_third_exceeds_the_depth(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    first = screened(tmp_path, project, "rq1")
    search.run_round(project, "s1", first, client(tmp_path / "cache" / "s1", Api(ROUND_1)))
    decide(project, ["W60"], "rq2")
    api = Api({})
    with pytest.raises(ValueError, match="started round s1 already"):
        search.run_round(project, "s2", first, client(tmp_path / "cache" / "s2", api))
    answers = {
        parents_url([60, 100]): page([work(60), work(100)]),
        citations_url("W60"): page([]),
        citations_url("W100"): page([work(63, refs=[100])]),
    }
    record = search.run_round(project, "s2", screened(tmp_path, project, "rq2", "s1"), client(tmp_path / "cache" / "s2", Api(answers)))
    assert record.snowball is not None
    assert (record.snowball.level, record.snowball.predecessor, record.snowball.parents, record.snowball.overflow) == (2, "s1", ["W60", "W100"], [])
    assert [(d.route, d.parent, d.level) for d in candidates.load(project).candidates["W63"].discoveries] == [("citation", "W100", 2)]
    decide(project, ["W63"], "rq3")
    with pytest.raises(ValueError, match="level 3, beyond the project's search depth 2"):
        search.run_round(project, "s3", screened(tmp_path, project, "rq3", "s2"), client(tmp_path / "cache" / "s3", api))
    assert (api.calls, (project / "candidates" / "runs" / "s3").exists()) == ([], False)


def test_a_round_without_parents_completes_with_no_request_and_ends_the_chain(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", ROUNDS)
    search.run_search(project, "q1", plan([("Q1", "alpha")]), client(tmp_path / "cache" / "q1", Api({query_url("alpha", "*"): page([work(9)])})))
    decide(project, ["W9"], "rq1", outcome="exclude")
    api = Api({})
    record = search.run_round(project, "s1", screened(tmp_path, project, "rq1"), client(tmp_path / "cache" / "s1", api))
    assert record.snowball is not None
    assert (record.status, record.requests, record.snowball.parents, record.snowball.includes, api.calls) == ("complete", [], [], {}, [])
    with pytest.raises(ValueError, match="round s1 had no parent and ends the chain"):
        search.run_round(project, "s2", screened(tmp_path, project, "rq2", "s1"), client(tmp_path / "cache" / "s2", api))
    assert (api.calls, (project / "candidates" / "runs" / "s2").exists()) == ([], False)


def test_a_round_follows_the_search_run_its_screening_scoped_beside_another_unfollowed_run(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    search.run_search(project, "q2", plan([("Q1", "gamma")]), client(tmp_path / "cache" / "q2", Api({query_url("gamma", "*"): page([work(7)])})))
    record = search.run_round(project, "s1", screened(tmp_path, project, "rq1", "q1"), client(tmp_path / "cache" / "s1", Api(ROUND_1)))
    assert record.snowball is not None
    assert (record.status, record.snowball.predecessor, record.snowball.parents) == ("complete", "q1", ["W10", "W20"])


@pytest.mark.parametrize(
    ("search_run", "match"),
    [
        (None, "screening run rq2 names no search run; screen again with --search-run <the predecessor run>"),
        ("q9", "screening run rq2 screened search run q9, which is no complete search run"),
        ("q1", "search run q1, which screening run rq2 screened, is followed by a round already"),
    ],
    ids=["unscoped", "unknown-run", "followed-run"],
)
def test_a_new_round_refuses_a_screening_that_scopes_no_complete_unfollowed_run(tmp_path: Path, search_run: str | None, match: str) -> None:
    project = rounds_project(tmp_path)
    search.run_round(project, "s1", screened(tmp_path, project, "rq1"), client(tmp_path / "cache" / "s1", Api(ROUND_1)))
    decide(project, ["W60"], "rq2")
    api = Api({})
    with pytest.raises(ValueError, match=match):
        search.run_round(project, "s2", screened(tmp_path, project, "rq2", search_run), client(tmp_path / "cache" / "s2", api))
    assert (api.calls, (project / "candidates" / "runs" / "s2").exists()) == ([], False)


def test_a_new_round_refuses_a_screening_of_another_result_of_its_search_run(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", ROUNDS)
    query = plan([("Q1", "alpha")])
    search.run_search(project, "q1", query, client(tmp_path / "cache" / "q1", Api({query_url("alpha", "*"): page([])})))
    rq1 = screened(tmp_path, project, "rq1")  # q1 has no hit, so its applied screening decided nothing
    shutil.rmtree(run_file(project, "q1").parent)  # no discovery names q1, so the search captures it afresh
    search.run_search(project, "q1", query, client(tmp_path / "fresh" / "q1", Api({query_url("alpha", "*"): page([work(10)])})))
    kept, api = candidate_tree(project), Api({})
    with pytest.raises(ValueError, match="screening run rq1 screened another result of search run q1; screen run q1 again with --search-run q1"):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", api))
    assert (api.calls, candidate_tree(project)) == ([], kept)


def test_a_repeat_of_a_round_keeps_its_pinned_parents_after_a_decision_changed(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    rq1 = screened(tmp_path, project, "rq1")
    first = search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", Api(ROUND_1)))
    candidates.exclude(project, candidates.load(project), "W10", "Out of scope.")
    decide(project, ["W9"], "rq2")  # W9 now included, before W10 in id order
    files, stored = ledger_files(project), run_file(project, "s1").read_bytes()
    offline = Api({})
    assert search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", offline)) == first
    assert (offline.calls, ledger_files(project), run_file(project, "s1").read_bytes()) == ([], files, stored)


def test_a_new_round_under_changed_criteria_is_refused_before_any_request(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    rq1 = screened(tmp_path, project, "rq1")
    changed = SETTINGS | {"search": ROUNDS, "inclusion_criteria": ["Other."]}
    store.write_record(project / "project.yaml", schema.ProjectSettings.model_validate(changed))
    api = Api(ROUND_1)
    with pytest.raises(ValueError, match="screened under criteria"):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", api))
    assert (api.calls, (project / "candidates" / "runs" / "s1").exists()) == ([], False)


def test_a_new_round_refuses_a_candidate_file_restored_to_its_copy_before_the_screening_apply(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    w10 = project / "candidates" / "W10.yaml"
    before = w10.read_bytes()  # W10 included by screening rq1
    decide(project, ["W10"], "rq2", outcome="exclude")  # what the apply of screening rq2 wrote and staged in its folder
    entry = {"path": "candidates/W10.yaml", "new": hashlib.sha256(w10.read_bytes()).hexdigest(), "staged": "apply/candidates/W10.yaml.new"}
    rq2 = screened(tmp_path, project, "rq2", journal={"files": [entry]})
    (rq2 / "apply" / "candidates").mkdir(parents=True)
    (rq2 / entry["staged"]).write_bytes(w10.read_bytes())
    w10.write_bytes(before)  # restored to its copy before that apply: W10 is a current include again
    api = Api(ROUND_1)
    with pytest.raises(ValueError, match="screening run rq2: W10 no longer holds the decision its apply wrote"):
        search.run_round(project, "s1", rq2, client(tmp_path / "cache" / "s1", api))
    assert (api.calls, (project / "candidates" / "runs" / "s1").exists()) == ([], False)


def test_a_new_round_refuses_a_predecessor_whose_result_the_ledger_no_longer_gives(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    (project / "candidates" / "W9.yaml").unlink()  # lost with its discovery of the predecessor q1
    api = Api(ROUND_1)
    with pytest.raises(ValueError, match="run q1: the ledger's discoveries of the run do not give its result digest"):
        search.run_round(project, "s1", screened(tmp_path, project, "rq1"), client(tmp_path / "cache" / "s1", api))
    assert (api.calls, (project / "candidates" / "runs" / "s1").exists()) == ([], False)


def test_an_unfinished_round_blocks_a_new_one_and_then_resumes(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    rq1 = screened(tmp_path, project, "rq1")
    with pytest.raises(http.SourceError, match="connection reset"):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", Api(ROUND_1, fail=citations_url("W20"))))
    assert run_record(project, "s1").status == "stopped"
    decide(project, ["W62"], "rq2")
    api = Api({})
    with pytest.raises(ValueError, match=r"round s1 of .* is unfinished"):
        search.run_round(project, "s2", screened(tmp_path, project, "rq2", "s1"), client(tmp_path / "cache" / "s2", api))
    assert api.calls == []
    rest = Api(ROUND_1)
    record = search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", rest))
    assert (rest.calls, record.status, [request.url for request in record.requests]) == ([citations_url("W20")], "complete", ROUND_1_REQUESTS)


@pytest.mark.parametrize(
    ("lost", "match"),
    [
        ("screening", r"run s1 pins screening run rq1 by the digests of its plan and apply journal, which .*elsewhere.* does not give"),
        ("predecessor", "run s1 pins predecessor run q1 by its record and result digest, which no record of that run holds"),
    ],
)
def test_a_resume_refuses_a_screening_or_a_predecessor_that_no_longer_gives_its_pins(tmp_path: Path, lost: str, match: str) -> None:
    project = rounds_project(tmp_path)
    rq1 = screened(tmp_path, project, "rq1")
    with pytest.raises(http.SourceError, match="connection reset"):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", Api(ROUND_1, fail=citations_url("W20"))))
    if lost == "screening":  # another completed apply in another folder of the same name
        rq1 = screened(tmp_path / "elsewhere", project, "rq1", journal={"attempt": 2})
    else:
        run_file(project, "q1").unlink()
    stored, api = run_file(project, "s1").read_bytes(), Api(ROUND_1)
    with pytest.raises(ValueError, match=match):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", api))
    assert (api.calls, run_file(project, "s1").read_bytes()) == ([], stored)


@pytest.mark.parametrize("start", ["new", "resume"])
def test_a_round_whose_chain_lost_its_query_run_record_is_refused_before_anything_is_written(tmp_path: Path, start: str) -> None:
    project = rounds_project(tmp_path)
    search.run_round(project, "s1", screened(tmp_path, project, "rq1"), client(tmp_path / "cache" / "s1", Api(ROUND_1)))
    decide(project, ["W60"], "rq2")
    rq2, cache = screened(tmp_path, project, "rq2", "s1"), tmp_path / "cache" / "s2"
    answers = {parents_url([60, 100]): page([work(60), work(100)]), citations_url("W60"): page([]), citations_url("W100"): page([])}
    if start == "resume":  # round s2 stopped at its last request
        with pytest.raises(http.SourceError, match="connection reset"):
            search.run_round(project, "s2", rq2, client(cache, Api(answers, fail=citations_url("W100"))))
    shutil.rmtree(run_file(project, "q1").parent)  # the query run's folder lost; round s1, its record and the ledger kept
    kept, api = candidate_tree(project), Api(answers)
    with pytest.raises(ValueError, match="run s1 pins predecessor run q1 by its record and result digest, which no record of that run holds"):
        search.run_round(project, "s2", rq2, client(cache, api))
    assert (api.calls, candidate_tree(project)) == ([], kept)


def test_a_round_record_that_names_another_run_is_refused_before_any_request(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    rq1 = screened(tmp_path, project, "rq1")
    with pytest.raises(http.SourceError, match="connection reset"):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", Api(ROUND_1, fail=citations_url("W20"))))
    copied = run_file(project, "s2")
    copied.parent.mkdir()
    copied.write_bytes(run_file(project, "s1").read_bytes())  # the stopped record of round s1 in the folder of run s2
    files, stored, api = ledger_files(project), copied.read_bytes(), Api(ROUND_1)
    with pytest.raises(ValueError, match="holds the record of run s1, not of run s2"):
        search.run_round(project, "s2", rq1, client(tmp_path / "cache" / "s2", api))
    assert (api.calls, ledger_files(project), copied.read_bytes()) == ([], files, stored)


def test_a_new_round_refuses_a_record_in_the_folder_of_another_run_before_any_request(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    rq1 = screened(tmp_path, project, "rq1")
    misplaced = run_file(project, "q2")
    misplaced.parent.mkdir()
    misplaced.write_bytes(run_file(project, "q1").read_bytes())  # the complete record of query run q1 in the folder of run q2
    files, api = ledger_files(project), Api(ROUND_1)
    with pytest.raises(ValueError, match="holds the record of run q1, not of run q2"):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", api))
    assert (api.calls, ledger_files(project), run_file(project, "s1").exists()) == ([], files, False)


@pytest.mark.parametrize("other", ["run", "level"])
def test_a_repeat_refuses_a_predecessor_record_of_another_run_or_level_with_the_pinned_digest(tmp_path: Path, other: str) -> None:
    project = make_project(tmp_path / "project", ROUNDS)
    search.run_search(project, "q1", plan([("Q1", "alpha")]), client(tmp_path / "cache" / "q1", Api({query_url("alpha", "*"): page([])})))
    rq1 = screened(tmp_path, project, "rq1")
    search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", Api({})))  # no include, so no parent: as empty as q1
    q1, s1 = run_record(project, "q1"), run_record(project, "s1")
    assert q1.result_sha256 == s1.result_sha256  # two empty runs give one digest
    substitute = q1.model_copy(update={"run": "q0"}) if other == "run" else s1.model_copy(update={"run": "q1"})  # q0 at level 0, q1 at level 1
    store.write_record(run_file(project, "q1"), substitute)
    files, stored, api = ledger_files(project), run_file(project, "s1").read_bytes(), Api({})
    with pytest.raises(ValueError, match="s1 pins predecessor run q1 by its record and result digest, which no record of that run holds at level 0"):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", api))
    assert (api.calls, ledger_files(project), run_file(project, "s1").read_bytes()) == ([], files, stored)


@pytest.mark.parametrize(
    ("changes", "missing", "match"),
    [
        ({}, "apply_report.md", "has no apply_report.md"),
        ({"plan": {"items": "statements"}}, None, "holds no completed screening apply"),
        ({"journal": {"project": "/elsewhere"}}, None, "holds no completed screening apply"),
        ({"journal": {"screening": False}}, None, "holds no completed screening apply"),
        ({"report": "# Another report\n"}, None, "holds no completed screening apply"),
    ],
    ids=["no-report", "no-screening-plan", "other-project", "no-screening-journal", "report-changed"],
)
def test_a_round_without_completed_screening_evidence_is_refused(tmp_path: Path, changes: dict[str, Any], missing: str | None, match: str) -> None:
    project = rounds_project(tmp_path)
    folder = screened(tmp_path, project, "rq1", **changes)
    if missing:
        (folder / missing).unlink()
    api = Api(ROUND_1)
    with pytest.raises(ValueError, match=match):
        search.run_round(project, "s1", folder, client(tmp_path / "cache" / "s1", api))
    assert (api.calls, (project / "candidates" / "runs" / "s1").exists()) == ([], False)


def test_a_damaged_cache_entry_refuses_a_repeat_and_keeps_the_record(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    rq1 = screened(tmp_path, project, "rq1")
    search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", Api(ROUND_1)))
    url = references_url([60, 61])
    entry = tmp_path / "cache" / "s1" / HOST / f"{hashlib.sha256(url.encode()).hexdigest()}.json"
    entry.write_text(json.dumps({"url": url, "status": 200, "body": page([work(60)])[1]}), encoding="utf-8")
    files, stored = ledger_files(project), run_file(project, "s1").read_bytes()
    with pytest.raises(ValueError, match="run s1: request 1 "):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", Api({})))
    assert (ledger_files(project), run_file(project, "s1").read_bytes()) == (files, stored)


def test_a_round_killed_after_a_pages_first_discovery_holds_its_request_and_refuses_a_resume_with_another_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = rounds_project(tmp_path)
    rq1, cache, record = screened(tmp_path, project, "rq1"), tmp_path / "cache" / "s1", candidates.record

    def record_then_kill(
        folder: Path, ledger: candidates.Ledger, found: schema.Candidate, works: Mapping[str, schema.Work]
    ) -> tuple[candidates.Outcome, candidates.Ledger]:
        written = record(folder, ledger, found, works)
        if found.discoveries[0].route == "reference":  # the process ends right after the reference page's first discovery write
            raise Killed
        return written

    monkeypatch.setattr(candidates, "record", record_then_kill)
    with pytest.raises(Killed):
        search.run_round(project, "s1", rq1, client(cache, Api(ROUND_1)))
    monkeypatch.setattr(candidates, "record", record)
    ledger = candidates.load(project)
    assert ("W60" in ledger.candidates, "W61" in ledger.candidates) == (True, False)
    answer = page([work(60), work(61)])[1]
    digest = hashlib.sha256(json.dumps(answer, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    stored = run_record(project, "s1")
    assert (stored.status, stored.requests[-1]) == ("running", schema.RunRequest(kind="references", url=references_url([60, 61]), sha256=digest))
    rewrite(cache, references_url([60, 61]), page([work(60)]))
    with pytest.raises(ValueError, match="run s1: request 1 "):
        search.run_round(project, "s1", rq1, client(cache, Api(ROUND_1)))
    assert run_record(project, "s1").status == "running"


def test_a_list_answer_without_a_results_list_is_neither_pinned_nor_kept_so_the_round_resumes(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    rq1, cache = screened(tmp_path, project, "rq1"), tmp_path / "cache" / "s1"
    with pytest.raises(http.SourceError, match="without a results list"):
        search.run_round(project, "s1", rq1, client(cache, Api(ROUND_1 | {parents_url([10, 20]): (200, {"meta": {}})})))
    stopped = run_record(project, "s1")
    assert (stopped.status, stopped.requests) == ("stopped", [])
    upstream = Api(ROUND_1)  # upstream answers correctly now
    record = search.run_round(project, "s1", rq1, client(cache, upstream))
    assert (upstream.calls, record.status, [request.url for request in record.requests]) == (ROUND_1_REQUESTS, "complete", ROUND_1_REQUESTS)


def test_a_reference_lookup_answering_a_work_it_did_not_ask_for_records_it_for_no_parent(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    rq1, cache = screened(tmp_path, project, "rq1"), tmp_path / "cache" / "s1"
    upstream = Api(ROUND_1 | {references_url([60, 61]): page([work(77), work(61)])})  # the batch of W60 and W61 answers W77 for W60
    record = search.run_round(project, "s1", rq1, client(cache, upstream))
    ledger = candidates.load(project)
    assert (record.status, [request.url for request in record.requests], record.counts["unrequested"]) == ("complete", ROUND_1_REQUESTS, 1)
    assert ("W77" in ledger.candidates, "W61" in ledger.candidates) == (False, True)


def test_a_parent_lookup_takes_references_only_of_the_parents_its_batch_asked_for(tmp_path: Path) -> None:
    numbers = range(101, 152)  # 51 parents: W101 to W150 in the first lookup, W151 alone in the second
    project = make_project(tmp_path / "project", ROUNDS | {"parents_per_level": 51, "citation_pages_per_parent": 0})
    query = Api({query_url("alpha", "*"): page([work(number) for number in numbers])})
    search.run_search(project, "q1", plan([("Q1", "alpha")]), client(tmp_path / "cache" / "q1", query))
    decide(project, [f"W{number}" for number in numbers], "rq1")
    first, second = parents_url(numbers[:50]), parents_url(numbers[50:])
    answers = {
        first: page([work(101, refs=[200]), *(work(number) for number in numbers[1:50])]),
        second: page([work(151), work(101, refs=[300])]),  # W101 again, which this lookup did not ask for, with other references
        references_url([200]): page([work(200)]),
        references_url([300]): page([work(300)]),
    }
    record = search.run_round(project, "s1", screened(tmp_path, project, "rq1"), client(tmp_path / "cache" / "s1", Api(answers)))
    ledger = candidates.load(project).candidates
    assert ([request.url for request in record.requests], record.counts.get("unrequested")) == ([first, second, references_url([200])], 1)
    assert ([(d.route, d.parent) for d in ledger["W200"].discoveries], "W300" in ledger) == ([("reference", "W101")], False)


def test_a_citation_row_whose_referenced_works_do_not_list_the_parent_is_counted_not_recorded(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    missing = {key: value for key, value in work(78).items() if key != "referenced_works"}
    rows = [work(77, refs=[99]), missing, work(79, referenced_works="https://openalex.org/W10"), work(62, refs=[10])]  # only W62 lists W10
    upstream = Api(ROUND_1 | {citations_url("W10"): page(rows)})
    record = search.run_round(project, "s1", screened(tmp_path, project, "rq1"), client(tmp_path / "cache" / "s1", upstream))
    ledger = candidates.load(project).candidates
    assert (record.status, [request.url for request in record.requests]) == ("complete", ROUND_1_REQUESTS)
    assert record.counts == {"citation level 1": 2, "citation_unconfirmed": 3, "new": 3, "reference level 1": 2, "seen": 1}
    assert [key for key in ("W62", "W77", "W78", "W79") if key in ledger] == ["W62"]


def test_a_resume_refuses_a_ledger_that_lost_a_pinned_include_decision(tmp_path: Path) -> None:
    project = rounds_project(tmp_path)
    rq1 = screened(tmp_path, project, "rq1")
    with pytest.raises(http.SourceError, match="connection reset"):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", Api(ROUND_1, fail=citations_url("W20"))))
    restored = candidates.load(project).candidates["W10"].model_copy(update={"decisions": []})  # its file as before the screening
    store.write_record(project / "candidates" / "W10.yaml", restored)
    files, stored, api = ledger_files(project), run_file(project, "s1").read_bytes(), Api(ROUND_1)
    with pytest.raises(ValueError, match="round s1: the ledger does not give its pinned screening evidence for W10"):
        search.run_round(project, "s1", rq1, client(tmp_path / "cache" / "s1", api))
    assert (api.calls, ledger_files(project), run_file(project, "s1").read_bytes()) == ([], files, stored)


@pytest.mark.parametrize("retry", [False, True], ids=["new", "retry"])
@pytest.mark.parametrize("kind", ["query", "round"])
def test_a_run_syncs_each_folder_of_its_path_into_its_parent_before_it_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, *, retry: bool
) -> None:
    project = rounds_project(tmp_path) if kind == "round" else make_project(tmp_path / "project", DEPTH_1)
    runs, synced, sync = project / "candidates" / "runs", [], common.files.sync_folder
    candidates.create(project)  # the ledger exists before any run folder (a no-op for the round's project)
    if retry:  # an earlier start was killed between `mkdir` and the sync of the run folder's parents
        (runs / "s1").mkdir(parents=True)

    def noted(folder: Path) -> None:
        synced.append(folder)
        sync(folder)

    monkeypatch.setattr(common.files, "sync_folder", noted)
    if kind == "round":
        search.run_round(project, "s1", screened(tmp_path, project, "rq1"), client(tmp_path / "cache" / "s1", Api(ROUND_1)))
    else:
        search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache" / "s1", Api(answers_1())))
    path = [runs / "s1", runs, project / "candidates", project]  # the run folder and each folder holding an entry of its path
    assert synced[: len(path)] == [folder.resolve() for folder in path]  # deepest first, existing ones too, before any write


# ---------------------------------------------------------------- replay and refusals
HELD_PLAN = plan([("Q1", "alpha"), ("Q2", "beta")])
HELD_ANSWERS = {  # W11 is the known work's OpenAlex id: `known_work`, not written
    query_url("alpha", "*"): page([work(11), work(12)], "c2"),
    query_url("alpha", "c2"): page([work(13)]),
    query_url("beta", "*"): page([work(14)]),
}


def test_a_repeat_of_a_complete_run_writes_nothing_after_a_held_hit_became_new(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    first = search.run_search(project, "s1", HELD_PLAN, client(tmp_path / "cache" / "s1", Api(HELD_ANSWERS)))
    ledger = candidates.load(project)
    assert (first.counts["known_work"], "W11" in ledger.candidates) == (1, False)
    found = [(key, discovery) for key, candidate in ledger.candidates.items() for discovery in candidate.discoveries if discovery.run == "s1"]
    assert first.result_sha256 == search.result_sha256(found)  # the hits the ledger took, the known work's not among them
    (project / "works" / "2020_Known_Work.yaml").unlink()  # no work holds W11 now, so recording its hit again would write it
    files, stored = ledger_files(project), run_file(project, "s1").read_bytes()
    assert search.run_search(project, "s1", HELD_PLAN, client(tmp_path / "cache" / "s1", Api({}))) == first  # a read-only success
    assert (ledger_files(project), run_file(project, "s1").read_bytes()) == (files, stored)


def test_a_rerun_of_a_run_whose_folder_and_cache_were_lost_is_refused_while_the_ledger_holds_its_discoveries(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    search.run_search(project, "s1", HELD_PLAN, client(tmp_path / "cache" / "s1", Api(HELD_ANSWERS)))
    shutil.rmtree(run_file(project, "s1").parent)  # the ledger keeps the discoveries of run s1
    shutil.rmtree(tmp_path / "cache" / "s1")
    files, api = ledger_files(project), Api(HELD_ANSWERS | {query_url("beta", "*"): page([work(14), work(15)])})  # W14 again, W15 new
    with pytest.raises(ValueError, match=r"run s1 has no record .* but discoveries in the ledger; restore the run's record, or use a new run id"):
        search.run_search(project, "s1", HELD_PLAN, client(tmp_path / "cache" / "s1", api))
    assert (api.calls, ledger_files(project), run_file(project, "s1").parent.exists()) == ([], files, False)


def test_a_resume_reproduces_every_recorded_request_before_it_writes_to_the_ledger(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    cache = tmp_path / "cache" / "s1"
    with pytest.raises(Killed):
        search.run_search(project, "s1", HELD_PLAN, client(cache, Api(HELD_ANSWERS, kill=query_url("beta", "*"))))
    (project / "works" / "2020_Known_Work.yaml").unlink()  # recording request 0's hits again would now write W11
    rewrite(cache, query_url("alpha", "c2"), page([work(15)]))
    files, stored = ledger_files(project), run_file(project, "s1").read_bytes()
    with pytest.raises(ValueError, match="run s1: request 1 "):
        search.run_search(project, "s1", HELD_PLAN, client(cache, Api(HELD_ANSWERS)))
    assert (ledger_files(project), run_file(project, "s1").read_bytes()) == (files, stored)


def test_a_repeat_replays_from_the_cache_and_records_nothing_new(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    first = search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache" / "s1", Api(answers_1())))
    files, stored = ledger_files(project), run_file(project, "s1").read_bytes()
    offline = Api({})
    second = search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache" / "s1", offline))
    assert offline.calls == []
    assert (second.requests, second.result_sha256, second.status) == (first.requests, first.result_sha256, "complete")
    assert second == first  # the stored record is returned, its counts those of the first run
    assert (ledger_files(project), run_file(project, "s1").read_bytes()) == (files, stored)


def test_a_changed_answer_is_refused_before_its_hits_are_recorded_and_the_record_stays(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache" / "s1", Api(answers_1())))
    files, stored = ledger_files(project), run_file(project, "s1").read_bytes()
    changed = Api(answers_1() | {query_url("beta", "*"): page([work(6), work(8)])})
    with pytest.raises(ValueError, match="run s1: request 4 ") as caught:
        search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache" / "changed", changed))
    assert query_url("beta", "*") in str(caught.value)
    assert (ledger_files(project), run_file(project, "s1").read_bytes()) == (files, stored)


def test_a_failed_page_keeps_the_hits_of_the_pages_before_it(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    with pytest.raises(http.SourceError, match="connection reset"):
        search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache", Api(answers_1(), fail=query_url("alpha", "c2"))))
    assert run_record(project, "s1").status == "stopped"
    ledger = candidates.load(project)
    assert sorted(ledger.candidates) == ["W1", "W2", "W3"]
    assert [ledger.candidates[key].discoveries[0].rank for key in ("W2", "W3")] == [1, 2]


def test_a_failed_request_stops_the_run_which_then_completes_from_the_cache(tmp_path: Path) -> None:
    fresh = search.run_search(make_project(tmp_path / "other", DEPTH_1), "s1", PLAN_1, client(tmp_path / "other-cache", Api(answers_1())))
    project = make_project(tmp_path / "project", DEPTH_1)
    with pytest.raises(http.SourceError, match="connection reset"):
        search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache", Api(answers_1(), fail=query_url("beta", "*"))))
    stopped = run_record(project, "s1")
    assert stopped.status == "stopped"
    assert stopped.reason is not None
    assert "connection reset" in stopped.reason
    assert stopped.result_sha256 is None
    assert len(stopped.requests) == len(REQUESTS_1) - 1
    stopped_bytes = run_file(project, "s1").read_bytes()
    with pytest.raises(http.SourceError, match="connection reset"):  # a fresh cache: the transport fails inside the stored requests
        search.run_search(project, "s1", PLAN_1, client(tmp_path / "fresh-cache", Api(answers_1(), fail=query_url("alpha", "c2"))))
    assert run_file(project, "s1").read_bytes() == stopped_bytes
    rest = Api(answers_1())
    record = search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache", rest))
    assert rest.calls == [query_url("beta", "*")]
    assert (record.status, record.result_sha256, record.requests) == ("complete", fresh.result_sha256, fresh.requests)


def test_a_project_that_does_not_allow_search_is_refused(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", {}, allowed=False)
    with pytest.raises(ValueError, match="does not allow search"):
        search.run_search(project, "s1", plan([("Q1", "alpha")]), client(tmp_path / "cache", Api({})))
    assert not (project / "candidates").exists()


def test_a_bad_run_id_is_refused(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", {})
    with pytest.raises(ValueError, match="run id"):
        search.run_search(project, "S_1", plan([("Q1", "alpha")]), client(tmp_path / "cache", Api({})))


def test_a_pending_review_apply_refuses_the_search_before_anything_is_written(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    (project / f"{common.locks.PENDING}r1").write_text("{}\n", encoding="utf-8")
    api = Api(answers_1())
    with pytest.raises(common.locks.LockError, match=r"\.review\.pending\.r1.*recover"):
        search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache", api))
    assert (api.calls, (project / "candidates").exists()) == ([], False)


def test_a_runs_folder_that_is_a_symbolic_link_into_another_project_refuses_the_search_before_anything_is_written(tmp_path: Path) -> None:
    other = make_project(tmp_path / "other", DEPTH_1)
    (other / "candidates" / "runs").mkdir(parents=True)
    project = make_project(tmp_path / "project", DEPTH_1)
    candidates.create(project)
    (project / "candidates" / "runs").symlink_to(other / "candidates" / "runs", target_is_directory=True)  # its lock is not held
    api = Api(answers_1())
    with pytest.raises(ValueError, match=r"candidates/runs/: a symbolic link"):
        search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache", api))
    assert (api.calls, list((other / "candidates" / "runs").iterdir())) == ([], [])


def test_a_cache_folder_inside_another_project_refuses_the_run_client_also_when_its_run_folder_links_out_of_it(tmp_path: Path) -> None:
    other = make_project(tmp_path / "other", {})  # another project, whose lock the search does not hold
    (other / "cache").mkdir()
    (tmp_path / "outside").mkdir()
    (other / "cache" / "s1").symlink_to(tmp_path / "outside", target_is_directory=True)  # the run's cache folder resolves outside
    with pytest.raises(common.locks.LockError, match="inside the project folder"):
        search.run_client(other / "cache", "s1", {})
    assert list((tmp_path / "outside").iterdir()) == []


@pytest.mark.parametrize(
    ("record", "match"), [(True, "was recorded with another plan"), (False, "has another plan")], ids=["run-record", "plan-file"]
)
def test_a_changed_plan_for_an_existing_run_is_refused(tmp_path: Path, *, record: bool, match: str) -> None:
    project = make_project(tmp_path / "project", {})
    api = Api({query_url("alpha", "*"): page([])})
    search.run_search(project, "s1", plan([("Q1", "alpha")]), client(tmp_path / "cache", api))
    if not record:  # a run that ended before its first record write keeps only its plan file
        run_file(project, "s1").unlink()
    with pytest.raises(ValueError, match=match):
        search.run_search(project, "s1", plan([("Q1", "alpha"), ("Q2", "beta")]), client(tmp_path / "cache", api))
    assert api.calls == [query_url("alpha", "*")]


def test_a_changed_plan_for_a_stopped_run_without_its_plan_file_is_refused_before_any_request(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    with pytest.raises(http.SourceError, match="connection reset"):
        search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache", Api(answers_1(), fail=query_url("beta", "*"))))
    plan_file = run_file(project, "s1").parent / search.PLAN_FILE
    plan_file.unlink()
    stored = run_file(project, "s1").read_bytes()
    data = PLAN_1.model_dump(mode="json")
    data["queries"][0]["rationale"] = "Another reason."
    api = Api(answers_1())
    with pytest.raises(ValueError, match="changed plan"):
        search.run_search(project, "s1", schema.SearchPlan.model_validate(data), client(tmp_path / "fresh-cache", api))
    assert api.calls == []
    assert run_file(project, "s1").read_bytes() == stored
    assert not plan_file.exists()


@pytest.mark.parametrize("killed", [False, True], ids=["complete-repeat", "interrupted-resume"])
def test_a_run_whose_plan_file_is_missing_is_refused_before_anything_is_written(tmp_path: Path, *, killed: bool) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    cache = tmp_path / "cache" / "s1"
    if killed:
        with pytest.raises(Killed):
            search.run_search(project, "s1", HELD_PLAN, client(cache, Api(HELD_ANSWERS, kill=query_url("beta", "*"))))
    else:
        search.run_search(project, "s1", HELD_PLAN, client(cache, Api(HELD_ANSWERS)))
    assert run_record(project, "s1").status == ("running" if killed else "complete")
    folder = run_file(project, "s1").parent
    (folder / search.PLAN_FILE).unlink()
    files, kept, api = ledger_files(project), {path.name: path.read_bytes() for path in folder.iterdir()}, Api(HELD_ANSWERS)
    with pytest.raises(ValueError, match="has a record but no plan"):
        search.run_search(project, "s1", HELD_PLAN, client(cache, api))
    assert (api.calls, ledger_files(project), {path.name: path.read_bytes() for path in folder.iterdir()}) == ([], files, kept)


def test_changed_search_settings_for_an_existing_run_are_refused_before_any_request(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project", DEPTH_1)
    search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache" / "s1", Api(answers_1())))
    files = {path: path.read_bytes() for path in (project / "candidates").rglob("*.yaml")}
    store.write_record(project / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS | {"search": DEPTH_1 | {"depth": 2}}))
    api = Api(answers_1())
    with pytest.raises(ValueError, match="changed search settings need a new run id"):
        search.run_search(project, "s1", PLAN_1, client(tmp_path / "cache" / "s2", api))
    assert api.calls == []
    assert {path: path.read_bytes() for path in (project / "candidates").rglob("*.yaml")} == files


def test_the_client_refuses_a_parameter_outside_the_six(tmp_path: Path) -> None:
    api = Api({})
    with pytest.raises(ValueError, match="mailto"):
        client(tmp_path / "cache", api).get(HOST, "/works", {"search": "alpha", "mailto": "someone@example.org"})
    assert api.calls == []
