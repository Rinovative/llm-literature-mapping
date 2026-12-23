"""Tests of the workbook output: what a row of each of the six sheets stands for, the marking of unverified statements, headers and writing.

Responsibilities:
  - Build one small synthetic project (two works, three implementations, a block in two method groups, a group without a guiding
    question, a question that equals a guiding question and one that does not, Alpha identified from OpenAlex with its
    implementation I1 verified) and read the built workbook back with openpyxl; single tests first edit one work or
    taxonomy file of their own copy
  - Check what each sheet holds, in order: overview with its links and counts (a matrix scope that is not verified
    included, a verified one not), a sub-theme's cell after its cluster's label and a PDF link through its folder below
    `pdfs/` (percent-encoded; the name alone for a record without its file), its area and contribution columns by
    default and the chosen `xlsx_columns` in their order, implementations with the labels of all assignments, method
    tree in block order, approach comparison, research questions with one group per guiding-question name (by the
    question's name, else by the first assignment) and the group of the others, and the aspects
  - Check the aspects' name: the default word of the project language, the project's `aspects_label` as sheet and column
    titles (also « in transfer», a name starting with "=" a string header and no formula), a project without aspect
    codes (no aspects sheet, no aspect columns, the other cells in place) and that a sheet without rows is left out,
    the overview always staying
  - Check the status marking on every statement-bearing sheet (italic grey text and the status word next to it, none on a
    verified implementation), the overview title marked with its label unless the bibliography was found, the summary's
    counts of `unverified` and `missing` items and its works not found, texts that look like a formula or an error value
    staying strings, XML-invalid characters dropped from texts and link targets, the refusal of a text beyond the cell
    limit, the headers in both project languages, and equal bytes and fixed document times from two builds a day apart
  - Check the dark look (a dark fill on legend row, header and every row cell, light and marked text in their colours)
    and that a light build keeps Excel's look
  - Check that an excluded work leaves the rows of every sheet and the summary
  - Check that a process temporary folder (TMPDIR) inside another project refuses the build before anything is written
    there

Design principles:
  - The project folder is written by `write_record` from validated dictionaries, so the build reads what the store loads
  - Assertions name sheet names and cell values by language table entries only where the language is the tested contract

This module does NOT:
  - Test the project store, the record schema, the column widths or the lock and publication of a build
    (test_outputs_build)
"""

import hashlib
import tempfile
import time
from collections.abc import Callable
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet
from pydantic import BaseModel

from literature_evidence_map.common import common_locks as locks
from literature_evidence_map.common import common_paths as paths
from literature_evidence_map.outputs import outputs_xlsx as xlsx
from literature_evidence_map.project import project_pdfs as pdfs
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store

ALPHA, BETA = "2020_Alpha_Network", "2021_Beta_Method"
SOURCE = {"artifact": "pdf", "ref": "p4"}
VERIFIED = {"page": 4, "place": "Section 3", "quote": "The model conserves mass.", "status": "verified", "source": SOURCE}
NEEDS_REVIEW = {"quote": "A quote that is similar.", "status": "needs_review", "source": SOURCE}
UNVERIFIED = {"status": "unverified", "source": {"artifact": "graph", "ref": "ideas/I2"}}
SETTINGS: dict[str, Any] = {
    "schema_version": 3,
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
            {"id": "T2", "name": "Question two", "task": "t2", "description": "d"},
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
            {"id": "A1", "name": "Block one", "description": "d", "hierarchy": []},
            {"id": "A2", "name": "Block two", "description": "d", "hierarchy": []},
        ],
    ),
    "method_families": (schema.CodeLabel, [{"code": "F1", "label": "Family"}]),
    "aspects": (schema.CodeLabel, [{"code": "P1", "label": "Mass"}, {"code": "P2", "label": "Energy"}]),
    "keywords": (schema.KeywordGroup, [{"group": "Data", "terms": ["grid"]}]),
}
# Statement and status column of each statement on the statement-bearing sheets; their first data row shows I1.
STATEMENT_COLUMNS: dict[str, tuple[str, ...]] = {
    "Implementations": ("FG", "HI"),
    "Method tree": ("FG",),
    "Approach comparison": ("EF", "GH"),
    "Research questions": ("FG",),
    "Aspects": ("EF",),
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
        "assignments": [{"block": block, "question": {"A1": "T1", "A2": "T2"}[block]} for block in blocks],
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
    store.write_record(folder / "records" / "taxonomy" / f"{name}.yaml", [TAXONOMY[name][0].model_validate(entry) for entry in entries])


def _write_project(folder: Path, language: str = "en", second_name: str = "Impl two") -> Path:
    """Write the project folder and file Alpha's PDF."""
    for name in ("records/taxonomy", "records/works", "records/resources", "pdfs"):
        (folder / name).mkdir(parents=True)
    (folder / "pdfs" / f"{ALPHA}.pdf").write_bytes(_PDF)
    store.write_record(folder / "records" / "project.yaml", schema.ProjectSettings.model_validate({**SETTINGS, "language": language}))
    _exclude(folder)
    for name, (_, entries) in TAXONOMY.items():
        _write_taxonomy(folder, name, entries)
    alpha = _work(
        ALPHA,
        "Alpha 2020",
        [
            _implementation("I1", "Impl one", "Question one", VERIFIED, ["A1", "A2"], aspects=["P1"]),
            _implementation("I2", second_name, "Free text", UNVERIFIED, ["A1"], transfer={"text": "Transfers.", "locator": UNVERIFIED}),
        ],
        claims={"result": {"text": "It works.", "locator": UNVERIFIED}},
        links={
            "code": [{"label": "Repo", "url": "https://example.org/code"}, {"label": "Training", "url": "https://example.org/train"}],
            "weights": [{"label": "Weights", "url": "https://example.org/weights"}],
        },
    )
    alpha["metadata"].update(doi="10.1000/x", pdf={"name": f"{ALPHA}.pdf", "sha256": hashlib.sha256(_PDF).hexdigest()})
    alpha["metadata"]["identified_from"] = {"artifact": "openalex", "ref": "W1"}
    beta = _work(BETA, "Beta 2021", [_implementation("I3", "Impl three", "Question two", NEEDS_REVIEW, ["A2"], aspects=["P1", "P2"])])
    for key, data in ((ALPHA, alpha), (BETA, beta)):
        store.write_record(folder / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(data))
    return folder


def _edit_work(folder: Path, key: str, edit: Callable[[dict[str, Any]], object]) -> None:
    """Apply an edit to the stored data of a work and write the work back through validation."""
    path = folder / "records" / "works" / f"{key}.yaml"
    data = schema.Work.model_validate(store.read_yaml(path)).model_dump(mode="json")  # with the sections the file leaves out
    edit(data)
    store.write_record(path, schema.Work.model_validate(data))


def _pdf_paths(folder: Path) -> dict[str, str]:
    """Return each file's path below the project's `pdfs/` by its name, as `build` passes it."""
    return {name: path.relative_to(folder / "pdfs").as_posix() for name, path in pdfs.pdf_files(folder).items()}


def _built(folder: Path, *, dark: bool = False) -> tuple[xlsx.XlsxSummary, Workbook]:
    """Build the workbook of a project folder and return its summary and the workbook reopened from its bytes."""
    data, summary = xlsx.build_xlsx(store.load_project(folder), _pdf_paths(folder), dark=dark)
    return summary, load_workbook(BytesIO(data))


def _build(folder: Path) -> Workbook:
    """Build the workbook of a project folder and return it reopened."""
    return _built(folder)[1]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[xlsx.XlsxSummary, Workbook]:
    """Return the summary and the reopened workbook of the English project."""
    return _built(_write_project(tmp_path_factory.mktemp("built") / "project"))


def _rows(sheet: Worksheet, *columns: int) -> list[tuple[Any, ...]]:
    """Return the data rows of a sheet (below legend and header) restricted to the 1-based columns."""
    return [tuple(row[column - 1] for column in columns) for row in sheet.iter_rows(min_row=3, values_only=True)]


def _marked(sheet: Worksheet, coordinate: str) -> bool:
    """Return whether a cell carries the status marking, italic grey text."""
    font = sheet[coordinate].font
    return bool(font.italic) and str(font.color.rgb).endswith("808080")


def test_overview_has_a_row_per_work_with_links_and_counts(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    sheet = workbook["Overview"]
    assert summary.rows["Overview"] == 2
    assert _rows(sheet, 1, 2, 3, 4, 5, 6, 14, 15) == [
        (ALPHA, "Alpha 2020", 2020, "Core", "Cluster 1", "grid", 2, 3),
        (BETA, "Beta 2021", 2021, "Core", "Cluster 1", "grid", 1, 1),
    ]
    assert sheet["J3"].hyperlink.target == "https://doi.org/10.1000/x"
    assert (sheet["K3"].value, sheet["K3"].hyperlink.target) == (f"{ALPHA}.pdf", f"../pdfs/{ALPHA}.pdf")
    code = "https://example.org/code"
    assert (sheet["L3"].value, sheet["L3"].hyperlink.target) == (f"{code}; https://example.org/train", code)  # every URL, linked to the first
    assert (sheet["M3"].value, sheet["M3"].hyperlink.target) == ("https://example.org/weights", "https://example.org/weights")
    assert [sheet[f"{column}4"].value for column in "JKLM"] == [None] * 4


def test_overview_names_a_sub_theme_after_its_cluster_and_links_a_pdf_through_its_folder(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _write_taxonomy(folder, "topic_clusters", [*TAXONOMY["topic_clusters"][1], {"key": "c1a", "label": "Sub one", "short": "S1", "parent": "c1"}])
    _edit_work(folder, ALPHA, lambda work: work["classification"].update(cluster="c1a"))
    _edit_work(folder, BETA, lambda work: work["metadata"].update(pdf={"name": f"{BETA}.pdf"}))  # a record without its file
    pdfs.file_pdfs(folder, store.load_project(folder))
    sheet = _build(folder)["Overview"]  # Beta's cluster comes before Alpha's sub-theme
    assert [sheet["A3"].value, sheet["A4"].value] == [BETA, ALPHA]
    assert [sheet["E3"].value, sheet["E4"].value] == ["Cluster 1", "Cluster 1 \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} Sub one"]
    assert (sheet["K4"].value, sheet["K4"].hyperlink.target) == (f"{ALPHA}.pdf", f"../pdfs/01_C1/01.01_S1/{ALPHA}.pdf")
    assert (sheet["K3"].value, sheet["K3"].hyperlink) == (f"{BETA}.pdf", None)
    data, _ = xlsx.build_xlsx(store.load_project(folder), {f"{ALPHA}.pdf": f"Topic #1/{ALPHA}.pdf"}, dark=False)  # a path that needs encoding
    assert load_workbook(BytesIO(data))["Overview"]["K4"].hyperlink.target == f"../pdfs/Topic%20%231/{ALPHA}.pdf"


def test_overview_shows_area_and_contribution_by_default_and_follows_chosen_columns(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, lambda work: work["classification"].update(area="Diffusion models", contribution="procedure"))
    _edit_work(folder, ALPHA, lambda work: work["display"].update(description="Couples two networks. Then more."))
    sheet = _build(folder)["Overview"]
    headers = [cell.value for cell in sheet[2]]
    assert headers[:9] == ["Key", "Citation label", "Year", "Tier", "Cluster", "Method", "Area", "Contribution", "Title"]
    assert [sheet["G3"].value, sheet["H3"].value, sheet["G4"].value, sheet["H4"].value] == ["Diffusion models", "Procedure", None, None]
    chosen = schema.Presentation(xlsx_columns=["contribution", "citation", "mechanism"])
    store.write_record(folder / "records" / "project.yaml", store.load_project(folder).settings.model_copy(update={"presentation": chosen}))
    sheet = _build(folder)["Overview"]
    assert [cell.value for cell in sheet[2]][:5] == ["Key", "Contribution", "Citation label", "Mechanism", "Title"]
    assert [sheet[f"{column}3"].value for column in "BCDE"] == ["Procedure", "Alpha 2020", "Couples two networks.", "Title Alpha 2020"]


def test_overview_has_no_tier_column_in_a_project_without_tiers(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    for key in (ALPHA, BETA):
        _edit_work(folder, key, lambda work: work["classification"].pop("tier"))
    store.write_record(folder / "records" / "project.yaml", store.load_project(folder).settings.model_copy(update={"tiers": []}))
    sheet = _build(folder)["Overview"]
    headers = [cell.value for cell in sheet[2]]
    assert "Tier" not in headers
    assert headers[2:4] == ["Year", "Cluster"]
    assert [sheet["D3"].value, sheet["M3"].value, sheet["N3"].value, sheet["O3"].value] == ["Cluster 1", 2, 3, None]  # one column fewer


@pytest.mark.parametrize(("locator", "count"), [(NEEDS_REVIEW, 4), (VERIFIED, 3)])
def test_overview_counts_a_matrix_scope_unless_it_is_verified(tmp_path: Path, locator: dict[str, Any], count: int) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, lambda work: work["matrix"].update(scope={"text": "Scope.", "locator": locator}))
    assert _build(folder)["Overview"]["O3"].value == count  # I2 how and transfer, the claim and a scope not verified


def test_implementations_have_a_row_each(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    assert summary.rows["Implementations"] == 3
    rows = _rows(workbook["Implementations"], 1, 3, 5, 10, 11, 12)
    assert rows == [
        (ALPHA, "I1", "Block one; Block two", "Mass", "Section 3", 4),
        (ALPHA, "I2", "Block one", None, None, None),
        (BETA, "I3", "Block two", "Mass; Energy", None, None),
    ]


def _exclude(folder: Path, *keys: str) -> None:
    """Record the exclusions of a project as `store` does, none without a key."""
    store.write_record(folder / "records" / "exclusions.yaml", [schema.Exclusion(id=key, reason="off topic") for key in keys])


def test_an_excluded_work_leaves_every_sheet(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _exclude(folder, BETA)
    summary, workbook = _built(folder)
    assert [row[0] for row in _rows(workbook["Overview"], 1)] == [ALPHA]
    citations = {"Implementations": 2, "Method tree": 4, "Approach comparison": 2, "Research questions": 3, "Aspects": 2}
    assert {row[0] for sheet, column in citations.items() for row in _rows(workbook[sheet], column)} == {"Alpha 2020"}
    assert (summary.rows["Implementations"], summary.not_found) == (2, ())


def test_implementations_join_the_labels_of_all_assignments(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    blocks = [{"id": block, "name": "Block", "description": "d", "hierarchy": []} for block in ("A1", "A2")]
    _write_taxonomy(folder, "building_blocks", blocks)  # two blocks with one label
    assert _rows(_build(folder)["Implementations"], 3, 5)[0] == ("I1", "Block; Block")


def test_implementations_name_a_block_assigned_for_two_questions_once(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, lambda data: data["implementations"][0]["assignments"].append({"block": "A1", "question": "T2"}))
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


def test_comparison_has_a_row_per_assignment_grouped_by_block_with_the_name_of_its_question(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    assert summary.rows["Approach comparison"] == 4
    assert _rows(workbook["Approach comparison"], 1, 3, 4) == [
        ("Block one", "Impl one", "Question one"),
        ("Block one", "Impl two", "Question one"),
        ("Block two", "Impl one", "Question two"),
        ("Block two", "Impl three", "Question two"),
    ]


def test_questions_group_by_the_name_else_by_the_first_assignment(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    assert summary.rows["Research questions"] == 3
    assert _rows(workbook["Research questions"], 1, 2, 4, 5) == [
        ("Question one", None, "Impl one", "Block one; Block two"),
        ("Question one", "Free text", "Impl two", "Block one"),  # assigned to T1, its text names no question (any more)
        ("Question two", None, "Impl three", "Block two"),
    ]


def test_the_question_name_wins_over_the_assignment_and_a_text_without_either_is_other(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, lambda work: work["implementations"][0].update(question="Question two"))  # I1, first assigned to T1
    _edit_work(folder, ALPHA, lambda work: work["implementations"][1].update(assignments=[]))
    assert _rows(_build(folder)["Research questions"], 1, 2, 4) == [
        ("Question two", None, "Impl one"),
        ("Question two", None, "Impl three"),
        ("(other)", "Free text", "Impl two"),
    ]


def test_questions_give_a_name_shared_by_two_guides_one_group(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    guides = [*TAXONOMY["guiding_questions"][1], {"id": "T3", "name": "Question one", "task": "t3", "description": "d"}]
    _write_taxonomy(folder, "guiding_questions", guides)
    assert _rows(_build(folder)["Research questions"], 1, 4) == [
        ("Question one", "Impl one"),
        ("Question one", "Impl two"),
        ("Question two", "Impl three"),
    ]


def test_aspects_have_a_row_per_implementation_with_a_tag(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    assert summary.rows["Aspects"] == 2
    assert _rows(workbook["Aspects"], 1, 3, 4) == [("Mass", "Impl one", "Section 3"), ("Mass; Energy", "Impl three", None)]
    assert [cell.value for cell in workbook["Aspects"][2]][:2] == ["Aspects tag", "Work"]
    assert [workbook["Implementations"]["J2"].value, workbook["Approach comparison"]["I2"].value, workbook["Approach comparison"]["J2"].value] == [
        "Aspects",
        "Aspects",
        "Aspects in transfer",
    ]


def test_the_aspects_take_the_projects_name_for_sheet_and_columns(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    settings = store.load_project(folder).settings.model_copy(update={"aspects_label": "Criteria"})
    store.write_record(folder / "records" / "project.yaml", settings)
    summary, workbook = _built(folder)
    assert workbook.sheetnames[-1] == "Criteria"
    assert summary.rows["Criteria"] == 2
    assert "Aspects" not in summary.rows
    assert [cell.value for cell in workbook["Criteria"][2]][:2] == ["Criteria tag", "Work"]
    assert [workbook["Implementations"]["J2"].value, workbook["Approach comparison"]["I2"].value, workbook["Approach comparison"]["J2"].value] == [
        "Criteria",
        "Criteria",
        "Criteria in transfer",
    ]
    assert _rows(workbook["Implementations"], 10)[0] == ("Mass",)  # the cells are those of the unnamed project


def test_a_header_from_the_projects_name_stays_a_string_and_no_formula(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    settings = store.load_project(folder).settings.model_copy(update={"aspects_label": "=Criteria"})
    store.write_record(folder / "records" / "project.yaml", settings)
    header = _built(folder)[1]["Implementations"]["J2"]
    assert (header.value, header.data_type) == ("=Criteria", "s")


def test_a_project_without_aspect_codes_has_no_aspects_sheet_and_no_aspect_columns(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    _write_taxonomy(folder, "aspects", [])
    for key in (ALPHA, BETA):
        _edit_work(folder, key, lambda work: [item.pop("aspects", None) for item in work["implementations"]])
    summary, workbook = _built(folder)
    assert workbook.sheetnames == ["Overview", "Implementations", "Method tree", "Approach comparison", "Research questions"]
    assert list(summary.rows) == workbook.sheetnames
    implementations, comparison = workbook["Implementations"], workbook["Approach comparison"]
    assert [cell.value for cell in implementations[2]][5:] == ["How", "How status", "Transfer", "Transfer status", "Place", "Page"]
    assert [cell.value for cell in comparison[2]] == [
        "Block",
        "Work",
        "Implementation",
        "Question",
        "How",
        "How status",
        "Transfer",
        "Transfer status",
    ]
    assert _rows(implementations, 1, 10, 11)[0] == (ALPHA, "Section 3", 4)  # place and page followed the removed column
    assert _rows(comparison, 3, 8)[1] == ("Impl two", "missing")  # the cells of the sheet kept their alignment


def test_a_sheet_without_rows_is_left_out_and_the_overview_always_stays(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project")
    for key in (ALPHA, BETA):
        _edit_work(folder, key, lambda work: [item.pop("aspects", None) for item in work["implementations"]])
    summary, workbook = _built(folder)  # the codes stay in the taxonomy: the sheet is empty and so left out, its columns stay
    assert "Aspects" not in workbook.sheetnames
    assert "Aspects" in [cell.value for cell in workbook["Implementations"][2]]
    assert "Aspects" not in summary.rows
    for key in (ALPHA, BETA):
        _edit_work(folder, key, lambda work: work.update(implementations=[]))
    summary, workbook = _built(folder)
    assert (workbook.sheetnames, dict(summary.rows)) == (["Overview"], {"Overview": 2})


def test_statements_that_are_not_verified_are_marked_with_their_status(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    sheet = workbook["Implementations"]
    assert (_marked(sheet, "F3"), sheet["G3"].value) == (False, "verified")  # I1 how
    assert (_marked(sheet, "F4"), sheet["G4"].value, _marked(sheet, "H4"), sheet["I4"].value) == (True, "missing", True, "missing")  # I2
    assert (_marked(sheet, "F5"), sheet["G5"].value) == (True, "unverified")  # I3 how, a quote that needs review
    assert (sheet["H3"].value, sheet["I3"].value, _marked(sheet, "H3")) == (None, None, False)  # no transfer, nothing to mark
    assert summary.marked_cells == 15  # implementations 3, tree 5, comparison 3, questions 2, aspects 1, Beta's title
    assert (summary.unverified, summary.missing) == (1, 2)  # I3; Alpha's claim and I2, each item once


def test_the_overview_marks_the_title_of_a_work_not_found_with_its_label(built: tuple[xlsx.XlsxSummary, Workbook]) -> None:
    summary, workbook = built
    sheet = workbook["Overview"]
    assert (sheet["I3"].value, _marked(sheet, "I3")) == ("Title Alpha 2020", False)  # identified from OpenAlex
    assert (sheet["I4"].value, _marked(sheet, "I4")) == ("Title Beta 2021 [not found in OpenAlex or Crossref]", True)
    assert summary.not_found == (BETA,)


def test_a_dark_workbook_fills_every_table_cell_and_a_light_one_keeps_excels_look(tmp_path: Path, built: tuple[Any, Workbook]) -> None:
    dark = _built(_write_project(tmp_path / "project"), dark=True)[1]["Implementations"]
    light = built[1]["Implementations"]
    for coordinate in ("A1", "B1", "A2", "F3", "F5", "H3"):  # legend, legend row, header, plain, marked and empty row cells
        assert (dark[coordinate].fill.fill_type, str(dark[coordinate].fill.fgColor.rgb)) == ("solid", "00262626")
        assert light[coordinate].fill.fill_type is None
    assert (str(dark["F3"].font.color.rgb), str(dark["F5"].font.color.rgb), dark["F5"].font.italic) == ("00F2F2F2", "00A6A6A6", True)
    assert not light["F3"].has_style  # a plain cell keeps Excel's default style
    assert _marked(light, "F5")


@pytest.mark.parametrize(("status", "word", "marked"), [("verified_normalized", "verified", False), ("no_text", "unverified", True)])
def test_every_statement_sheet_marks_unless_the_implementation_is_verified(tmp_path: Path, status: str, word: str, *, marked: bool) -> None:
    folder = _write_project(tmp_path / "project")
    statement = {"text": "Stated.", "locator": {**VERIFIED, "status": status}}
    _edit_work(folder, ALPHA, lambda work: work["implementations"][0].update(how=statement, transfer=statement))  # I1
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
    assert (sheet["I3"].value, sheet["J3"].value, sheet["J3"].hyperlink.target) == ("Title one", "10.1000/x", "https://doi.org/10.1000/x")


@pytest.mark.parametrize("text", ["x" * 32_768, "\U0001f600" * 16_384], ids=["ascii", "astral"])  # 32,768 UTF-16 code units each
def test_a_text_beyond_the_cell_limit_refuses_the_build(tmp_path: Path, text: str) -> None:
    folder = _write_project(tmp_path / "project")
    _edit_work(folder, ALPHA, lambda work: work["implementations"][0]["how"].update(text=text))  # I1
    with pytest.raises(ValueError, match=rf"sheet 'Implementations', cell F3 \(work {ALPHA}, implementation I1\)"):
        _build(folder)


def test_headers_and_status_words_follow_the_project_language(tmp_path: Path) -> None:
    folder = _write_project(tmp_path / "project", language="de")
    _edit_work(folder, ALPHA, lambda work: work["implementations"][1].update(assignments=[]))  # I2, whose text names no question
    workbook = _build(folder)
    assert workbook.sheetnames == ["Übersicht", "Umsetzungen", "Methodenbaum", "Ansatzvergleich", "Forschungsfragen", "Aspekte"]
    assert workbook["Ansatzvergleich"]["J2"].value == "Aspekte im Transfer"
    sheet = workbook["Umsetzungen"]
    assert [sheet["A2"].value, sheet["F2"].value, sheet["G2"].value] == ["Schlüssel", "Wie", "Status Wie"]
    assert (sheet["G3"].value, sheet["G5"].value) == ("geprüft", "ungeprüft")  # I1 verified, I3 unverified
    assert "PDF-Text" in workbook["Übersicht"]["A1"].value
    assert workbook["Übersicht"]["O2"].value == "Ungeprüfte Aussagen"
    assert [row[0] for row in workbook["Forschungsfragen"].iter_rows(min_row=3, values_only=True)][-1] == "(andere)"


def test_two_builds_a_day_apart_have_equal_bytes_and_fixed_document_times(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = store.load_project(_write_project(tmp_path / "project"))
    first = xlsx.build_xlsx(project, {}, dark=False)[0]
    clock = time.localtime  # the zip writer's source of every member time, the clock's and a staged file's
    monkeypatch.setattr(time, "localtime", lambda seconds=None: clock((time.time() if seconds is None else seconds) + 86_400))
    assert xlsx.build_xlsx(project, {}, dark=False)[0] == first
    workbook = load_workbook(BytesIO(first))
    assert [workbook[name].freeze_panes for name in workbook.sheetnames] == ["A3"] * 6
    assert workbook.properties.created == workbook.properties.modified == datetime(2000, 1, 1)  # noqa: DTZ001 - the fixed document time


def _other(tmp_path: Path) -> Path:
    """Return another project folder with an empty `works/` and `reports/`, whose lock no build of the test holds."""
    other = tmp_path / "other"
    for name in ("works", "reports"):
        (other / "records" / name).mkdir(parents=True)
    (other / paths.PROJECT_FILE).write_text("name: other\n", encoding="utf-8")
    return other


def test_a_process_temporary_folder_inside_a_project_refuses_the_build_before_anything_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = store.load_project(_write_project(tmp_path / "project"))
    other = _other(tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", str(other / "records" / "works"))  # TMPDIR: openpyxl stages each sheet there
    with pytest.raises(locks.LockError, match="inside the project folder"):
        xlsx.build_xlsx(project, {}, dark=False)
    assert list((other / "records" / "works").iterdir()) == []
