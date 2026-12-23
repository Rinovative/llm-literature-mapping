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
  - Check the title route of a PDF without DOI: it is attached to the work without PDF or filed as the candidate whose
    title its title block holds (the report names `by title`), and it stays where it is when the title stands only in the
    abstract, two records hold it (the reason names them), it only opens the PDF's longer title or it has fewer than 30
    letters; the longest known title wins whatever line numbers and hyphenation do; a PDF whose DOIs name two works with
    its title never takes this route; an archive in the inbox is listed as not read
  - Check that a PDF with a stamped DOI is attached although its metadata cannot be decoded
  - Check the records with the source of each PDF (its bare file name, or the address of a fetched one), the copied PDFs
    and the report of that import, and a new conference paper filed under the year of its proceedings
  - Check the removal: a mixed import deletes the attached, created and duplicate PDFs from `inbox/` and
    `records/fetched/` with the folder it empties, keeps the unfiled PDFs, the other files and the receipts, and reports
    and prints the count; a filed PDF stays when it lies outside the project, is reached through a link or belongs to a
    project inside the inbox, when its filed copy is missing or damaged, and when another file took its place meanwhile

Design principles:
  - The PDFs are built from page texts (the builder of test_sources_identify) and the project is written by
    `write_record` from small dictionaries, so no fixture file and no real content is versioned
  - The mount table is a file of the test naming the root as local, so the project lock is taken on any machine

This module does NOT:
  - Test the DOI identification rules themselves (test_sources_identify) or the text recovery (test_evidence_text)
"""

import hashlib
from pathlib import Path
from typing import Any

import pytest
from test_sources_identify import CROSSREF, OPENALEX, SETTINGS, TAXONOMY, UNDECODABLE, FakeApi, _pdf, _work, oa_work

from literature_evidence_map import cli, common
from literature_evidence_map.project import project_candidates as candidates
from literature_evidence_map.project import project_schema as schema
from literature_evidence_map.project import project_store as store
from literature_evidence_map.sources import sources_http as common_http
from literature_evidence_map.sources import sources_import as importer

ALPHA, BETA, EPSILON = "2020_Alpha_Network", "2021_Beta_Method", "2022_Stone_Unrelated"
NEW_KEY = "2023_Lin_Su_etal_Diffusion_Models"
NEW_PDF = f"{NEW_KEY}_for_Image_Restoration.pdf"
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
    store.write_record(folder / "records" / "exclusions.yaml", [])
    for name in TAXONOMY:
        (folder / "records" / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    for name, pages in INBOX.items():
        (folder / "inbox" / name).write_bytes(_pdf(pages))
    (folder / "inbox" / "notes.txt").write_text("not a PDF\n", encoding="utf-8")
    filed = _sha("a_filed.pdf")
    unrelated = "Unrelated Record Title"
    works = [
        _work(ALPHA, "Alpha Network", pdf=filed),
        _work(BETA, "Beta Method") | {"metadata": {"title": "Beta Method", "citation_label": "Brown (2021)", "openalex_id": "W2"}},
        _work(EPSILON, unrelated) | {"metadata": {"title": unrelated, "citation_label": "Stone (2022)", "openalex_id": "W5"}},
    ]
    for work in works:
        store.write_record(folder / "records" / "works" / f"{work['key']}.yaml", schema.Work.model_validate(work))
    return folder


def _sha(name: str) -> str:
    """Return the sha256 of a PDF of `INBOX`, which the import may have removed."""
    return hashlib.sha256(_pdf(INBOX[name])).hexdigest()


def _run(project: Path) -> dict[str, importer.PdfResult]:
    """Import the project's inbox with the fake API; return each result by its path below the inbox."""
    report = importer.import_pdfs(project, [], project.parent / "cache", env={}, transport=FakeApi(ANSWERS))
    assert report.path == project / "records" / "reports" / "import.md"
    return {result.source.removeprefix(f"{(project / 'inbox').as_posix()}/"): result for result in report.pdfs}


def test_a_pdf_of_a_work_without_pdf_is_attached(project: Path) -> None:
    before = store.load_project(project).works[BETA]
    result = _run(project)["f_attach.pdf"]
    work, sha256 = store.load_project(project).works[BETA], _sha("f_attach.pdf")
    assert (result.outcome, result.key, result.pdf_name) == ("attached", BETA, f"{BETA}.pdf")
    assert work.metadata.pdf == schema.PdfFile(name=f"{BETA}.pdf", sha256=sha256, source="f_attach.pdf")
    assert work.model_copy(update={"metadata": work.metadata.model_copy(update={"pdf": None})}) == before  # only the PDF
    assert (project / "pdfs" / f"{BETA}.pdf").read_bytes() == _pdf(INBOX["f_attach.pdf"])


def test_a_pdf_of_a_new_work_is_filed_under_names_from_its_record(project: Path) -> None:
    result = _run(project)["new.pdf"]
    created = store.load_project(project).works[NEW_KEY]
    metadata, sha256 = created.metadata, _sha("new.pdf")
    assert (result.outcome, result.key, result.pdf_name) == ("created", NEW_KEY, NEW_PDF)
    assert (created.legacy_id, created.classification.core, created.display.title) == (NEW_KEY, False, "Diffusion Models for Image Restoration")
    assert (metadata.title, metadata.authors, metadata.year, metadata.doi, metadata.citation_label) == (
        "Diffusion Models for Image Restoration",  # as the provider gives it, typographically cleaned
        ["Annabelle Lin", "Bonifacio Su", "Cyprian Wu"],
        2023,
        "10.1000/new",
        "Lin, Su et al. (2023)",
    )
    assert metadata.identified_from == schema.SourceRef(artifact="openalex", ref="W8")
    assert metadata.pdf == schema.PdfFile(name=NEW_PDF, sha256=sha256, source="new.pdf")  # the bare file name, no path
    assert metadata.publication == schema.Publication(providers=["crossref"], type="journal-article", container="J. Flow", volume="5")
    assert result.reason == ""
    assert (project / "pdfs" / NEW_PDF).read_bytes() == _pdf(INBOX["new.pdf"])  # no cluster: directly in pdfs/


def test_a_new_conference_paper_is_filed_under_the_year_of_its_proceedings(project: Path) -> None:
    container = ["Proceedings of the 2019 Conference on Image Restoration"]
    registered = {"message": {"DOI": "10.1000/new", "type": "proceedings-article", "container-title": container}}
    api = FakeApi(ANSWERS | {f"{CROSSREF}/10.1000/new": (200, registered)})
    (result,) = importer.import_pdfs(project, [project / "inbox" / "new.pdf"], project.parent / "cache", env={}, transport=api).pdfs
    assert (result.outcome, result.key) == ("created", NEW_KEY.replace("2023", "2019"))
    metadata = store.load_project(project).works[result.key or ""].metadata
    assert (metadata.year, metadata.citation_label) == (2019, "Lin, Su et al. (2019)")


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
    assert not (project / "pdfs" / f"{ALPHA}.pdf").exists()


def test_a_pdf_without_own_doi_stays_where_it_is_with_the_reason_in_the_report(project: Path) -> None:
    result = _run(project)["c_no_doi.pdf"]
    assert (result.outcome, result.reason) == ("unidentified", "no DOI in the PDF text")
    assert (project / "inbox" / "c_no_doi.pdf").exists()
    assert {work.metadata.pdf.sha256 for work in store.load_project(project).works.values() if work.metadata.pdf} == {
        _sha(name) for name in ("a_filed.pdf", "f_attach.pdf", "new.pdf", "sub/h_deep.pdf")
    }
    rendered = (project / "records" / "reports" / "import.md").read_text(encoding="utf-8")
    assert f"| `'{result.source}'` | unidentified |  |  | no DOI in the PDF text |  |" in rendered


# ---------------------------------------------------------------- removal of what is filed
def _below(folder: Path) -> list[str]:
    """Return the paths of every entry below the folder, relative to it."""
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


def test_a_mixed_import_removes_the_filed_pdfs_with_their_empty_folder_and_leaves_the_rest(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "pdfs" / f"{ALPHA}.pdf").write_bytes(_pdf(INBOX["a_filed.pdf"]))
    fetched = _fetched(project, "W2", INBOX["f_attach.pdf"])  # the same bytes as in the inbox: a duplicate once that is attached
    (project / "inbox" / "with_note").mkdir()
    (project / "inbox" / "with_note" / "again.pdf").write_bytes(_pdf(INBOX["new.pdf"]))
    (project / "inbox" / "with_note" / "papers.zip").write_bytes(b"PK")
    (project / "inbox" / "empty_before").mkdir()
    run = importer.import_pdfs
    monkeypatch.setattr(importer, "import_pdfs", lambda *args, **kwargs: run(*args, transport=FakeApi(ANSWERS), **kwargs))
    assert cli.main(["import", "--project", str(project), "--cache", str(project.parent / "cache")]) == 0
    left = ["b_blank.pdf", "c_no_doi.pdf", "e_mismatch.pdf", "empty_before", "notes.txt", "with_note", "with_note/papers.zip"]
    assert _below(project / "inbox") == left  # `sub/` was emptied by the import, `empty_before/` was not
    assert (fetched.exists(), _below(project / "records" / "fetched")) == (False, ["W2.yaml"])  # the receipt stays
    assert "removed from inbox/ and records/fetched/: 6\n" in capsys.readouterr().out
    rendered = (project / "records" / "reports" / "import.md").read_text(encoding="utf-8")
    assert "Removed from `inbox/` and `records/fetched/`, since `pdfs/` holds them: 6\n" in rendered
    assert f"| `'{(project / 'inbox' / 'new.pdf').as_posix()}'` | created | {NEW_KEY} | {NEW_PDF} |  | yes |" in rendered


@pytest.mark.parametrize("route", ["path", "linked-file", "linked-folder", "linked-inbox", "project-in-the-inbox"])
def test_a_filed_pdf_that_lies_outside_the_projects_own_folders_is_never_removed(project: Path, tmp_path: Path, route: str) -> None:
    outside = tmp_path / "library"
    outside.mkdir()
    pdf, inbox = outside / "f_attach.pdf", project / "inbox"
    pdf.write_bytes(_pdf(INBOX["f_attach.pdf"]))
    given = pdf
    if route == "linked-file":
        given = inbox / "link.pdf"
        given.symlink_to(pdf)
    elif route == "linked-folder":
        (inbox / "linked").symlink_to(outside, target_is_directory=True)
        given = inbox / "linked" / pdf.name
    elif route == "linked-inbox":
        inbox.rename(tmp_path / "old_inbox")
        inbox.symlink_to(outside, target_is_directory=True)
        given = inbox / pdf.name
    elif route == "project-in-the-inbox":  # another project, whose own PDF this is
        (inbox / "other" / "records").mkdir(parents=True)
        (inbox / "other" / common.paths.PROJECT_FILE).write_text("", encoding="utf-8")
        pdf = given = pdf.rename(inbox / "other" / pdf.name)
    report = importer.import_pdfs(project, [given], tmp_path / "cache", env={}, transport=FakeApi(ANSWERS))
    assert (report.pdfs[0].outcome, report.removed()) == ("attached", 0)
    assert given.read_bytes() == pdf.read_bytes() == (project / "pdfs" / f"{BETA}.pdf").read_bytes()


@pytest.mark.parametrize("copy", [None, b"%PDF- cut off"], ids=["missing", "damaged"])
def test_a_duplicate_whose_filed_copy_is_missing_or_damaged_stays_with_that_reason(project: Path, copy: bytes | None) -> None:
    if copy is not None:
        (project / "pdfs" / f"{ALPHA}.pdf").write_bytes(copy)
    result = _run(project)["a_filed.pdf"]
    assert (result.outcome, result.removed, result.reason) == ("duplicate", False, "left in place: pdfs/ holds no intact file of it")
    assert (project / "inbox" / "a_filed.pdf").read_bytes() == _pdf(INBOX["a_filed.pdf"])


def test_a_file_that_took_the_place_of_a_filed_pdf_during_the_import_stays(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    given, filing = project / "inbox" / "f_attach.pdf", importer.project_pdfs.file_pdfs

    def replacing(folder: Path, loaded: store.Project) -> int:
        given.write_bytes(b"%PDF- another paper")
        return filing(folder, loaded)

    monkeypatch.setattr(importer.project_pdfs, "file_pdfs", replacing)  # after the PDF is filed, before the removal
    result = _run(project)["f_attach.pdf"]
    assert (result.outcome, result.removed) == ("attached", False)
    assert given.read_bytes() == b"%PDF- another paper"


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
    assert f"literature-evidence-map recover-texts --cache {pages} {project / 'inbox' / 'b_blank.pdf'}" in rendered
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
    commands = [
        line
        for line in (project / "records" / "reports" / "import.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("literature-evidence-map ")
    ]
    recover, rerun = commands
    assert "recover-texts" in recover
    assert "--env-file" not in recover
    assert rerun == f"literature-evidence-map import --project {project} --env-file {Path.cwd() / 'keys.env'} --cache {cache} {blank}"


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
    address = "https://example.org/a.pdf"  # the fetched attempt's of its receipt
    assert works[BETA].metadata.pdf == schema.PdfFile(name=f"{BETA}.pdf", sha256=attached.sha256, source=address)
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
    pdf_file = store.load_project(project).works[BETA].metadata.pdf
    assert pdf_file is not None
    assert pdf_file.source == other.name  # no receipt of its own: the bare name
    assert not any(url.startswith(f"{OPENALEX}/W2") for url in api.calls)


def test_the_inbox_is_read_recursively_and_other_files_are_skipped(project: Path) -> None:
    results = _run(project)
    assert list(results) == sorted(INBOX)  # sorted, the subfolder included, `notes.txt` skipped
    deep = results["sub/h_deep.pdf"]
    assert (deep.outcome, deep.key, deep.pdf_name) == ("created", "2020_Zane_Zeta_Field", "2020_Zane_Zeta_Field.pdf")


SPECTRAL = "Spectral Operators for Layered Transport Problems"
GRAPH = "Graph Kernels for Molecular Property Prediction"
NO_DOI = "no DOI in the PDF text"


def _known_work(project: Path, key: str, title: str, author: str = "Annabelle Lin") -> None:
    """Write a work of the author and Bo Berg without PDF."""
    data = _work(key, title)
    data["metadata"]["authors"] = [author, "Bo Berg"]
    store.write_record(project / "records" / "works" / f"{key}.yaml", schema.Work.model_validate(data))


def _title_run(project: Path, pages: list[str], answers: dict[str, tuple[int, Any]] | None = None, *, subject: str = "") -> importer.PdfResult:
    """Import one PDF of the given page texts and subject with the fake API; return its result."""
    pdf = project / "inbox" / "t.pdf"
    pdf.write_bytes(_pdf(pages, subject=subject))
    transport = FakeApi(ANSWERS | (answers or {}))
    (result,) = importer.import_pdfs(project, [pdf], project.parent / "cache", env={}, transport=transport).pdfs
    return result


def test_a_pdf_without_doi_is_attached_to_the_work_without_pdf_whose_title_its_title_block_holds(project: Path) -> None:
    _known_work(project, "2024_Lee_Spectral_Operators", SPECTRAL)
    result = _title_run(project, [f"{SPECTRAL}\nAnnabelle Lin\nAbstract\nWe study."])
    assert (result.outcome, result.key, result.reason) == ("attached", "2024_Lee_Spectral_Operators", "by title")
    assert "by title" in (project / "records" / "reports" / "import.md").read_text(encoding="utf-8")


def test_a_pdf_without_doi_whose_title_is_a_candidates_is_filed_as_the_work_openalex_gives(project: Path) -> None:
    found = {"id": "W77", "title": GRAPH, "authors": ["Ida Ivy"], "discoveries": [{"run": "r1", "route": "seed"}]}
    candidates.record(project, candidates.load(project, ()), schema.Candidate.model_validate(found))
    answers = {f"{OPENALEX}/W77": _answer(77, GRAPH, 2024, ("Ida Ivy",), "10.1000/graph")}
    result = _title_run(project, [f"{GRAPH}\nIda Ivy\nAbstract\nWe study."], answers)
    assert (result.outcome, result.reason.startswith("by title")) == ("created", True)
    assert store.load_project(project).works[result.key or ""].metadata.identified_from == schema.SourceRef(artifact="openalex", ref="W77")


def test_a_pdf_of_an_excluded_candidate_is_refused_with_the_reason_of_the_exclusion(project: Path) -> None:
    found = {"id": "W77", "title": GRAPH, "authors": ["Ida Ivy"], "discoveries": [{"run": "r1", "route": "seed"}]}
    candidates.record(project, candidates.load(project, ()), schema.Candidate.model_validate(found))
    store.write_record(project / "records" / "exclusions.yaml", [schema.Exclusion(id="W77", reason="off topic")])
    answers = {f"{OPENALEX}/W77": _answer(77, GRAPH, 2024, ("Ida Ivy",), "10.1000/graph")}
    result = _title_run(project, [f"{GRAPH}\nIda Ivy\nAbstract\nWe study."], answers)
    assert (result.outcome, result.key, result.reason.endswith("off topic")) == ("refused", None, True)


@pytest.mark.parametrize(
    ("known", "page", "reason"),
    [
        # the known title and its author stand only in the abstract, whatever its heading looks like
        ([(SPECTRAL, "Annabelle Lin")], f"A Different Study\nBeth Jones\nAbstract\nWe extend {SPECTRAL} by Annabelle Lin.", NO_DOI),
        ([(SPECTRAL, "Annabelle Lin")], f"A Different Study\nBeth Jones\nA B S T R A C T\nWe extend {SPECTRAL} by Annabelle Lin.", NO_DOI),
        # two records with one title
        (
            [(SPECTRAL, "Annabelle Lin")] * 2,
            f"{SPECTRAL}\nAnnabelle Lin\nAbstract\nWe study.",
            "several records hold its title: 2024_Known_0, 2024_Known_1",
        ),
        # the known title opens the PDF's longer one, by the same author and by another one with "li" in the subtitle
        (
            [(SPECTRAL, "Annabelle Lin")],
            f"{SPECTRAL}\nwith Learned Boundary Conditions and Multiscale Priors\nAnnabelle Lin\nAbstract\nWe study.",
            NO_DOI,
        ),
        ([(SPECTRAL, "Wei Li")], f"{SPECTRAL}: A Reliability Study\nBeth Jones\nAbstract\nWe study.", NO_DOI),
        ([("Layered Transport", "Annabelle Lin")], "Layered Transport\nAnnabelle Lin\nAbstract\nWe study.", NO_DOI),  # fewer than 30 letters
    ],
    ids=[
        "title-only-in-the-abstract",
        "title-only-after-a-letterspaced-heading",
        "two-records-with-one-title",
        "opens-a-longer-title",
        "opens-a-longer-title-of-another-author",
        "title-too-short",
    ],
)
def test_a_pdf_stays_where_it_is_when_its_title_match_is_in_doubt(project: Path, known: list[tuple[str, str]], page: str, reason: str) -> None:
    for number, (title, author) in enumerate(known):
        _known_work(project, f"2024_Known_{number}", title, author)
    result = _title_run(project, [page])
    assert (result.outcome, result.reason) == ("unidentified", reason)


def test_a_pdf_whose_dois_name_two_works_of_its_title_stays_where_it_is_although_a_known_work_has_that_title(project: Path) -> None:
    _known_work(project, "2024_Lee_Spectral_Operators", SPECTRAL)
    dois = {"10.1000/one": 71, "10.1000/two": 72}
    answers = {f"{OPENALEX}/doi:{doi}": _answer(number, SPECTRAL, 2024, ("Annabelle Lin",), doi) for doi, number in dois.items()}
    result = _title_run(project, [f"{SPECTRAL}\nAnnabelle Lin\nAbstract\nIt names 10.1000/one and 10.1000/two."], answers)
    assert result.outcome == "unidentified"
    assert "10.1000/one, 10.1000/two" in result.reason


def test_a_pdf_is_attached_by_its_stamped_doi_whatever_its_metadata_holds(project: Path) -> None:
    result = _title_run(project, ["Beta Method by C. Brown\nAbstract, doi: 10.1000/beta."], subject=UNDECODABLE)
    assert (result.outcome, result.key, result.reason) == ("attached", BETA, "")


def test_the_longest_known_title_in_the_title_block_wins_whatever_line_numbers_and_hyphenation_do(project: Path) -> None:
    _known_work(project, "2024_Lee_Spectral_Operators", "Spectral Operators for Layered Transport")
    _known_work(project, "2024_Lee_Spectral_Operators_Problems", SPECTRAL)
    result = _title_run(project, ["1 Spectral Operators for Lay-\n2 ered Transport Problems\n3 Annabelle Lin\nAbstract\nWe study."])
    assert (result.outcome, result.key) == ("attached", "2024_Lee_Spectral_Operators_Problems")


def test_an_archive_in_the_inbox_is_named_in_the_report_as_not_read(project: Path) -> None:
    archive = project / "inbox" / "sub" / "papers.ZIP"
    archive.write_bytes(b"PK")
    report = importer.import_pdfs(project, [], project.parent / "cache", env={}, transport=FakeApi(ANSWERS))
    assert report.archives == (archive.as_posix(),)
    rendered = report.path.read_text(encoding="utf-8")
    assert f"- `'{archive.as_posix()}'`: not read" in rendered
    assert "Unpack an archive" in rendered
