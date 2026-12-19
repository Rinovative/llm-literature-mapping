"""Tests of the D1 recall scoring over a chain of search runs: reference export, chain checks, matching, counts, pass rule, refusals and script.

Responsibilities:
  - Check `export_reference`: core tiers in `project.yaml` order, DOI normalised, works sorted by key, and one error
    naming every work without a tier
  - Check `score` on a three-run chain: found by OpenAlex id, by DOI only, the cumulative levels, the earliest level over
    several matching candidates, a candidate of a run outside the chain not counted, an unidentified miss and a
    title-only miss, tier order and per-tier and pooled numbers, the chain with its digests; the found works screening
    included under the current criteria; a one-run chain at level 0 with the pass rule at its boundary (9 of 10 passes,
    8 fails); and the chain's hits the ledger did not take (DOI collision, unusable), summed over its runs and each
    count above 0 named in one note of the verdict line, whose verdict stays as computed
  - Check the refusals: a chain with a broken digest link, a gap, a swap, a repeated run, a screening followed twice, a
    pinned include the ledger lacks, a parent that is no pinned include or a discovery of a chain run that the run does
    not reproduce, whose repeat the search refuses as well, and so a predecessor record restored to an older copy of the
    same run id, level and result digest; a reference whose works are not sorted by key or hold a DOI that is not
    normalised; a reference without a core work, when built and at `score` after its core tiers were emptied; `score`
    with a bad run id, a missing run record, a stopped run or a pending review apply
  - Check the script: `score` end to end (files written, verdict printed, existing files refused), an output inside the
    input project of either command, an export through a dangling link in a project folder that leads out of it, and a
    dangling link among the outputs refused before anything is written or staged

Design principles:
  - Each project is a small folder in a temporary directory; the search project's chain is run by the search itself
    (`sources_search.run_search`, `run_round`) on a fixture API, each round after a screening folder of the three files
    a round reads and an include decision written by `project_candidates.decide`, so every round pins real includes and
    parents and every record, discovery and result digest is the search's own; a refusal test then rewrites one pin and
    scores the chain that ends in that round, since a round after it pins the changed record by its bytes

This module does NOT:
  - Test the search's own contracts (test_sources_search) or the ledger's record rules (test_project_candidates)
"""

import contextlib
import hashlib
import json
import re
import runpy
import shutil
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import pytest
import yaml

from llm_literature_mapping import common
from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.sources import sources_http as http
from llm_literature_mapping.sources import sources_recall as recall
from llm_literature_mapping.sources import sources_search as search

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "recall_test.py"
TAXONOMY = ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "physics", "keywords")
WEIGHTS = {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1}
TIERS = [("V", False), ("K1", True), ("K2", True)]  # V first, so the core tiers keep their own order
CHAIN = ("r0", "r1", "r2")  # the query run and two rounds; run `r<n>` is level n
LAST = CHAIN[-1]
PARENTS = {1: 1000, 2: 2000}  # the parent of round `r<n>` by its OpenAlex id number, a hit of the run before it
HOST = "api.openalex.org"
SEARCH_SETTINGS: dict[str, Any] = {"schema_version": 2, "name": "search", "title": "S", "language": "de", "search_allowed": True}
SEARCH_SETTINGS |= {"edge_type_weights": WEIGHTS, "inclusion_criteria": ["The work trains a neural operator."]}
SEARCH_SETTINGS |= {"search": {"depth": 2, "pages_per_query": 1, "parents_per_level": 5, "references_per_parent": 50, "citation_pages_per_parent": 0}}
PLAN = schema.SearchPlan.model_validate({"queries": [{"question": "Q1", "query": "neural operators", "rationale": "Core term."}]})
QUERY_URL = http.request_url(HOST, "/works", {"search": "neural operators", "per_page": "100", "select": search.SELECT, "cursor": "*"})
REASON = schema.Reason(criterion=0, text="Fits.", quote="operator")


class Api:
    """Answer each URL with its page of works and fail one URL with a connection error; any other URL fails the test."""

    def __init__(self, pages: dict[str, list[dict[str, Any]]], fail: str | None = None) -> None:
        """Keep the pages by URL and the URL that fails."""
        self.pages = pages
        self.fail = fail

    def __call__(self, url: str) -> tuple[int, bytes]:
        """Answer the URL with its page."""
        if url == self.fail:
            msg = "connection reset"
            raise OSError(msg)
        return 200, json.dumps({"meta": {"next_cursor": None}, "results": self.pages[url]}).encode()


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the search takes the project lock on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


def make_reference(folder: Path, works: Sequence[tuple[str, str | None, str | None, str | None, str]]) -> Path:
    """Write a project with the tiers and works given as (key, tier, OpenAlex id, DOI, title)."""
    for name in ("taxonomy", "works", "resources"):
        (folder / name).mkdir(parents=True)
    tiers = [{"key": key, "label": key, "description": key, "core": core} for key, core in TIERS]
    settings: dict[str, Any] = {"schema_version": 2, "name": "ref", "title": "Ref", "language": "de", "search_allowed": False}
    settings |= {"edge_type_weights": WEIGHTS, "tiers": tiers}
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(settings))
    for name in TAXONOMY:
        (folder / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    for key, tier, openalex_id, doi, title in works:
        metadata = {"title": title, "citation_label": key, "openalex_id": openalex_id, "doi": doi, "year": 2020}
        record = {"key": key, "legacy_id": key, "metadata": metadata, "classification": {"core": False, "tier": tier}, "display": {"title": title}}
        store.write_record(folder / "works" / f"{key}.yaml", schema.Work.model_validate(record))
    return folder


def run_path(folder: Path, run: str) -> Path:
    return folder / candidates.FOLDER / candidates.RUNS / run / "run.yaml"


def criteria() -> str:
    return candidates.criteria_sha256(schema.ProjectSettings.model_validate(SEARCH_SETTINGS))


def answer(number: int, doi: str | None, title: str, refs: Sequence[int] = ()) -> dict[str, Any]:
    """Return an OpenAlex work object with the fields the search reads."""
    references = [f"https://openalex.org/W{ref}" for ref in refs]
    return {"id": f"https://openalex.org/W{number}", "doi": doi, "display_name": title, "referenced_works": references}


def works_url(numbers: Sequence[int], select: str) -> str:
    """Return the URL of a parent lookup (`search.PARENT_SELECT`) or a references batch (`search.SELECT`) of the ids."""
    ids = "|".join(f"W{number}" for number in numbers)
    return http.request_url(HOST, "/works", {"filter": f"openalex:{ids}", "per_page": "50", "select": select})


def client(folder: Path, run: str, api: Api) -> http.JsonClient:
    """Return the request client of a run of the project, its cache folder beside the project."""
    cache = folder.parent / f"{folder.name}-cache" / run
    cache.mkdir(parents=True, exist_ok=True)
    return http.JsonClient(cache, transport=api, sleep=lambda _: None)


def screening(folder: Path, name: str) -> Path:
    """Return the folder of a screening run of the project, beside the project."""
    return folder.parent / f"{folder.name}-screenings" / name


def screened(folder: Path, name: str, search_run: str) -> Path:
    """Write a screening run of the search run as its record is now, whose apply completed: the plan, journal and report a round reads."""
    path = screening(folder, name)
    path.mkdir(parents=True)
    report = "# Apply of review run\n"
    scope = {"criteria_sha256": criteria(), "search_run": search_run, "search_result_sha256": digest(folder, search_run)}
    plan = {"project": folder.name, "items": "screening", "screening": scope}
    report_sha256 = hashlib.sha256(report.encode()).hexdigest()
    journal = {"project": str(folder.resolve()), "run": name, "screening": True, "files": [], "report": {"sha256": report_sha256}}
    (path / "run.yaml").write_text(yaml.safe_dump(plan), encoding="utf-8")
    (path / "apply.journal.json").write_text(json.dumps(journal), encoding="utf-8")
    (path / "apply_report.md").write_text(report, encoding="utf-8")
    return path


def make_search(folder: Path, hits: Sequence[tuple[str, str | None, str, str]], chain: Sequence[str] = CHAIN, *, stop: bool = False) -> Path:
    """Run a search project's chain, then its other runs, through the search on a fixture API; hits are (id, DOI, title, run).

    `r0` is a query run; round `r<n>` follows a screening `rq<n>` that includes its parent (`PARENTS`) and finds its hits
    as that parent's references. Each run of the chain but the last also finds the next round's parent; every other run
    is a query run after the chain. With `stop`, the last round fails at its first request and is stopped.
    """
    for name in ("taxonomy", "works", "resources"):
        (folder / name).mkdir(parents=True)
    for name in TAXONOMY:
        (folder / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(SEARCH_SETTINGS))
    for level, run in enumerate(chain):
        found = [(int(key[1:]), doi, title) for key, doi, title, at in hits if at == run]
        found += [(PARENTS[level + 1], None, "Parent")] if level + 1 < len(chain) else []
        works = [answer(*item) for item in found]
        if not level:
            search.run_search(folder, run, PLAN, client(folder, run, Api({QUERY_URL: works})))
            continue
        parent, numbers, stopped = PARENTS[level], [number for number, *_ in found], stop and run == chain[-1]
        decision = schema.Decision(outcome="include", criteria_sha256=criteria(), reasons=[REASON], run=f"rq{level}", worker="w", checker="c")
        candidates.decide(folder, candidates.load(folder), f"W{parent}", decision)
        lookup = works_url([parent], search.PARENT_SELECT)
        api = Api({lookup: [answer(parent, None, "Parent", numbers)], works_url(numbers, search.SELECT): works}, fail=lookup if stopped else None)
        with pytest.raises(http.SourceError) if stopped else contextlib.nullcontext():
            search.run_round(folder, run, screened(folder, f"rq{level}", chain[level - 1]), client(folder, run, api))
    for run in dict.fromkeys(at for *_, at in hits if at not in chain):  # the runs outside the chain, after it
        works = [answer(int(key[1:]), doi, title) for key, doi, title, at in hits if at == run]
        search.run_search(folder, run, PLAN, client(folder, run, Api({QUERY_URL: works})))
    return folder


def digest(folder: Path, run: str) -> str | None:
    """Return the result digest of a run's record."""
    return schema.SearchRun.model_validate(store.read_yaml(run_path(folder, run))).result_sha256


def repin(folder: Path, run: str, **changes: Any) -> None:  # noqa: ANN401 - pin values of any type
    """Rewrite a round's record with changed pins; a changed predecessor comes with its result and record digests unless the changes name them."""
    record = schema.SearchRun.model_validate(store.read_yaml(run_path(folder, run)))
    assert record.snowball is not None
    if "predecessor" in changes:
        linked = {"predecessor_sha256": digest(folder, changes["predecessor"])}
        linked["predecessor_record_sha256"] = hashlib.sha256(run_path(folder, changes["predecessor"]).read_bytes()).hexdigest()
        changes = linked | changes
    store.write_record(run_path(folder, run), record.model_copy(update={"snowball": record.snowball.model_copy(update=changes)}))


def _dump(path: Path, record: recall.Reference) -> Path:
    store.write_record(path, record)
    return path


REFERENCE_WORKS = [
    ("2019a_V", "V", "W5", None, "Comparison work"),
    ("2020a_A", "K1", "W1", None, "Found at level two"),
    ("2020a_B", "K1", "W2", "https://doi.org/10.1/B", "Found by DOI"),
    ("2020a_C", "K1", "W3", "10.1/c", "Found twice"),
    ("2020a_D", "K1", "W4", None, "Deep  Operator Networks"),
    ("2020a_E", "K1", None, None, "Unidentified work"),
    ("2020a_F", "K2", "W6", None, "Found at level one"),
]
HITS = [
    ("W5", None, "Comparison work", "r0"),
    ("W1", None, "Found at level two", "r2"),
    ("W99", "10.1/b", "Found by DOI", "r0"),  # another id, the work's DOI
    ("W3", None, "Found twice", "r2"),
    ("W30", "10.1/c", "Found twice, published", "r1"),  # the DOI's candidate, a smaller level
    ("W4", None, "Deep Operator Networks", "x0"),  # a run outside the chain only
    ("W40", None, "deep operator  networks", "r1"),  # the title of 2020a_D, never counted
    ("W6", None, "Found at level one", "r1"),
]


def test_export_reference_orders_tiers_normalises_doi_and_sorts_by_key(tmp_path: Path) -> None:
    reference = recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS))
    assert reference.name == "ref"
    assert reference.core_tiers == ["K1", "K2"]
    assert [work.key for work in reference.works] == sorted(key for key, *_ in REFERENCE_WORKS)
    by_key = {work.key: work for work in reference.works}
    assert by_key["2020a_B"] == recall.ReferenceWork(key="2020a_B", tier="K1", doi="10.1/b", openalex_id="W2", title="Found by DOI", year=2020)
    assert by_key["2020a_E"].openalex_id is None
    assert by_key["2020a_E"].doi is None
    assert recall.Reference.model_validate(store.read_yaml(_dump(tmp_path / "reference.yaml", reference))) == reference


def test_export_reference_refuses_every_work_without_a_tier(tmp_path: Path) -> None:
    works = [("2020a_A", None, "W1", None, "A"), ("2020a_B", "K1", "W2", None, "B"), ("2020a_C", None, None, None, "C")]
    with pytest.raises(ValueError, match="without a tier") as raised:
        recall.export_reference(make_reference(tmp_path / "ref", works))
    assert "2020a_A" in str(raised.value)
    assert "2020a_C" in str(raised.value)
    assert "2020a_B" not in str(raised.value)


def test_score_matches_by_id_and_doi_at_the_earliest_level_of_the_chain(tmp_path: Path) -> None:
    reference = recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS))
    folder = make_search(tmp_path / "search", HITS)
    result = recall.score(folder, LAST, reference)
    assert [(link.run, link.level, link.result_sha256, link.screening) for link in result.chain] == [
        ("r0", 0, digest(folder, "r0"), None),
        ("r1", 1, digest(folder, "r1"), "rq1"),
        ("r2", 2, digest(folder, "r2"), "rq2"),
    ]
    assert (result.reference_project, result.depth) == ("ref", 2)
    assert list(result.tiers) == ["K1", "K2", "V"]
    # K1: B at level 0 (DOI only), C at level 1 (its DOI's candidate), A at level 2; D outside the chain (title only), E unidentified
    assert result.tiers["K1"] == recall.TierRecall(total=5, identified=4, found=[1, 2, 3], included=0)
    assert result.tiers["K2"] == recall.TierRecall(total=1, identified=1, found=[0, 1, 1], included=0)
    assert result.tiers["V"] == recall.TierRecall(total=1, identified=1, found=[1, 1, 1], included=0)
    assert result.core == recall.TierRecall(total=6, identified=5, found=[1, 3, 4], included=0)
    assert (result.required, result.passed) == (6, False)
    assert result.misses == [
        recall.Miss(key="2020a_D", tier="K1", cause="not_found", title_candidates=["W40"]),
        recall.Miss(key="2020a_E", tier="K1", cause="unidentified", title_candidates=[]),
    ]
    assert recall.score(folder, LAST, reference) == result
    assert recall.score(folder, "r1", reference).core.found == [1, 3]  # the chain up to r1: B, then C and F


def test_score_counts_the_found_works_screening_included_under_the_current_criteria(tmp_path: Path) -> None:
    reference = recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS))
    folder = make_search(tmp_path / "search", HITS)
    ledger = candidates.load(folder)
    current = criteria()
    for key, outcome, digest in [("W99", "include", current), ("W30", "exclude", current), ("W6", "include", "d" * 64), ("W40", "include", current)]:
        decision = schema.Decision(outcome=outcome, criteria_sha256=digest, reasons=[REASON], run="rq1", worker="w", checker="c")
        ledger = candidates.decide(folder, ledger, key, decision)  # B included, C excluded, F under old criteria, W40 a title match only
    result = recall.score(folder, LAST, reference)
    assert [(result.tiers[tier].found[-1], result.tiers[tier].included) for tier in ("K1", "K2")] == [(3, 1), (1, 0)]
    assert (result.core.found[-1], result.core.included) == (4, 1)
    assert "| Kern (gepoolt) | 6 | 5 | 1 | 3 | 4 | 1 |" in recall.render_markdown(result)


@pytest.mark.parametrize(("found", "passed"), [(9, True), (8, False)])
def test_a_query_run_alone_scores_at_level_0_and_passes_at_nine_tenths(tmp_path: Path, *, found: int, passed: bool) -> None:
    works = [recall.ReferenceWork(key=f"2020a_W{n:02d}", tier="K1", doi=None, openalex_id=f"W{n}", title=f"T{n}", year=None) for n in range(1, 11)]
    reference = recall.Reference(name="ref", core_tiers=["K1"], works=works)
    folder = make_search(tmp_path / "search", [(f"W{n}", None, f"T{n}", "r0") for n in range(1, found + 1)], chain=["r0"])
    result = recall.score(folder, "r0", reference)
    assert ([link.run for link in result.chain], result.depth, result.core.found) == (["r0"], 0, [found])
    assert (result.required, result.passed) == (9, passed)


@pytest.mark.parametrize(
    ("run", "changes", "match"),
    [
        ("r2", {"predecessor_sha256": "9" * 64}, "run r2 pins predecessor run r1 by its record and result digest"),
        ("r2", {"predecessor": "r0"}, "r2 pins predecessor run r0 by its record and result digest, which no record of that run holds at level 1"),
        ("r1", {"predecessor": "r2"}, "r1 pins predecessor run r2 by its record and result digest, which no record of that run holds at level 0"),
        ("r2", {"screening": "rq1"}, "follows screening run rq1 twice"),
        ("r1", {"includes": {"W1": "d" * 64}}, "round r1: its screening evidence does not hold for W1"),
        ("r1", {"parents": ["W1"]}, "round r1: its screening evidence does not hold for parent W1"),
    ],
    ids=["broken-digest", "gap", "repeat", "screening-twice", "include-not-in-ledger", "parent-no-include"],
)
def test_score_refuses_a_chain_it_cannot_verify(tmp_path: Path, run: str, changes: dict[str, Any], match: str) -> None:
    reference = recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS))
    folder = make_search(tmp_path / "search", HITS)
    repin(folder, run, **changes)  # a round after it would refuse the changed record by its bytes, so the chain ends there
    with pytest.raises(ValueError, match=re.escape(match)):
        recall.score(folder, run, reference)


def test_a_discovery_of_a_chain_run_it_does_not_reproduce_refuses_the_runs_repeat_and_the_score(tmp_path: Path) -> None:
    reference = recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS))
    folder = make_search(tmp_path / "search", HITS)
    planted = schema.Discovery(run="r1", route="reference", parent=f"W{PARENTS[1]}", level=1)  # as if r1's parent had referenced W77
    candidates.record(folder, candidates.load(folder), schema.Candidate(id="W77", title="Planted", discoveries=[planted]), {})
    stored = run_path(folder, "r1").read_bytes()
    with pytest.raises(ValueError, match="run r1 does not reproduce the ledger's discoveries of the run on W77;"):
        search.run_round(folder, "r1", screening(folder, "rq1"), client(folder, "r1", Api({})))
    assert run_path(folder, "r1").read_bytes() == stored
    with pytest.raises(ValueError, match="run r1: the ledger's discoveries of the run do not give its result digest"):
        recall.score(folder, LAST, reference)


def test_score_refuses_swapped_rounds(tmp_path: Path) -> None:
    reference = recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS))
    folder = make_search(tmp_path / "search", HITS)
    repin(folder, "r2", predecessor="r0")  # r0 <- r2 <- r1: r2 is level 2 where level 0 is due
    repin(folder, "r1", predecessor="r2")
    with pytest.raises(ValueError, match="r1 pins predecessor run r2 by its record and result digest, which no record of that run holds at level 0"):
        recall.score(folder, "r1", reference)


def test_a_predecessor_record_restored_to_an_older_copy_of_its_id_level_and_digest_refuses_the_repeat_and_the_score(tmp_path: Path) -> None:
    folder = make_search(tmp_path / "search", [("W8", None, "Eight", "r0"), ("W9", None, "Nine", "r0")], chain=["r0"])

    def decide(key: str, outcome: Literal["include", "exclude"], screening_run: str) -> None:
        decision = schema.Decision(outcome=outcome, criteria_sha256=criteria(), reasons=[REASON], run=screening_run, worker="w", checker="c")
        candidates.decide(folder, candidates.load(folder), key, decision)

    decide("W8", "exclude", "rq1")
    decide("W9", "exclude", "rq1")
    search.run_round(folder, "r1", screened(folder, "rq1", "r0"), client(folder, "r1", Api({})))  # no include, so no parent: the chain ends
    older = run_path(folder, "r1").read_bytes()
    shutil.rmtree(run_path(folder, "r1").parent)  # no discovery names round r1, so its id starts afresh
    decide("W9", "include", "rq2")
    lookup = {works_url([9], search.PARENT_SELECT): [answer(9, None, "Nine")]}  # W9 references nothing: again no discovery
    search.run_round(folder, "r1", screened(folder, "rq2", "r0"), client(folder, "r1", Api(lookup)))
    decide("W8", "include", "rq3")
    pages = {works_url([8], search.PARENT_SELECT): [answer(8, None, "Eight", [1])], works_url([1], search.SELECT): [answer(1, None, "Found")]}
    search.run_round(folder, "r2", screened(folder, "rq3", "r1"), client(folder, "r2", Api(pages)))
    run_path(folder, "r1").write_bytes(older)  # round r1 again at level 1 with the empty result's digest, but without parent
    match = "run r2 pins predecessor run r1 by its record and result digest"
    with pytest.raises(ValueError, match=match):
        search.run_round(folder, "r2", screening(folder, "rq3"), client(folder, "r2", Api({})))
    work = recall.ReferenceWork(key="2020a_A", tier="K1", doi=None, openalex_id="W1", title="Found", year=None)
    with pytest.raises(ValueError, match=match):
        recall.score(folder, "r2", recall.Reference(name="ref", core_tiers=["K1"], works=[work]))


def test_score_refuses_a_pending_review_apply(tmp_path: Path) -> None:
    reference = recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS))
    folder = make_search(tmp_path / "search", HITS)
    (folder / f"{common.locks.PENDING}rq9").write_text("{}\n", encoding="utf-8")  # an apply killed after its crash marker
    with pytest.raises(common.locks.LockError, match=r"\.review\.pending\.rq9.*recover"):
        recall.score(folder, LAST, reference)


def test_score_counts_the_hits_the_ledger_did_not_take(tmp_path: Path) -> None:
    reference = recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS))
    conflicts = [("W97", "10.1/b", "Conflict", "r0"), ("W96", "10.1/c", "Conflict", "r1")]  # the DOIs of W99 and W30, recorded before
    untitled = [("W95", None, " ", "r2")]  # no title: unusable
    plain = recall.score(make_search(tmp_path / "plain", HITS), LAST, reference)
    lost = recall.score(make_search(tmp_path / "lost", [*HITS, *conflicts, *untitled]), LAST, reference)
    unusable = recall.score(make_search(tmp_path / "unusable", [*HITS, *untitled, ("W94", None, " ", "r0")]), LAST, reference)
    assert [(result.conflicts, result.unusable) for result in (plain, lost, unusable)] == [(0, 0), (2, 1), (0, 2)]  # summed over the runs
    assert lost.model_copy(update={"conflicts": 0, "unusable": 0, "chain": plain.chain}) == plain  # the verdict stays as computed
    assert "DOI" not in recall.verdict(plain)
    assert "unbrauchbar" not in recall.verdict(plain)
    line = recall.verdict(lost)
    assert line.startswith(recall.verdict(plain))
    assert "2 wegen DOI-Kollision" in line
    assert "1 unbrauchbar" in line
    assert line in recall.render_markdown(lost)
    only = recall.verdict(unusable)
    assert only.startswith(recall.verdict(plain))
    assert "2 unbrauchbar" in only
    assert "DOI" not in only


@pytest.mark.parametrize(
    ("keys", "doi", "message"),
    [(("2020a_B", "2020a_A"), None, "sorted by key, each key once"), (("2020a_A", "2020a_B"), "10.1/B", "not normalised")],
)
def test_a_reference_out_of_order_or_with_a_raw_doi_is_refused(keys: tuple[str, str], doi: str | None, message: str) -> None:
    works = [recall.ReferenceWork(key=key, tier="K1", doi=doi, openalex_id=None, title=key, year=None) for key in keys]
    with pytest.raises(ValueError, match=message):
        recall.Reference(name="ref", core_tiers=["K1"], works=works)


def test_a_reference_without_a_core_work_is_refused(tmp_path: Path) -> None:
    work = recall.ReferenceWork(key="2020a_A", tier="V", doi=None, openalex_id="W1", title="A", year=None)
    with pytest.raises(ValueError, match="no work of a core tier"):
        recall.Reference(name="ref", core_tiers=["K1"], works=[work])
    emptied = recall.Reference(name="ref", core_tiers=["V"], works=[work])
    emptied.core_tiers.clear()  # a frozen model refuses a new value, not a change of the list it holds
    folder = make_search(tmp_path / "search", [("W1", None, "A", "r0")])
    with pytest.raises(ValueError, match="no work of a core tier"):
        recall.score(folder, LAST, emptied)


def test_score_refuses_a_bad_run_id_a_missing_record_and_a_stopped_run(tmp_path: Path) -> None:
    work = recall.ReferenceWork(key="2020a_A", tier="K1", doi=None, openalex_id="W1", title="A", year=None)
    reference = recall.Reference(name="ref", core_tiers=["K1"], works=[work])
    stopped = make_search(tmp_path / "stopped", [("W1", None, "T", "r0")], stop=True)
    with pytest.raises(ValueError, match="does not match"):
        recall.score(stopped, "Bad_Run", reference)
    with pytest.raises(ValueError, match="no run record"):
        recall.score(stopped, "r9", reference)
    with pytest.raises(ValueError, match="r2 is stopped"):
        recall.score(stopped, LAST, reference)


def test_script_score_writes_the_report_and_refuses_existing_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    reference = _dump(tmp_path / "reference.yaml", recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS)))
    folder = make_search(tmp_path / "search", HITS)
    out = tmp_path / "out" / "recall"
    argv = ["recall_test.py", "score", "--project", str(folder), "--run", LAST, "--reference", str(reference), "--out", str(out)]
    monkeypatch.setattr(sys, "argv", argv)
    runpy.run_path(str(SCRIPT), run_name="__main__")
    (line,) = capsys.readouterr().out.splitlines()
    assert "nicht bestanden" in line
    assert "4 von 6" in line
    assert recall.Recall.model_validate(store.read_yaml(out / "recall.yaml")) == recall.score(folder, LAST, recall.export_reference(tmp_path / "ref"))
    assert "2020a_D (K1): nicht gefunden; gleicher Titel: W40" in (out / "recall.md").read_text(encoding="utf-8")
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert raised.value.code == 1
    assert "output files exist" in capsys.readouterr().err


def test_script_score_refuses_a_dangling_link_among_the_outputs_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    reference = _dump(tmp_path / "reference.yaml", recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS)))
    folder = make_search(tmp_path / "search", HITS)
    out = tmp_path / "out"
    out.mkdir()
    (out / "recall.md").symlink_to(tmp_path / "missing")
    argv = ["recall_test.py", "score", "--project", str(folder), "--run", LAST, "--reference", str(reference), "--out", str(out)]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert raised.value.code == 1
    assert "output files exist" in capsys.readouterr().err
    assert sorted(path.name for path in out.iterdir()) == ["recall.md"]


@pytest.mark.parametrize("case", ["export", "export-dangling", "score", "score-other"])
def test_script_refuses_an_output_inside_a_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *, case: str
) -> None:
    ref = make_reference(tmp_path / "ref", REFERENCE_WORKS)
    reference = _dump(tmp_path / "reference.yaml", recall.export_reference(ref))
    folder = make_search(tmp_path / "search", HITS)
    (tmp_path / "link").symlink_to(ref)  # the export's output reaches the reference project through it, seen once resolved
    (ref / "outputs").mkdir()
    (ref / "outputs" / "reference.yaml").symlink_to(tmp_path / "outside.yaml")  # dangling, out of the project: its folder is inside
    arguments = {
        "export": ["export", "--project", str(ref), "--out", str(tmp_path / "link" / "reference.yaml")],
        "export-dangling": ["export", "--project", str(ref), "--out", str(ref / "outputs" / "reference.yaml")],
        "score": ["score", "--project", str(folder), "--run", LAST, "--reference", str(reference), "--out", str(folder)],
        # an output folder inside another project than the one scored: no writer holds that project's lock
        "score-other": ["score", "--project", str(folder), "--run", LAST, "--reference", str(reference), "--out", str(ref / "recall")],
    }
    before, staged, named = sorted(tmp_path.rglob("*")), [], tempfile.NamedTemporaryFile

    def staging(*args: Any, **options: Any) -> Any:  # noqa: ANN401 - the arguments and file object of `NamedTemporaryFile`
        staged.append(options.get("dir"))
        return named(*args, **options)

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", staging)
    monkeypatch.setattr(sys, "argv", ["recall_test.py", *arguments[case]])
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert raised.value.code == 1
    assert "inside the project" in capsys.readouterr().err
    assert (sorted(tmp_path.rglob("*")), staged) == (before, [])  # nothing staged, so a kill could strand nothing in a project
