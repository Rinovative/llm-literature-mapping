"""Tests of the quote back-fill: prepare, answer validation and ingest on a tiny synthetic project with a two-page PDF.

Responsibilities:
  - Check that prepare lists the open statements of every kind in record order (verified ones skipped), writes the page
    file, the task and the cache file, and refuses to overwrite them
  - Check the PDF refusals (missing file, sha256 mismatch), the refusal of a task folder inside the project folder before
    anything is written, and the answer refusals (unknown and repeated statement ids)
  - Check one ingest with every outcome: a verified quote, a quote on another page (`needs_review`), a quote not found
    (record kept), `found: false` and an unanswered statement, with cell locators in `matrix.locators`, the previous
    locators of a claim, an implementation and a cell kept as alternatives with their own sources (none for a cell that
    had none) and a folder that still loads
  - Check that an ingest leaves every record byte-identical when its report cannot be published (an existing report, a
    failed publication) and when the second of two tasks no longer matches its record (then without a report)

Design principles:
  - The project folder is written by `write_record` from small dictionaries and the PDF is built in the test, so no
    fixture file and no real content is versioned
  - A failed publication is simulated by replacing `common.files.write_new_text`, so no test depends on folder permissions

This module does NOT:
  - Test the quote matching stages (test_evidence_quotes) or the page-text cache (test_evidence_text)
"""

import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml

from src import common
from src.extraction import extraction_quotes as quotes
from src.project import project_schema as schema
from src.project import project_store as store

KEY = "2020_Alpha_Network"
PDF = f"{KEY}_Paper.pdf"
PAGE_ONE = "The model conserves the total mass of all particles exactly."
PAGE_TWO = "Energy drifts slowly over long rollouts in every test case."
LEGACY = {"page": 3, "place": "Section 2", "status": "unverified", "source": {"artifact": "graph", "ref": "ideas/B1"}}
CELL_LEGACY = {"status": "unverified", "source": {"artifact": "workbook", "ref": "row 7"}}
CHECKED = {"page": 1, "place": "Abstract", "quote": PAGE_ONE, "status": "verified", "source": {"artifact": "pdf", "ref": PDF}}
SETTINGS = {
    "schema_version": 2,
    "name": "demo",
    "title": "Demo",
    "language": "en",
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
    "matrix": {
        "key": "cq",
        "label": "Conserved",
        "columns": [{"key": "mass", "label": "Mass"}, {"key": "energy", "label": "Energy"}, {"key": "momentum", "label": "Momentum"}],
        "codes": [{"code": "R", "meaning": "fixed identity"}],
    },
}
TAXONOMY = ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "physics", "keywords")
OPEN = [
    "claims.result",
    "claims.limit",
    "matrix.scope",
    "matrix.cells.mass",
    "matrix.cells.momentum",
    "implementations[I1].how",
    "implementations[I1].transfer",
    "implementations[I2].how",
]


def _pdf(page_texts: list[str]) -> bytes:
    """Build a PDF with one Helvetica line per page (the builder of test_evidence_text)."""
    count = len(page_texts)
    kids = " ".join(f"{3 + i} 0 R" for i in range(count))
    font = "<< /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >>"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode()]
    objects.extend(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 300] /Contents {3 + count + i} 0 R /Resources {font} >>".encode() for i in range(count)
    )
    for content in page_texts:
        stream = f"BT /F1 10 Tf 20 150 Td ({content}) Tj ET".encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    body = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return body + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def _statement(text: str, locator: dict[str, Any] = LEGACY) -> dict[str, Any]:
    return {"text": text, "locator": locator}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Return a valid project folder with one work, its PDF in `pdfs/` and an empty cache folder beside it."""
    folder = tmp_path / "project"
    for name in ("taxonomy", "works", "resources", "pdfs"):
        (folder / name).mkdir(parents=True)
    (tmp_path / "cache").mkdir()
    data = _pdf([PAGE_ONE, PAGE_TWO])
    (folder / "pdfs" / PDF).write_bytes(data)
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name in TAXONOMY:
        (folder / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    implementation = {"legacy_id": "I1", "name": "N", "question": "Q", "task": "T", "how": _statement("How."), "transfer": _statement("Transfer.")}
    second = {"legacy_id": "I2", "name": "N2", "question": "Q", "task": "T", "how": _statement("How two.")}
    work = {
        "key": KEY,
        "legacy_id": "W1",
        "metadata": {"title": "Alpha", "citation_label": "Alpha (2020)", "pdf": {"name": PDF, "sha256": hashlib.sha256(data).hexdigest()}},
        "classification": {"core": True},
        "display": {"title": "Alpha"},
        "claims": {"result": _statement("Mass is conserved."), "limit": _statement("Energy drifts."), "use": _statement("Checked.", CHECKED)},
        "matrix": {
            "scope": _statement("Scope."),
            "cells": {"mass": "R", "energy": None, "momentum": "R"},
            "labels": {"mass": "Fluid mass"},
            "locators": {"momentum": CELL_LEGACY},
        },
        "implementations": [implementation, second],
    }
    store.write_record(folder / "works" / f"{KEY}.yaml", schema.Work.model_validate(work))
    return folder


def _prepare(project: Path) -> Path:
    out = project.parent / "tasks"
    quotes.prepare_quotes(project, [KEY], out, project.parent / "cache")
    return out


def _answer(out: Path, answers: list[dict[str, Any]]) -> None:
    (out / f"{KEY}.answer.yaml").write_text(yaml.safe_dump({"work": KEY, "answers": answers}), encoding="utf-8")


def _records(project: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in (project / "works").iterdir()}


def _unwritable(path: Path, _text: str) -> None:
    msg = f"{path} is not writable"
    raise PermissionError(msg)


def test_prepare_lists_the_open_statements_in_record_order(project: Path) -> None:
    out = _prepare(project)
    task = store.read_yaml(out / f"{KEY}.task.yaml")
    assert isinstance(task, dict)
    assert (task["work"], task["pdf"], task["pages"]) == (KEY, PDF, 2)
    assert [statement["id"] for statement in task["statements"]] == OPEN  # claims.use is verified, the empty energy cell no statement
    cell = task["statements"][3]
    assert all(part in cell["text"] for part in ("Fluid mass", "R", "fixed identity"))
    assert (cell["hint_page"], task["statements"][0]["hint_page"], task["statements"][0]["hint_place"]) == (None, 3, "Section 2")
    pages = (out / f"{KEY}.pages.txt").read_text(encoding="utf-8")
    assert pages.index("=== page 1 ===") < pages.index(PAGE_ONE) < pages.index("=== page 2 ===") < pages.index(PAGE_TWO)
    assert len(list((project.parent / "cache").iterdir())) == 1
    with pytest.raises(FileExistsError, match="output files exist"):
        _prepare(project)


@pytest.mark.parametrize(("change", "error", "reason"), [("remove", FileNotFoundError, "is missing"), ("replace", ValueError, "has sha256")])
def test_prepare_refuses_a_missing_or_other_pdf(project: Path, change: str, error: type[Exception], reason: str) -> None:
    path = project / "pdfs" / PDF
    if change == "remove":
        path.unlink()
    else:
        path.write_bytes(_pdf([PAGE_TWO]))
    with pytest.raises(error, match=reason):
        _prepare(project)
    assert not (project.parent / "tasks").exists()


def test_prepare_refuses_an_out_folder_inside_the_project(project: Path) -> None:
    out = project / "tasks"
    with pytest.raises(ValueError, match=r"^out folder .* must lie outside the project folder"):
        quotes.prepare_quotes(project, [KEY], out, project.parent / "cache")
    assert not out.exists()
    assert not any((project.parent / "cache").iterdir())


@pytest.mark.parametrize(
    ("statement", "reason"),
    [("claims.use", r"unknown statement ids \['claims.use'\]"), ("claims.result", r"repeated statement ids \['claims.result'\]")],
)
def test_ingest_refuses_an_unknown_or_repeated_statement_id(project: Path, statement: str, reason: str) -> None:
    out = _prepare(project)
    before = (project / "works" / f"{KEY}.yaml").read_text(encoding="utf-8")
    _answer(out, [{"statement": "claims.result", "found": False, "note": "n"}, {"statement": statement, "found": False, "note": "n"}])
    with pytest.raises(ValueError, match=reason):
        quotes.ingest_quotes(project, out, project.parent / "cache")
    assert (project / "works" / f"{KEY}.yaml").read_text(encoding="utf-8") == before


def test_ingest_writes_accepted_locators_and_reports_every_outcome(project: Path) -> None:
    out = _prepare(project)
    _answer(
        out,
        [
            {"statement": "claims.result", "page": 1, "place": "Abstract", "quote": "The model conserves the total mass of all particles"},
            {"statement": "claims.limit", "page": 1, "place": "Results", "quote": "Energy drifts slowly over long rollouts"},
            {"statement": "matrix.scope", "page": 2, "place": "Results", "quote": "Nothing like this sentence appears in the paper"},
            {"statement": "matrix.cells.mass", "page": 1, "place": "Abstract", "quote": "conserves the total mass of all particles exactly"},
            {"statement": "matrix.cells.momentum", "page": 2, "place": "Results", "quote": "slowly over long rollouts in every test case"},
            {"statement": "implementations[I1].how", "found": False, "note": "not in the paper"},
            {"statement": "implementations[I2].how", "page": 2, "place": "Section 3", "quote": PAGE_TWO},
        ],
    )
    report = quotes.ingest_quotes(project, out, project.parent / "cache")
    rows = {row.statement: row for row in report.works[0].statements}
    assert [row.statement for row in report.works[0].statements] == OPEN
    assert {statement: row.outcome for statement, row in rows.items()} == {
        "claims.result": "verified",
        "claims.limit": "needs_review",
        "matrix.scope": "kept",
        "matrix.cells.mass": "verified",
        "matrix.cells.momentum": "verified",
        "implementations[I1].how": "not_found",
        "implementations[I1].transfer": "unanswered",
        "implementations[I2].how": "verified",
    }
    assert (rows["claims.limit"].stated_page, rows["claims.limit"].found_page) == (1, 2)
    assert rows["matrix.scope"].reason.startswith("unverified")
    assert report.totals() == {"verified": 4, "verified_normalized": 0, "needs_review": 1, "kept": 1, "not_found": 1, "unanswered": 1}
    work = store.load_project(project).works[KEY]
    assert work.claims.result is not None
    assert work.claims.limit is not None
    assert work.matrix.scope is not None
    source = schema.SourceRef(artifact="pdf", ref=PDF)
    quote = "The model conserves the total mass of all particles"
    assert work.claims.result.locator == schema.Locator(page=1, place="Abstract", quote=quote, status="verified", source=source)
    assert (work.claims.limit.locator.status, work.claims.limit.locator.page) == ("needs_review", 2)
    assert work.matrix.scope.locator == schema.Locator.model_validate(LEGACY)
    assert work.implementations[0].how.locator == schema.Locator.model_validate(LEGACY)
    assert work.implementations[1].how.locator == schema.Locator(page=2, place="Section 3", quote=PAGE_TWO, status="verified", source=source)
    assert work.matrix.locators["mass"].status == "verified"
    cell_quote = "slowly over long rollouts in every test case"
    assert work.matrix.locators["momentum"] == schema.Locator(page=2, place="Results", quote=cell_quote, status="verified", source=source)
    previous = {alternative.field: alternative for alternative in work.alternatives}
    replaced = {"claims.result.locator", "claims.limit.locator", "matrix.locators.momentum", "implementations[I2].how.locator"}
    assert set(previous) == replaced  # the mass cell had no locator before
    legacy = schema.Locator.model_validate(LEGACY).model_dump(mode="json")
    assert previous["claims.result.locator"].value == legacy
    assert previous["claims.result.locator"].source == schema.SourceRef(artifact="graph", ref="ideas/B1")
    how = previous["implementations[I2].how.locator"]
    assert (how.value, how.source, how.note) == (legacy, schema.SourceRef(artifact="graph", ref="ideas/B1"), "locator before the quote back-fill")
    cell = previous["matrix.locators.momentum"]
    assert cell.value == schema.Locator.model_validate(CELL_LEGACY).model_dump(mode="json")
    assert cell.source == schema.SourceRef(artifact="workbook", ref="row 7")
    assert all(statement in quotes.render_ingest_report(report) for statement in OPEN)


@pytest.mark.parametrize(("failure", "error"), [("existing", FileExistsError), ("unwritable", PermissionError)])
def test_ingest_leaves_every_record_when_the_report_cannot_be_published(
    project: Path, monkeypatch: pytest.MonkeyPatch, failure: str, error: type[Exception]
) -> None:
    out = _prepare(project)
    _answer(out, [{"statement": "claims.result", "page": 1, "place": "Abstract", "quote": PAGE_ONE}])
    if failure == "existing":
        (out / "ingest_report.md").write_text("earlier report\n", encoding="utf-8")
    else:
        monkeypatch.setattr(common.files, "write_new_text", _unwritable)
    before = _records(project)
    with pytest.raises(error, match=r"ingest_report\.md"):
        quotes.ingest_quotes(project, out, project.parent / "cache")
    assert _records(project) == before


def test_ingest_refuses_a_stale_task_before_any_record_write(project: Path) -> None:
    second = "2021_Beta_Network"
    data = (project / "pdfs" / PDF).read_bytes()
    (project / "pdfs" / f"{second}.pdf").write_bytes(data)
    work = {
        "key": second,
        "legacy_id": "W2",
        "metadata": {"title": "Beta", "citation_label": "Beta (2021)", "pdf": {"name": f"{second}.pdf", "sha256": hashlib.sha256(data).hexdigest()}},
        "classification": {"core": False},
        "display": {"title": "Beta"},
        "claims": {"result": _statement("Beta result.")},
    }
    store.write_record(project / "works" / f"{second}.yaml", schema.Work.model_validate(work))
    out = project.parent / "tasks"
    quotes.prepare_quotes(project, [KEY, second], out, project.parent / "cache")
    task = out / f"{second}.task.yaml"  # sorts after the first task, whose answer would be accepted
    task.write_text(task.read_text(encoding="utf-8").replace("Beta result.", "Beta result, edited."), encoding="utf-8")
    _answer(out, [{"statement": "claims.result", "page": 1, "place": "Abstract", "quote": PAGE_ONE}])
    before = _records(project)
    with pytest.raises(ValueError, match="prepare it again"):
        quotes.ingest_quotes(project, out, project.parent / "cache")
    assert _records(project) == before
    assert not (out / "ingest_report.md").exists()
