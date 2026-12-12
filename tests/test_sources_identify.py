"""Tests of the identification of works on a tiny synthetic project with a fake transport and no network request.

Responsibilities:
  - Check one run over four works that takes every path: record DOI (with a contradicting PDF DOI), DOI from the PDF
    text, an accepted title search whose hit's DOI is looked up and a DOI unknown to OpenAlex found in Crossref
  - Check the write policy on that run: empty and new fields filled, a differing title kept with an alternative, a key-year
    mismatch reported; and that a second run changes no record and sends no request
  - Check the citation edges: a new `cites` relation, none beside a typed relation to the same target, and a typed relation
    without citation evidence reported; and the PDF identity `match` and `mismatch`
  - Check the refusals: an ambiguous, a dissimilar and a distant-year title search and a hit whose DOI names another work;
    a PDF DOI of a cited paper; a Crossref answer for another DOI; an identity conflict; a cache folder inside the project;
    a network error and a failed report publication (`reports` a regular file, a failing write), which leave every
    record unchanged
  - Check that an OpenAlex DOI alias becomes an alternative and that a declared PDF that is not filed is reported missing

Design principles:
  - The project folder is written by `write_record` from small dictionaries and the PDFs are built in the test, so no
    fixture file and no real content is versioned

This module does NOT:
  - Test the HTTP cache, retries and key hygiene or the parsing of OpenAlex objects (test_sources_openalex)
"""

import hashlib
import json
import re
import urllib.parse
from pathlib import Path
from typing import Any

import pytest

from src import common
from src.project import project_schema as schema
from src.project import project_store as store
from src.sources import sources_http as http
from src.sources import sources_identify as identify

ALPHA, BETA, GAMMA, DELTA = "2020_Alpha_Network", "2021_Beta_Method", "2019_Gamma_Model", "2022_Delta_Net"
OPENALEX = "https://api.openalex.org/works"
GAMMA_TITLE = "Gamma Model for Granular Flows"
SEARCH = f"{OPENALEX}?{urllib.parse.urlencode({'per_page': '5', 'search': GAMMA_TITLE})}"
SETTINGS = {
    "schema_version": 1,
    "name": "demo",
    "title": "Demo",
    "language": "en",
    "search_allowed": False,
    "edge_type_weights": {"cites": 1, "compares": 2, "uses": 2, "extends": 3, "hierarchy": 3, "block": 2, "describes": 2, "refers": 1},
}
TAXONOMY = ("guiding_questions", "topic_clusters", "method_groups", "building_blocks", "method_families", "physics", "keywords")
LEGACY = {"status": "unverified", "source": {"artifact": "graph", "ref": "edges/1"}}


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


class FakeApi:
    """Answer each URL, the API key removed, from a dictionary, 404 for any other, and record every URL as sent."""

    def __init__(self, answers: dict[str, tuple[int, Any]]) -> None:
        """Keep the answers by URL without the key."""
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, url: str) -> tuple[int, bytes]:
        """Record the URL as sent and answer it."""
        self.calls.append(url)
        status, payload = self.answers.get(re.sub(r"[?&]api_key=[^&]*$", "", url), (404, "not found"))
        return status, (payload if isinstance(payload, str) else json.dumps(payload)).encode()


def oa_work(number: int, title: str, year: int, authors: tuple[str, ...] = (), refs: tuple[int, ...] = ()) -> dict[str, Any]:
    return {
        "id": f"https://openalex.org/W{number}",
        "doi": None,
        "title": title,
        "publication_year": year,
        "publication_date": f"{year}-03-01",
        "authorships": [{"author": {"display_name": name}} for name in authors],
        "open_access": {"is_oa": True, "oa_url": f"https://arxiv.org/pdf/{number}"},
        "referenced_works": [f"https://openalex.org/W{ref}" for ref in refs],
    }


def answers() -> dict[str, tuple[int, Any]]:
    """Answers for the four works: Alpha by record DOI, Beta by PDF DOI, Gamma by title search, Delta in Crossref.

    Gamma's search hit carries a DOI whose answer names an author the hit lacks, so only that answer makes a second run idle.
    """
    alpha = oa_work(1, "The Alpha Network", 2021, ("Ada Smith", "Bo Jones"), (2, 3, 99)) | {"doi": "https://doi.org/10.1000/alpha"}
    gamma = oa_work(3, "Gamma model for granular  flows", 2019) | {"doi": "https://doi.org/10.1000/gamma"}
    delta = {"DOI": "10.1000/DELTA", "title": ["Delta Net"], "author": [{"given": "Di", "family": "Ng"}], "issued": {"date-parts": [[2022, 5]]}}
    return {
        f"{OPENALEX}/doi:10.1000/alpha": (200, alpha),
        f"{OPENALEX}/doi:10.1000/beta": (200, oa_work(2, "Beta Method", 2021, ("Cy Brown",)) | {"doi": "https://doi.org/10.1000/beta"}),
        SEARCH: (200, {"results": [oa_work(9, "Gamma Models of Something Else", 2019), gamma]}),
        f"{OPENALEX}/doi:10.1000/gamma": (200, gamma | {"authorships": [{"author": {"display_name": "Gil Grey"}}]}),
        "https://api.crossref.org/works/10.1000/delta": (200, {"message": delta}),
    }


def _work(key: str, title: str, *, doi: str | None = None, pdf: str | None = None, relations: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    metadata: dict[str, Any] = {"title": title, "citation_label": key, "doi": doi}
    if pdf is not None:
        metadata["pdf"] = {"name": f"{key}.pdf", "sha256": pdf}
    return {
        "key": key,
        "legacy_id": key,
        "metadata": metadata,
        "classification": {"core": True},
        "display": {"title": title},
        "relations": relations or [],
    }


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Return a valid project with four works, PDFs for Alpha and Beta, and an empty cache folder beside it."""
    folder = tmp_path / "project"
    for name in ("taxonomy", "works", "resources", "pdfs"):
        (folder / name).mkdir(parents=True)
    (tmp_path / "cache").mkdir()
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate(SETTINGS))
    for name in TAXONOMY:
        (folder / "taxonomy" / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    pdfs = {
        ALPHA: _pdf(["The Alpha Network by A. Smith1 and B. Jones2, doi: 10.1000/other.", "Results."]),  # affiliation marks
        BETA: _pdf(["Beta Method. Journal header, https://doi.org/10.1000/BETA.", "Nothing about the authors."]),
    }
    hashes = {}
    for key, data in pdfs.items():
        (folder / "pdfs" / f"{key}.pdf").write_bytes(data)
        hashes[key] = hashlib.sha256(data).hexdigest()
    relations = [
        {"role": "extends", "target": GAMMA, "detail": "d", "citing": LEGACY},
        {"role": "uses", "target": DELTA, "detail": "d", "citing": LEGACY},
    ]
    works = [
        _work(ALPHA, "Alpha Network", doi="10.1000/ALPHA", pdf=hashes[ALPHA], relations=relations),
        _work(BETA, "Beta Method", pdf=hashes[BETA]),
        _work(GAMMA, GAMMA_TITLE) | {"metadata": {"title": GAMMA_TITLE, "citation_label": GAMMA, "year": 2019}},
        _work(DELTA, "Delta Net", doi="https://doi.org/10.1000/delta"),
    ]
    for work in works:
        store.write_record(folder / "works" / f"{work['key']}.yaml", schema.Work.model_validate(work))
    return folder


def _records(project: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in (project / "works").iterdir()}


def test_a_run_identifies_fills_links_checks_and_a_second_run_changes_nothing(project: Path) -> None:
    api = FakeApi(answers())
    report = identify.identify_works(project, project.parent / "cache", env={}, transport=api)
    results = {result.key: result for result in report.works}
    assert {key: (result.route, result.found and result.found.source) for key, result in results.items()} == {
        ALPHA: ("record_doi", "openalex"),
        BETA: ("pdf_doi", "openalex"),
        GAMMA: ("title_search", "openalex"),
        DELTA: ("record_doi", "crossref"),
    }
    assert results[ALPHA].doi_contradiction == ("10.1000/alpha", "10.1000/other")
    assert results[ALPHA].key_year == 2020  # OpenAlex says 2021
    assert results[ALPHA].differences == (identify.Difference("title", "Alpha Network", "The Alpha Network"),)
    assert results[ALPHA].new_edges == (BETA,)  # Gamma has a typed relation already, W99 is no work of the project
    assert results[ALPHA].unsupported == (("uses", DELTA),)  # Delta has no OpenAlex id, so no reference names it
    assert (results[ALPHA].pdf, results[BETA].pdf and results[BETA].pdf.status) == (identify.PdfCheck("match", ""), "mismatch")
    loaded = store.load_project(project).works
    alpha = loaded[ALPHA].metadata
    assert (alpha.title, alpha.doi, alpha.year, alpha.openalex_id) == ("Alpha Network", "10.1000/ALPHA", 2021, "W1")
    assert alpha.authors == ["Ada Smith", "Bo Jones"]
    assert alpha.open_access == schema.OpenAccess(is_oa=True, url="https://arxiv.org/pdf/1")
    source = schema.SourceRef(artifact="openalex", ref="W1")
    note = "bibliographic source disagrees"
    assert loaded[ALPHA].alternatives == [schema.Alternative(field="metadata.title", value="The Alpha Network", source=source, note=note)]
    cites = [relation for relation in loaded[ALPHA].relations if relation.role == "cites"]
    assert [(relation.target, relation.detail, relation.citing) for relation in cites] == [
        (BETA, "OpenAlex reference list", schema.Locator(status="unverified", source=source))
    ]
    assert (loaded[BETA].metadata.doi, loaded[GAMMA].metadata.openalex_id) == ("10.1000/beta", "W3")
    assert (loaded[GAMMA].metadata.doi, loaded[GAMMA].metadata.authors) == ("10.1000/gamma", ["Gil Grey"])  # from the DOI answer
    delta = loaded[DELTA].metadata
    assert (delta.title, delta.year, delta.publication_date, delta.authors, delta.openalex_id) == ("Delta Net", 2022, "2022-05", ["Di Ng"], None)
    text = report.path.read_text(encoding="utf-8")
    assert report.path == project / "reports" / "identify.md"
    assert all(part in text for part in ("10.1000/other", "The Alpha Network", f"| {ALPHA} | {BETA} |", "mismatch"))
    assert set(report.changed) == {ALPHA, BETA, GAMMA, DELTA}
    before, calls = _records(project), len(api.calls)
    again = identify.identify_works(project, project.parent / "cache", env={}, transport=api)
    assert (_records(project), len(api.calls), again.changed) == (before, calls, ())
    assert all(result.new_edges == () for result in again.works)


@pytest.mark.parametrize(
    ("results", "reason"),
    [
        ([oa_work(3, GAMMA_TITLE, 2019), oa_work(4, GAMMA_TITLE.upper(), 2020)], r"2 candidates pass \(W3, W4\)"),
        ([oa_work(3, "Gamma Model for Granular Media", 2019)], "no candidate passes; best similarity"),
        ([oa_work(3, GAMMA_TITLE, 2016)], "no candidate passes; best similarity 100 for W3"),
        ([oa_work(3, GAMMA_TITLE, 2019) | {"doi": "https://doi.org/10.1000/gamma"}], r"W3 carries DOI 10\.1000/gamma, which OpenAlex resolves to W8"),
    ],
)
def test_a_title_search_is_refused_unless_one_candidate_passes_and_its_doi_names_it(
    project: Path, results: list[dict[str, Any]], reason: str
) -> None:
    api = FakeApi({SEARCH: (200, {"results": results}), f"{OPENALEX}/doi:10.1000/gamma": (200, oa_work(8, GAMMA_TITLE, 2019))})
    report = identify.identify_works(project, project.parent / "cache", keys=[GAMMA], env={}, transport=api)
    assert (report.works[0].found, report.works[0].route, report.changed) == (None, "title_search", ())
    assert re.search(reason, report.works[0].reason)


def test_a_pdf_doi_of_a_cited_paper_falls_through_to_the_title_search(project: Path) -> None:
    data = _pdf(["Beta Method. Abstract: we build on earlier work.", "References: An Earlier Cited Paper, doi 10.1000/cited."])
    (project / "pdfs" / f"{BETA}.pdf").write_bytes(data)
    record = _work(BETA, "Beta Method", pdf=hashlib.sha256(data).hexdigest())
    store.write_record(project / "works" / f"{BETA}.yaml", schema.Work.model_validate(record))
    search = f"{OPENALEX}?{urllib.parse.urlencode({'per_page': '5', 'search': 'Beta Method'})}"
    api = FakeApi(
        {
            f"{OPENALEX}/doi:10.1000/cited": (200, oa_work(7, "An Earlier Cited Paper", 2010)),
            search: (200, {"results": [oa_work(2, "Beta Method", 2021)]}),
        }
    )
    report = identify.identify_works(project, project.parent / "cache", keys=[BETA], env={}, transport=api)
    result = report.works[0]
    assert (result.route, result.found and result.found.id) == ("title_search", "W2")
    assert result.pdf_doi_rejected == ("10.1000/cited", "PDF DOI rejected: title not in the title block of page 1")
    assert "PDF DOI rejected: title not in the title block of page 1" in report.path.read_text(encoding="utf-8")
    assert store.load_project(project).works[BETA].metadata.openalex_id == "W2"


def test_an_openalex_doi_alias_becomes_an_alternative_listed_as_alias(project: Path) -> None:
    alias = oa_work(1, "Alpha Network", 2020) | {"doi": "https://doi.org/10.1000/published"}
    api = FakeApi({f"{OPENALEX}/doi:10.1000/alpha": (200, alias)})
    report = identify.identify_works(project, project.parent / "cache", keys=[ALPHA], env={}, transport=api)
    alpha = store.load_project(project).works[ALPHA]
    assert (report.works[0].found and report.works[0].found.id, alpha.metadata.doi) == ("W1", "10.1000/ALPHA")
    source = schema.SourceRef(artifact="openalex", ref="W1")
    assert alpha.alternatives == [
        schema.Alternative(field="metadata.doi", value="10.1000/published", source=source, note="bibliographic source disagrees")
    ]
    assert "| DOI alias | 10.1000/ALPHA | 10.1000/published |" in report.path.read_text(encoding="utf-8")


@pytest.mark.parametrize("message", [{}, {"DOI": "10.1000/other", "title": ["Delta Net"]}])
def test_a_crossref_answer_that_does_not_name_the_queried_doi_is_refused(project: Path, message: dict[str, Any]) -> None:
    api = FakeApi({"https://api.crossref.org/works/10.1000/delta": (200, {"message": message})})
    before = _records(project)
    with pytest.raises(http.SourceError, match=r"Crossref answered DOI 10\.1000/delta"):
        identify.identify_works(project, project.parent / "cache", keys=[DELTA], env={}, transport=api)
    assert _records(project) == before


def test_a_stored_openalex_id_that_differs_from_the_found_one_is_a_conflict_without_edges_or_writes(project: Path) -> None:
    beta = store.load_project(project).works[BETA]
    store.write_record(
        project / "works" / f"{BETA}.yaml", beta.model_copy(update={"metadata": beta.metadata.model_copy(update={"openalex_id": "W99"})})
    )
    before = _records(project)[f"{BETA}.yaml"]
    report = identify.identify_works(project, project.parent / "cache", env={}, transport=FakeApi(answers()))
    results = {result.key: result for result in report.works}
    assert (results[BETA].found, results[ALPHA].new_edges) == (None, ())  # Alpha's references W2 and W99 confirm no work
    assert re.fullmatch(r"identity conflict: .*W99.*W2", results[BETA].reason)
    assert _records(project)[f"{BETA}.yaml"] == before
    assert "identity conflict" in report.path.read_text(encoding="utf-8")


def test_a_declared_pdf_that_is_not_filed_is_reported_missing_and_the_work_still_enriched(project: Path) -> None:
    (project / "pdfs" / f"{ALPHA}.pdf").unlink()
    report = identify.identify_works(project, project.parent / "cache", keys=[ALPHA], env={}, transport=FakeApi(answers()))
    assert report.works[0].pdf == identify.PdfCheck("missing", f"declared PDF missing: pdfs/{ALPHA}.pdf")
    assert (report.counts().get("PDF missing"), report.counts().get("PDF not filed")) == (1, None)
    assert "declared PDF missing" in report.path.read_text(encoding="utf-8")
    assert store.load_project(project).works[ALPHA].metadata.authors == ["Ada Smith", "Bo Jones"]


def test_a_network_error_leaves_every_record_unchanged(project: Path) -> None:
    api = FakeApi(answers() | {f"{OPENALEX}/doi:10.1000/beta": (403, "forbidden")})
    before = _records(project)
    with pytest.raises(http.SourceError, match=r"doi:10\.1000/beta: HTTP 403"):
        identify.identify_works(project, project.parent / "cache", env={"OPENALEX_API_KEY": "test-key-7f3a"}, transport=api)
    assert _records(project) == before
    assert not (project / "reports").exists()
    assert f"{OPENALEX}/doi:10.1000/alpha?api_key=test-key-7f3a" in api.calls


def test_a_reports_path_that_is_a_file_refuses_the_run_before_any_record_changes(project: Path) -> None:
    (project / "reports").write_text("not a folder\n", encoding="utf-8")
    before = _records(project)
    with pytest.raises(FileExistsError):  # the same run without the file changes all four records (first test)
        identify.identify_works(project, project.parent / "cache", env={}, transport=FakeApi(answers()))
    assert _records(project) == before
    assert (project / "reports").read_text(encoding="utf-8") == "not a folder\n"


def test_a_failed_report_publication_leaves_every_record_unchanged(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    publish = common.files.replace_text

    def fail_for_the_report(path: Path, text: str) -> None:
        if path == project / "reports" / "identify.md":
            msg = "no space left on device"
            raise OSError(msg)
        publish(path, text)

    monkeypatch.setattr(common.files, "replace_text", fail_for_the_report)
    before = _records(project)
    with pytest.raises(OSError, match="no space left on device"):
        identify.identify_works(project, project.parent / "cache", env={}, transport=FakeApi(answers()))
    assert _records(project) == before
    assert not (project / "reports" / "identify.md").exists()


def test_a_cache_folder_inside_the_project_is_refused(project: Path) -> None:
    api = FakeApi({})
    with pytest.raises(ValueError, match="must lie outside the project folder"):
        identify.identify_works(project, project / "works", env={}, transport=api)
    assert api.calls == []
