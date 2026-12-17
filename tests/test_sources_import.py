"""Tests of the import of PDFs that no work names, on a tiny synthetic project with a fake transport and no network request.

Responsibilities:
  - Check one import over a folder (a subfolder and a non-PDF file included) and a single file that reaches every
    outcome: `filed`, `no_text`, `unidentified` (no DOI, a DOI of a cited paper outside the title block, a PDF identity
    `mismatch`), `attached` (a work holding the found OpenAlex id), `conflict` (a work holding the found DOI and another
    PDF, two PDFs of the same work) and `created`
  - Check the records and files of that run: the attached work gains only its PDF; the created work's key, PDF name,
    metadata of a first identification, citation label (read back by `parse_citation_label`) and fields; the copied
    PDFs; the report rows and the PDF source list, whose earlier rows stay; and that a second run files both PDFs
  - Check that an invalid record, a target PDF name that holds other bytes and a source row of the work with other values
    write nothing, and that a rerun completes an import interrupted after the PDFs or after the PDF source list
  - Check the conflicts of an attachment (a work found by DOI that stores another OpenAlex id, a PDF name another work
    declares), a citation label that reads back to other authors, a new key beside a legacy id another work retains,
    repeated spaces of an original path in the report, a PDF that PDFium cannot read in the script, a held project lock
    and the script's one-line refusal of it

Design principles:
  - The PDFs are built once per session from page texts (the builder of test_sources_identify), and the project is
    written by `write_record` from small dictionaries, so no fixture file and no real content is versioned
  - The mount table is a file of the test naming the root as local, so the project lock is taken on any machine

This module does NOT:
  - Test the identification rules themselves (the title-block gate, the own-DOI answer, `pdf_identity`; test_sources_identify)
"""

import hashlib
import re
import runpy
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from test_common_locks import held
from test_sources_identify import OPENALEX, SETTINGS, TAXONOMY, FakeApi, _pdf, _set_metadata, _work, oa_work

from src import common
from src.project import project_keys as keys
from src.project import project_schema as schema
from src.project import project_store as store
from src.sources import sources_http as http
from src.sources import sources_import as importer

ALPHA, BETA, GAMMA = "2020_Alpha_Network", "2021_Beta_Method", "2019_Gamma_Model"
NEW_KEY = "2023_Lin_Su_etal_Neural_Operators"
NEW_PDF = f"{NEW_KEY}_for_Fluid_Flow.pdf"
HEADER = "key\tpdf_name\tlegacy_path\tsha256\n"
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "import_pdfs.py"
INBOX = {  # file in the inbox folder: page texts; sorted, so the run takes them in this order
    "a_filed.pdf": ["Alpha Network by A. Smith."],
    "b_blank.pdf": [""],
    "c_no_doi.pdf": ["A Paper Without Identifier by A. Smith."],
    "d_cited.pdf": ["Delta Net by D. Ng. Abstract: we build on doi 10.1000/cited."],
    "e_mismatch.pdf": ["Epsilon Flow, an anonymous preprint, doi 10.1000/epsilon."],
    "f_attach.pdf": ["Beta Method by C. Brown, doi 10.1000/beta."],
    "g_held.pdf": ["Gamma Model for Granular Flows by G. Grey, doi 10.1000/gamma."],
    "sub/h_twin.pdf": ["Zeta Field by Z. Zane, doi 10.1000/zeta."],
    "sub/i_twin.pdf": ["Zeta Field by Z. Zane, doi 10.1000/zeta.", "Supplement."],
}
ELSEWHERE = {  # file in the folder beside the inbox: page texts
    "new.pdf": ["Neural Operators for Fluid Flow by A. Lin, B. Su and C. Wu, doi 10.1000/new."],
    "junior.pdf": ["Operator Learning by Jane Smith,Jr., doi 10.1000/junior."],  # one author whose last word holds a comma
}


def _answer(number: int, title: str, year: int, authors: tuple[str, ...], doi: str) -> tuple[int, dict[str, Any]]:
    return 200, oa_work(number, title, year, authors) | {"doi": f"https://doi.org/{doi}"}


ANSWERS = {
    f"{OPENALEX}/doi:10.1000/cited": _answer(7, "An Earlier Cited Paper", 2010, ("Al Old",), "10.1000/cited"),
    f"{OPENALEX}/doi:10.1000/epsilon": _answer(5, "Epsilon Flow", 2022, ("Eve Stone",), "10.1000/epsilon"),
    f"{OPENALEX}/doi:10.1000/beta": _answer(2, "Beta Method", 2021, ("Cy Brown",), "10.1000/beta"),
    f"{OPENALEX}/doi:10.1000/gamma": _answer(3, "Gamma Model for Granular Flows", 2019, ("Gil Grey",), "10.1000/gamma"),
    f"{OPENALEX}/doi:10.1000/zeta": _answer(6, "Zeta Field", 2020, ("Zoe Zane",), "10.1000/zeta"),
    f"{OPENALEX}/doi:10.1000/new": _answer(8, "Neural  Operators for <i>Fluid</i> Flow", 2023, ("Ann Lin", "Bo Su", "Cy Wu"), "10.1000/new"),
    f"{OPENALEX}/doi:10.1000/junior": _answer(10, "Operator Learning", 2023, ("Jane Smith,Jr.",), "10.1000/junior"),
}


@pytest.fixture(scope="session")
def pdfs() -> dict[str, bytes]:
    """Return the bytes of every PDF beside the project by its path there (`inbox/...` and `elsewhere/...`)."""
    return {f"inbox/{name}": _pdf(pages) for name, pages in INBOX.items()} | {f"elsewhere/{name}": _pdf(pages) for name, pages in ELSEWHERE.items()}


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the project lock is taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


@pytest.fixture
def project(tmp_path: Path, pdfs: dict[str, bytes]) -> Path:
    """Return a project of three works with a PDF source list, an inbox folder, a folder of other PDFs and a cache folder.

    Alpha files the first inbox PDF; Beta holds OpenAlex id W2 and no PDF; Gamma holds the DOI of W3 and another PDF.
    """
    folder = tmp_path / "project"
    for name in ("taxonomy", "works", "resources", "pdfs", "reports"):
        (folder / name).mkdir(parents=True)
    for name in ("cache", "inbox/sub", "elsewhere"):
        (tmp_path / name).mkdir(parents=True)
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name in TAXONOMY:
        (folder / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    for name, data in pdfs.items():
        (tmp_path / name).write_bytes(data)
    (tmp_path / "inbox" / "notes.txt").write_text("not a PDF\n", encoding="utf-8")
    filed = hashlib.sha256(pdfs["inbox/a_filed.pdf"]).hexdigest()
    works = [
        _work(ALPHA, "Alpha Network", pdf=filed),
        _work(BETA, "Beta Method") | {"metadata": {"title": "Beta Method", "citation_label": "Brown (2021)", "openalex_id": "W2"}},
        _work(GAMMA, "Gamma Model for Granular Flows", doi="10.1000/GAMMA", pdf="b" * 64),
    ]
    for work in works:
        store.write_record(folder / "works" / f"{work['key']}.yaml", schema.Work.model_validate(work))
    (folder / "reports" / "pdf_sources.tsv").write_text(f"{HEADER}{ALPHA}\t{ALPHA}.pdf\tlegacy/alpha.pdf\t{filed}\n", encoding="utf-8")
    return folder


def _state(project: Path) -> dict[str, bytes]:
    """Return the bytes of every file of the project by its path, but of the lock file that every run creates and keeps."""
    return {path.relative_to(project).as_posix(): path.read_bytes() for path in project.rglob("*") if path.is_file() and path.name != ".review.lock"}


def _run(project: Path, *paths: str) -> importer.ImportReport:
    """Import the given paths beside the project, by default the inbox folder and then the new work's PDF."""
    given = [project.parent / path for path in paths or ("inbox", "elsewhere/new.pdf")]
    return importer.import_pdfs(project, given, project.parent / "cache", env={}, transport=FakeApi(ANSWERS))


def test_an_import_reaches_every_outcome_writes_the_records_files_and_lists_and_a_second_run_files_them(
    project: Path, pdfs: dict[str, bytes]
) -> None:
    before = store.load_project(project).works
    report = _run(project)
    inbox, new = (project.parent / "inbox").as_posix(), (project.parent / "elsewhere" / "new.pdf").as_posix()
    outcomes = {result.source: (result.outcome, result.key, result.pdf_name) for result in report.pdfs}
    assert outcomes == {
        f"{inbox}/a_filed.pdf": ("filed", ALPHA, f"{ALPHA}.pdf"),
        f"{inbox}/b_blank.pdf": ("no_text", None, None),
        f"{inbox}/c_no_doi.pdf": ("unidentified", None, None),
        f"{inbox}/d_cited.pdf": ("unidentified", None, None),
        f"{inbox}/e_mismatch.pdf": ("unidentified", None, None),
        f"{inbox}/f_attach.pdf": ("attached", BETA, f"{BETA}.pdf"),
        f"{inbox}/g_held.pdf": ("conflict", GAMMA, None),
        f"{inbox}/sub/h_twin.pdf": ("conflict", None, None),
        f"{inbox}/sub/i_twin.pdf": ("conflict", None, None),
        new: ("created", NEW_KEY, NEW_PDF),
    }
    assert [result.source for result in report.pdfs] == list(outcomes)  # input order: the folder sorted, then the file
    reasons = {result.source.rpartition("/")[2]: result.reason for result in report.pdfs}
    assert reasons["c_no_doi.pdf"] == "no DOI in the PDF text"
    assert reasons["d_cited.pdf"] == "DOI 10.1000/cited: PDF DOI rejected: title not in the title block of page 1"
    assert reasons["e_mismatch.pdf"].startswith("PDF identity mismatch with openalex W5: title similarity 100, 0 of 1 author surnames")
    assert reasons["g_held.pdf"] == f"work {GAMMA} holds the PDF {GAMMA}.pdf"
    assert reasons["h_twin.pdf"] == f"identifies the same work W6 as {inbox}/sub/i_twin.pdf"
    works = store.load_project(project).works
    pdf = works[BETA].metadata.pdf
    assert works[BETA].model_copy(update={"metadata": works[BETA].metadata.model_copy(update={"pdf": None})}) == before[BETA]  # only the PDF
    assert pdf == schema.PdfFile(name=f"{BETA}.pdf", sha256=hashlib.sha256(pdfs["inbox/f_attach.pdf"]).hexdigest())
    assert (works[ALPHA], works[GAMMA]) == (before[ALPHA], before[GAMMA])
    created = works[NEW_KEY]
    metadata = created.metadata
    assert (created.legacy_id, created.classification.core, created.display.title) == (NEW_KEY, False, "Neural Operators for Fluid Flow")
    assert (metadata.title, metadata.authors, metadata.year, metadata.doi, metadata.openalex_id) == (
        "Neural Operators for Fluid Flow",  # cleaned: whitespace and markup
        ["Ann Lin", "Bo Su", "Cy Wu"],
        2023,
        "10.1000/new",
        "W8",
    )
    assert (metadata.identified_from, metadata.pdf) == (
        schema.SourceRef(artifact="openalex", ref="W8"),
        schema.PdfFile(name=NEW_PDF, sha256=hashlib.sha256(pdfs["elsewhere/new.pdf"]).hexdigest()),
    )
    assert metadata.citation_label == "Lin, Su et al. (2023)"
    assert keys.parse_citation_label(metadata.citation_label) == keys.CitationAuthors(("Lin", "Su"), et_al=True)
    assert sorted(path.name for path in (project / "pdfs").iterdir()) == sorted([f"{BETA}.pdf", NEW_PDF])
    copied = ((project / "pdfs" / NEW_PDF).read_bytes(), (project / "pdfs" / f"{BETA}.pdf").read_bytes())
    assert copied == (pdfs["elsewhere/new.pdf"], pdfs["inbox/f_attach.pdf"])
    rows = (project / "reports" / "pdf_sources.tsv").read_text(encoding="utf-8").splitlines(keepends=True)
    assert rows[:2] == [HEADER, f"{ALPHA}\t{ALPHA}.pdf\tlegacy/alpha.pdf\t{hashlib.sha256(pdfs['inbox/a_filed.pdf']).hexdigest()}\n"]
    assert rows[2:] == [f"{BETA}\t{BETA}.pdf\t{inbox}/f_attach.pdf\t{pdf.sha256}\n", f"{NEW_KEY}\t{NEW_PDF}\t{new}\t{metadata.pdf.sha256}\n"]
    text = report.path.read_text(encoding="utf-8")
    assert report.path == project / "reports" / "import.md"
    assert f"| `'{new}'` | created | {NEW_KEY} | {NEW_PDF} |  |" in text  # an original path as a literal
    assert f"| `'{inbox}/b_blank.pdf'` | no_text |  |  |  |" in text
    assert "| conflict | 3 |" in text
    state = _state(project)
    again = {result.source: result.outcome for result in _run(project).pdfs}
    assert (again[f"{inbox}/f_attach.pdf"], again[new]) == ("filed", "filed")
    assert {name: data for name, data in _state(project).items() if name != "reports/import.md"} == {
        name: data for name, data in state.items() if name != "reports/import.md"
    }


@pytest.mark.parametrize("failure", ["invalid-record", "existing-pdf", "other-source-row"])
def test_a_refused_import_writes_nothing(project: Path, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    validated: list[set[str]] = []

    def refuse(*records: object) -> None:  # settings, taxonomy, works, resources
        works = records[2]
        assert isinstance(works, Mapping)
        validated.append(set(works))
        msg = "invalid project records"
        raise ValueError(msg)

    if failure == "invalid-record":
        monkeypatch.setattr(store, "validate_records", refuse)
    elif failure == "existing-pdf":
        (project / "pdfs" / f"{BETA}.pdf").write_bytes(b"a stray file of the attached work's PDF name")
    else:  # a row of the attached work with another original path
        with (project / "reports" / "pdf_sources.tsv").open("a", encoding="utf-8") as sources:
            sources.write(f"{BETA}\t{BETA}.pdf\tlegacy/beta.pdf\t{'0' * 64}\n")
    before = _state(project)
    with pytest.raises(FileExistsError if failure == "existing-pdf" else ValueError):
        _run(project)
    assert _state(project) == before
    assert validated == ([{ALPHA, BETA, GAMMA, NEW_KEY}] if failure == "invalid-record" else [])  # the whole project, the new work in it


@pytest.mark.parametrize("failing", ["reports/pdf_sources.tsv", f"works/{BETA}.yaml"], ids=["after-the-pdfs", "after-the-source-list"])
def test_a_rerun_completes_an_import_that_failed_after_a_publication(project: Path, failing: str) -> None:
    twin = shutil.copytree(project, project.parent / "twin")
    _run(twin)  # the same import, not interrupted
    publish = common.files.replace_text

    def fail(path: Path, text: str, *, temporary: str | None = None) -> None:
        if path == project / failing:
            msg = "injected failure"
            raise OSError(msg)
        publish(path, text, temporary=temporary)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(common.files, "replace_text", fail)
        with pytest.raises(OSError, match="injected failure"):
            _run(project)
    assert sorted(path.name for path in (project / "pdfs").iterdir()) == sorted([f"{BETA}.pdf", NEW_PDF])  # published before the failure
    _run(project)
    assert _state(project) == _state(twin)


def test_a_work_found_by_doi_that_stores_another_openalex_id_is_a_conflict(project: Path) -> None:
    _set_metadata(project, BETA, doi="10.1000/beta", openalex_id="W9")  # the DOI of the found work W2, another id
    (result,) = _run(project, "inbox/f_attach.pdf").pdfs
    assert (result.outcome, result.key) == ("conflict", BETA)
    assert re.fullmatch(r"identity conflict: .*W9.*W2", result.reason)


def test_an_attachment_whose_pdf_name_another_work_declares_is_a_conflict(project: Path) -> None:
    pdf = {"name": "2021_Beta_method.pdf", "sha256": "c" * 64}  # its key and a part: Beta's bare PDF name, case-folded
    other = _work("2021_Beta", "Beta") | {"metadata": {"title": "Beta", "citation_label": "Beta (2021)", "pdf": pdf}}
    store.write_record(project / "works" / "2021_Beta.yaml", schema.Work.model_validate(other))
    (result,) = _run(project, "inbox/f_attach.pdf").pdfs
    assert (result.outcome, result.key, result.reason) == ("conflict", BETA, "work 2021_Beta declares the PDF name 2021_Beta_method.pdf")


def test_a_citation_label_that_reads_back_to_other_authors_leaves_the_pdf_unidentified(project: Path) -> None:
    (result,) = _run(project, "elsewhere/junior.pdf").pdfs  # `Smith,Jr. (2023)` reads back as the two authors Smith and Jr.
    assert (result.outcome, result.key) == ("unidentified", None)
    assert result.reason.startswith("no citation label from the found authors: ")
    assert set(store.load_project(project).works) == {ALPHA, BETA, GAMMA}


def test_a_new_key_avoids_a_legacy_id_another_work_retains(project: Path) -> None:
    alpha = store.load_project(project).works[ALPHA]
    store.write_record(project / "works" / f"{ALPHA}.yaml", alpha.model_copy(update={"legacy_id": NEW_KEY}))
    (result,) = _run(project, "elsewhere/new.pdf").pdfs
    assert (result.outcome, result.key) == ("created", "2023a_Lin_Su_etal_Neural_Operators")


def test_the_report_keeps_repeated_spaces_of_an_original_path(project: Path, pdfs: dict[str, bytes]) -> None:
    (project.parent / "elsewhere" / "two  spaces.pdf").write_bytes(pdfs["inbox/c_no_doi.pdf"])
    report = _run(project, "elsewhere/two  spaces.pdf")
    folder = (project.parent / "elsewhere").as_posix()
    assert f"| `'{folder}/two\\x20\\x20spaces.pdf'` | unidentified |" in report.path.read_text(encoding="utf-8")


def test_the_script_reports_a_pdf_that_pdfium_cannot_read_with_its_path(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = project.parent / "elsewhere" / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4\nnot a document\n")
    monkeypatch.setattr(sys, "argv", ["import_pdfs.py", "--project", str(project), "--cache", str(project.parent / "cache"), str(broken)])
    with pytest.raises(SystemExit) as caught:  # any other exception would reach the interpreter as a traceback
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert caught.value.code == 1
    assert f"import failed: PDF {broken} cannot be read" in capsys.readouterr().err


def test_a_held_project_lock_refuses_the_import_before_anything_is_written(project: Path) -> None:
    before = _state(project)
    with held(project / ".review.lock"), pytest.raises(RuntimeError, match=r"\.review\.lock is held"):
        _run(project)
    assert _state(project) == before


def test_the_script_reports_a_held_project_lock_in_one_line(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(http.KEY_VARIABLE, "test-key")  # no key warning on stderr
    monkeypatch.setattr(
        sys, "argv", ["import_pdfs.py", "--project", str(project), "--cache", str(project.parent / "cache"), str(project.parent / "inbox")]
    )
    with held(project / ".review.lock"), pytest.raises(SystemExit) as caught:  # a RuntimeError would reach the interpreter as a traceback
        runpy.run_path(str(SCRIPT), run_name="__main__")
    lines = capsys.readouterr().err.splitlines()
    assert caught.value.code == 1
    assert len(lines) == 1
    assert lines[0].startswith("import failed: ")
    assert ".review.lock is held" in lines[0]
