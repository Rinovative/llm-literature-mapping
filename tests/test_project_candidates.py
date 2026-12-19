"""Tests of the candidate ledger: search settings, discovery routes, recording, loading, decisions and exclusions.

Responsibilities:
  - Check that settings without `search` load with its defaults, a bound refuses, and a folder without `candidates/` is
    an empty ledger
  - Check one valid discovery per route and the refusal of a field another route uses
  - Check every outcome of `record`: new, seen with a new discovery (other fields as first recorded), seen again without
    a write, a known work by OpenAlex id and by DOI (also a work DOI in another spelling), and a DOI conflict; a seen hit
    fills a DOI the candidate lacks (with or without a new discovery), once, and the filled DOI refuses another candidate
  - Check that one load error names a stray file, a file name that is not the id, a DOI two files share (by both file
    names, also beside a wrong file name) and an exclusion of no candidate, checks the valid exclusion rows beside an
    invalid one, and refuses an exclusion file that is no list with one violation
  - Check that `load_files` reads the named files alone (no ledger-wide rule, no other file) and lists the violations of
    an invalid, a misnamed and a missing one, and refuses an id that is no OpenAlex id (`../W1` beside a valid `W1.yaml`
    above the ledger) before a file is touched
  - Check that the first write creates `candidates/` with an empty `exclusions.yaml` and leaves no staging folder or
    slot, that a ledger whose exclusions file is missing, a symbolic link, a folder or malformed is refused (naming its
    restoration), that a `candidates/` that is a symbolic link, dangling or to a whole ledger, is refused and never
    read as an unused ledger, as is an unused ledger beside a `works/` that is one, and that a SIGKILL right before or
    after the rename of the first creation leaves no ledger or a whole empty one and no other entry in the project, on
    which the next write goes on
  - Check the decisions, criteria digest and exclusions, and that every writer returns the ledger `load` reads after it
    (the given one when it writes nothing) without reading a ledger file; that `appended` composes exactly what
    `decide` writes without touching a file

Design principles:
  - Candidates, works and settings are small dictionaries validated by the schema; the ledger lives in a temporary folder

This module does NOT:
  - Test the YAML reader, the dump or the atomic write (test_project_store owns them)
"""

import signal
import subprocess
import sys
from pathlib import Path
from typing import Any, NoReturn

import pytest
from pydantic import ValidationError

from llm_literature_mapping.project import project_candidates as candidates
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

SETTINGS: dict[str, Any] = {
    "schema_version": 2,
    "name": "demo",
    "title": "Demo project",
    "language": "en",
    "search_allowed": True,
    "inclusion_criteria": ["Neural operators", "Conserved quantities"],
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
QUERY = {"run": "s1", "route": "query", "question": "T1", "query": "neural operator mass", "level": 0, "rank": 3}
REFERENCE = {"run": "s1", "route": "reference", "parent": "W9", "level": 1}
CITATION = {"run": "s2", "route": "citation", "parent": "W9", "level": 2}
SEED = {"run": "s1", "route": "seed", "level": 0}
LOCATION = {"pdf_url": "https://example.org/a.pdf", "landing_url": None, "is_oa": True, "version": "publishedVersion", "license": "cc-by"}
ROLES = {"run": "r1", "worker": "w", "checker": "c"}


def candidate(candidate_id: str, doi: str | None, discovery: dict[str, Any] = QUERY, abstract: str = "We conserve mass.") -> schema.Candidate:
    return schema.Candidate.model_validate(
        {
            "id": candidate_id,
            "doi": doi,
            "title": "A neural operator",
            "authors": ["Ada Lovelace"],
            "year": 2021,
            "type": "article",
            "abstract": abstract,
            "locations": [LOCATION],
            "discoveries": [discovery],
        },
    )


def decision(outcome: str, criteria: str) -> schema.Decision:
    reason = {"criterion": 0, "text": "Uses a neural operator.", "quote": "We conserve mass."}
    return schema.Decision.model_validate({"outcome": outcome, "criteria_sha256": criteria, "reasons": [reason], **ROLES})


def works(doi: str, openalex_id: str) -> dict[str, schema.Work]:
    metadata = {"title": "Alpha", "citation_label": "Alpha (2020)", "doi": doi, "openalex_id": openalex_id}
    work = {"key": "2020_Alpha_Network", "legacy_id": "A", "metadata": metadata, "classification": {"core": True}, "display": {"title": "Alpha"}}
    return {"2020_Alpha_Network": schema.Work.model_validate(work)}


def violations(project: Path) -> list[str]:
    with pytest.raises(ValueError, match="Invalid candidate ledger") as caught:
        candidates.load(project)
    return str(caught.value).splitlines()[1:]


def loaded(ledger: candidates.Ledger, project: Path) -> bool:
    again = candidates.load(project)
    return ledger == again and list(ledger.candidates) == list(again.candidates)


WORKS = works("10.1000/alpha", "W100")


def test_settings_without_search_and_a_folder_without_candidates_load_unchanged(tmp_path: Path) -> None:
    settings = schema.ProjectSettings.model_validate(SETTINGS)
    assert settings.search == schema.SearchSettings()
    assert (settings.search.depth, settings.search.pages_per_query, settings.search.parents_per_level) == (1, 2, 40)
    assert candidates.load(tmp_path) == candidates.Ledger({}, ())
    with pytest.raises(ValidationError, match="pages_per_query"):
        schema.ProjectSettings.model_validate(SETTINGS | {"search": {"pages_per_query": 11}})


@pytest.mark.parametrize("discovery", [QUERY, REFERENCE, CITATION, SEED])
def test_a_discovery_of_each_route_validates(discovery: dict[str, Any]) -> None:
    assert schema.Discovery.model_validate(discovery).route == discovery["route"]


def test_a_discovery_refuses_a_field_of_another_route() -> None:
    with pytest.raises(ValidationError, match="route seed does not use parent"):
        schema.Discovery.model_validate(SEED | {"parent": "W9"})


def test_record_writes_new_appends_seen_and_skips_known_works_and_conflicts(tmp_path: Path) -> None:
    path = tmp_path / "candidates" / "W1.yaml"
    outcome, ledger = candidates.record(tmp_path, candidates.load(tmp_path), candidate("W1", "10.1/a"), WORKS)
    assert outcome == "new"
    assert loaded(ledger, tmp_path)
    outcome, ledger = candidates.record(tmp_path, ledger, candidate("W1", "10.1/a", CITATION, abstract="Another abstract."), WORKS)
    assert outcome == "seen"
    assert loaded(ledger, tmp_path)
    recorded = ledger.candidates["W1"]
    assert recorded.abstract == "We conserve mass."
    assert recorded.discoveries == [schema.Discovery.model_validate(QUERY), schema.Discovery.model_validate(CITATION)]
    before = (path.read_bytes(), path.stat().st_ino)
    unchanged = [
        (candidate("W1", "10.1/a", CITATION), "seen"),
        (candidate("W100", None), "known_work"),
        (candidate("W2", "10.1000/alpha"), "known_work"),
        (candidate("W3", "10.1/a"), "conflict"),
    ]
    for found, expected in unchanged:
        outcome, after = candidates.record(tmp_path, ledger, found, WORKS)
        assert outcome == expected
        assert after is ledger
    assert (path.read_bytes(), path.stat().st_ino) == before
    assert loaded(ledger, tmp_path)
    assert list(candidates.load(tmp_path).candidates) == ["W1"]


def test_record_finds_a_known_work_by_another_spelling_of_its_doi(tmp_path: Path) -> None:
    ledger = candidates.load(tmp_path)
    outcome, after = candidates.record(tmp_path, ledger, candidate("W5", "10.1000/alpha"), works("https://doi.org/10.1000/ALPHA", "W200"))
    assert outcome == "known_work"
    assert after is ledger
    assert not (tmp_path / "candidates").exists()


@pytest.mark.parametrize(("discovery", "discoveries"), [(CITATION, [QUERY, CITATION]), (QUERY, [QUERY])], ids=["new-discovery", "same-discovery"])
def test_record_fills_a_missing_doi_and_refuses_it_to_another_candidate(
    tmp_path: Path, discovery: dict[str, Any], discoveries: list[dict[str, Any]]
) -> None:
    path = tmp_path / "candidates" / "W1.yaml"
    _, ledger = candidates.record(tmp_path, candidates.load(tmp_path), candidate("W1", None), WORKS)
    found = candidate("W1", "10.1000/a", discovery, abstract="Another abstract.")
    outcome, ledger = candidates.record(tmp_path, ledger, found, WORKS)
    assert outcome == "seen"
    assert loaded(ledger, tmp_path)
    recorded = ledger.candidates["W1"]
    assert (recorded.doi, recorded.abstract) == ("10.1000/a", "We conserve mass.")
    assert recorded.discoveries == [schema.Discovery.model_validate(item) for item in discoveries]
    before = (path.read_bytes(), path.stat().st_ino)
    for hit, expected in ((found, "seen"), (candidate("W2", "10.1000/a"), "conflict")):
        outcome, after = candidates.record(tmp_path, ledger, hit, WORKS)
        assert outcome == expected
        assert after is ledger
    assert (path.read_bytes(), path.stat().st_ino) == before
    assert list(candidates.load(tmp_path).candidates) == ["W1"]


def test_load_names_every_violation_in_one_error(tmp_path: Path) -> None:
    folder = tmp_path / "candidates"
    folder.mkdir()
    (folder / "runs").mkdir()
    store.write_record(folder / "W1.yaml", candidate("W1", "10.1/a"))
    store.write_record(folder / "W2.yaml", candidate("W2", "10.1/a"))
    store.write_record(folder / "W3.yaml", candidate("W4", None))
    (folder / "notes.txt").write_text("stray", encoding="utf-8")
    store.write_record(folder / "exclusions.yaml", [schema.CandidateExclusion(candidate="W7", reason="off topic")])
    assert sorted(violations(tmp_path)) == [
        "- candidates/W2.yaml: doi '10.1/a' is also the doi of candidates/W1.yaml",
        "- candidates/W3.yaml: id 'W4' differs from the file name",
        "- candidates/exclusions.yaml: [0].candidate: 'W7' is no candidate",
        "- candidates/notes.txt: not a ledger entry; only <id>.yaml, exclusions.yaml and runs/ belong here",
    ]


def test_load_checks_each_exclusion_row_on_its_own_and_refuses_a_file_that_is_no_list_once(tmp_path: Path) -> None:
    folder = tmp_path / "candidates"
    folder.mkdir()
    store.write_record(folder / "W1.yaml", candidate("W1", None))
    rows = "- candidate: W1\n  reason: ' '\n- candidate: W9\n  reason: off topic\n- candidate: W9\n  reason: again\n"
    (folder / "exclusions.yaml").write_text(rows, encoding="utf-8")
    blank, *others = violations(tmp_path)
    assert blank.startswith("- candidates/exclusions.yaml: [0].reason: ")
    assert others == [
        "- candidates/exclusions.yaml: [1].candidate: 'W9' is no candidate",
        "- candidates/exclusions.yaml: [2].candidate: 'W9' is no candidate",
        "- candidates/exclusions.yaml: [2].candidate: 'W9' is excluded before",
    ]
    (folder / "exclusions.yaml").write_text("candidate: W1\nreason: off topic\n", encoding="utf-8")
    assert [line.startswith("- candidates/exclusions.yaml: ") for line in violations(tmp_path)] == [True]


def test_load_names_a_doi_shared_by_two_files_beside_a_wrong_file_name(tmp_path: Path) -> None:
    folder = tmp_path / "candidates"
    folder.mkdir()
    (folder / "exclusions.yaml").write_text("[]\n", encoding="utf-8")
    for name in ("W1", "W2"):
        store.write_record(folder / f"{name}.yaml", candidate("W1", "10.1000/beta"))
    assert violations(tmp_path) == [
        "- candidates/W2.yaml: id 'W1' differs from the file name",
        "- candidates/W2.yaml: doi '10.1000/beta' is also the doi of candidates/W1.yaml",
    ]


def test_load_files_reads_the_named_files_alone_and_names_every_violation(tmp_path: Path) -> None:
    folder = tmp_path / "candidates"
    folder.mkdir()
    for name in ("W1", "W2"):
        store.write_record(folder / f"{name}.yaml", candidate(name, "10.1/a"))  # a DOI two files share is no concern of `load_files`
    store.write_record(folder / "W3.yaml", candidate("W4", None))
    (folder / "W5.yaml").write_text("id: [unclosed", encoding="utf-8")
    (folder / "exclusions.yaml").write_text("not: a list", encoding="utf-8")
    assert dict(candidates.load_files(tmp_path, ["W2", "W1", "W2"])) == {"W2": candidate("W2", "10.1/a"), "W1": candidate("W1", "10.1/a")}
    with pytest.raises(ValueError, match="Invalid candidate files") as caught:
        candidates.load_files(tmp_path, ["W1", "W3", "W5", "W6"])
    lines = str(caught.value).splitlines()[1:]
    assert [line.split(":")[0] for line in lines] == ["- candidates/W3.yaml", "- candidates/W5.yaml", "- candidates/W6.yaml"]
    assert lines[0].endswith("id 'W4' differs from the file name")
    assert lines[2].endswith("no candidate file")


def test_load_files_refuses_an_id_that_is_no_openalex_id_before_a_file_is_touched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "candidates").mkdir()
    store.write_record(tmp_path / "W1.yaml", candidate("W1", None))  # `candidates/../W1.yaml`: a valid candidate above the ledger

    def refuse(*_: object) -> NoReturn:
        pytest.fail("a file was touched for an id that is no OpenAlex id")

    with monkeypatch.context() as patch:
        patch.setattr(candidates.store, "read_yaml", refuse)
        patch.setattr(Path, "is_file", refuse)
        with pytest.raises(ValueError, match=r"candidate ids \['\.\./W1', '\.\./W2'\] do not match"):  # every invalid id named
            candidates.load_files(tmp_path, ["../W1", "W1", "../W2"])


def test_decide_keeps_decisions_per_criteria_version_and_current_picks_the_given_one(tmp_path: Path) -> None:
    first = schema.ProjectSettings.model_validate(SETTINGS)
    parsed = store.parse_yaml("inclusion_criteria:\n  - Neural operators\n  -   Conserved quantities\n")
    assert isinstance(parsed, dict)
    reformatted = schema.ProjectSettings.model_validate(SETTINGS | parsed)
    changed = schema.ProjectSettings.model_validate(SETTINGS | {"inclusion_criteria": ["Neural operators"]})
    old, new = candidates.criteria_sha256(first), candidates.criteria_sha256(changed)
    assert candidates.criteria_sha256(reformatted) == old != new
    _, ledger = candidates.record(tmp_path, candidates.load(tmp_path), candidate("W1", None), WORKS)
    ledger = candidates.decide(tmp_path, ledger, "W1", decision("include", old))
    ledger = candidates.decide(tmp_path, ledger, "W1", decision("exclude", new))
    assert loaded(ledger, tmp_path)
    written = ledger.candidates["W1"]
    assert [item.outcome for item in written.decisions] == ["include", "exclude"]
    assert candidates.current(written, old) == decision("include", old)
    assert candidates.current(written, new) == decision("exclude", new)
    assert candidates.current(written, "0" * 64) is None
    with pytest.raises(ValueError, match="is no candidate"):
        candidates.decide(tmp_path, ledger, "W2", decision("include", old))


def test_appended_composes_what_decide_writes_and_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, ledger = candidates.record(tmp_path, candidates.load(tmp_path), candidate("W1", None), WORKS)
    ledger = candidates.decide(tmp_path, ledger, "W1", decision("include", "0" * 64))
    path, before = tmp_path / candidates.FOLDER / "W1.yaml", (tmp_path / candidates.FOLDER / "W1.yaml").read_bytes()

    def refuse(*_: object, **__: object) -> NoReturn:
        pytest.fail("the composition wrote a file")

    with monkeypatch.context() as patch:
        patch.setattr(candidates.store, "write_record", refuse)
        patch.setattr(Path, "mkdir", refuse)
        composed = candidates.appended(ledger, "W1", decision("exclude", "1" * 64))
        with pytest.raises(ValueError, match="is no candidate"):
            candidates.appended(ledger, "W2", decision("exclude", "1" * 64))
    assert (path.read_bytes(), [item.outcome for item in composed.decisions]) == (before, ["include", "exclude"])
    candidates.decide(tmp_path, ledger, "W1", decision("exclude", "1" * 64))
    assert path.read_text(encoding="utf-8") == store.dump_record(composed)  # one renderer: the bytes the apply stages


def test_exclude_is_written_loaded_and_refused_when_repeated(tmp_path: Path) -> None:
    _, ledger = candidates.record(tmp_path, candidates.load(tmp_path), candidate("W1", None), WORKS)
    ledger = candidates.exclude(tmp_path, ledger, "W1", "off topic")
    assert loaded(ledger, tmp_path)
    assert candidates.load(tmp_path).exclusions == (schema.CandidateExclusion(candidate="W1", reason="off topic"),)
    with pytest.raises(ValueError, match="excluded already"):
        candidates.exclude(tmp_path, ledger, "W1", "again")


def test_the_first_write_creates_the_ledger_with_empty_exclusions_through_the_slot(tmp_path: Path) -> None:
    _, ledger = candidates.record(tmp_path, candidates.load(tmp_path), candidate("W1", None), WORKS)
    assert ((tmp_path / "candidates" / "exclusions.yaml").read_text(encoding="utf-8"), ledger.exclusions) == ("[]\n", ())
    assert sorted(path.name for path in tmp_path.iterdir()) == ["candidates"]  # no staging folder and no slot left
    candidates.create(tmp_path)  # an existing ledger stays as it is
    assert sorted(path.name for path in (tmp_path / "candidates").iterdir()) == ["W1.yaml", "exclusions.yaml"]


@pytest.mark.parametrize("damage", ["missing", "symbolic-link", "folder", "malformed"])
def test_a_ledger_without_a_regular_valid_exclusions_file_is_refused(tmp_path: Path, damage: str) -> None:
    _, ledger = candidates.record(tmp_path, candidates.load(tmp_path), candidate("W1", None), WORKS)
    candidates.exclude(tmp_path, ledger, "W1", "off topic")
    owner = tmp_path / "candidates" / "exclusions.yaml"
    moved = owner.rename(tmp_path / "kept.yaml")
    {
        "missing": lambda: None,
        "symbolic-link": lambda: owner.symlink_to(moved),  # the owner's rows, but not a file of the ledger
        "folder": owner.mkdir,
        "malformed": lambda: owner.write_text("[unclosed", encoding="utf-8"),
    }[damage]()
    lines = violations(tmp_path)
    assert len(lines) == 1
    assert lines[0].startswith("- candidates/exclusions.yaml: ")
    if damage != "malformed":
        assert "restore it, or create it holding [] once the owner confirms" in lines[0]


@pytest.mark.parametrize("dangling", [True, False], ids=["dangling", "to-a-ledger"])
def test_a_ledger_folder_that_is_a_symbolic_link_is_refused_and_never_read_as_an_unused_ledger(tmp_path: Path, *, dangling: bool) -> None:
    backing = tmp_path / "elsewhere"
    if not dangling:  # a whole ledger, but behind a link
        backing.mkdir()
        (backing / "exclusions.yaml").write_text("[]\n", encoding="utf-8")
    (tmp_path / "candidates").symlink_to(backing, target_is_directory=True)
    lines = violations(tmp_path)
    assert len(lines) == 1
    assert lines[0].startswith("- candidates/: a symbolic link")


def test_an_unused_ledger_beside_a_write_folder_that_is_a_symbolic_link_is_refused(tmp_path: Path) -> None:
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "works").symlink_to(tmp_path / "elsewhere", target_is_directory=True)  # no `candidates` entry: an unused ledger
    lines = violations(tmp_path)
    assert len(lines) == 1
    assert lines[0].startswith("- works/: a symbolic link")


_KILLED_CREATION = """
import os, signal, sys
from pathlib import Path
from llm_literature_mapping.project import project_candidates as candidates

rename = os.rename

def killing(*args):
    if sys.argv[2] == "after":
        rename(*args)
    os.kill(os.getpid(), signal.SIGKILL)

os.rename = killing
candidates.create(Path(sys.argv[1]))
"""


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_kill_during_the_first_ledger_creation_leaves_no_ledger_or_a_whole_one_and_no_other_project_entry(tmp_path: Path, when: str) -> None:
    project = tmp_path / "project"
    project.mkdir()
    done = subprocess.run(  # noqa: S603 - the test's own interpreter and code
        [sys.executable, "-c", _KILLED_CREATION, str(project), when],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == -signal.SIGKILL, done.stderr
    assert candidates.load(project) == candidates.Ledger({}, ())  # an unused ledger, or a whole one without candidates
    assert sorted(path.name for path in project.iterdir()) == (["candidates"] if when == "after" else [])  # nothing staged inside
    _, ledger = candidates.record(project, candidates.load(project), candidate("W1", None), WORKS)
    assert loaded(ledger, project)


def test_the_writers_take_the_ledger_and_read_no_ledger_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = candidates.load(tmp_path)

    def refuse(*_: object) -> NoReturn:
        pytest.fail("a writer read the ledger")

    monkeypatch.setattr(candidates.store, "read_yaml", refuse)
    monkeypatch.setattr(candidates, "load", refuse)
    first, ledger = candidates.record(tmp_path, ledger, candidate("W2", None), WORKS)
    second, ledger = candidates.record(tmp_path, ledger, candidate("W10", None), WORKS)
    ledger = candidates.decide(tmp_path, ledger, "W2", decision("include", "0" * 64))
    ledger = candidates.exclude(tmp_path, ledger, "W10", "off topic")
    monkeypatch.undo()
    assert (first, second) == ("new", "new")
    assert list(ledger.candidates) == ["W10", "W2"]
    assert loaded(ledger, tmp_path)
