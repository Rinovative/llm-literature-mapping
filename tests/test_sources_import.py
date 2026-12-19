"""Tests of the flat import of PDFs, on a tiny synthetic project with a fake API and no network request.

Responsibilities:
  - Check each outcome of one import over the project's inbox (a subfolder and a non-PDF file included): a PDF of a
    work without PDF is attached, a PDF of a new work is filed under names from its record with its publication data
    (Crossref's; OpenAlex names no venue to agree on), or without it and the warning as its reported reason when the
    lookup times out, a PDF a work holds is a duplicate, a PDF without an own DOI and one whose title does not match its
    identified work stay where they are with the reason, and a PDF without a usable text layer is listed with the text
    recovery command
  - Check the records, the copied PDFs, the PDF source list (its earlier rows kept) and the report of that import

Design principles:
  - The PDFs are built from page texts (the builder of test_sources_identify) and the project is written by
    `write_record` from small dictionaries, so no fixture file and no real content is versioned
  - The mount table is a file of the test naming the root as local, so the project lock is taken on any machine

This module does NOT:
  - Test the identification rules themselves (test_sources_identify) or the text recovery (test_evidence_text)
"""

import hashlib
from pathlib import Path
from typing import Any

import pytest
from test_sources_identify import CROSSREF, OPENALEX, SETTINGS, TAXONOMY, FakeApi, _pdf, _work, oa_work

from llm_literature_mapping import common
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.sources import sources_import as importer

ALPHA, BETA, EPSILON = "2020_Alpha_Network", "2021_Beta_Method", "2022_Stone_Unrelated"
NEW_KEY = "2023_Lin_Su_etal_Neural_Operators"
NEW_PDF = f"{NEW_KEY}_for_Fluid_Flow.pdf"
HEADER = "key\tpdf_name\tlegacy_path\tsha256\n"
INBOX = {  # file in the project's inbox: page texts; each title block ends at its abstract
    "a_filed.pdf": ["Alpha Network by A. Smith."],
    "b_blank.pdf": [""],
    "c_no_doi.pdf": ["A Paper Without Identifier by A. Smith."],
    "e_mismatch.pdf": ["Epsilon Flow, an anonymous preprint\nAbstract, doi: 10.1000/epsilon."],
    "f_attach.pdf": ["Beta Method by C. Brown\nAbstract, doi: 10.1000/beta."],
    "new.pdf": ["Neural Operators for Fluid Flow\nAnnabelle Lin, Bonifacio Su and Cyprian Wu\nAbstract, doi: 10.1000/new."],
    "sub/h_deep.pdf": ["Zeta Field by Z. Zane\nAbstract, doi: 10.1000/zeta."],
}


def _answer(number: int, title: str, year: int, authors: tuple[str, ...], doi: str) -> tuple[int, dict[str, Any]]:
    return 200, oa_work(number, title, year, authors) | {"doi": f"https://doi.org/{doi}", "type": "article"}


ANSWERS = {
    f"{OPENALEX}/doi:10.1000/epsilon": _answer(5, "Epsilon Flow", 2022, ("Eve Stone",), "10.1000/epsilon"),
    f"{OPENALEX}/doi:10.1000/beta": _answer(2, "Beta Method", 2021, ("Cy Brown",), "10.1000/beta"),
    f"{OPENALEX}/doi:10.1000/zeta": _answer(6, "Zeta Field", 2020, ("Zoe Zane",), "10.1000/zeta"),
    f"{OPENALEX}/doi:10.1000/new": _answer(
        8, "Neural  Operators for <jats:italic>Fluid</jats:italic> Flow", 2023, ("Annabelle Lin", "Bonifacio Su", "Cyprian Wu"), "10.1000/new"
    ),
    f"{CROSSREF}/10.1000/new": (200, {"message": {"DOI": "10.1000/new", "type": "journal-article", "container-title": ["J. Flow"], "volume": "5"}}),
}


@pytest.fixture(autouse=True)
def local_mounts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the mount table at a file of the test naming the root as ext4, so the locks are taken on any machine."""
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(common.locks, "MOUNTS", mounts)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Return a project whose inbox holds the PDFs of `INBOX` and a note; Alpha files the first PDF, Beta (W2) and Epsilon (W5) have none."""
    folder = tmp_path / "project"
    for name in ("taxonomy", "works", "resources", "pdfs", "reports", "inbox/sub"):
        (folder / name).mkdir(parents=True)
    (tmp_path / "cache").mkdir()
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name in TAXONOMY:
        (folder / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    for name, pages in INBOX.items():
        (folder / "inbox" / name).write_bytes(_pdf(pages))
    (folder / "inbox" / "notes.txt").write_text("not a PDF\n", encoding="utf-8")
    filed = _sha(folder, "a_filed.pdf")
    unrelated = "Unrelated Record Title"
    works = [
        _work(ALPHA, "Alpha Network", pdf=filed),
        _work(BETA, "Beta Method") | {"metadata": {"title": "Beta Method", "citation_label": "Brown (2021)", "openalex_id": "W2"}},
        _work(EPSILON, unrelated) | {"metadata": {"title": unrelated, "citation_label": "Stone (2022)", "openalex_id": "W5"}},
    ]
    for work in works:
        store.write_record(folder / "works" / f"{work['key']}.yaml", schema.Work.model_validate(work))
    (folder / "reports" / "pdf_sources.tsv").write_text(f"{HEADER}{ALPHA}\t{ALPHA}.pdf\tlegacy/alpha.pdf\t{filed}\n", encoding="utf-8")
    return folder


def _sha(project: Path, name: str) -> str:
    return hashlib.sha256((project / "inbox" / name).read_bytes()).hexdigest()


def _run(project: Path) -> dict[str, importer.PdfResult]:
    """Import the project's inbox with the fake API; return each result by its path below the inbox."""
    report = importer.import_pdfs(project, [], project.parent / "cache", env={}, transport=FakeApi(ANSWERS))
    assert report.path == project / "reports" / "import.md"
    return {result.source.removeprefix(f"{(project / 'inbox').as_posix()}/"): result for result in report.pdfs}


def _rows(project: Path) -> list[str]:
    return (project / store.PDF_SOURCES).read_text(encoding="utf-8").splitlines(keepends=True)


def test_a_pdf_of_a_work_without_pdf_is_attached(project: Path) -> None:
    before = store.load_project(project).works[BETA]
    result = _run(project)["f_attach.pdf"]
    work, sha256 = store.load_project(project).works[BETA], _sha(project, "f_attach.pdf")
    assert (result.outcome, result.key, result.pdf_name) == ("attached", BETA, f"{BETA}.pdf")
    assert work.metadata.pdf == schema.PdfFile(name=f"{BETA}.pdf", sha256=sha256)
    assert work.model_copy(update={"metadata": work.metadata.model_copy(update={"pdf": None})}) == before  # only the PDF
    assert (project / "pdfs" / f"{BETA}.pdf").read_bytes() == (project / "inbox" / "f_attach.pdf").read_bytes()
    assert f"{BETA}\t{BETA}.pdf\t{result.source}\t{sha256}\n" in _rows(project)


def test_a_pdf_of_a_new_work_is_filed_under_names_from_its_record(project: Path) -> None:
    result = _run(project)["new.pdf"]
    created = store.load_project(project).works[NEW_KEY]
    metadata, sha256 = created.metadata, _sha(project, "new.pdf")
    assert (result.outcome, result.key, result.pdf_name) == ("created", NEW_KEY, NEW_PDF)
    assert (created.legacy_id, created.classification.core, created.display.title) == (NEW_KEY, False, "Neural Operators for Fluid Flow")
    assert (metadata.title, metadata.authors, metadata.year, metadata.doi, metadata.citation_label) == (
        "Neural Operators for Fluid Flow",  # as the provider gives it, typographically cleaned
        ["Annabelle Lin", "Bonifacio Su", "Cyprian Wu"],
        2023,
        "10.1000/new",
        "Lin, Su et al. (2023)",
    )
    assert (metadata.identified_from, metadata.pdf) == (schema.SourceRef(artifact="openalex", ref="W8"), schema.PdfFile(name=NEW_PDF, sha256=sha256))
    assert metadata.publication == schema.Publication(providers=["crossref"], type="journal-article", container="J. Flow", volume="5")
    assert result.reason == ""
    assert (project / "pdfs" / NEW_PDF).read_bytes() == (project / "inbox" / "new.pdf").read_bytes()
    rows = _rows(project)
    assert rows[:2] == [HEADER, f"{ALPHA}\t{ALPHA}.pdf\tlegacy/alpha.pdf\t{_sha(project, 'a_filed.pdf')}\n"]  # earlier rows kept
    assert f"{NEW_KEY}\t{NEW_PDF}\t{result.source}\t{sha256}\n" in rows


def test_a_new_work_whose_publication_lookup_times_out_is_filed_without_it_and_the_warning_reported(project: Path) -> None:
    api = FakeApi(ANSWERS)

    def timing_out(url: str) -> tuple[int, bytes]:
        if url == f"{CROSSREF}/10.1000/new":  # identification answers from OpenAlex; only the publication lookup asks Crossref
            raise TimeoutError(url)
        return api(url)

    report = importer.import_pdfs(project, [project / "inbox" / "new.pdf"], project.parent / "cache", env={}, transport=timing_out)
    (result,) = report.pdfs
    assert (result.outcome, result.key, result.pdf_name) == ("created", NEW_KEY, NEW_PDF)
    assert store.load_project(project).works[NEW_KEY].metadata.publication is None
    assert result.reason.startswith("no publication data, the lookup failed: ")
    assert "TimeoutError" in result.reason
    assert result.reason in report.path.read_text(encoding="utf-8")


def test_a_pdf_a_work_holds_is_a_duplicate_and_nothing_is_written_for_it(project: Path) -> None:
    result = _run(project)["a_filed.pdf"]
    assert (result.outcome, result.key, result.pdf_name) == ("duplicate", ALPHA, f"{ALPHA}.pdf")
    assert sum(row.startswith(f"{ALPHA}\t") for row in _rows(project)) == 1
    assert not (project / "pdfs" / f"{ALPHA}.pdf").exists()


def test_a_pdf_without_own_doi_stays_where_it_is_with_the_reason_in_the_report(project: Path) -> None:
    result = _run(project)["c_no_doi.pdf"]
    assert (result.outcome, result.reason) == ("unidentified", "no DOI in the PDF text")
    assert (project / "inbox" / "c_no_doi.pdf").exists()
    assert {work.metadata.pdf.sha256 for work in store.load_project(project).works.values() if work.metadata.pdf} == {
        _sha(project, name) for name in ("a_filed.pdf", "f_attach.pdf", "new.pdf", "sub/h_deep.pdf")
    }
    rendered = (project / "reports" / "import.md").read_text(encoding="utf-8")
    assert f"| `'{result.source}'` | unidentified |  |  | no DOI in the PDF text |" in rendered


def test_a_title_mismatch_is_reported_and_the_pdf_left(project: Path) -> None:
    result = _run(project)["e_mismatch.pdf"]
    assert (result.outcome, result.key) == ("mismatch", EPSILON)
    assert "'Unrelated Record Title'" in result.reason
    assert store.load_project(project).works[EPSILON].metadata.pdf is None


def test_a_pdf_without_usable_text_is_reported_with_the_ocr_command(project: Path) -> None:
    result = _run(project)["b_blank.pdf"]
    assert result.outcome == "no_text"
    rendered = (project / "reports" / "import.md").read_text(encoding="utf-8")
    pages = project.parent / "cache" / "pages"
    assert f"llm-literature-mapping recover-texts --cache {pages} {project / 'inbox' / 'b_blank.pdf'}" in rendered


def test_the_inbox_is_read_recursively_and_other_files_are_skipped(project: Path) -> None:
    results = _run(project)
    assert list(results) == sorted(INBOX)  # sorted, the subfolder included, `notes.txt` skipped
    deep = results["sub/h_deep.pdf"]
    assert (deep.outcome, deep.key, deep.pdf_name) == ("created", "2020_Zane_Zeta_Field", "2020_Zane_Zeta_Field.pdf")
