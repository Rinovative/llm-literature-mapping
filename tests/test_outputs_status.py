"""Tests of `status`: the check of a project and the counts of what is filled and what is open.

Responsibilities:
  - Check that an invalid project prints every error of the load on stderr and exits with status 1
  - Check the exact counts of a small valid project (the two-work project of test_outputs_xlsx with one admitted
    classification, a candidate ledger with a held and a free candidate, and an inbox with a filed and a new PDF), the
    same state from a project the caller loaded, and the works line `status` prints
  - Check that a work's stored slide texts and a resource's item count among the evidence items, each by its status
  - Check that an excluded work leaves every count and key list and that `status` prints the number of excluded works

Design principles:
  - The project comes from the workbook test's builder, so the evidence statuses are those the workbook marks

This module does NOT:
  - Test the rules the counts apply (the store, checks, graph data and slides tests do)
"""

from pathlib import Path

import pytest
from test_outputs_xlsx import ALPHA, BETA, UNVERIFIED, VERIFIED, _edit_work, _pdf, _write_project

from llm_literature_mapping import cli
from llm_literature_mapping.outputs import outputs_status as status
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store


def test_an_invalid_project_prints_every_error_and_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _write_project(tmp_path / "project")
    (folder / "records" / "taxonomy" / "aspects.yaml").unlink()
    (folder / "records" / "works" / "stray.txt").write_text("", encoding="utf-8")
    assert cli.main(["status", "--project", str(folder)]) == 1
    captured = capsys.readouterr()
    assert "taxonomy/aspects.yaml: file is missing" in captured.err
    assert "works/stray.txt: not a record file" in captured.err
    assert captured.out == ""


def _add_candidates_and_inbox(folder: Path) -> None:
    """Add a candidate ledger with a candidate Alpha holds by its DOI and a free one, and an inbox with Alpha's PDF and a new one."""
    (folder / "records" / "candidates").mkdir()
    store.write_record(folder / "records" / "candidates" / "exclusions.yaml", [])
    for openalex, doi in (("W1", "10.1000/x"), ("W2", None)):  # W1 is Alpha by its DOI
        candidate = schema.Candidate(id=openalex, doi=doi, title=openalex, discoveries=[schema.Discovery(run="r1", route="seed")])
        store.write_record(folder / "records" / "candidates" / f"{openalex}.yaml", candidate)
    (folder / "inbox").mkdir()
    (folder / "inbox" / "filed.PDF").write_bytes((folder / "pdfs" / f"{ALPHA}.pdf").read_bytes())  # Alpha's bytes
    (folder / "inbox" / "new.pdf").write_bytes(_pdf(("New",)))


def test_a_valid_project_reports_exact_counts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, lambda work: work["classification"].update(method=None, contribution="procedure"))  # admitted
    _add_candidates_and_inbox(folder)
    state = status.project_status(folder)
    assert (state.works, state.with_pdf, state.without_pdf, state.resources) == (2, 1, 1, 0)
    assert dict(state.evidence) == {"verified": 1, "unverified": 1, "missing": 2}  # I1; I3; Alpha's claim and I2
    assert state.not_found == (BETA,)
    assert list(state.refused_classifications) == [BETA]
    assert state.without_slide_texts == (ALPHA, BETA)
    assert (state.candidates, dict(state.waiting)) == ((2, 1), {"inbox": 1, "records/fetched": 0})
    assert status.project_status(folder, project=store.load_project(folder)) == state  # a caller's own load gives the same state
    assert cli.main(["status", "--project", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "works: 2 (1 with PDF, 1 without); resources: 0\n" in out
    assert "candidates: 2 (1 held by a work)" in out


def test_the_stored_slide_texts_are_evidence_items(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    slide = {"problem": {"text": "Problem.", "locator": VERIFIED}, "results": {"text": "Results.", "locator": UNVERIFIED}, "footnote": "Note."}
    _edit_work(folder, BETA, lambda work: work.update(slide=slide))
    state = status.project_status(folder)
    assert dict(state.evidence) == {"verified": 2, "unverified": 1, "missing": 3}  # the two of the project plus a verified and a missing text


def test_a_resource_item_counts_among_the_evidence_items(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    described = {"work": ALPHA, "reason": "Describes it.", "locator": VERIFIED}
    resource = {"key": "r1", "kind": "dataset", "name": "Data", "description": "D", "described_by": described}
    (folder / "records" / "resources").mkdir(exist_ok=True)
    store.write_record(folder / "records" / "resources" / "r1.yaml", schema.Resource.model_validate(resource))
    state = status.project_status(folder)
    assert dict(state.evidence) == {"verified": 2, "unverified": 1, "missing": 2}  # the project's four plus the resource's verified reason


def test_an_excluded_work_leaves_the_counts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _write_project(tmp_path / "project")
    settings = store.load_project(folder).settings
    store.write_record(folder / "records" / "project.yaml", settings.model_copy(update={"exclusions": [BETA]}))
    state = status.project_status(folder)
    assert (state.works, state.with_pdf, state.excluded) == (1, 1, 1)
    assert dict(state.evidence) == {"verified": 1, "unverified": 0, "missing": 2}  # Beta's I3 gone
    assert (state.not_found, list(state.refused_classifications), state.without_slide_texts) == ((), [ALPHA], (ALPHA,))
    assert cli.main(["status", "--project", str(folder)]) == 0
    assert "excluded works: 1\n" in capsys.readouterr().out
