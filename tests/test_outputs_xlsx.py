"""Tests of the workbook output: the row grain of the six sheets, the marking of unchecked statements, headers and writing.

Responsibilities:
  - Build one small synthetic project (two works, three implementations, a block in two method groups, a group without a guiding
    question, a question that equals a guiding question and one that does not, Alpha's PDF filed and its implementation I1
    checked against it) and read the built workbook back with openpyxl; single tests first edit one work or taxonomy file of
    their own copy
  - Check what each sheet holds, in order: overview with its links and counts (an unchecked matrix scope included, a checked one
    not), implementations with the labels of all assignments, method tree in block order, approach comparison, research
    questions with one group per guiding-question name and the group of the other questions, and original physics
  - Check the D2 marking on every statement-bearing sheet (italic grey text and the locator's status word next to it, none and
    the word for checked on the text of a checked implementation, also when a check no longer recomputes), the overview title
    marked unless all four bibliographic checks are current (missing, current and stale stamps, a work without PDF and
    without statements) with the reasons in the summary, the concrete reason of a PDF without current binding (other
    bytes, a missing file, a PDF that PDFium cannot read, which still renders), texts that look like
    a formula or an error value staying strings, XML-invalid characters dropped from texts and link targets, the refusal of a
    text beyond the cell limit, the headers in both project languages, equal content and fixed document times from two builds,
    and the refusal of an existing output without a stray temporary file and of a dangling symbolic link at the
    destination before anything is staged
  - Check that a build into a project folder (through a symlinked parent) holds that project's lock from the load and
    publishes through its slot, clearing what a killed writer left there, that a lock another process holds refuses it
    with the slot left, and that a project on a remote file system refuses it before any lock file exists; that a cache
    inside another project refuses the build before its lock, also when no work's PDF would reach the cache, and a
    process temporary folder (TMPDIR) inside another project refuses it before anything is written there
  - Check the overview's title verified by agent on page images and the mark of four checks on mixed evidence

Design principles:
  - The project folder is written by `write_record` from validated dictionaries, so the build reads what the store loads; the
    page-text cache lies next to the project folder
  - Assertions name sheet names and cell values by language table entries only where the language is the tested contract

This module does NOT:
  - Test the project store, the record schema or the column widths
"""

import hashlib
import os
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet
from pydantic import BaseModel
from test_common_locks import held

from llm_literature_mapping.common import common_files
from llm_literature_mapping.common import common_locks as locks
from llm_literature_mapping.evidence import evidence_text as text
from llm_literature_mapping.outputs import outputs_xlsx as xlsx
from llm_literature_mapping.project import project_checks as checks
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

ALPHA, BETA = "2020_Alpha_Network", "2021_Beta_Method"
SOURCE = {"artifact": "pdf", "ref": "p4"}
VERIFIED = {"page": 4, "place": "Section 3", "quote": "The model conserves mass.", "status": "verified", "source": SOURCE}
NEEDS_REVIEW = {"quote": "A quote that is similar.", "status": "needs_review", "source": SOURCE}
UNVERIFIED = {"status": "unverified", "source": {"artifact": "graph", "ref": "ideas/I2"}}
SETTINGS: dict[str, Any] = {
    "schema_version": 2,
    "name": "demo",
    "title": "Demo project",
    "language": "en",
    "outputs": ["xlsx"],
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
    "tiers": [{"key": "core", "label": "Core", "description": "Core works", "core": True}],
}
TAXONOMY: dict[str, tuple[type[BaseModel], list[dict[str, Any]]]] = {
    "guiding_questions": (
        schema.GuidingQuestion,
        [
            {"id": "T1", "name": "Question one", "task": "t", "description": "d"},
            {"id": "T2", "name": "Question two", "task": "t", "description": "d"},
        ],
    ),
    "topic_clusters": (schema.TopicCluster, [{"key": "c1", "label": "Cluster 1", "short": "C1"}]),
    "method_groups": (
        schema.MethodGroup,
        [
            {"id": "M1", "name": "G1", "description": "d", "guides": ["T1"], "members": ["A1", "A2"], "children": []},
            {"id": "M2", "name": "G2", "description": "d", "guides": ["T1", "T2"], "members": ["A2"], "children": []},
            {"id": "M3", "name": "G3", "description": "d", "guides": [], "members": ["A1"], "children": []},
        ],
    ),
    "building_blocks": (
        schema.BuildingBlock,
        [
            {"id": "A1", "name": "Block one", "description": "d", "appended": False, "hierarchy": []},
            {"id": "A2", "name": "Block two", "description": "d", "appended": False, "hierarchy": []},
        ],
    ),
    "method_families": (schema.CodeLabel, [{"code": "F1", "label": "Family"}]),
    "physics": (schema.CodeLabel, [{"code": "P1", "label": "Mass"}, {"code": "P2", "label": "Energy"}]),
    "keywords": (schema.KeywordGroup, [{"group": "Data", "terms": ["grid"]}]),
}
# Statement and status column of each statement on the statement-bearing sheets; their first data row shows I1.
STATEMENT_COLUMNS: dict[str, tuple[str, ...]] = {
    "Implementations": ("FG", "HI"),
    "Method tree": ("FG",),
    "Approach comparison": ("EF", "GH"),
    "Research questions": ("FG",),
    "Original physics": ("EF",),
}


def _pdf(page_texts: tuple[str, ...]) -> bytes:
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


_PDF = _pdf(("Alpha",))


def _implementation(legacy_id: str, name: str, question: str, how: dict[str, Any], blocks: list[str], **fields: object) -> dict[str, Any]:
    return {
        "legacy_id": legacy_id,
        "name": name,
        "question": question,
        "task": "Discretise",
        "how": {"text": f"How {legacy_id}.", "locator": how},
        "assignments": [{"block": block, "task": f"t-{legacy_id}-{block}"} for block in blocks],
        **fields,
    }


def _work(key: str, label: str, implementations: list[dict[str, Any]], **fields: object) -> dict[str, Any]:
    return {
        "key": key,
        "legacy_id": key[:4],
        "metadata": {"title": f"Title {label}", "citation_label": label, "year": int(key[:4])},
        "classification": {"tier": "core", "core": True, "cluster": "c1", "method": "grid"},
        "display": {"title": f"Title {label}"},
        "implementations": implementations,
        **fields,
    }


def _write_taxonomy(folder: Path, name: str, entries: list[dict[str, Any]]) -> None:
    """Write a taxonomy file of the project folder from entries validated by its model."""
    store.write_record(folder / "taxonomy" / f"{name}.yaml", [TAXONOMY[name][0].model_validate(entry) for entry in entries])


def _write_project(folder: Path, language: str = "en", second_name: str = "Impl two") -> Path:
    """Write the project folder, file Alpha's PDF, create the cache next to the folder and check implementation I1."""
    for name in ("taxonomy", "works", "resources", "pdfs"):
        (folder / name).mkdir(parents=True)
    (folder.parent / "cache").mkdir(exist_ok=True)
    (folder / "pdfs" / f"{ALPHA}.pdf").write_bytes(_PDF)
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate({**SETTINGS, "language": language}))
    for name, (_, entries) in TAXONOMY.items():
        _write_taxonomy(folder, name, entries)
    alpha = _work(
        ALPHA,
        "Alpha 2020",
        [
            _implementation("I1", "Impl one", "Question one", VERIFIED, ["A1", "A2"], physics=["P1"]),
            _implementation("I2", second_name, "Free text", UNVERIFIED, ["A1"], transfer={"text": "Transfers.", "locator": UNVERIFIED}),
        ],
        claims={"result": {"text": "It works.", "locator": UNVERIFIED}},
        links={
            "code": [{"label": "Repo", "url": "https://example.org/code"}, {"label": "Training", "url": "https://example.org/train"}],
            "weights": [{"label": "Weights", "url": "https://example.org/weights"}],
        },
    )
    alpha["metadata"].update(doi="10.1000/x", pdf={"name": f"{ALPHA}.pdf", "sha256": hashlib.sha256(_PDF).hexdigest()})
    beta = _work(BETA, "Beta 2021", [_implementation("I3", "Impl three", "Question two", NEEDS_REVIEW, ["A2"], physics=["P1", "P2"])])
    for key, data in ((ALPHA, alpha), (BETA, beta)):
        store.write_record(folder / "works" / f"{key}.yaml", schema.Work.model_validate(data))
    _check(folder, "implementations[I1]")
    return folder


def _check(folder: Path, path: str, *, images: bool = False) -> None:
    """Record a check of Alpha's item at the path against the current binding of its PDF (or its page images), replacing one of the same path."""
    binding: schema.EvidenceBinding | schema.ImageBinding
    binding = checks.binding(text.load_page_texts(folder / "pdfs" / f"{ALPHA}.pdf", folder.parent / "cache"))
    if images:
        binding = schema.ImageBinding(pdf_sha256=binding.pdf_sha256, pages=[1], images_sha256="b" * 64, render="png/1")
    work_path = folder / "works" / f"{ALPHA}.yaml"
    work = schema.Work.model_validate(store.read_yaml(work_path))
    data = {"field": path, "outcome": "confirmed", "digest": checks.item_digest(work, path, binding), "worker": "w", "checker": "c", "run": "run1"}
    check = schema.Check.model_validate(data | {"evidence": binding.model_dump()})
    store.write_record(work_path, work.model_copy(update={"checks": [*(item for item in work.checks if item.field != path), check]}))


def _edit_work(folder: Path, key: str, edit: Callable[[dict[str, Any]], object]) -> None:
    """Apply an edit to the stored data of a work and write the work back through validation."""
    path = folder / "works" / f"{key}.yaml"
    data = store.read_yaml(path)
    assert isinstance(data, dict)
    edit(data)
    store.write_record(path, schema.Work.model_validate(data))


def _build(folder: Path) -> Workbook:
    """Build the workbook of a project folder next to the folder, with the cache next to it, and return it reopened."""
    out = folder.parent / "demo.xlsx"
    xlsx.build_xlsx(folder, out, folder.parent / "cache")
    return load_workbook(out)


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[xlsx.XlsxSummary, Workbook]:
    """Return the summary and the reopened workbook of the English project."""
    folder = _write_project(tmp_path_factory.mktemp("built") / "project")
    out = tmp_path_factory.mktemp("out") / "demo.xlsx"
    return xlsx.build_xlsx(folder, out, folder.parent / "cache"), load_workbook(out)


def _rows(sheet: Worksheet, *columns: int) -> list[tuple[Any, ...]]:
    """Return the data rows of a sheet (below legend and header) restricted to the 1-based columns."""
    return [tuple(row[column - 1] for column in columns) for row in sheet.iter_rows(min_row=3, values_only=True)]


def _marked(sheet: Worksheet, coordinate: str) -> bool:
    """Return whether a cell carries the D2 marking, italic grey text."""
    font = sheet[coordinate].font
    return bool(font.italic) and str(font.color.rgb).endswith("808080")


def test_overview_has_a_row_per_work_with_links_and_counts(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    sheet = workbook["Overview"]
    assert summary.rows["Overview"] == 2
    assert _rows(sheet, 1, 2, 4, 5, 6, 12, 13) == [
        (ALPHA, "Alpha 2020", 2020, "Core", "Cluster 1", 2, 3),
        (BETA, "Beta 2021", 2021, "Core", "Cluster 1", 1, 1),
    ]
    assert sheet["H3"].hyperlink.target == "https://doi.org/10.1000/x"
    assert (sheet["I3"].value, sheet["I3"].hyperlink.target) == (f"{ALPHA}.pdf", f"../pdfs/{ALPHA}.pdf")
    code = "https://example.org/code"
    assert (sheet["J3"].value, sheet["J3"].hyperlink.target) == (f"{code}; https://example.org/train", code)  # every URL, linked to the first
    assert (sheet["K3"].value, sheet["K3"].hyperlink.target) == ("https://example.org/weights", "https://example.org/weights")
    assert [sheet[f"{column}4"].value for column in "HIJK"] == [None] * 4


def test_overview_counts_an_unchecked_matrix_scope_and_not_a_checked_one(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, lambda work: work["matrix"].update(scope={"text": "Scope.", "locator": VERIFIED}))
    assert _build(folder)["Overview"]["M3"].value == 4  # I2 how and transfer, the claim and the unchecked scope
    (tmp_path / "demo.xlsx").unlink()
    _check(folder, "matrix.scope")
    assert _build(folder)["Overview"]["M3"].value == 3


def test_implementations_have_a_row_each(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    assert summary.rows["Implementations"] == 3
    rows = _rows(workbook["Implementations"], 1, 3, 5, 10, 11, 12)
    assert rows == [
        (ALPHA, "I1", "Block one; Block two", "Mass", "Section 3", 4),
        (ALPHA, "I2", "Block one", None, None, None),
        (BETA, "I3", "Block two", "Mass; Energy", None, None),
    ]


def test_implementations_join_the_labels_of_all_assignments(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    blocks = [{"id": block, "name": "Block", "description": "d", "appended": False, "hierarchy": []} for block in ("A1", "A2")]
    _write_taxonomy(folder, "building_blocks", blocks)  # two blocks with one label
    assert _rows(_build(folder)["Implementations"], 3, 5)[0] == ("I1", "Block; Block")


def test_implementations_name_a_block_assigned_for_two_tasks_once(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, lambda data: data["implementations"][0]["assignments"].append({"block": "A1", "task": "another task"}))
    assert _rows(_build(folder)["Implementations"], 3, 5)[0] == ("I1", "Block one; Block two")


def test_method_tree_lists_a_block_under_each_of_its_groups(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    rows = _rows(workbook["Method tree"], 1, 2, 3, 5)
    assert summary.rows["Method tree"] == len(rows) == 10
    assert rows == [
        ("Question one", "G1", "Block one", "Impl one"),
        ("Question one", "G1", "Block one", "Impl two"),
        ("Question one", "G1", "Block two", "Impl one"),
        ("Question one", "G1", "Block two", "Impl three"),
        ("Question one", "G2", "Block two", "Impl one"),  # block two again, under G2
        ("Question one", "G2", "Block two", "Impl three"),
        ("Question two", "G2", "Block two", "Impl one"),  # G2 serves both questions
        ("Question two", "G2", "Block two", "Impl three"),
        ("(none)", "G3", "Block one", "Impl one"),  # a group without a guiding question
        ("(none)", "G3", "Block one", "Impl two"),
    ]


def test_method_tree_keeps_an_assignment_whose_block_is_in_no_group(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    groups = [{"id": "M1", "name": "G1", "description": "d", "guides": ["T1"], "members": ["A1"], "children": []}]  # block two is in no group
    _write_taxonomy(folder, "method_groups", groups)
    assert _rows(_build(folder)["Method tree"], 1, 2, 3, 5) == [
        ("Question one", "G1", "Block one", "Impl one"),
        ("Question one", "G1", "Block one", "Impl two"),
        ("(none)", "(no group)", "Block two", "Impl one"),
        ("(none)", "(no group)", "Block two", "Impl three"),
    ]


def test_method_tree_follows_the_block_order_and_lists_a_repeated_member_once(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    groups = [{"id": "M1", "name": "G1", "description": "d", "guides": ["T1"], "members": ["A2", "A1", "A2"], "children": []}]  # reversed, A2 twice
    _write_taxonomy(folder, "method_groups", groups)
    assert _rows(_build(folder)["Method tree"], 1, 2, 3, 5) == [
        ("Question one", "G1", "Block one", "Impl one"),
        ("Question one", "G1", "Block one", "Impl two"),
        ("Question one", "G1", "Block two", "Impl one"),
        ("Question one", "G1", "Block two", "Impl three"),
    ]


def test_comparison_has_a_row_per_assignment_grouped_by_block(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    assert summary.rows["Approach comparison"] == 4
    assert _rows(workbook["Approach comparison"], 1, 3, 4) == [
        ("Block one", "Impl one", "t-I1-A1"),
        ("Block one", "Impl two", "t-I2-A1"),
        ("Block two", "Impl one", "t-I1-A2"),
        ("Block two", "Impl three", "t-I3-A2"),
    ]


def test_questions_group_exact_matches_and_keep_other_texts(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    assert summary.rows["Research questions"] == 3
    assert _rows(workbook["Research questions"], 1, 2, 4, 5) == [
        ("Question one", None, "Impl one", "Block one; Block two"),
        ("Question two", None, "Impl three", "Block two"),
        ("(other)", "Free text", "Impl two", "Block one"),
    ]


def test_questions_give_a_name_shared_by_two_guides_one_group(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    guides = [*TAXONOMY["guiding_questions"][1], {"id": "T3", "name": "Question one", "task": "t", "description": "d"}]
    _write_taxonomy(folder, "guiding_questions", guides)
    assert _rows(_build(folder)["Research questions"], 1, 4) == [
        ("Question one", "Impl one"),
        ("Question two", "Impl three"),
        ("(other)", "Impl two"),
    ]


def test_physics_has_a_row_per_implementation_with_a_tag(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    assert summary.rows["Original physics"] == 2
    assert _rows(workbook["Original physics"], 1, 3, 4) == [("Mass", "Impl one", "Section 3"), ("Mass; Energy", "Impl three", None)]


def test_unchecked_statements_are_marked_with_their_status(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    sheet = workbook["Implementations"]
    assert (_marked(sheet, "F3"), sheet["G3"].value) == (False, "checked")  # I1 how, checked
    assert (_marked(sheet, "F4"), sheet["G4"].value, _marked(sheet, "H4"), sheet["I4"].value) == (True, "unverified", True, "unverified")  # I2
    assert (_marked(sheet, "F5"), sheet["G5"].value) == (True, "needs review")  # I3 how
    assert (sheet["H3"].value, sheet["I3"].value, _marked(sheet, "H3")) == (None, None, False)  # no transfer, nothing to mark
    assert summary.marked_cells == 18  # implementations 3, tree 5, comparison 3, questions 2, physics 1, overview 2 titles, 2 classifications


def _with_bibliography(work: dict[str, Any]) -> None:
    """Give Alpha's stored data a title-page bibliography (another version) that its label and authors agree with."""
    byline = {**VERIFIED, "source": {"artifact": "pdf", "ref": f"{ALPHA}.pdf"}}
    bibliography = {"version": "other", "names": [{"family": "Alpha"}], "byline": byline}
    work["metadata"].update(citation_label="Alpha (2020)", authors=["Alpha"], bibliography=bibliography)


def _overview(folder: Path, name: str) -> tuple[xlsx.XlsxSummary, Worksheet]:
    """Build the workbook into a new file next to the folder and return the summary and the reopened overview."""
    out = folder.parent / name
    return xlsx.build_xlsx(folder, out, folder.parent / "cache"), load_workbook(out)["Overview"]


def test_the_overview_marks_a_title_unless_the_whole_bibliography_is_checked(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, _with_bibliography)
    _edit_work(folder, BETA, lambda work: work.update(implementations=[]))  # no statement, still a title that shows its status
    missing, sheet = _overview(folder, "missing.xlsx")
    assert (_marked(sheet, "C3"), _marked(sheet, "C4"), sheet["M4"].value) == (True, True, 0)
    paths = ", ".join(sorted(schema.BIBLIOGRAPHIC_PATHS))
    assert dict(missing.unchecked_bibliographies) == {ALPHA: f"missing or stale checks of {paths}", BETA: "no PDF declared"}
    for path in sorted(schema.BIBLIOGRAPHIC_PATHS):
        _check(folder, path)
    current, sheet = _overview(folder, "current.xlsx")
    assert (sheet["C3"].value, _marked(sheet, "C3"), _marked(sheet, "C4")) == ("Title Alpha 2020", False, True)
    assert dict(current.unchecked_bibliographies) == {BETA: "no PDF declared"}
    _edit_work(folder, ALPHA, lambda work: work["metadata"].update(title="Changed title"))  # its title check no longer recomputes
    stale, sheet = _overview(folder, "stale.xlsx")
    assert _marked(sheet, "C3")
    assert stale.unchecked_bibliographies[ALPHA] == "missing or stale checks of metadata.title"


def test_the_overview_names_a_title_verified_by_agent_on_its_page_images(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, _with_bibliography)
    for path in sorted(schema.BIBLIOGRAPHIC_PATHS):
        _check(folder, path, images=True)
    summary, sheet = _overview(folder, "agent.xlsx")
    shown = (sheet["C3"].value, _marked(sheet, "C3"), ALPHA in summary.unchecked_bibliographies)
    assert shown == ("Title Alpha 2020 [verified by agent]", False, False)
    _check(folder, "metadata.title")  # one check on the page texts beside three on the images
    mixed, sheet = _overview(folder, "mixed.xlsx")
    assert (_marked(sheet, "C3"), mixed.unchecked_bibliographies[ALPHA]) == (True, checks.MIXED_EVIDENCE)


def test_the_summary_names_why_each_pdf_has_no_current_binding(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    (folder / "pdfs" / f"{ALPHA}.pdf").write_bytes(_pdf(("Other",)))  # other bytes than the record names
    _edit_work(folder, BETA, lambda work: work["metadata"].update(pdf={"name": f"{BETA}.pdf", "sha256": "0" * 64}))  # declared, not filed
    reasons = _overview(folder, "demo.xlsx")[0].unchecked_bibliographies
    assert f"has sha256 {hashlib.sha256(_pdf(('Other',))).hexdigest()}" in reasons[ALPHA]
    assert reasons[BETA].endswith(f"{BETA}.pdf is missing")


def test_a_pdf_that_pdfium_cannot_read_leaves_its_title_marked_and_the_build_renders(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    (folder / "pdfs" / f"{ALPHA}.pdf").write_bytes(b"no PDF")
    _edit_work(folder, ALPHA, lambda work: work["metadata"]["pdf"].update(sha256=hashlib.sha256(b"no PDF").hexdigest()))  # the record names them
    summary, sheet = _overview(folder, "demo.xlsx")
    assert _marked(sheet, "C3")
    assert summary.unchecked_bibliographies[ALPHA].startswith(f"PDF {ALPHA}.pdf cannot be read: ")


@pytest.mark.parametrize(
    ("rechecked", "status", "word", "marked"),
    [
        (True, "verified_normalized", "checked", False),
        (False, "verified_normalized", "verified (normalized)", True),
        (False, "no_text", "no text", True),
    ],
)
def test_every_statement_sheet_marks_unless_the_implementation_is_checked(
    tmp_path: Path, status: str, word: str, *, rechecked: bool, marked: bool
) -> None:
    folder = _write_project(tmp_path / "project")
    statement = {"text": "Stated.", "locator": {**VERIFIED, "status": status}}
    _edit_work(folder, ALPHA, lambda work: work["implementations"][0].update(how=statement, transfer=statement))  # I1: its check no longer recomputes
    if rechecked:
        _check(folder, "implementations[I1]")
    workbook = _build(folder)
    for name, pairs in STATEMENT_COLUMNS.items():
        sheet = workbook[name]
        for column, status_column in pairs:
            cell = f"{column}3"
            assert (sheet[cell].value, _marked(sheet, cell), sheet[f"{status_column}3"].value) == ("Stated.", marked, word), (name, cell)


@pytest.mark.parametrize("name", ["=1+1", "#N/A"])
def test_a_text_like_a_formula_or_an_error_value_stays_a_string(tmp_path: Path, name: str) -> None:
    cell = _build(_write_project(tmp_path / "project", second_name=name))["Implementations"]["D4"]
    assert (cell.value, cell.data_type) == (name, "s")


def test_characters_outside_xml_are_dropped_from_texts_and_link_targets(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, lambda work: work["metadata"].update(title="Title\U0000fffe one\x01", doi="10.1000/\U0000ffffx"))
    sheet = _build(folder)["Overview"]
    assert (sheet["C3"].value, sheet["H3"].value, sheet["H3"].hyperlink.target) == ("Title one", "10.1000/x", "https://doi.org/10.1000/x")


@pytest.mark.parametrize("text", ["x" * 32_768, "\U0001f600" * 16_384], ids=["ascii", "astral"])  # 32,768 UTF-16 code units each
def test_a_text_beyond_the_cell_limit_refuses_the_build(tmp_path: Path, text: str) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, lambda work: work["implementations"][0]["how"].update(text=text))  # I1
    with pytest.raises(ValueError, match=rf"sheet 'Implementations', cell F3 \(work {ALPHA}, implementation I1\)"):
        _build(folder)
    assert not (tmp_path / "demo.xlsx").exists()


def test_headers_and_status_words_follow_the_project_language(tmp_path: Path) -> None:
    workbook = _build(_write_project(tmp_path / "project", language="de"))
    assert workbook.sheetnames == ["Übersicht", "Umsetzungen", "Methodenbaum", "Ansatzvergleich", "Forschungsfragen", "Originalphysik"]
    sheet = workbook["Umsetzungen"]
    assert [sheet["A2"].value, sheet["F2"].value, sheet["G2"].value] == ["Schlüssel", "Wie", "Status Wie"]
    assert (sheet["G3"].value, sheet["G4"].value) == ("geprüft", "ungeprüft")  # I1 checked, I2 by its locator status
    assert "aktuelle PDF" in workbook["Übersicht"]["A1"].value
    assert workbook["Übersicht"]["M2"].value == "Ungeprüfte Aussagen"
    assert [row[0] for row in workbook["Forschungsfragen"].iter_rows(min_row=3, values_only=True)][-1] == "(andere)"


def test_two_builds_have_equal_content_and_fixed_document_times(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    first, second, cache = tmp_path / "first.xlsx", tmp_path / "second.xlsx", tmp_path / "cache"
    assert xlsx.build_xlsx(folder, first, cache) == xlsx.build_xlsx(folder, second, cache)
    one, two = load_workbook(first), load_workbook(second)
    assert one.sheetnames == two.sheetnames
    for name in one.sheetnames:
        assert list(one[name].values) == list(two[name].values)
        assert one[name].freeze_panes == "A3"
    assert one.properties.created == one.properties.modified == two.properties.modified == datetime(2000, 1, 1)  # noqa: DTZ001 - the fixed document time


def test_an_existing_output_is_refused_and_leaves_no_temporary_file(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    out = tmp_path / "out" / "demo.xlsx"
    out.parent.mkdir()
    out.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        xlsx.build_xlsx(folder, out, tmp_path / "cache")
    assert out.read_text(encoding="utf-8") == "keep"
    assert [path.name for path in out.parent.iterdir()] == ["demo.xlsx"]


def test_a_destination_that_is_a_dangling_symbolic_link_refuses_the_build_before_anything_is_staged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _write_project(tmp_path / "project")
    (folder / "outputs").mkdir()
    out = folder / "outputs" / "demo.xlsx"
    out.symlink_to(tmp_path / "external" / "demo.xlsx")  # it leads outside every project, so no owner is found through it

    def staged(*_: object, **__: object) -> None:
        pytest.fail("the build staged its workbook beside the link, in the project folder")

    monkeypatch.setattr(common_files, "write_new_bytes", staged)
    with pytest.raises(FileExistsError):
        xlsx.build_xlsx(folder, out, tmp_path / "cache")
    assert (out.is_symlink(), [path.name for path in (folder / "outputs").iterdir()]) == (True, ["demo.xlsx"])


def _mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, table: str) -> None:
    mounts = tmp_path / "mounts"
    mounts.write_text(table, encoding="utf-8")
    monkeypatch.setattr(locks, "MOUNTS", mounts)


@pytest.mark.parametrize("other", [False, True], ids=["free", "held-by-another-process"])
def test_a_build_into_a_project_folder_holds_its_lock_from_the_load_and_publishes_through_its_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, other: bool
) -> None:
    folder = _write_project(tmp_path / "project")
    _mounts(tmp_path, monkeypatch, "rootfs / ext4 rw 0 0\n")
    (folder / "outputs").mkdir()
    (tmp_path / "linked").symlink_to(folder / "outputs", target_is_directory=True)  # a symlinked parent leads into the project
    out, slot = tmp_path / "linked" / "demo.xlsx", folder / locks.SLOT
    slot.write_bytes(b"what a killed writer left")
    load = store.load_project

    def loading(path: Path) -> store.Project:
        with pytest.raises(locks.LockError, match="is held"), locks.hold_project(folder, "a probe"):
            pass
        return load(path)

    monkeypatch.setattr(xlsx.store, "load_project", loading)
    if other:
        with held(folder / locks.PROJECT_LOCK), pytest.raises(locks.LockError, match="is held"):
            xlsx.build_xlsx(folder, out, tmp_path / "cache")
        assert (out.exists(), slot.exists()) == (False, True)  # a refused build clears no slot
        return
    xlsx.build_xlsx(folder, out, tmp_path / "cache")
    assert (load_workbook(out).sheetnames[0], slot.exists()) == ("Overview", False)


def _other(tmp_path: Path) -> Path:
    """Return another project folder with an empty `works/` and `reports/`, whose lock no build of the test holds."""
    other = tmp_path / "other"
    for name in ("works", "reports"):
        (other / name).mkdir(parents=True)
    (other / locks.PROJECT_FILE).write_text("name: other\n", encoding="utf-8")
    return other


def test_a_cache_inside_a_project_refuses_the_build_before_its_lock_also_when_no_pdf_reaches_the_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, other = _write_project(tmp_path / "project"), _other(tmp_path)
    for path in (folder / "works").iterdir():  # no work, so no PDF lookup would reach the cache
        path.unlink()
    _mounts(tmp_path, monkeypatch, "rootfs / ext4 rw 0 0\n")
    (folder / "outputs").mkdir()
    with pytest.raises(locks.LockError, match="inside the project folder"):
        xlsx.build_xlsx(folder, folder / "outputs" / "demo.xlsx", other / "reports")
    assert (os.path.lexists(folder / locks.PROJECT_LOCK), list((folder / "outputs").iterdir())) == (False, [])


def test_a_process_temporary_folder_inside_a_project_refuses_the_build_before_anything_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, other = _write_project(tmp_path / "project"), _other(tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", str(other / "works"))  # TMPDIR: openpyxl stages each sheet there
    out = tmp_path / "out" / "demo.xlsx"
    out.parent.mkdir()
    with pytest.raises(locks.LockError, match="inside the project folder"):
        xlsx.build_xlsx(folder, out, tmp_path / "cache")
    assert (list((other / "works").iterdir()), out.exists()) == ([], False)


def test_a_build_into_a_project_folder_on_a_remote_file_system_is_refused_before_any_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = _write_project(tmp_path / "project")
    _mounts(tmp_path, monkeypatch, f"rootfs / ext4 rw 0 0\nserver:/share {folder.resolve()} nfs4 rw 0 0\n")
    with pytest.raises(locks.LockError, match="nfs4"):
        xlsx.build_xlsx(folder, folder / "demo.xlsx", tmp_path / "cache")
    assert not (folder / locks.PROJECT_LOCK).exists()
    assert not (folder / "demo.xlsx").exists()
