"""Tests of the flat import of PDFs, on a tiny synthetic project with a fake API and no network request.

Responsibilities:
  - Check each outcome of one import over the project's inbox (a subfolder and a non-PDF file included): a PDF of a
    work without PDF is attached, a PDF of a new work is filed under names from its record with its publication data
    (Crossref's; OpenAlex names no venue to agree on), or without it and the warning as its reported reason when the
    lookup times out, a PDF a work holds is a duplicate, a PDF without an own DOI and one whose title does not match its
    identified work stay where they are with the reason, and a PDF without a usable text layer is listed with the text
    recovery command, whose rerun import names `--env-file <absolute path>` exactly when the import was given one
  - Check a PDF of `records/fetched/` that its receipt names: it is filed by the receipt's OpenAlex id without any DOI in
    its text (attached to the work holding the id, or as a new work), a title off its first pages is a `mismatch`, an
    invalid receipt leaves it `unidentified` with the receipt's error and a receipt naming another file takes the DOI route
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

from llm_literature_mapping import cli, common
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store
from llm_literature_mapping.sources import sources_http as common_http
from llm_literature_mapping.sources import sources_import as importer

ALPHA, BETA, EPSILON = "2020_Alpha_Network", "2021_Beta_Method", "2022_Stone_Unrelated"
NEW_KEY = "2023_Lin_Su_etal_Diffusion_Models"
NEW_PDF = f"{NEW_KEY}_for_Image_Restoration.pdf"
HEADER = "key\tpdf_name\tlegacy_path\tsha256\n"
INBOX = {  # file in the project's inbox: page texts; each title block ends at its abstract
    "a_filed.pdf": ["Alpha Network by A. Smith."],
    "b_blank.pdf": [""],
    "c_no_doi.pdf": ["A Paper Without Identifier by A. Smith."],
    "e_mismatch.pdf": ["Epsilon Flow, an anonymous preprint\nAbstract, doi: 10.1000/epsilon."],
    "f_attach.pdf": ["Beta Method by C. Brown\nAbstract, doi: 10.1000/beta."],
    "new.pdf": ["Diffusion Models for Image Restoration\nAnnabelle Lin, Bonifacio Su and Cyprian Wu\nAbstract, doi: 10.1000/new."],
    "sub/h_deep.pdf": ["Zeta Field by Z. Zane\nAbstract, doi: 10.1000/zeta."],
}


def _answer(number: int, title: str, year: int, authors: tuple[str, ...], doi: str) -> tuple[int, dict[str, Any]]:
    return 200, oa_work(number, title, year, authors) | {"doi": f"https://doi.org/{doi}", "type": "article"}


ANSWERS = {
    f"{OPENALEX}/doi:10.1000/epsilon": _answer(5, "Epsilon Flow", 2022, ("Eve Stone",), "10.1000/epsilon"),
    f"{OPENALEX}/doi:10.1000/beta": _answer(2, "Beta Method", 2021, ("Cy Brown",), "10.1000/beta"),
    f"{OPENALEX}/doi:10.1000/zeta": _answer(6, "Zeta Field", 2020, ("Zoe Zane",), "10.1000/zeta"),
    f"{OPENALEX}/doi:10.1000/new": _answer(
        8, "Diffusion  Models for <jats:italic>Image</jats:italic> Restoration", 2023, ("Annabelle Lin", "Bonifacio Su", "Cyprian Wu"), "10.1000/new"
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
    for name in ("records/taxonomy", "records/works", "records/resources", "pdfs", "records/reports", "inbox/sub"):
        (folder / name).mkdir(parents=True)
    (tmp_path / "cache").mkdir()
    store.write_record(folder / "records" / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name in TAXONOMY:
        (folder / "records" / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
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
        store.write_record(folder / "records" / "works" / f"{work['key']}.yaml", schema.Work.model_validate(work))
    (folder / "records" / "reports" / "pdf_sources.tsv").write_text(f"{HEADER}{ALPHA}\t{ALPHA}.pdf\tlegacy/alpha.pdf\t{filed}\n", encoding="utf-8")
    return folder


def _sha(project: Path, name: str) -> str:
    return hashlib.sha256((project / "inbox" / name).read_bytes()).hexdigest()


def _run(project: Path) -> dict[str, importer.PdfResult]:
    """Import the project's inbox with the fake API; return each result by its path below the inbox."""
    report = importer.import_pdfs(project, [], project.parent / "cache", env={}, transport=FakeApi(ANSWERS))
    assert report.path == project / "records" / "reports" / "import.md"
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
    assert (created.legacy_id, created.classification.core, created.display.title) == (NEW_KEY, False, "Diffusion Models for Image Restoration")
    assert (metadata.title, metadata.authors, metadata.year, metadata.doi, metadata.citation_label) == (
        "Diffusion Models for Image Restoration",  # as the provider gives it, typographically cleaned
        ["Annabelle Lin", "Bonifacio Su", "Cyprian Wu"],
        2023,
        "10.1000/new",
        "Lin, Su et al. (2023)",
    )
    assert (metadata.identified_from, metadata.pdf) == (schema.SourceRef(artifact="openalex", ref="W8"), schema.PdfFile(name=NEW_PDF, sha256=sha256))
    assert metadata.publication == schema.Publication(providers=["crossref"], type="journal-article", container="J. Flow", volume="5")
    assert result.reason == ""
    assert (project / "pdfs" / NEW_PDF).read_bytes() == (project / "inbox" / "new.pdf").read_bytes()  # no cluster: directly in pdfs/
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
    rendered = (project / "records" / "reports" / "import.md").read_text(encoding="utf-8")
    assert f"| `'{result.source}'` | unidentified |  |  | no DOI in the PDF text |" in rendered


def test_a_title_mismatch_is_reported_and_the_pdf_left(project: Path) -> None:
    result = _run(project)["e_mismatch.pdf"]
    assert (result.outcome, result.key) == ("mismatch", EPSILON)
    assert "'Unrelated Record Title'" in result.reason
    assert store.load_project(project).works[EPSILON].metadata.pdf is None


def test_a_pdf_without_usable_text_is_reported_with_the_ocr_command(project: Path) -> None:
    result = _run(project)["b_blank.pdf"]
    assert result.outcome == "no_text"
    rendered = (project / "records" / "reports" / "import.md").read_text(encoding="utf-8")
    pages = project.parent / "cache" / "pages"
    assert "Recover the text of the `no_text` PDFs, then import them again:" in rendered
    assert f"llm-literature-mapping recover-texts --cache {pages} {project / 'inbox' / 'b_blank.pdf'}" in rendered
    assert "--env-file" not in rendered  # the import was given none


def test_the_rerun_import_of_a_no_text_pdf_names_the_imports_env_file_and_the_text_recovery_none(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blank, cache = project / "inbox" / "b_blank.pdf", project.parent / "cache"
    monkeypatch.chdir(tmp_path)
    Path("keys.env").write_text(f"{common_http.KEY_VARIABLE}=key-file-1\n", encoding="utf-8")
    run = importer.import_pdfs
    monkeypatch.setattr(importer, "import_pdfs", lambda *args, **kwargs: run(*args, transport=FakeApi(ANSWERS), **kwargs))
    assert cli.main(["import", "--project", str(project), "--cache", str(cache), "--env-file", "keys.env", str(blank)]) == 0  # a relative path
    commands = [line for line in (project / "records" / "reports" / "import.md").read_text(encoding="utf-8").splitlines() if line.startswith("llm-")]
    recover, rerun = commands
    assert "recover-texts" in recover
    assert "--env-file" not in recover
    assert rerun == f"llm-literature-mapping import --project {project} --env-file {Path.cwd() / 'keys.env'} --cache {cache} {blank}"


def _fetched(project: Path, candidate: str, pages: list[str]) -> Path:
    """Write a PDF as the fetch publishes it, `records/fetched/<candidate>-<12 hex>.pdf` with its valid receipt; return the PDF."""
    data = _pdf(pages)
    digest = hashlib.sha256(data).hexdigest()
    folder = project / "records" / "fetched"
    folder.mkdir(exist_ok=True)
    pdf = folder / schema.fetched_pdf_name(candidate, digest)
    pdf.write_bytes(data)
    attempt = {"url": "https://example.org/a.pdf", "outcome": "fetched", "status": 200, "sha256": digest, "size": len(data)}
    receipt = schema.FetchReceipt.model_validate({"candidate": candidate, "attempts": [attempt], "pdf": pdf.name})
    store.write_record(folder / f"{candidate}.yaml", receipt)
    return pdf


def _import_fetched(project: Path, *pdfs: Path) -> tuple[list[importer.PdfResult], FakeApi]:
    """Import the PDFs with the fake API, which also answers OpenAlex's works W5, W2 and W9 by id."""
    answers = ANSWERS | {
        f"{OPENALEX}/W5": _answer(5, "Epsilon Flow", 2022, ("Eve Stone",), "10.1000/epsilon"),
        f"{OPENALEX}/W2": _answer(2, "Beta Method", 2021, ("Cy Brown",), "10.1000/beta"),
        f"{OPENALEX}/W9": _answer(9, "Gamma Field", 2024, ("Gina Gray",), "10.1000/gamma"),
    }
    api = FakeApi(answers)
    return list(importer.import_pdfs(project, list(pdfs), project.parent / "cache", env={}, transport=api).pdfs), api


def test_a_fetched_pdf_without_doi_is_filed_by_the_id_of_its_receipt(project: Path) -> None:
    beta = _fetched(project, "W2", ["Beta Method by C. Brown."])
    gamma = _fetched(project, "W9", ["Gamma Field by Gina Gray."])
    (attached, created), api = _import_fetched(project, beta, gamma)
    works = store.load_project(project).works
    assert (attached.outcome, attached.key, attached.pdf_name) == ("attached", BETA, f"{BETA}.pdf")
    assert works[BETA].metadata.pdf == schema.PdfFile(name=f"{BETA}.pdf", sha256=attached.sha256)
    assert (created.outcome, created.pdf_name) == ("created", f"{created.key}.pdf")
    assert works[created.key].metadata.identified_from == schema.SourceRef(artifact="openalex", ref="W9")
    assert not any("/doi:" in url for url in api.calls)  # identified by the ids alone


def test_a_fetched_pdf_whose_title_is_not_on_its_first_pages_is_a_mismatch(project: Path) -> None:
    (result,), _ = _import_fetched(project, _fetched(project, "W5", ["A Different Subject Altogether."]))
    assert (result.outcome, result.key) == ("mismatch", EPSILON)
    assert store.load_project(project).works[EPSILON].metadata.pdf is None


def test_a_fetched_pdf_with_an_invalid_receipt_is_unidentified_with_the_receipts_error(project: Path) -> None:
    pdf = _fetched(project, "W2", ["Beta Method by C. Brown\nAbstract, doi: 10.1000/beta."])
    (pdf.parent / "W2.yaml").write_text("candidate: W2\nattempts: []\n", encoding="utf-8")
    (result,), api = _import_fetched(project, pdf)
    assert result.outcome == "unidentified"
    assert "FetchReceipt" in result.reason
    assert "attempts" in result.reason
    assert api.calls == []  # no fallback to the text route


def test_a_fetched_pdf_that_its_receipt_does_not_name_takes_the_doi_route(project: Path) -> None:
    pdf = _fetched(project, "W2", ["Beta Method by C. Brown\nAbstract, doi: 10.1000/beta."])
    other = pdf.rename(pdf.with_name("W2-bbbbbbbbbbbb.pdf"))
    (result,), api = _import_fetched(project, other)
    assert (result.outcome, result.key) == ("attached", BETA)
    assert not any(url.startswith(f"{OPENALEX}/W2") for url in api.calls)


def test_the_inbox_is_read_recursively_and_other_files_are_skipped(project: Path) -> None:
    results = _run(project)
    assert list(results) == sorted(INBOX)  # sorted, the subfolder included, `notes.txt` skipped
    deep = results["sub/h_deep.pdf"]
    assert (deep.outcome, deep.key, deep.pdf_name) == ("created", "2020_Zane_Zeta_Field", "2020_Zane_Zeta_Field.pdf")
