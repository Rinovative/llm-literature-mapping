"""Tests of the recall scoring of a search project: reference export, matching, counts, pass rule, refusals and script.

Responsibilities:
  - Check `export_reference`: core tiers in `project.yaml` order, DOI normalised, works sorted by key, and one error
    naming every work without a tier
  - Check `score`: a reference work found by a candidate's OpenAlex id, by a candidate's DOI only, by a work of the search
    project (by OpenAlex id, by DOI in another spelling), an unidentified miss and a title-only miss (the title never
    counts), tier order, per-tier and pooled numbers, the verdict line and the report that holds it, and the pass rule at
    its boundary (9 of 10 passes, 8 fails)
  - Check the refusals: a reference whose works are not sorted by key or hold a DOI that is not normalised, a reference
    without a core work, when built and at `score` after its core tiers were emptied
  - Check the script: `score` end to end (files written, verdict printed, existing files refused), an output inside the
    input project of either command, an export through a dangling link in a project folder that leads out of it, and a
    dangling link among the outputs refused before anything is written or staged

Design principles:
  - Each project is a small folder in a temporary directory; the search project holds candidates written by
    `project_candidates.record` and works as records, since the search itself is tested in test_sources_search

This module does NOT:
  - Test the search's own contracts (test_sources_search) or the ledger's record rules (test_project_candidates)
"""

import runpy
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from literature_evidence_map import common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.sources import sources_recall as recall

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "recall_test.py"
TAXONOMY = ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "aspects", "keywords")
WEIGHTS = {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1}
TIERS = [("V", False), ("K1", True), ("K2", True)]  # V first, so the core tiers keep their own order
SEARCH_SETTINGS: dict[str, Any] = {"schema_version": 3, "name": "search", "title": "S", "language": "de", "search_allowed": True}
SEARCH_SETTINGS["edge_type_weights"] = WEIGHTS


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so `score` takes the project lock on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


def write_project(folder: Path, settings: dict[str, Any], works: Sequence[tuple[str, str | None, str | None, str | None, str]]) -> Path:
    """Write a project with the works given as (key, tier, OpenAlex id, DOI, title)."""
    for name in ("taxonomy", "works", "resources"):
        (folder / "records" / name).mkdir(parents=True)
    store.write_record(folder / "records" / "project.yaml", schema.ProjectSettings.model_validate(settings))
    store.write_record(folder / "records" / "exclusions.yaml", [])
    for name in TAXONOMY:
        (folder / "records" / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    for key, tier, openalex_id, doi, title in works:
        metadata = {"title": title, "citation_label": key, "openalex_id": openalex_id, "doi": doi, "year": 2020}
        record = {"key": key, "legacy_id": key, "metadata": metadata, "classification": {"core": False, "tier": tier}, "display": {"title": title}}
        store.write_record(folder / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(record))
    return folder


def make_reference(folder: Path, works: Sequence[tuple[str, str | None, str | None, str | None, str]]) -> Path:
    """Write a reference project with the tiers and works given as (key, tier, OpenAlex id, DOI, title)."""
    tiers = [{"key": key, "label": key, "description": key, "core": core} for key, core in TIERS]
    return write_project(folder, {**SEARCH_SETTINGS, "name": "ref", "title": "Ref", "search_allowed": False, "tiers": tiers}, works)


def make_search(folder: Path, hits: Sequence[tuple[str, str | None, str]], works: Sequence[tuple[str, str | None, str | None]] = ()) -> Path:
    """Write a search project holding the candidates (id, normalised DOI, title) and the works (key, OpenAlex id, DOI)."""
    write_project(folder, SEARCH_SETTINGS, [(key, None, openalex_id, doi, key) for key, openalex_id, doi in works])
    ledger = candidates.load(folder, ())
    for candidate_id, doi, title in hits:
        found = schema.Candidate(id=candidate_id, doi=doi, title=title, discoveries=[schema.Discovery(run="s1", route="query", query="q", rank=1)])
        _, ledger = candidates.record(folder, ledger, found)
    return folder


def _dump(path: Path, record: recall.Reference) -> Path:
    store.write_record(path, record)
    return path


REFERENCE_WORKS = [
    ("2019a_V", "V", "W5", None, "Comparison work"),
    ("2020a_A", "K1", "W1", None, "Found by id"),
    ("2020a_B", "K1", "W2", "https://doi.org/10.1/B", "Found by DOI"),
    ("2020a_C", "K1", "W3", "10.1/c", "Found as a work"),
    ("2020a_D", "K1", "W4", None, "Deep  Operator Networks"),
    ("2020a_E", "K1", None, None, "Unidentified work"),
    ("2020a_F", "K2", "W6", "10.1/f", "Found as a work by DOI"),
]
HITS = [
    ("W5", None, "Comparison work"),
    ("W1", None, "Found by id"),
    ("W99", "10.1/b", "Found by DOI"),  # another id, the work's DOI
    ("W40", None, "deep operator  networks"),  # the title of 2020a_D, never counted
]
SEARCH_WORKS = [("2020_Holds_C", "W3", None), ("2020_Holds_F", None, "https://doi.org/10.1/F")]  # by OpenAlex id, by DOI in another spelling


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


def test_score_finds_a_reference_work_as_a_candidate_or_as_a_work_by_id_or_doi(tmp_path: Path) -> None:
    reference = recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS))
    folder = make_search(tmp_path / "search", HITS, SEARCH_WORKS)
    result = recall.score(folder, reference)
    assert result.reference_project == "ref"
    assert list(result.tiers) == ["K1", "K2", "V"]
    # K1: A by id, B by DOI only, C as a work by id; D only by title, E unidentified
    assert result.tiers["K1"] == recall.TierRecall(total=5, identified=4, found=3)
    assert result.tiers["K2"] == recall.TierRecall(total=1, identified=1, found=1)  # F as a work by its DOI in another spelling
    assert result.tiers["V"] == recall.TierRecall(total=1, identified=1, found=1)
    assert result.core == recall.TierRecall(total=6, identified=5, found=4)
    assert (result.required, result.passed) == (6, False)
    assert result.misses == [
        recall.Miss(key="2020a_D", tier="K1", cause="not_found", title_candidates=["W40"]),
        recall.Miss(key="2020a_E", tier="K1", cause="unidentified", title_candidates=[]),
    ]
    assert recall.score(folder, reference) == result
    line = recall.verdict(result)
    assert line == "Recall-Test nicht bestanden: 4 von 6 Kernwerken gefunden, nötig 6 (90 %)"
    text = recall.render_markdown(result)
    assert line in text
    assert "| Kern (gepoolt) | 6 | 5 | 4 |" in text
    assert "- 2020a_D (K1): nicht gefunden; gleicher Titel: W40" in text


@pytest.mark.parametrize(("found", "passed"), [(9, True), (8, False)])
def test_a_search_passes_at_nine_tenths_of_the_core_works(tmp_path: Path, *, found: int, passed: bool) -> None:
    works = [recall.ReferenceWork(key=f"2020a_W{n:02d}", tier="K1", doi=None, openalex_id=f"W{n}", title=f"T{n}", year=None) for n in range(1, 11)]
    reference = recall.Reference(name="ref", core_tiers=["K1"], works=works)
    result = recall.score(make_search(tmp_path / "search", [(f"W{n}", None, f"T{n}") for n in range(1, found + 1)]), reference)
    assert (result.core.found, result.required, result.passed) == (found, 9, passed)
    assert ("bestanden" if passed else "nicht bestanden") in recall.verdict(result)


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
    with pytest.raises(ValueError, match="no work of a core tier"):
        recall.score(make_search(tmp_path / "search", [("W1", None, "A")]), emptied)


def test_script_score_writes_the_report_and_refuses_existing_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    reference = _dump(tmp_path / "reference.yaml", recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS)))
    folder = make_search(tmp_path / "search", HITS, SEARCH_WORKS)
    out = tmp_path / "out" / "recall"
    argv = ["recall_test.py", "score", "--project", str(folder), "--reference", str(reference), "--out", str(out)]
    monkeypatch.setattr(sys, "argv", argv)
    runpy.run_path(str(SCRIPT), run_name="__main__")
    (line,) = capsys.readouterr().out.splitlines()
    assert "nicht bestanden" in line
    assert "4 von 6" in line
    assert recall.Recall.model_validate(store.read_yaml(out / "recall.yaml")) == recall.score(folder, recall.export_reference(tmp_path / "ref"))
    assert "2020a_D (K1): nicht gefunden; gleicher Titel: W40" in (out / "recall.md").read_text(encoding="utf-8")
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert raised.value.code == 1
    assert "output files exist" in capsys.readouterr().err


def test_script_score_refuses_a_dangling_link_among_the_outputs_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    reference = _dump(tmp_path / "reference.yaml", recall.export_reference(make_reference(tmp_path / "ref", REFERENCE_WORKS)))
    folder = make_search(tmp_path / "search", HITS, SEARCH_WORKS)
    out = tmp_path / "out"
    out.mkdir()
    (out / "recall.md").symlink_to(tmp_path / "missing")
    argv = ["recall_test.py", "score", "--project", str(folder), "--reference", str(reference), "--out", str(out)]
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
    folder = make_search(tmp_path / "search", HITS, SEARCH_WORKS)
    (tmp_path / "link").symlink_to(ref)  # the export's output reaches the reference project through it, seen once resolved
    (ref / "outputs").mkdir()
    (ref / "outputs" / "reference.yaml").symlink_to(tmp_path / "outside.yaml")  # dangling, out of the project: its folder is inside
    arguments = {
        "export": ["export", "--project", str(ref), "--out", str(tmp_path / "link" / "reference.yaml")],
        "export-dangling": ["export", "--project", str(ref), "--out", str(ref / "outputs" / "reference.yaml")],
        "score": ["score", "--project", str(folder), "--reference", str(reference), "--out", str(folder)],
        # an output folder inside another project than the one scored: no writer holds that project's lock
        "score-other": ["score", "--project", str(folder), "--reference", str(reference), "--out", str(ref / "recall")],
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
