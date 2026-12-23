"""Tests of the candidate ranking: the three signals and their order, the counts, the report and the command `candidates`.

Responsibilities:
  - Check the signals: a work of the first tier counts double, every core work once without tiers, a work that is not
    core or excluded nothing, a parent or query of several runs once, a work linked in both directions once in the sum
  - Check the order on a known ledger, equal values sharing their mean rank and equal scores ordered by id
  - Check that held and excluded candidates are counted and absent, also from the ranks of the others
  - Check the text signal: from ten held and ten excluded candidates on, not before, a candidate in the words of the held
    ones passes one in the words of the excluded ones with the same links and queries; equal texts share their score
  - Check the report (its limit, the cut abstract, the sentence without links) and that the command prints the counts and
    the candidates most key works cite, replaces its one report and refuses a limit below 1 and a held lock

Design principles:
  - Invented works and candidates in memory; only the command's tests write a project folder

This module does NOT:
  - Test the search that fills the ledger (test_sources_search)
"""

import dataclasses
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from literature_evidence_map import cli, common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.sources import sources_rank as rank
from literature_evidence_map.sources import sources_rank_text as rank_text

TAXONOMY = ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "aspects", "keywords")
FIRST, SECOND, THIRD, SIDE = "W901", "W902", "W903", "W904"  # OpenAlex ids of the works: tiers one, two and two, and no core work
WORKS = {FIRST: ("one", True), SECOND: ("two", True), THIRD: ("two", True), SIDE: ("side", False)}
EXCLUSION = "Out of scope."


def make_project(folder: Path, *, tiers: bool = True, excluded: Sequence[str] = ()) -> store.Project:
    """Write a project with the four works and return it loaded; `excluded` names works by OpenAlex id."""
    for name in ("taxonomy", "works", "resources"):
        (folder / "records" / name).mkdir(parents=True)
    settings: dict[str, Any] = {
        "schema_version": 3,
        "name": "demo",
        "title": "Demo",
        "language": "en",
        "search_allowed": False,
        "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
        "tiers": [{"key": key, "label": key, "description": key, "core": key != "side"} for key in ("one", "two", "side")] if tiers else [],
    }
    store.write_record(folder / "records" / "project.yaml", schema.ProjectSettings.model_validate(settings))
    store.write_record(folder / "records" / "exclusions.yaml", [schema.Exclusion(id=f"2020_{name}", reason=EXCLUSION) for name in excluded])
    for name in TAXONOMY:
        (folder / "records" / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    for name, (tier, core) in WORKS.items():
        key = f"2020_{name}"
        metadata = {"title": key, "citation_label": key, "openalex_id": name}
        classification = {"core": core, "tier": tier if tiers else None}
        record = {"key": key, "legacy_id": key, "metadata": metadata, "classification": classification, "display": {"title": key}}
        store.write_record(folder / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(record))
    return store.load_project(folder)


def found(number: int, queries: Sequence[str] = (), cited_by: Sequence[str] = (), cites: Sequence[str] = (), **fields: Any) -> schema.Candidate:  # noqa: ANN401 - candidate field values of any type
    """Return a candidate with its queries, the works that cite it and those it cites, each found in two runs."""
    ways = [{"route": "query", "query": query} for query in queries]
    ways += [{"route": "reference", "parent": parent} for parent in cited_by] + [{"route": "citation", "parent": parent} for parent in cites]
    discoveries = [{"run": run, **way} for run in ("s1", "s2") for way in ways]
    return schema.Candidate.model_validate({"id": f"W{number}", "title": f"Candidate {number}", "discoveries": discoveries} | fields)


def ledger(*items: schema.Candidate) -> candidates.Ledger:
    return candidates.Ledger({item.id: item for item in items})


def order(ranking: rank.Ranking) -> list[str]:
    return [item.candidate.id for item in ranking.ranked]


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the project lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


@pytest.mark.parametrize(
    ("tiers", "excluded", "links"),
    [(True, (), [2, 1, 0, 4]), (False, (), [1, 1, 0, 3]), (True, (FIRST,), [0, 1, 0, 2])],  # with tiers, without, the first tier's work excluded
)
def test_links_weigh_the_first_tier_double_and_count_each_core_work_once(
    tmp_path: Path, *, tiers: bool, excluded: Sequence[str], links: list[int]
) -> None:
    project = make_project(tmp_path / "project", tiers=tiers, excluded=excluded)
    items = [
        found(1, cited_by=[FIRST]),
        found(2, cites=[SECOND]),
        found(3, ["alpha"], cited_by=[SIDE, "W999"]),  # a work that is not core, a parent that is no work
        found(4, ["alpha", "beta"], cited_by=[FIRST, SECOND], cites=[SECOND, THIRD]),
    ]
    by_id = {item.candidate.id: item for item in rank.rank(project, ledger(*items)).ranked}
    assert [by_id[f"W{number}"].links for number in range(1, 5)] == links
    assert (by_id["W3"].queries, by_id["W4"].queries) == (1, 2)  # a query of two runs is one query
    if not excluded:
        assert (by_id["W4"].cited_by, by_id["W4"].cites) == (2, 2)


def test_the_order_adds_the_reciprocal_ranks_with_shared_mean_ranks_then_the_links_then_the_id(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project")
    items = [
        found(5, ["alpha"]),  # links rank 5, queries rank 4
        found(6, ["alpha", "beta", "gamma"]),  # links rank 5, queries rank 1
        found(7, ["alpha"], cited_by=[FIRST, SECOND]),  # links rank 1, queries rank 4
        found(8, ["alpha", "beta"], cited_by=[FIRST]),  # links rank 2, queries rank 2
        found(9, ["alpha"], cites=[SECOND]),  # links rank 3, queries rank 4
        found(10, ["alpha"]),  # as W5: equal score, "W10" before "W5"
    ]
    ranking = rank.rank(project, ledger(*items))
    # ranks (links, queries): W8 (2, 2), W7 (1, 4.5), W6 (5, 1), W9 (3, 4.5), W10 and W5 (5, 4.5)
    assert order(ranking) == ["W8", "W7", "W6", "W9", "W10", "W5"]
    assert ranking.linked
    even = [found(1, ["alpha", "beta"]), found(2, ["alpha"], cited_by=[SECOND])]  # links and queries ranks 2 and 1, then 1 and 2
    assert order(rank.rank(project, ledger(*even))) == ["W2", "W1"]


def test_held_and_excluded_candidates_are_counted_and_take_no_rank(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project")
    left = [found(1, ["alpha"], cited_by=[FIRST]), found(2, ["alpha", "beta", "gamma"])]
    held = found(int(FIRST[1:]), ["alpha", "beta"])  # the work itself, and excluded too: counted once
    excluding = dataclasses.replace(project, exclusions=tuple(schema.Exclusion(id=name, reason=EXCLUSION) for name in ("W3", "W4", FIRST)))
    ranking = rank.rank(excluding, ledger(*left, held, found(3, ["alpha", "beta"]), found(4, ["alpha", "beta"])))
    assert ranking.counts() == {"candidates": 5, "held by a work": 1, "excluded": 2, "left": 2}
    assert order(ranking) == ["W1", "W2"]  # the three others stand between them by queries and would turn them round
    assert ranking.ranked == rank.rank(project, ledger(*left)).ranked


@pytest.mark.parametrize("judged", [9, 10])
def test_from_ten_judged_candidates_on_each_side_the_texts_count_too(tmp_path: Path, judged: int) -> None:
    project = make_project(tmp_path / "project")
    side = project.works[f"2020_{SIDE}"]
    fitting, other = "Radar echoes show rain over the coast", "Steel beams carry loads in tall buildings"
    works, items, exclusions = dict(project.works), [], []
    for number in range(judged):
        name = f"W{100 + number}"
        works[f"2020_{name}"] = side.model_copy(update={"key": f"2020_{name}", "metadata": side.metadata.model_copy(update={"openalex_id": name})})
        items += [found(100 + number, ["alpha"], abstract=f"{fitting} {number}"), found(200 + number, ["alpha"], abstract=f"{other} {number}")]
        exclusions.append(schema.Exclusion(id=f"W{200 + number}", reason=EXCLUSION))
    items += [found(1, ["alpha"], abstract=other), found(2, ["alpha"], abstract=fitting), found(3, ["alpha", "beta"], abstract=other)]
    ranking = rank.rank(dataclasses.replace(project, works=works, exclusions=tuple(exclusions)), ledger(*items))
    assert (order(ranking), ranking.learned) == ((["W2", "W3", "W1"], True) if judged == 10 else (["W3", "W1", "W2"], False))
    assert (rank.NO_TEXT in rank.render_report(ranking, 10)) != ranking.learned


def test_a_word_of_the_accepted_side_never_turns_against_it() -> None:  # a step too long for the bias made it do so
    texts = [*["beta gamma"] * 19, "", "beta gamma", "delta"]
    scores = rank_text.closeness(texts, range(10), range(10, 20))
    assert scores[20] > scores[21] == 0.0


def test_equal_texts_share_their_score_and_words_of_neither_side_say_nothing() -> None:
    texts = ["rain on the coast", "steel beams bend", "rain on the coast", "", "coast rain", "beams bend"]
    scores = rank_text.closeness(texts, [0], [1])
    assert scores[0] == scores[2] > scores[4] > scores[3] == 0.0 > scores[1] == scores[5]  # «steel» stands in one text only


def test_without_a_snowball_the_queries_alone_decide_and_the_report_says_so(tmp_path: Path) -> None:
    project = make_project(tmp_path / "project")
    ranking = rank.rank(project, ledger(found(1, ["alpha"]), found(2, ["alpha", "beta"])))
    assert (order(ranking), ranking.linked) == (["W2", "W1"], False)
    assert rank.NO_LINKS in rank.render_report(ranking, 10)
    assert "None." in rank.render_report(rank.rank(project, ledger()), 10)


def test_the_command_writes_the_first_candidates_and_prints_the_counts_and_the_most_cited(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "project"
    make_project(folder)
    state = candidates.load(folder, ())
    for item in (
        found(1, cited_by=[FIRST, SECOND], year=2019, type="article", abstract="Mass \n" + "x" * 600),
        found(2, cited_by=[SECOND]),
        found(3, ["alpha"], cites=[THIRD]),
    ):
        _, state = candidates.record(folder, state, item.model_copy(update={"discoveries": item.discoveries[:1]}))
        for discovery in item.discoveries[1:]:
            _, state = candidates.record(folder, state, item.model_copy(update={"discoveries": [discovery]}))
    before = {path for path in folder.rglob("*") if path.is_file()}
    assert cli.main(["candidates", "--project", str(folder), "--top", "1"]) == 0
    out = capsys.readouterr().out.splitlines()
    path = folder / "records" / "reports" / "candidates.md"
    assert out == [
        *("candidates: 3", "held by a work: 0", "excluded: 0", "left: 3"),
        *("cited by 2 key works\tW1\tCandidate 1", "cited by 1 key works\tW2\tCandidate 2"),
        f"report: {path}",
    ]
    assert {item for item in folder.rglob("*") if item.is_file()} - before == {path, folder / common.paths.LOCK}
    text = path.read_text(encoding="utf-8")
    assert "1. W1 «Candidate 1» (2019, article): cited by 2 key works, cites 0, found by 0 queries\n   Mass " + "x" * 495 + " …\n" in text
    assert "W2" not in text
    assert cli.main(["candidates", "--project", str(folder)]) == 0  # replaced, now with every candidate
    assert "3. " in path.read_text(encoding="utf-8")


def test_the_command_refuses_a_limit_below_one_and_a_held_lock_and_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "project"
    make_project(folder)
    with pytest.raises(SystemExit) as refused:
        cli.main(["candidates", "--project", str(folder), "--top", "0"])
    with common.locks.hold(folder / common.paths.LOCK, "test"), pytest.raises(SystemExit) as held:
        cli.main(["candidates", "--project", str(folder)])
    assert (refused.value.code, held.value.code) == (1, 1)
    assert "is held" in capsys.readouterr().err
    assert not (folder / "records" / "reports").exists()
